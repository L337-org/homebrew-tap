#!/usr/bin/env python3

"""Bring each project's formulae up to date with its GitHub releases.

Each project in projects.yaml gets two formulae.  The default one, named as the project's
``formula`` key says, follows the newest full release.  The testing one, the same name with
``-testing`` after it, follows the newest release of either kind, so it carries pre-releases and
also any full release newer than the last pre-release.  A release is a pre-release when GitHub
marks it so; its tag is not read for that, as the apt repository does not read it either.

A release counts only once it serves exactly one file matching the project's ``asset`` pattern.
A formula is written from templates/formula.rb.in.  It carries the checksum GitHub records for
that file, and before a formula is changed the file is downloaded and hashed, so a formula never
names a checksum that the file served does not have.  A formula that would come out the same as
the one already there is left alone, without a download.

A formula is never deleted.  One that exists while its project has no release that could fill it
stops the run, because that means either the releases were withdrawn, which a person should look
at, or GitHub answered wrongly, and the formula is left as it is.

Lives in a script rather than inline in the workflow so that the publishing run and the
pull-request dry run execute the same code.
"""

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import string
import subprocess
import sys
from typing import NoReturn
import tempfile
import urllib.parse
import urllib.request

# The keys a project entry may have, and whether each is required.  Any other key stops the run,
# so that a misspelt optional key is reported rather than silently ignored.
KEYS = {
    "repo": True,
    "formula": True,
    "asset": True,
    "description": True,
    "license": True,
    "bin": True,
    "test": True,
    "homepage": False,
}

TESTING_SUFFIX = "-testing"

# The largest file a formula may name.  Far above any archive a formula should install; the cap
# only has to stop a runaway download from filling the runner's disk.
MAX_ASSET_BYTES = 512 * 1024 * 1024

# Text that goes inside a Ruby string literal in the formula: printable ASCII without the
# characters that would end the string or start an interpolation.  Refusing them is simpler and
# safer than escaping them, and no value a formula needs has one.
RUBY_SAFE = re.compile(r"[ !$-\[\]-~]*")
FORMULA_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
BIN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+_-]*")
DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
VERSION_LINE = re.compile(r'^  version "([^"]*)"$', re.MULTILINE)


def fail(message: str) -> NoReturn:
    """Stop the run with a message, which is all the workflow needs to report it."""
    sys.exit(f"publish: {message}")


def ruby_string(value, what):
    """Return value for use inside a Ruby string literal, or stop the run naming what it is.

    Args:
        value (str): The text to check.
        what (str): What the value is, for the message.

    Returns:
        str: value, unchanged.
    """
    if not isinstance(value, str) or not value or not RUBY_SAFE.fullmatch(value):
        fail(f"{what} is {value!r}; it must be non-empty printable ASCII without a double quote, backslash or #")
    return value


def load_config(path):
    """Load and validate projects.yaml.

    Every mistake is reported naming the file and the entry, never as a traceback, because the
    file is edited by hand and a traceback names a Python type rather than the mistake.

    Args:
        path (str): Path to projects.yaml.

    Returns:
        list: The project entries, each a dict with every required key and a homepage.
    """
    try:
        import yaml
    except ImportError:
        fail("PyYAML is missing; install python3-yaml")
    try:
        with open(path, encoding="utf-8") as handle:
            config = yaml.safe_load(handle)
    except OSError as exc:
        fail(f"cannot read {path}: {exc.strerror or exc}")
    except yaml.YAMLError as exc:
        fail(f"{path} is not valid YAML:\n{exc}")

    if not isinstance(config, dict) or "projects" not in config:
        fail(f"{path} must be a mapping with a projects: list")
    projects = config["projects"]
    if not isinstance(projects, list) or not projects:
        fail(f"{path}: projects: must be a list naming at least one project")

    names = {}
    for position, entry in enumerate(projects, start=1):
        where = f"{path}: entry {position} under projects:"
        if not isinstance(entry, dict):
            fail(f"{where} is not a mapping - got {entry!r}")
        unknown = sorted(set(entry) - set(KEYS))
        if unknown:
            fail(f"{where} has unknown key(s) {', '.join(map(repr, unknown))}; the keys are {', '.join(KEYS)}")
        missing = [key for key, required in KEYS.items() if required and key not in entry]
        if missing:
            fail(f"{where} is missing {', '.join(missing)}")

        repo = entry["repo"]
        if (
            not isinstance(repo, str)
            or repo.count("/") != 1
            or not all(repo.split("/"))
            or any(c.isspace() for c in repo)
        ):
            fail(f"{where} has repo={repo!r}; it must be a single owner/name")

        formula = entry["formula"]
        if not isinstance(formula, str) or not FORMULA_NAME.fullmatch(formula) or formula.endswith(TESTING_SUFFIX):
            fail(
                f"{where} has formula={formula!r}; it must be lower-case letters, digits and hyphens, "
                f"and not end in {TESTING_SUFFIX}, which is added for the testing formula"
            )
        for name in (formula, formula + TESTING_SUFFIX):
            if name in names:
                fail(f"{where} would write the formula {name}, which entry {names[name]} also writes")
            names[name] = position

        ruby_string(entry["asset"], f"{where} asset")
        ruby_string(entry["description"], f"{where} description")
        ruby_string(entry["license"], f"{where} license")
        entry.setdefault("homepage", f"https://github.com/{repo}")
        ruby_string(entry["homepage"], f"{where} homepage")

        bins = entry["bin"]
        if not isinstance(bins, list) or not bins:
            fail(f"{where} bin must be a list naming at least one file in the archive to install")
        for name in bins:
            if not isinstance(name, str) or not BIN_NAME.fullmatch(name):
                fail(f"{where} bin names {name!r}, which is not a plain file name")

        test = entry["test"]
        if not isinstance(test, list) or not test:
            fail(f"{where} test must be a list: a command from bin, then its arguments")
        if test[0] not in bins:
            fail(f"{where} test starts with {test[0]!r}, which is not one of bin: {bins!r}")
        for argument in test[1:]:
            ruby_string(argument, f"{where} test argument")
    return projects


def releases_for(repo):
    """Fetch a repository's releases, newest first, from every page.

    Args:
        repo (str): owner/name.

    Returns:
        list: The releases as GitHub's API gives them.
    """
    gh = shutil.which("gh")
    if not gh:
        fail("gh is not on PATH, so releases cannot be listed")
    result = subprocess.run(  # noqa: S603 - fixed argument list, no shell, repo validated by load_config
        [gh, "api", "--paginate", "--slurp", f"repos/{repo}/releases?per_page=100"],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
        timeout=120,
    )
    if result.returncode != 0:
        fail(
            f"listing the releases of {repo} failed, gh exit {result.returncode}: "
            f"{result.stderr.strip() or '(no message)'}"
        )
    try:
        pages = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        fail(f"gh returned unparseable JSON for the releases of {repo}: {exc}")
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        fail(f"gh returned the releases of {repo} in an unexpected shape: not a list of pages")
    return [release for page in pages for release in page]


def matching_asset(project, release):
    """Return the one uploaded asset of a release matching the project's pattern, or None.

    Args:
        project (dict): A validated project entry.
        release (dict): A release from the API.

    Returns:
        dict or None: The asset, or None if the release serves none.
    """
    matches = [
        asset
        for asset in release.get("assets") or []
        if fnmatch.fnmatchcase(asset.get("name", ""), project["asset"]) and asset.get("state", "uploaded") == "uploaded"
    ]
    if len(matches) > 1:
        names = ", ".join(asset["name"] for asset in matches)
        fail(
            f"release {release.get('tag_name')!r} of {project['repo']} serves {len(matches)} files matching "
            f"{project['asset']!r} ({names}), so which one the formula should name is not known"
        )
    return matches[0] if matches else None


def select(project, releases):
    """Pick the release each of a project's two formulae should follow.

    Args:
        project (dict): A validated project entry.
        releases (list): The project's releases, newest first.

    Returns:
        dict: Formula name to (release, asset), for each formula that has a release; a formula
        with none is absent.
    """
    chosen = {}
    default = project["formula"]
    testing = default + TESTING_SUFFIX
    for release in releases:
        if release.get("draft") is True:
            continue
        asset = matching_asset(project, release)
        if asset is None:
            continue
        chosen.setdefault(testing, (release, asset))
        if release.get("prerelease") is not True:
            chosen.setdefault(default, (release, asset))
        if default in chosen:
            break
    return chosen


def class_name(formula):
    """Return the Ruby class name Homebrew expects for a formula name, as quaffed-testing -> QuaffedTesting."""
    return "".join(part[:1].upper() + part[1:] for part in formula.split("-"))


def other_formula(project, formula):
    """Return the name of a project's formula other than the one given."""
    default = project["formula"]
    return default + TESTING_SUFFIX if formula == default else default


def version_of(tag):
    """Return the version a release's tag names: the tag, without a v before a digit."""
    version = tag[1:] if re.match(r"v[0-9]", tag) else tag
    if not VERSION.fullmatch(version):
        fail(f"the tag {tag!r} does not name a version a formula can carry")
    return version


def render(template, project, formula, release, asset, sha256, other_published):
    """Return the text of one formula.

    The two formulae install the same commands, so each declares that it conflicts with the other,
    but only while the other is published: Homebrew warns every user who installs a formula naming
    a conflict it cannot find, and tells them to remove the line.

    Args:
        template (str): The text of templates/formula.rb.in.
        project (dict): A validated project entry.
        formula (str): The formula's name.
        release (dict): The release it follows.
        asset (dict): The file it installs from.
        sha256 (str): That file's checksum, as hex.
        other_published (bool): Whether the project's other formula is published too.

    Returns:
        str: The formula.
    """
    other = other_formula(project, formula)
    url = asset.get("browser_download_url", "")
    prefix = f"https://github.com/{project['repo']}/releases/download/"
    if not isinstance(url, str) or not url.startswith(prefix):
        fail(f"{asset.get('name')!r} of {project['repo']} has the download URL {url!r}, which is not under {prefix}")
    ruby_string(url, f"the download URL of {asset.get('name')!r}")
    conflicts = f'\n  conflicts_with "{other}", because: "both install the same commands"\n' if other_published else ""
    arguments = [f'bin/"{project["test"][0]}"'] + [f'"{argument}"' for argument in project["test"][1:]]
    return string.Template(template).substitute(
        class_name=class_name(formula),
        description=project["description"],
        homepage=project["homepage"],
        url=url,
        version=version_of(str(release.get("tag_name", ""))),
        sha256=sha256,
        license=project["license"],
        conflicts=conflicts,
        install="\n".join(f'    bin.install "{name}"' for name in project["bin"]),
        test=", ".join(arguments),
    )


def recorded_digest(project, release, asset):
    """Return the sha256 GitHub records for a release file, as hex, or stop the run naming it."""
    digest = asset.get("digest")
    match = DIGEST.fullmatch(digest) if isinstance(digest, str) else None
    if not match:
        fail(
            f"{asset.get('name')!r} of release {release.get('tag_name')!r} of {project['repo']} has the digest "
            f"{digest!r}, not a sha256 one, so the file served cannot be checked; nothing was written"
        )
    return match.group(1)


def download_sha256(url, serve_from=None):
    """Download a file and return its sha256 as hex, without keeping it.

    The URL comes from an API response, so it is held to the origin it should have; the redirect
    GitHub then sends to its file host is followed.

    Args:
        url (str): The asset's download URL.
        serve_from (str): For the offline tests only: read the file from this directory, at the
            URL's path, rather than from the network.

    Returns:
        str: The sha256 of the bytes served.
    """
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "github.com":
        fail(f"refusing to download {url!r}: expected an https URL on github.com")
    digest = hashlib.sha256()
    total = 0
    try:
        if serve_from is not None:
            opened = open(os.path.join(serve_from, parsed.path.lstrip("/")), "rb")  # noqa: SIM115 - closed below
        else:
            opened = urllib.request.urlopen(url, timeout=300)  # noqa: S310 - scheme and host checked above
        with opened as response:
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_ASSET_BYTES:
                    fail(f"{url} is larger than {MAX_ASSET_BYTES} bytes, so it was not downloaded in full")
                digest.update(chunk)
    except OSError as exc:
        fail(f"downloading {url} failed after {total} bytes: {exc}")
    return digest.hexdigest()


def write_atomically(path, text):
    """Replace path with text, readable by all, so a failure leaves either the old file or the new one."""
    directory = os.path.dirname(path) or "."
    handle, partial = tempfile.mkstemp(dir=directory, prefix=".publish-", suffix=".rb")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        # mkstemp makes the file readable by its owner alone, and the rename keeps that; brew style
        # refuses a formula others cannot read.
        os.chmod(partial, 0o644)  # noqa: S103 - a formula is published, so readable by all
        os.replace(partial, path)
    finally:
        if os.path.exists(partial):
            os.remove(partial)


def publish(projects, template, formula_dir, serve_from=None):
    """Bring every project's formulae up to date, and return the paths of those changed.

    Args:
        projects (list): Validated project entries.
        template (str): The text of templates/formula.rb.in.
        formula_dir (str): The directory holding the formulae.
        serve_from (str): Passed to download_sha256; for the offline tests only.

    Returns:
        list: Paths of the formulae written, in the order written.
    """
    changed = []
    for project in projects:
        releases = releases_for(project["repo"])
        chosen = select(project, releases)
        print(f"{project['repo']}: {len(releases)} release(s) listed", file=sys.stderr)
        for formula in (project["formula"], project["formula"] + TESTING_SUFFIX):
            path = os.path.join(formula_dir, f"{formula}.rb")
            existing = None
            if os.path.exists(path):
                with open(path, encoding="utf-8") as handle:
                    existing = handle.read()
            if formula not in chosen:
                if existing is not None:
                    kind = "full release" if formula == project["formula"] else "release"
                    fail(
                        f"{path} exists, but {project['repo']} lists no {kind} serving a file matching "
                        f"{project['asset']!r}, so there is nothing for it to follow; it was left as it is.  "
                        f"If the releases were withdrawn, delete the formula by pull request"
                    )
                print(f"  {formula}: no release to follow yet, so there is no formula", file=sys.stderr)
                continue
            release, asset = chosen[formula]
            expected = recorded_digest(project, release, asset)
            # Every formula is published once this run ends: one with nothing to follow stops the run.
            other_published = other_formula(project, formula) in chosen
            text = render(template, project, formula, release, asset, expected, other_published)
            if text == existing:
                print(f"  {formula}: {release['tag_name']}, unchanged", file=sys.stderr)
                continue
            served = download_sha256(asset["browser_download_url"], serve_from)
            if served != expected:
                fail(
                    f"{asset['name']!r} of release {release['tag_name']!r} of {project['repo']} is served with "
                    f"sha256 {served}, but GitHub records {expected} for it, so {path} was not written"
                )
            write_atomically(path, text)
            changed.append(path)
            found = VERSION_LINE.search(existing) if existing else None
            before = found.group(1) if found else None
            print(
                f"  {formula}: {'written at' if before is None else f'{before} ->'} {version_of(release['tag_name'])}",
                file=sys.stderr,
            )
    return changed


def main():
    """Parse the arguments and publish."""
    parser = argparse.ArgumentParser(description="Bring each project's formulae up to date with its releases.")
    parser.add_argument("--config", required=True, help="path to projects.yaml")
    parser.add_argument("--template", required=True, help="path to templates/formula.rb.in")
    parser.add_argument("--formula-dir", required=True, help="the directory holding the formulae (must exist)")
    parser.add_argument("--changed", required=True, help="file to write the changed formulae's paths to, one a line")
    parser.add_argument(
        "--serve-from",
        help="offline tests only, never in CI or production: read each download from this directory, at its URL's path",
    )
    args = parser.parse_args()
    # A relaxation that is on says so, so a run can be audited from its own output.
    if args.serve_from is not None:
        print(
            f"WARNING: --serve-from is set, so each file is read from {args.serve_from} rather than "
            "downloaded, and its checksum is whatever that directory holds.  This is for the offline tests only.",
            file=sys.stderr,
        )
    if not os.path.isdir(args.formula_dir):
        fail(f"--formula-dir is not a directory: {args.formula_dir}")
    try:
        with open(args.template, encoding="utf-8") as handle:
            template = handle.read()
    except OSError as exc:
        fail(f"cannot read the template {args.template}: {exc.strerror or exc}")

    changed = publish(load_config(args.config), template, args.formula_dir, args.serve_from)
    with open(args.changed, "w", encoding="utf-8") as out:
        out.writelines(f"{path}\n" for path in changed)
    print(f"{len(changed)} formula(e) changed", file=sys.stderr)


if __name__ == "__main__":
    main()

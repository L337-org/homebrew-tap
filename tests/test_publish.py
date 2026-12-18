"""Tests for scripts/publish.py and scripts/commit-formulae.py, against a stubbed GitHub.

Each test runs a script as the workflow does, with a stub gh first on PATH and each download
read from a directory through --serve-from, so nothing here needs the network or a token.
"""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLISH = os.path.join(ROOT, "scripts", "publish.py")
COMMIT = os.path.join(ROOT, "scripts", "commit-formulae.py")
TEMPLATE = os.path.join(ROOT, "templates", "formula.rb.in")

# Answers `gh api --paginate --slurp repos/<owner>/<name>/releases?per_page=100` from
# $FIXTURES/<owner>_<name>.json, which holds one page of releases, or FAIL to stand in for an API
# error.  Answers `gh api graphql --input -` by keeping the request in $FIXTURES/graphql-request.json
# and printing $FIXTURES/graphql-reply.json, exiting with the status in graphql-status if present.
STUB = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import os, sys
    fixtures = os.environ["FIXTURES"]
    args = sys.argv[1:]
    if args[:2] == ["api", "graphql"]:
        if args != ["api", "graphql", "--input", "-"]:
            sys.exit(f"stub gh: unexpected arguments: {args}")
        with open(os.path.join(fixtures, "graphql-request.json"), "w") as out:
            out.write(sys.stdin.read())
        status = 0
        if os.path.exists(os.path.join(fixtures, "graphql-status")):
            status = int(open(os.path.join(fixtures, "graphql-status")).read())
        reply = open(os.path.join(fixtures, "graphql-reply.json")).read()
        (sys.stderr if status else sys.stdout).write(reply)
        sys.exit(status)
    if len(args) != 4 or args[:3] != ["api", "--paginate", "--slurp"] or not args[3].endswith("/releases?per_page=100"):
        sys.exit(f"stub gh: unexpected arguments: {args}")
    repo = args[3].removeprefix("repos/").removesuffix("/releases?per_page=100")
    path = os.path.join(fixtures, repo.replace("/", "_") + ".json")
    text = open(path).read()
    if text.strip() == "FAIL":
        sys.stderr.write("HTTP 503: upstream is having a bad day\\n")
        sys.exit(1)
    sys.stdout.write("[" + text + "]")
    """
)

CONFIG = textwrap.dedent(
    """\
    projects:
      - repo: org/tool
        formula: tool
        asset: tool-*-macos-universal.tar.gz
        description: Does a thing well
        license: MIT
        bin: [tool]
        test: [tool, --version]
    """
)


class Case(unittest.TestCase):
    """A scratch tap, a fixtures directory and a served-files directory, per test."""

    def setUp(self):
        """Lay out the scratch directories and the stub."""
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = scratch.name
        for name in ("bin", "fixtures", "served", "Formula"):
            os.mkdir(os.path.join(self.dir, name))
        stub = os.path.join(self.dir, "bin", "gh")
        with open(stub, "w") as out:
            out.write(STUB)
        os.chmod(stub, 0o700)
        self.config(CONFIG)
        self.releases = []

    def path(self, *parts):
        """Return a path inside the scratch directory."""
        return os.path.join(self.dir, *parts)

    def config(self, text):
        """Write projects.yaml."""
        with open(self.path("projects.yaml"), "w") as out:
            out.write(text)

    def release(self, tag, prerelease=False, draft=False, assets=None, payload=None, digest=None):
        """Add a release, newest last, serving one archive unless assets is given.

        Returns:
            str: The sha256 of the archive served, as hex.
        """
        payload = payload if payload is not None else f"archive of {tag}".encode()
        name = f"tool-{tag.lstrip('v')}-macos-universal.tar.gz"
        url_path = f"org/tool/releases/download/{tag}/{name}"
        os.makedirs(os.path.dirname(self.path("served", url_path)), exist_ok=True)
        with open(self.path("served", url_path), "wb") as out:
            out.write(payload)
        sha = hashlib.sha256(payload).hexdigest()
        if assets is None:
            assets = [
                {
                    "name": name,
                    "state": "uploaded",
                    "browser_download_url": f"https://github.com/{url_path}",
                    "digest": digest if digest is not None else f"sha256:{sha}",
                }
            ]
        self.releases.insert(0, {"tag_name": tag, "prerelease": prerelease, "draft": draft, "assets": assets})
        return sha

    def run_publish(self):
        """Run publish.py over the scratch tap; return (exit status, output)."""
        with open(self.path("fixtures", "org_tool.json"), "w") as out:
            out.write(json.dumps(self.releases))
        env = dict(os.environ, FIXTURES=self.path("fixtures"), PATH=self.path("bin") + os.pathsep + os.environ["PATH"])
        result = subprocess.run(  # noqa: S603 - the script under test, no shell
            [
                sys.executable,
                PUBLISH,
                "--config",
                self.path("projects.yaml"),
                "--template",
                TEMPLATE,
                "--formula-dir",
                self.path("Formula"),
                "--changed",
                self.path("changed"),
                "--serve-from",
                self.path("served"),
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
            check=False,
        )
        return result.returncode, result.stdout + result.stderr

    def formula(self, name):
        """Return a written formula's text, or an empty string if there is none."""
        path = self.path("Formula", f"{name}.rb")
        if not os.path.exists(path):
            return ""
        with open(path) as handle:
            return handle.read()

    def changed(self):
        """Return the formula names the run listed as changed."""
        with open(self.path("changed")) as handle:
            return [os.path.basename(line.strip()).removesuffix(".rb") for line in handle if line.strip()]

    def assert_ok(self):
        """Run publish.py and assert it succeeded; return its output."""
        status, output = self.run_publish()
        self.assertEqual(status, 0, output)
        return output

    def assert_fails(self, *fragments):
        """Run publish.py and assert it failed saying each fragment; return its output."""
        status, output = self.run_publish()
        self.assertNotEqual(status, 0, output)
        self.assertNotIn("Traceback", output)
        for fragment in fragments:
            self.assertIn(fragment, output)
        return output


class Selection(Case):
    """Which release each formula follows."""

    def test_pre_release_alone_fills_only_the_testing_formula(self):
        """A project with only pre-releases is installable from -testing, and has no default formula."""
        sha = self.release("v0.1.2", prerelease=True)
        self.assert_ok()
        self.assertEqual(self.formula("tool"), "")
        text = self.formula("tool-testing")
        self.assertIn('version "0.1.2"', text)
        self.assertIn(f'sha256 "{sha}"', text)
        self.assertEqual(self.changed(), ["tool-testing"])

    def test_newer_full_release_fills_both(self):
        """A full release newer than every pre-release is what both formulae follow."""
        self.release("v1.0.0-rc1", prerelease=True)
        sha = self.release("v1.0.0")
        self.assert_ok()
        for name in ("tool", "tool-testing"):
            self.assertIn('version "1.0.0"', self.formula(name))
            self.assertIn(f'sha256 "{sha}"', self.formula(name))

    def test_pre_release_does_not_replace_the_default(self):
        """A pre-release newer than the last full release moves only the testing formula."""
        self.release("v1.0.0")
        self.release("v1.1.0-rc1", prerelease=True)
        self.assert_ok()
        self.assertIn('version "1.0.0"', self.formula("tool"))
        self.assertIn('version "1.1.0-rc1"', self.formula("tool-testing"))

    def test_the_flag_decides_not_the_tag(self):
        """A release not marked pre-release is a full release whatever its tag says, as in the apt repository."""
        self.release("v0.2.0")
        self.assert_ok()
        self.assertIn('version "0.2.0"', self.formula("tool"))

    def test_drafts_and_releases_without_the_file_are_passed_over(self):
        """A draft, and a release not serving the archive, leave the formula on the release before."""
        self.release("v1.0.0")
        self.release("v1.1.0", assets=[])
        self.release("v1.2.0", draft=True)
        self.assert_ok()
        self.assertIn('version "1.0.0"', self.formula("tool"))
        self.assertIn('version "1.0.0"', self.formula("tool-testing"))

    def test_no_release_yet_writes_nothing_and_succeeds(self):
        """A project added before its first archive is a wait, not a failure."""
        self.release("v0.1.0", assets=[])
        output = self.assert_ok()
        self.assertEqual(os.listdir(self.path("Formula")), [])
        self.assertIn("no release to follow yet", output)

    def test_two_matching_files_stop_the_run(self):
        """A release serving two files that match leaves no way to choose, so nothing is written."""
        self.release("v1.0.0")
        twin = dict(self.releases[0]["assets"][0], name="tool-1.0.0-extra-macos-universal.tar.gz")
        self.releases[0]["assets"].append(twin)
        self.assert_fails("serves 2 files matching", "'v1.0.0'")
        self.assertEqual(os.listdir(self.path("Formula")), [])


class Checksums(Case):
    """The formula carries the served file's checksum, or nothing changes."""

    def test_a_served_file_that_differs_from_its_digest_stops_the_run(self):
        """The file is downloaded and hashed before a formula names it."""
        self.release("v1.0.0", digest="sha256:" + "0" * 64)
        self.assert_fails("'tool-1.0.0-macos-universal.tar.gz'", "is served with sha256", "was not written")
        self.assertEqual(self.formula("tool"), "")
        self.assertEqual(self.formula("tool-testing"), "")

    def test_a_missing_file_stops_the_run(self):
        """A release whose file cannot be downloaded names the file."""
        self.release("v1.0.0")
        os.remove(self.path("served", "org/tool/releases/download/v1.0.0/tool-1.0.0-macos-universal.tar.gz"))
        self.assert_fails("downloading https://github.com/org/tool/releases/download/v1.0.0/tool-1.0.0")
        self.assertEqual(self.formula("tool"), "")

    def test_a_file_without_a_digest_stops_the_run(self):
        """Without GitHub's digest the served file cannot be checked, so nothing is written."""
        self.release("v1.0.0")
        del self.releases[0]["assets"][0]["digest"]
        self.assert_fails("'tool-1.0.0-macos-universal.tar.gz'", "not a sha256 one", "nothing was written")
        self.assertEqual(self.formula("tool"), "")

    def test_a_download_url_off_github_is_refused(self):
        """The URL comes from an API reply, so it is held to the project's releases."""
        self.release("v1.0.0")
        self.releases[0]["assets"][0]["browser_download_url"] = "https://example.com/tool.tar.gz"
        self.assert_fails(
            "'https://example.com/tool.tar.gz'", "is not under https://github.com/org/tool/releases/download/"
        )

    def test_an_unchanged_formula_is_not_downloaded_again(self):
        """A second run finds nothing to do, and does not fetch the file."""
        self.release("v1.0.0")
        self.assert_ok()
        os.remove(self.path("served", "org/tool/releases/download/v1.0.0/tool-1.0.0-macos-universal.tar.gz"))
        output = self.assert_ok()
        self.assertEqual(self.changed(), [])
        self.assertIn("tool: v1.0.0, unchanged", output)

    def test_a_hand_edit_is_replaced(self):
        """A formula edited by hand is written again from the template."""
        self.release("v1.0.0")
        self.assert_ok()
        with open(self.path("Formula", "tool.rb"), "a") as out:
            out.write("# an edit\n")
        self.assert_ok()
        self.assertEqual(self.changed(), ["tool"])
        self.assertNotIn("an edit", self.formula("tool"))


class Failures(Case):
    """Failures that leave the tap as it was."""

    def test_an_existing_formula_with_nothing_to_follow_stops_the_run(self):
        """A formula is never deleted: releases that vanish need a person, and the file is left alone."""
        with open(self.path("Formula", "tool.rb"), "w") as out:
            out.write("kept\n")
        self.release("v0.1.0", prerelease=True)
        self.assert_fails("tool.rb exists", "no full release serving a file")
        self.assertEqual(self.formula("tool"), "kept\n")

    def test_an_api_failure_names_the_project_and_quotes_gh(self):
        """A failed listing says which project and what gh said."""
        with open(self.path("fixtures", "org_tool.json"), "w") as out:
            out.write("FAIL")
        status, output = self.run_publish_raw()
        self.assertNotEqual(status, 0)
        self.assertIn("listing the releases of org/tool failed", output)
        self.assertIn("HTTP 503", output)

    def run_publish_raw(self):
        """Run publish.py without rewriting the fixture."""
        env = dict(os.environ, FIXTURES=self.path("fixtures"), PATH=self.path("bin") + os.pathsep + os.environ["PATH"])
        result = subprocess.run(  # noqa: S603 - the script under test, no shell
            [
                sys.executable,
                PUBLISH,
                "--config",
                self.path("projects.yaml"),
                "--template",
                TEMPLATE,
                "--formula-dir",
                self.path("Formula"),
                "--changed",
                self.path("changed"),
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
            check=False,
        )
        return result.returncode, result.stdout + result.stderr


class Config(Case):
    """projects.yaml mistakes are reported naming the mistake."""

    def check(self, replace, by, *fragments):
        """Change one line of the config and assert the run fails saying each fragment."""
        self.assertIn(replace, CONFIG)
        self.config(CONFIG.replace(replace, by))
        self.release("v1.0.0")
        self.assert_fails(*fragments)

    def test_unknown_key(self):
        """A misspelt key is reported, not ignored."""
        self.check("    license: MIT\n", "    licence: MIT\n", "unknown key(s) 'licence'")

    def test_testing_suffix(self):
        """The default formula's name cannot end in -testing."""
        self.check("formula: tool\n", "formula: tool-testing\n", "not end in -testing")

    def test_bad_formula_name(self):
        """A formula name Homebrew would not accept is refused."""
        self.check("formula: tool\n", "formula: Tool\n", "formula='Tool'")

    def test_test_command_not_installed(self):
        """The test must run something the formula installs."""
        self.check("test: [tool, --version]", "test: [other, --version]", "'other', which is not one of bin")

    def test_text_that_would_break_the_formula(self):
        """A quote in a value would end a Ruby string, so it is refused."""
        self.check("Does a thing well", 'Does a "thing" well', "description is 'Does a \"thing\" well'")

    def test_bad_repo(self):
        """A repo that is not owner/name is a config mistake, not an API 404."""
        self.check("repo: org/tool", "repo: tool", "repo='tool'")

    def test_two_entries_writing_one_formula(self):
        """Two projects cannot write the same formula."""
        entry = CONFIG.split("projects:\n", 1)[1]
        self.config(CONFIG + entry.replace("repo: org/tool", "repo: org/other"))
        self.release("v1.0.0")
        self.assert_fails("would write the formula tool, which entry 1 also writes")


class Formula(Case):
    """The formula written."""

    def test_formula_text(self):
        """The whole formula, so a change to the template is seen in review."""
        sha = self.release("v1.0.0")
        self.assert_ok()
        expected = textwrap.dedent(
            f"""\
            # Written by scripts/publish.py from projects.yaml and templates/formula.rb.in.  An edit here is
            # replaced by the next publish run, so change one of those instead.
            class ToolTesting < Formula
              desc "Does a thing well"
              homepage "https://github.com/org/tool"
              url "https://github.com/org/tool/releases/download/v1.0.0/tool-1.0.0-macos-universal.tar.gz"
              version "1.0.0"
              sha256 "{sha}"
              license "MIT"

              depends_on :macos

              conflicts_with "tool", because: "both install the same commands"

              def install
                bin.install "tool"
              end

              test do
                system bin/"tool", "--version"
              end
            end
            """
        )
        self.assertEqual(self.formula("tool-testing"), expected)
        self.assertIn("class Tool < Formula", self.formula("tool"))
        self.assertIn('conflicts_with "tool-testing"', self.formula("tool"))

    @unittest.skipUnless(shutil.which("ruby"), "ruby is not installed")
    def test_formula_is_valid_ruby(self):
        """Ruby parses what is written."""
        self.release("v1.0.0")
        self.assert_ok()
        for name in ("tool", "tool-testing"):
            result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
                [shutil.which("ruby") or "ruby", "-c", self.path("Formula", f"{name}.rb")],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class Commit(Case):
    """commit-formulae.py sends one commit, on top of the head the formulae came from."""

    def run_commit(self, reply, status=0):
        """Run commit-formulae.py from the scratch tap; return (exit status, output, request)."""
        with open(self.path("fixtures", "graphql-reply.json"), "w") as out:
            out.write(reply)
        if status:
            with open(self.path("fixtures", "graphql-status"), "w") as out:
                out.write(str(status))
        env = dict(os.environ, FIXTURES=self.path("fixtures"), PATH=self.path("bin") + os.pathsep + os.environ["PATH"])
        result = subprocess.run(  # noqa: S603 - the script under test, no shell
            [
                sys.executable,
                COMMIT,
                "--repo",
                "org/tap",
                "--branch",
                "main",
                "--expected-head",
                "a" * 40,
                "--changed",
                self.path("changed"),
            ],
            capture_output=True,
            text=True,
            env=env,
            cwd=self.dir,
            timeout=60,
            check=False,
        )
        request_path = self.path("fixtures", "graphql-request.json")
        request = json.load(open(request_path)) if os.path.exists(request_path) else None
        return result.returncode, result.stdout + result.stderr, request

    def written(self):
        """Publish one release, and make the changed list relative to the scratch tap."""
        self.release("v1.0.0")
        self.assert_ok()
        with open(self.path("changed"), "w") as out:
            out.write("Formula/tool.rb\nFormula/tool-testing.rb\n")

    def test_one_commit_with_every_formula(self):
        """Both formulae go in one commit, which names the head it was worked out from."""
        self.written()
        reply = json.dumps(
            {
                "data": {
                    "createCommitOnBranch": {
                        "commit": {"oid": "b" * 40, "url": "u", "signature": {"isValid": True, "state": "VALID"}}
                    }
                }
            }
        )
        status, output, request = self.run_commit(reply)
        self.assertEqual(status, 0, output)
        commit = request["variables"]["input"]
        self.assertEqual(commit["expectedHeadOid"], "a" * 40)
        self.assertEqual(commit["branch"], {"repositoryNameWithOwner": "org/tap", "branchName": "main"})
        self.assertEqual(commit["message"]["headline"], "Publish tool 1.0.0, tool-testing 1.0.0")
        additions = {a["path"]: base64.b64decode(a["contents"]).decode() for a in commit["fileChanges"]["additions"]}
        self.assertEqual(additions["Formula/tool.rb"], self.formula("tool"))
        self.assertEqual(sorted(additions), ["Formula/tool-testing.rb", "Formula/tool.rb"])
        self.assertIn("signature: valid=True state=VALID", output)

    def test_a_refused_commit_quotes_github(self):
        """A branch that moved, or a rule broken, fails naming the files and quoting GitHub."""
        self.written()
        status, output, _ = self.run_commit("Expected branch to point to aaaa but it did not", status=1)
        self.assertNotEqual(status, 0)
        self.assertIn("committing Formula/tool.rb, Formula/tool-testing.rb to main of org/tap", output)
        self.assertIn("Expected branch to point to", output)

    def test_nothing_to_commit_is_refused(self):
        """An empty list is a mistake in the workflow, not a commit with no change."""
        with open(self.path("changed"), "w") as out:
            out.write("")
        status, output, request = self.run_commit("{}")
        self.assertNotEqual(status, 0)
        self.assertIn("names no formula", output)
        self.assertIsNone(request)


if __name__ == "__main__":
    unittest.main()

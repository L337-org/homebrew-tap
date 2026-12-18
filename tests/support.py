"""What the tests of publish.py and commit-formulae.py share: a stubbed gh and a scratch tap.

Each test runs a script as the workflow does, with the stub gh first on PATH and each download
read from a directory through --serve-from, so nothing here needs the network or a token.
"""

import hashlib
import json
import os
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

"""Tests for scripts/commit-formulae.py, against a stubbed gh (tests/support.py)."""

import base64
import json
import os
import subprocess
import sys
import unittest

from support import COMMIT, Case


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

    def test_a_path_outside_the_repository_is_refused(self):
        """Only paths inside the repository are committed, and nothing is sent otherwise."""
        for path in ("/etc/passwd", "Formula/../../x.rb"):
            with self.subTest(path=path):
                with open(self.path("changed"), "w") as out:
                    out.write(path + "\n")
                status, output, request = self.run_commit("{}")
                self.assertNotEqual(status, 0)
                self.assertIn("is not a path inside the repository", output)
                self.assertIsNone(request)

    def test_a_reply_naming_no_commit_fails(self):
        """GitHub accepting the request but naming no commit is reported, quoting the reply."""
        self.written()
        status, output, _ = self.run_commit('{"data": {"createCommitOnBranch": null}}')
        self.assertNotEqual(status, 0)
        self.assertIn("its reply does not name it", output)
        self.assertIn("createCommitOnBranch", output)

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

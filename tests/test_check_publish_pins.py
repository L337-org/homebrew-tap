"""Tests for scripts/check-publish-pins.sh: it refuses what it should, not only passes this repository."""

import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PINS = os.path.join(ROOT, "scripts", "check-publish-pins.sh")
DISPATCH = os.path.join(ROOT, "scripts", "check-dispatch-inputs.py")
BASH = shutil.which("bash") or "bash"
SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"


class Scratch(unittest.TestCase):
    """A scratch directory per test."""

    def setUp(self):
        """Make the scratch directory."""
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = scratch.name

    def write(self, name, text):
        """Write a workflow file and return its path."""
        path = os.path.join(self.dir, name)
        with open(path, "w") as out:
            out.write(text)
        return path


@unittest.skipUnless(shutil.which("bash"), "bash is not installed")
class PublishPins(Scratch):
    """The publish workflow takes only commit SHAs, and nothing from the shared workflows."""

    def passes(self, *uses):
        """Return whether the check passes a workflow with these uses: lines."""
        steps = "".join(f"      - uses: {line}\n" for line in uses)
        path = self.write("w.yaml", f"jobs:\n  a:\n    steps:\n{steps}")
        result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [BASH, PINS, path], capture_output=True, text=True, timeout=60, check=False
        )
        return result.returncode == 0

    def test_accepted(self):
        """A full SHA, quoted or not, and a local action."""
        self.assertTrue(self.passes(f"actions/checkout@{SHA} # v7.0.1"))
        self.assertTrue(self.passes(f"'actions/checkout@{SHA}'"))
        self.assertTrue(self.passes("./.github/actions/thing"))

    def test_refused(self):
        """The shared workflows at any ref, a tag, a branch, a short SHA, and one bad among good."""
        for uses in (
            ["L337-org/github-workflows/actions/repo-hygiene@v2"],
            [f"L337-org/github-workflows/actions/repo-hygiene@{SHA}"],
            [f"l337-org/github-workflows/actions/repo-hygiene@{SHA}"],
            ["actions/checkout@v7"],
            ["actions/checkout@main"],
            [f"actions/checkout@{SHA[:12]}"],
            [f"actions/checkout@{SHA}", "actions/setup-python@v6"],
        ):
            with self.subTest(uses=uses):
                self.assertFalse(self.passes(*uses))

    def test_nothing_to_check_is_not_a_pass(self):
        """A workflow with no uses: at all fails, since the pattern more likely stopped matching."""
        path = self.write("w.yaml", "jobs:\n  a:\n    steps:\n      - run: true\n")
        result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [BASH, PINS, path], capture_output=True, text=True, timeout=60, check=False
        )
        self.assertNotEqual(result.returncode, 0)

    def test_this_repository(self):
        """The real publish workflow passes."""
        result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [BASH, PINS], capture_output=True, text=True, cwd=ROOT, timeout=60, check=False
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

"""Tests for scripts/check-dispatch-inputs.py: it refuses what it should, not only passes this repository."""

import os
import shutil
import subprocess
import sys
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


class DispatchInputs(Scratch):
    """No workflow that can be dispatched takes inputs."""

    def passes(self, on_block, name="w"):
        """Return whether the check passes a workflow with this on: block."""
        path = self.write(f"{name}.yaml", f"name: x\n{on_block}\njobs:\n  a:\n    runs-on: ubuntu-latest\n")
        result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [sys.executable, DISPATCH, path], capture_output=True, text=True, timeout=60, check=False
        )
        return result.returncode == 0

    def test_accepted(self):
        """Dispatch triggers without inputs, in each form YAML allows."""
        for block in (
            'on:\n  schedule:\n    - cron: "23 * * * *"\n  workflow_dispatch:\n\npermissions:\n  contents: read',
            "on:\n  push:\n  workflow_dispatch:",
            "on:\n  workflow_dispatch:  # by hand\n  # inputs: would go here\npermissions: {}",
            "on:\n  workflow_dispatch: {}",
            "on: [push, workflow_dispatch]",
            "on: workflow_dispatch",
        ):
            with self.subTest(block=block):
                self.assertTrue(self.passes(block))

    def test_refused(self):
        """Inputs in every spelling, an unparseable file, and no dispatch trigger at all."""
        for block in (
            "on:\n  workflow_dispatch:\n    inputs:\n      force:\n        type: boolean",
            "on:\n  workflow_dispatch: {inputs: {force: {type: boolean}}}",
            "on:\n  workflow_dispatch:\n    # why\n    inputs:\n      x: {}",
            'on:\n  "workflow_dispatch":\n    inputs:\n      x: {}',
            '"on":\n  workflow_dispatch:\n    inputs:\n      x: {}',
            "on: {workflow_dispatch: {inputs: {x: {}}}}",
            "on:\n  workflow_dispatch:\n    inputs: [unclosed",
            "on:\n  push:",
        ):
            with self.subTest(block=block):
                self.assertFalse(self.passes(block))

    def test_one_bad_of_two(self):
        """One bad workflow among good ones fails the whole check."""
        good = self.write("good.yaml", "on:\n  workflow_dispatch:\njobs: {}\n")
        bad = self.write("bad.yaml", "on:\n  workflow_dispatch:\n    inputs:\n      x: {}\njobs: {}\n")
        result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [sys.executable, DISPATCH, good, bad], capture_output=True, text=True, timeout=60, check=False
        )
        self.assertNotEqual(result.returncode, 0)

    def test_this_repository(self):
        """The real workflows pass."""
        result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [sys.executable, DISPATCH], capture_output=True, text=True, cwd=ROOT, timeout=60, check=False
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

"""Tests that projects.yaml and Formula/ agree."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import publish  # noqa: E402 - found through the path set above


class Projects(unittest.TestCase):
    """The real projects.yaml and Formula/ of this repository."""

    def test_the_list_is_valid(self):
        """projects.yaml passes the checks the publish run makes."""
        self.assertTrue(publish.load_config(os.path.join(ROOT, "projects.yaml")))

    def test_every_formula_is_a_listed_projects(self):
        """A formula left behind when its project was removed would never be updated again."""
        projects = publish.load_config(os.path.join(ROOT, "projects.yaml"))
        listed = {name for p in projects for name in (p["formula"], p["formula"] + publish.TESTING_SUFFIX)}
        present = {f.removesuffix(".rb") for f in os.listdir(os.path.join(ROOT, "Formula")) if f.endswith(".rb")}
        self.assertEqual(present - listed, set(), "formulae with no entry in projects.yaml")


if __name__ == "__main__":
    unittest.main()

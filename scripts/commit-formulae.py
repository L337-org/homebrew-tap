#!/usr/bin/env python3

"""Commit the formulae publish.py changed to a branch, through GitHub's API, as one commit.

The commit is made by GitHub on behalf of whoever owns the token, which in the publish workflow
is the Push to Tap App.  GitHub signs a commit it makes this way, so it meets the branch's
signed-commits rule with no signing key anywhere in this repository.

The commit names the branch's head that the formulae were worked out from.  If the branch has
moved since, GitHub refuses the commit and nothing changes; the next run starts from the new head.

Usage: commit-formulae.py --repo OWNER/NAME --branch BRANCH --expected-head SHA --changed FILE
The token is read by gh from GH_TOKEN.
"""

import argparse
import base64
import json
import re
import shutil
import subprocess
import sys
from typing import NoReturn

MUTATION = """
mutation ($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input: $input) {
    commit { oid url signature { isValid state } }
  }
}
"""

VERSION_LINE = re.compile(r'^  version "([^"]*)"$', re.MULTILINE)


def fail(message: str) -> NoReturn:
    """Stop the run with a message."""
    sys.exit(f"commit-formulae: {message}")


def headline(paths, contents):
    """Return the commit's first line, naming each formula and the version it now carries.

    Args:
        paths (list): The formulae's paths.
        contents (list): Their text, in the same order.

    Returns:
        str: The headline.
    """
    parts = []
    for path, text in zip(paths, contents, strict=True):
        name = path.rsplit("/", 1)[-1].removesuffix(".rb")
        match = VERSION_LINE.search(text)
        parts.append(f"{name} {match.group(1)}" if match else name)
    return "Publish " + ", ".join(parts)


def main():
    """Parse the arguments and make the commit."""
    parser = argparse.ArgumentParser(description="Commit the changed formulae through GitHub's API.")
    parser.add_argument("--repo", required=True, help="owner/name of the repository to commit to")
    parser.add_argument("--branch", required=True, help="the branch to commit to")
    parser.add_argument("--expected-head", required=True, help="the commit the formulae were worked out from")
    parser.add_argument("--changed", required=True, help="file listing the changed formulae's paths, one a line")
    args = parser.parse_args()

    try:
        with open(args.changed, encoding="utf-8") as handle:
            paths = [line.strip() for line in handle if line.strip()]
    except OSError as exc:
        fail(f"cannot read {args.changed}: {exc.strerror or exc}")
    if not paths:
        fail(f"{args.changed} names no formula, so there is nothing to commit")
    contents = []
    for path in paths:
        if path.startswith("/") or ".." in path.split("/"):
            fail(f"{path!r} is not a path inside the repository")
        try:
            with open(path, encoding="utf-8") as handle:
                contents.append(handle.read())
        except OSError as exc:
            fail(f"cannot read {path}: {exc.strerror or exc}")

    title = headline(paths, contents)
    body = {
        "query": MUTATION,
        "variables": {
            "input": {
                "branch": {"repositoryNameWithOwner": args.repo, "branchName": args.branch},
                "expectedHeadOid": args.expected_head,
                "message": {
                    "headline": title,
                    "body": "Written by the publish workflow from each project's newest releases.",
                },
                "fileChanges": {
                    "additions": [
                        {"path": path, "contents": base64.b64encode(text.encode("utf-8")).decode("ascii")}
                        for path, text in zip(paths, contents, strict=True)
                    ]
                },
            }
        },
    }

    gh = shutil.which("gh")
    if not gh:
        fail("gh is not on PATH, so the commit cannot be made")
    result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
        [gh, "api", "graphql", "--input", "-"],
        input=json.dumps(body),
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
        timeout=120,
    )
    # gh exits non-zero for a GraphQL error too, and prints GitHub's message, which says why:
    # a moved branch, a rule the commit breaks, or a token that cannot write.
    if result.returncode != 0:
        fail(
            f"committing {', '.join(paths)} to {args.branch} of {args.repo} on top of {args.expected_head} "
            f"failed, gh exit {result.returncode}: {result.stderr.strip() or result.stdout.strip() or '(no message)'}"
        )
    try:
        commit = json.loads(result.stdout)["data"]["createCommitOnBranch"]["commit"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        fail(f"GitHub accepted the commit but its reply does not name it ({exc!r}): {result.stdout.strip()}")
    signature = commit.get("signature") or {}
    print(f"{title}: committed {commit.get('oid')} {commit.get('url')}", file=sys.stderr)
    print(f"signature: valid={signature.get('isValid')} state={signature.get('state')}", file=sys.stderr)


if __name__ == "__main__":
    main()

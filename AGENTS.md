# AGENTS.md

The shared instruction file for this repository. Every assistant reads this one; `CLAUDE.md` and
`.github/copilot-instructions.md` are pointers to it.

## Read these before changing the matching area

| Before changing | Read |
|---|---|
| `scripts/publish.py`, `scripts/commit-formulae.py`, `templates/`, `projects.yaml`, or anything under `.github/workflows/` | [architecture/publishing.md](architecture/publishing.md) |

## Project Overview

`homebrew-tap` is the Homebrew tap `l337-org/tap`.  It holds no application code: the formulae in
`Formula/`, which are written by the publish workflow and never by hand, the scripts that write
and commit them, their tests, and `projects.yaml`, which lists the projects whose releases the
formulae follow.  README.md says what a user installs and how a project is added.

- **Never edit a formula by hand.**  The next publish run writes it again from
  `templates/formula.rb.in` and `projects.yaml`; change those.
- **Push to Tap's key is the only credential that can write here**, and it is a secret of the
  `Push` environment, which only `main` may use.  Never move it to a repository secret, never
  give a workflow that can be dispatched an input, and never call
  `L337-org/github-workflows` from `publish.yaml` or name an action there by anything but a
  commit SHA.  The premerge checks enforce the last two; README.md's *Credentials* says why.

## Conventions

- Tests are `unittest` under `tests/`, run with `python3 -m unittest discover -s tests`.  `gh` is
  stubbed and downloads are read from a scratch directory through `publish.py --serve-from`, so
  they need neither the network nor a token.  `--serve-from` is for the tests only.
- Every third-party GitHub Action `uses:` is pinned to a 40-hex commit SHA, with a trailing
  `# vX.Y.Z` comment that Dependabot keeps up to date.  `L337-org/github-workflows` is the
  exception, at its major-version tag, except in `publish.yaml`.
- Bash scripts run under `set -euo pipefail`.

## Python and shell style

`scripts/*.py` and `tests/*.py` are linted and formatted by `ruff` and type-checked by `mypy`;
`scripts/*.sh` is linted by `shellcheck`.  `ruff.toml` holds the configuration and
`requirements-dev.txt` pins the versions.  Docstrings are Google style, enforced by `ruff`'s
pydocstyle rules.

The repository-hygiene and action-pins checks run the shared copies from
`L337-org/github-workflows`, at its major-version tag.

<!-- BEGIN GENERATED -->
## Read these when they apply

- Read `.agents/policy/review-context.md` always - these apply to every activity.
- Read `.agents/policy/testing.md` when writing or running tests, or adding behaviour that needs them.
- Read `.agents/policy/architecture.md` when changing module structure, public surface, docstrings, generated files, deprecation, or log levels.

<!-- END GENERATED -->

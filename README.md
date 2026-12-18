# homebrew-tap

[Homebrew](https://brew.sh) formulae for the macOS builds of L337-org projects, kept up to date
from each project's GitHub releases.

## Installing

Each project here has two formulae:

- **`<name>`** follows the project's newest full release.
- **`<name>-testing`** follows its newest release of either kind: pre-releases, and any full
  release newer than the last pre-release.

```bash
brew install l337-org/tap/<name>-testing
```

- **A project with only pre-releases**, as a project at 0.x should be, has only the `-testing`
  formula until its first full release.
- **Use the fully qualified name.**  Homebrew 6.0 and later trusts a formula from a tap that is not
  its own only when it is installed by that form.  After `brew tap l337-org/tap`, the short form
  also needs `brew trust --formula l337-org/tap/<name>`.
- **The two formulae conflict**, since they install the same commands.  To move from one to the
  other, `brew uninstall` the one installed first.  Each names the other as a conflict only while
  both are published, since Homebrew warns about a conflict with a formula it cannot find.
- `brew upgrade` takes each formula to whatever release it follows now.

The projects, and the files their formulae install, are listed in [projects.yaml](projects.yaml).

## How formulae are published

[`publish.yaml`](.github/workflows/publish.yaml) runs
[`scripts/publish.py`](scripts/publish.py), which for each project in `projects.yaml`:

1. lists the project's releases, and picks for each formula the newest release that serves exactly
   one file matching the project's `asset` pattern.  A release is a pre-release when GitHub marks it
   so; its tag is not read for that, so a project must refuse a release whose tag and flag
   disagree (*Adding a project*, step 1).
2. writes the formula from [`templates/formula.rb.in`](templates/formula.rb.in), with the checksum
   GitHub records for that file.  Before a formula changes, the file is downloaded and hashed, and
   a file that does not match stops the run, naming it, with nothing written.
3. leaves a formula that would come out the same alone, without a download.

Then [`scripts/commit-formulae.py`](scripts/commit-formulae.py) commits the changed formulae to
`main` as one commit, through GitHub's API, as the Push to Tap App.  GitHub signs a commit made
that way.

It runs when a project's release starts it, once the release's files are attached, every hour in
case a start failed or was missed, and when someone presses *Run workflow*.  A formula is never
deleted by a run: one whose project has nothing left for it to follow stops the run until it is
deleted by pull request.  [architecture/publishing.md](architecture/publishing.md) has the
reasoning.

### Credentials

What must hold, and how to check each.  Nothing in this repository can set these up, and only
part of item 5 is checked by its tests.

1. **Push to Tap** must be a GitHub App with the single repository permission *Contents: read and
   write*, installed only on this repository, since its key can write here.  Check in the App's
   settings, under *Permissions* and *Install App*.
2. **Its ID and private key** must be the secrets `PUSH_TO_TAP_APP_ID` and `PUSH_TO_TAP_PRIVATE_KEY`
   of the `Push` environment, never of the repository or the organisation, and that environment
   must allow only the branch `main`.  Check: `gh api repos/L337-org/homebrew-tap/environments/Push/deployment-branch-policies`
   lists only `main`, `gh api repos/L337-org/homebrew-tap/environments/Push/secrets` lists both,
   and `gh api repos/L337-org/homebrew-tap/actions/secrets` lists neither.
3. **Push to Tap must bypass only the pull-request rule.**  A ruleset's bypass list covers all its
   rules, so the rule requiring a reviewed pull request must be in a ruleset of its own, with Push
   to Tap on its bypass list, and the rules requiring signed commits and refusing force-pushes and
   deletion in another, without it.  Check: `gh api repos/L337-org/homebrew-tap/rulesets`, then
   each ruleset's `rules` and `bypass_actors`.
4. **No other credential should be able to write here**: no personal access token or deploy key
   held by another repository.  Check: `gh api repos/L337-org/homebrew-tap/keys`, and the
   repository's *Collaborators and teams* settings.
5. **publish-artefact**, the App that starts the publish workflow from a project's release, must
   have only *Actions: read and write* here, so it can start, cancel or re-run workflows but not
   write.  No workflow here that can be started may take inputs, which
   `scripts/check-dispatch-inputs.py` checks.  The
   [apt repository's README](https://github.com/L337-org/apt#starting-a-run-from-a-release) describes
   that App and what a leak of its key can do.

- **What a leaked Push to Tap key can do:** commit anything to `main`, so it could publish a formula
  that installs anything on a user's Mac.  Rotate it at once.
- **Rotating the key:** in the App's settings, generate a new private key, replace the
  `PUSH_TO_TAP_PRIVATE_KEY` secret's value with it, and delete the old key.
- **If a release's start fails**, press *Run workflow* on the publish workflow, or wait for the
  hourly run.

### Checks

- [`channel-install.yaml`](.github/workflows/channel-install.yaml) installs every formula the
  published tap offers, daily and by hand, on Apple silicon and Intel, and runs each formula's own
  test.
- [`report-failures.yaml`](.github/workflows/report-failures.yaml) posts a failed run of the
  publish workflow, the install check or any other workflow here to the organisation's Slack
  channel.  A run whose only unfinished jobs got no hosted runner is started again, as many
  times as its `attempts` allows, before it is posted.

## Adding a project

No change to the code here is needed.

1. Make the project's release workflow attach a macOS archive to each GitHub release: a `.tar.gz`
   holding one top-level directory with the commands inside it.  Before attaching anything, the
   workflow must refuse a release whose pre-release flag disagrees with its tag, as the shared
   `release-preflight` action does, since the flag alone decides which formula a release fills.
2. Add an entry to [projects.yaml](projects.yaml), by pull request, with the keys its header
   describes.  It can be added before the first such release; until then the run says there is
   nothing to follow yet.
3. To have its releases start the publish workflow, share the two `PUBLISH_ARTEFACT_*` organisation
   secrets with the project, and add this repository's `publish.yaml` to the workflows its
   release workflow starts through the shared `release-attach` action, whose README describes
   that.  Without it, its releases wait for the hourly run.
4. Once a run has published its formulae, run the install check by hand.

To stop publishing a project, remove its entry and delete its formulae in one pull request.

## Developing

The checks a pull request must pass are in [`premerge.yaml`](.github/workflows/premerge.yaml).
To run them locally, with Python 3.12 or later:

```bash
pip install -r requirements-dev.txt pyyaml
ruff check . && ruff format --check .
mypy scripts tests
shellcheck scripts/*.sh
python3 -m unittest discover -s tests
```

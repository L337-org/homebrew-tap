# Publishing formulae

How a project's release becomes a formula here, and why it is built this way.  README.md says
what it does for a user and how to add a project.

## The shape

Formulae are pulled from releases by this repository, rather than pushed here by each project.
The apt and dnf repositories work the same way.  A project needs no credential that can write
here; its release only starts the publish workflow, and the hourly run covers a start that failed.

Homebrew reads formulae from the tap's default branch, and a formula is a Ruby file carrying the
download URL and checksum together, with no signature over it.  So whoever can write to `main` can
make every user's next `brew upgrade` install anything.  That decides the credential below.

## Which release each formula follows

- `<name>` follows the newest release GitHub does not mark pre-release; `<name>-testing` the newest
  release of either kind.  So a pre-release never replaces the default formula, and a project
  with only pre-releases is still installable.
- The flag alone decides, as in the apt repository.  Whether the tag and the flag agree is for
  each project's release workflow to check before attaching anything; README.md's *Adding a
  project* requires it, so a mismatched release never serves the archive this looks for.
- Newest is the order GitHub's API lists releases in.  Drafts are passed over.
- A release counts only once it serves exactly one file matching the project's `asset` pattern.
  One still being built serves none, so the formula stays on the release before until the next
  run.  Two matching files stop the run, because which one is meant is not known.
- The formula's version is the tag, without a `v` before a digit.  The archive's own name can
  carry the declared version without the pre-release stage, so it is not read for this.

## Checksums

The formula carries the sha256 GitHub records for the file, the asset's `digest`.  Before a
formula is written, the file is downloaded from its download URL and hashed, and a file that does
not match stops the run with nothing written.  Homebrew then checks the same checksum on every
install.

A file with no sha256 digest stops the run, since the served file could not be checked.

A formula that would come out unchanged is left alone without a download, so an hourly run costs
an API listing per project.  The accepted cost: a file replaced on a release under the same name,
with a new digest, is caught by the next run, which sees the formula would change.

## Never deleting

A run never deletes a formula.  If one exists while its project lists nothing it could follow,
the run stops, naming it, and leaves it as it is.  The apt repository's prune guard exists because
GitHub's list endpoint has answered with an empty list during incidents; here, deleting on such an
answer would remove a formula users have installed, and keeping the old one costs nothing.  A
project with no formula yet and nothing to follow is a wait, not a failure, so a project can be
listed before its first release.

## Committing

`commit-formulae.py` commits every changed formula as one commit with GraphQL's
`createCommitOnBranch`, naming as `expectedHeadOid` the commit the run checked out.  The run checks
out `main` as it is when its job starts, rather than the commit its trigger named, so a run that
waited behind another starts from the head that one left.  If `main` moves while a run works,
GitHub refuses the commit, so a merged pull request is never overwritten.  **Accepted:** that run
then fails and is reported, though the next run will publish the same formulae.

A commit made this way through an App's token is signed by GitHub, which meets the
signed-commits rule with no signing key held here.

### The credential

Push to Tap is a GitHub App with *Contents: write* on this repository.  The token is minted only
when a formula changed, for this repository and that permission alone.

`main`'s rules are split over two rulesets because a ruleset's bypass list applies to all its
rules, and Push to Tap must bypass only the pull-request rule.  README.md's *Credentials* lists
what must hold and how to check it.

Rejected:

- **Each project pushing its own formula with a personal access token**, as docker-mcp did.  A
  token in every producing repository, belonging to a person, able to write here, and a template
  copied into each project.
- **A separate published branch with looser rules, made the default branch.**  Homebrew reads the
  default branch, so loosening that branch's rules loosens them exactly where users install from,
  for people as well as the workflow.
- **Signing commits with a key held here and pushing**, as the apt repository does for its
  `gh-pages`.  It still needs something that can bypass the pull-request rule on the default
  branch, and adds a key to hold and rotate.
- **The publish-artefact App**, which already starts this workflow.  It would need Contents: write,
  and its key is held by every project whose release starts a package repository, so a leak from
  any of them could write here.

### Dispatches and environments

The publish-artefact App can start any workflow here, at any ref, with any inputs a workflow
declares.  So Push to Tap's key must be a secret of the `Push` environment, which only `main` may
use; GitHub enforces that whatever another ref's copy of the workflow says.  No workflow that can be
dispatched may declare inputs, which `scripts/check-dispatch-inputs.py` checks.  `publish.yaml`
takes actions only by commit SHA and nothing from `L337-org/github-workflows`, whose major-version
tag moves without a pull request here; `scripts/check-publish-pins.sh` checks that.

A publish or install-check run that outlasts its timeout ends as cancelled, and
`report-failures.yaml` posts a cancelled run as it does a failed one.  Neither workflow turns a
cancellation into a failure, because a job cancelled for want of a hosted runner is re-run
before anything is posted, and a failure beside it would stop that.

**Accepted limitation:** the shared reporter does not post a cancelled run when a newer run of
the same workflow already exists, since it cannot tell a timeout from a run that was replaced.
Neither workflow here replaces a run in progress, so that newer run is one queued behind it,
and only its own outcome is posted.

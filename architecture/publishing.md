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
- The flag alone decides, as in the apt repository.  Whether the tag and the flag agree is checked
  by each project's release workflow before anything is attached, so a mismatched release never
  serves the archive this looks for.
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
`createCommitOnBranch`, naming as `expectedHeadOid` the commit the run checked out.  If `main` moved
in between, GitHub refuses the commit and the next run starts from the new head, so a merged pull
request is never overwritten.

A commit made this way through an App's token is signed by GitHub, which meets the
signed-commits rule with no signing key held here.

### The credential

Push to Tap is a GitHub App with *Contents: write*, installed only on this repository.  The token
is minted only when a formula changed, for this repository and that permission alone.

`main`'s rules are split over two rulesets because a ruleset's bypass list applies to all its
rules.  Push to Tap is on the bypass list of the one holding the pull-request rule, and not of the
one holding signed commits, no force-push and no deletion.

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
  and its key is shared with every project that releases, so a leak from any of them could write
  here.

### Dispatches and environments

The publish-artefact App can start any workflow here, at any ref, with any inputs a workflow
declares.  Push to Tap's key is a secret of the `Push` environment, which only `main` may use, and
GitHub enforces that whatever another ref's copy of the workflow says.  No workflow that can be
dispatched may declare inputs, which `scripts/check-dispatch-inputs.py` checks.  `publish.yaml`
takes actions only by commit SHA and nothing from `L337-org/github-workflows`, whose major-version
tag moves without a pull request here; `scripts/check-publish-pins.sh` checks that.

A publish run that outlasts its timeout ends as cancelled, which raises no notification, so a
second job turns it into a failure for `report-failures.yaml` to post.

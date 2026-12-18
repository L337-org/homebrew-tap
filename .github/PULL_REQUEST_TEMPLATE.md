## Summary

<!-- What does this change do, and why? -->

## Test plan

<!-- What the premerge checks do not cover that you ran by hand, or that nothing else needed running and why. -->

## Checklist

- [ ] No formula in `Formula/` is edited by hand: the publish workflow writes them from `projects.yaml` and `templates/formula.rb.in`, and replaces a hand edit on its next run.  Deleting a formula with its project's entry is the exception.
- [ ] If the template changed: the publish dry run's style check passes, and the formula text in `tests/test_publish.py` shows the change.
- [ ] If this changes how publishing works or who can write here: `README.md` and `architecture/publishing.md` agree with it.

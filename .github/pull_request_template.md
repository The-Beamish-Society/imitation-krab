## Summary

<!-- What changed? Keep this concrete and brief. -->

## Problem and bounded solution

<!-- What problem does this solve, and why is this the smallest useful change? -->

## Non-goals

<!-- State what remains deliberately outside this change. Write "None" if unambiguous. -->

## Verification

<!-- List exact commands and results. Include focused and full-suite checks. -->

## Compatibility and security

<!-- Note schema, migration, visibility, authorization, deployment, or rollback effects. -->

## Checklist

- [ ] The diff is focused and contains no credentials, tokens, databases, backups, or private message data.
- [ ] New behavior was demonstrated by a failing test first and covers relevant success and rejection paths.
- [ ] Focused manual mutation checks were run where behavior changed.
- [ ] `make check` passes. It includes the complete suite and the 85% branch-coverage floor.
- [ ] Public schemas and documentation were updated where required.
- [ ] Database changes include a transactional migration, integrity checks, and migration tests.
- [ ] I reviewed the final diff, including any agent-assisted output.

<!-- Link related issues with "Fixes #..." or "Relates to #...". -->

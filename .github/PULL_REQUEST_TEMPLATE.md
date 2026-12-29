## Summary

<!--
What does this PR change, and why? Link the related issue
(e.g. "Closes #12") if there is one.
-->

## Changes

<!-- Bullet list of the notable changes. -->

-

## Tests

<!--
How was this verified? Paste the test command and result, and describe
any new/updated tests. Tests must not require network access or a token.
-->

```bash
python -m unittest discover -s tests
```

- [ ] Full test suite passes locally
- [ ] New/updated tests cover this change (or N/A, explained above)

## Scoring / schema impact

<!--
Required. Delete the lines that do not apply, but keep this section.
See the scoring-change policy in CONTRIBUTING.md.
-->

- [ ] No scoring impact: scores, grades, coverage, and recommendation
      ordering are unchanged for the same input.
- [ ] Scoring changed: `scoring_version` bumped, before/after effect on a
      representative fixture shown below, and `CHANGELOG.md` updated.
- [ ] JSON schema changed: `schema_version` impact assessed (additive
      vs breaking) and `CHANGELOG.md` updated.

<!-- Before/after scores or schema diff, if applicable: -->

## Checklist

- [ ] Standard library only — no new runtime dependency (or explicit
      justification provided and discussed in an issue first)
- [ ] Compatible with Python 3.10+ (CI runs 3.10–3.12)
- [ ] Deterministic output: same input + options + `scoring_version`
      gives the same scores and ordering
- [ ] Heuristic results are labelled as heuristics in user-facing output
- [ ] No token is printed, logged, stored, or embedded in any output,
      cache, history, or report
- [ ] Untrusted GitHub content is escaped in the HTML report; dashboard
      stays fully offline (no external assets)
- [ ] Documentation updated (`README.md` / `CHANGELOG.md` *Unreleased*)
      for any user-visible change, or N/A
- [ ] No real credentials, tokens, or private data in code, tests,
      fixtures, or examples (use `YOUR_TOKEN` / fictional users)

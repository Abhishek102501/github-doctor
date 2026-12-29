# Contributing to github-doctor

Thanks for your interest in improving github-doctor! Bug reports,
documentation fixes, new checks, and report improvements are all welcome.
Please follow the [Code of Conduct](CODE_OF_CONDUCT.md) in every project
space.

## Before you start

- Search [existing issues](https://github.com/Abhishek102501/github-doctor/issues)
  to avoid duplicates.
- For a bug, use the bug-report template and include the exact command,
  your github-doctor version (`github-doctor version`), OS, and Python
  version. **Never paste a real GitHub token** into an issue — redact it
  as `YOUR_TOKEN`, including in `--verbose` output.
- For a larger feature or any scoring change, open an issue first so the
  approach can be agreed before you invest time in code.
- Security vulnerabilities must **not** be reported in public issues —
  see [SECURITY.md](SECURITY.md).

## Development setup

Requires Python 3.10+.

```bash
git clone https://github.com/Abhishek102501/github-doctor.git
cd github-doctor
pip install -e .          # editable install
github-doctor version     # smoke test
python -m github_doctor version
```

## Running the tests

```bash
python -m unittest discover -s tests
```

- Tests use mocked GitHub API responses — no network access or token is
  required, and tests must stay that way.
- Add or update tests for every behaviour change; a bug fix should come
  with a regression test that fails without the fix.
- CI runs the suite on Python 3.10, 3.11, and 3.12. Keep code compatible
  with 3.10 (no newer-only syntax or stdlib APIs without a fallback).

## Code style

- **Standard library only.** Zero runtime dependencies is a core feature:
  it keeps installation trivial and the supply-chain surface empty. A new
  runtime dependency requires explicit justification in the pull request
  (what it enables, why the standard library cannot do it, its maintenance
  and security posture) and maintainer approval before merge. Prefer
  solving the problem with the standard library.
- Match the existing style: clear module boundaries, type hints where they
  aid readability, docstrings on public functions, and no dead code.
- Keep output deterministic: same input data, options, and
  `scoring_version` must produce the same scores and ordering. Sort
  explicitly; never depend on dict/set iteration order for user-visible
  results.
- Label heuristics as heuristics. Anything inferred from patterns (README
  sections, profile quality, project type, recruiter/compare views) must
  be presented as an estimate, never as fact, and never as a judgement of
  a person's skill or hireability.
- Never print, log, store, or embed a user's token anywhere — including
  error messages, `--verbose` output, cache entries, history records, and
  generated reports.
- Escape all untrusted content (anything fetched from GitHub) in the HTML
  report, and keep the dashboard fully offline: no external assets, no
  tracking, restrictive Content-Security-Policy.

## Scoring-change policy

Scores are a public contract: users track them over time in local history
and gate CI on `--min-score`. Therefore:

1. Any change that can alter a score, grade, category weighting, coverage
   calculation, or recommendation ordering for the same input **must bump
   `scoring_version`** and be called out in the pull request and in
   `CHANGELOG.md`.
2. Scoring changes need tests that pin the new expected scores, and the
   PR description must show the before/after effect on at least one
   representative fixture profile.
3. Changes to the JSON output shape must consider `schema_version`:
   additive fields are preferred; breaking changes bump `schema_version`
   and are documented in the changelog.
4. Explain the *why*: which real-world presentation signal the change
   measures better, and how it avoids penalising users for data that
   could not be assessed (unassessed data stays out of the denominator).

## Pull-request process

1. Fork the repository and create a topic branch from `main`.
2. Make focused changes — one concern per pull request.
3. Run the full test suite (`python -m unittest discover -s tests`) and
   make sure it passes.
4. Update documentation (`README.md`, `CHANGELOG.md` under *Unreleased*)
   for any user-visible change, new flag, or behaviour change.
5. Open the pull request using the template: summary, tests run,
   `scoring_version` / `schema_version` impact, and the checklist.
6. Respond to review feedback; maintainers may ask for changes before
   merging. Small, well-tested PRs merge fastest.

## Documentation contributions

Documentation-only pull requests are very welcome and follow the same
process. Keep examples illustrative (fictional usernames such as
`example-dev`), never claim a live scan of a real user, and never include
real credentials — use `YOUR_TOKEN` placeholders.

## License

By contributing, you agree that your contributions will be licensed under
the project's [MIT License](LICENSE).

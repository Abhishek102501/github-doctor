# Changelog

All notable changes to github-doctor are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Scores are only directly comparable within the same `scoring_version`;
any scoring change bumps it and is called out here.

## [Unreleased]

## [2.0.0] - 2026-12-29

The profile-intelligence release. github-doctor grows from a per-repository
audit into a full GitHub profile diagnosis — **Diagnose. Improve. Stand
Out.** — with a new category-based scoring model (`scoring_version: 2.0`)
and a stable, versioned JSON schema (`schema_version: 2.0`). Because the
scoring model changed, 2.0.0 scores are not directly comparable with
1.0.0 scores.

### Added

- **Profile analysis**: bio/branding signals and profile README heuristics
  (labelled as heuristics in every report).
- **Category scoring** out of 100 — Profile branding (15), Repository
  health (25), Documentation (25), Project showcase (20), and
  Configuration & security indicators (15) — with grades A+ (90+), A (80+),
  B (70+), C (50+), and D (below 50).
- **Coverage percentage** on every report; data that could not be assessed
  is excluded from the scoring denominator, and partial results are
  flagged instead of failing the scan.
- **README section heuristics** (overview, installation, usage, demo,
  features, tech stack, contributing, and similar), clearly labelled as
  heuristic detection.
- **Community-file checks**: `LICENSE`, `CONTRIBUTING.md`,
  `CODE_OF_CONDUCT.md`, `SECURITY.md`, issue templates, and pull-request
  template.
- **Project-type detection** for Python, Node, React, Java, Spring, and
  static-site projects, used to tailor recommendations.
- **Portfolio intelligence**: top showcase project ranking with transparent,
  printed criteria.
- **Structured recommendations** with effort/impact estimates, a quick-wins
  list, a 7-day improvement roadmap, and a potential score.
- **New commands**: `repo OWNER/REPO`, `recruiter USERNAME` (advisory
  heuristic first-impression view, not a hiring prediction),
  `quick-wins USERNAME`, `compare USER1 USER2` (presentation comparison,
  not a skill measure), `history` with local scan trends and
  `history --clear --yes`, and `version`. `check` also accepts
  `owner/repo` directly.
- **Standalone offline HTML dashboard** (`--format html` / `--format all`):
  single self-contained file with dark/light themes, search, sort, filter,
  print CSS, a restrictive Content-Security-Policy, and escaped untrusted
  content. `--output DIR` writes report files and `--open` opens the
  dashboard.
- **Premium terminal output**: ANSI colour and progress on a TTY,
  automatically plain when piped, honouring `NO_COLOR`, `--no-color`,
  `--plain`, `--quiet`, `--verbose`, and `--no-progress`.
- **ETag caching** (`~/.cache/github-doctor`, `--cache-dir`, `--no-cache`)
  so repeat scans are gentle on the GitHub rate limit.
- **Local scan history** (`~/.local/share/github-doctor/history`,
  configurable via `--history-dir` or `GITHUB_DOCTOR_HISTORY_DIR`,
  disable with `--no-history`). No telemetry and no uploads; the token is
  never stored or printed.
- **More `check` options**: `--format terminal|json|markdown|html|all`,
  `--top`, `--max-repos`, `--timeout`, and the options above. Legacy
  `--json` and `--markdown` remain as aliases.
- **Open-source project files**: `CONTRIBUTING.md`, `SECURITY.md`,
  `CODE_OF_CONDUCT.md`, issue templates, and a pull-request template.

### Changed

- **Scoring model replaced**: the 1.0.0 per-repository point-deduction
  model is superseded by the five-category model above
  (`scoring_version: 2.0`). Grades changed accordingly (A+ at 90+ through
  D below 50).
- **JSON output is now a stable, versioned schema**
  (`schema_version: 2.0`) including category scores, coverage, findings,
  structured recommendations, and scan metadata. Consumers of the 1.0.0
  JSON shape should migrate.
- **Exit codes are now more granular**: 0 success, 1 `--min-score` not met
  or history clear refused, 2 usage error / invalid target, 3 not found,
  4 rate limit, 5 network/auth error, 6 output error. (In 1.0.0, not-found
  shared code 2 and rate-limit/network were 3/4.)
- Markdown report expanded with category, showcase, recommendation, and
  roadmap sections.

## [1.0.0] - 2026-12-29

Initial release.

### Added

- Repository audit checks with severity, point deduction, and a concrete
  fix for each finding: empty repository, missing README, missing or short
  description, missing homepage, broken homepage (`--check-links`),
  missing topics, stale repository (`--stale-days`), missing license, and
  informational archived/fork findings.
- Per-repository health score (0–100) with grades, plus a summary with
  average score, healthy count, and most common issues; repositories
  listed worst-first.
- `check USERNAME` and `check owner/repo` commands with `--json`,
  `--markdown`, `--include-forks`, `--include-archived`, `--skip-readme`,
  `--check-links`, `--min-score` (CI gate), and `--token` / `GITHUB_TOKEN`
  authentication (60 requests/hour anonymous, 5,000/hour authenticated).
- Text, JSON, and Markdown reports.
- Zero runtime dependencies; Python 3.10+ standard library only.
- Test suite of 50 tests using mocked GitHub API responses, run in CI on
  Python 3.10, 3.11, and 3.12.
- MIT license.

[Unreleased]: https://github.com/Abhishek102501/github-doctor/compare/v2.0.0...HEAD
[2.0.0]: https://github.com/Abhishek102501/github-doctor/releases/tag/v2.0.0
[1.0.0]: https://github.com/Abhishek102501/github-doctor/releases/tag/v1.0.0

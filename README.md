# github-doctor 🩺

[![CI](https://github.com/Abhishek102501/github-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/Abhishek102501/github-doctor/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

A zero-dependency Python CLI that audits GitHub repositories for the polish
recruiters and collaborators actually look for: descriptions, topics, live
demo links, READMEs, licenses, and signs of life. Every issue comes with a
severity, a point deduction, and a concrete fix — and every repo gets a
health score from 0 to 100.

## What it checks

| Check | Severity | Deduction | What it means |
| --- | --- | ---: | --- |
| `empty` | critical | −40 | Repository has no code pushed |
| `missing-readme` | error | −20 | No README GitHub can render |
| `missing-description` | error | −15 | No About description |
| `broken-homepage` | error | −15 | Homepage URL does not respond (`--check-links` only) |
| `missing-homepage` | warning | −10 | No homepage / live-demo link |
| `missing-topics` | warning | −10 | No topics set |
| `stale` | warning | −10 | No push within `--stale-days` (default 180) |
| `missing-license` | warning | −8 | No license detected |
| `short-description` | warning | −7 | Description under 20 characters |
| `archived` | info | 0 | Repository is archived (read-only) |
| `fork` | info | 0 | Repository is a fork |

## Install

Requires Python 3.10+. No runtime dependencies — standard library only.

Install straight from GitHub:

```bash
pip install git+https://github.com/Abhishek102501/github-doctor.git
```

Or clone and install locally:

```bash
git clone https://github.com/Abhishek102501/github-doctor.git
cd github-doctor
pip install .
```

No install at all? Run it from the cloned directory:

```bash
python3 -m github_doctor check Abhishek102501
```

## Usage

Audit every public repo of a user (forks and archived repos are skipped by
default):

```bash
github-doctor check Abhishek102501
```

Audit a single repository:

```bash
github-doctor check Abhishek102501/Inquora
```

### Options

| Flag | Description |
| --- | --- |
| `--json` | Output the full report as JSON |
| `--markdown` | Output a Markdown report (great for pasting into issues/PRs) |
| `--stale-days N` | Flag repos with no push in N days as stale (default: 180) |
| `--include-forks` | Include forked repositories |
| `--include-archived` | Include archived repositories |
| `--skip-readme` | Skip the README check (saves one API call per repo) |
| `--check-links` | Verify each homepage URL actually responds |
| `--min-score N` | Exit non-zero if the average score is below N (CI gate) |
| `--token TOKEN` | GitHub token for higher rate limits (or set `GITHUB_TOKEN`) |

Examples:

```bash
# Machine-readable report
github-doctor check Abhishek102501 --json > report.json

# Markdown report, including forks and archived repos
github-doctor check Abhishek102501 --markdown --include-forks --include-archived

# Stricter staleness, verify live links, fail CI below an average of 80
github-doctor check Abhishek102501 --stale-days 90 --check-links --min-score 80

# Authenticated (5,000 requests/hour instead of 60)
GITHUB_TOKEN=ghp_... github-doctor check Abhishek102501
```

## Sample output

```text
$ github-doctor check Abhishek102501/github-doctor
github-doctor 1.0.0 — audit of Abhishek102501/github-doctor
============================================================

Abhishek102501/github-doctor  [72/100 · C]
  https://github.com/Abhishek102501/github-doctor
  Python · ★ 1 · last push 2026-12-29
  ▲ [warning] No homepage / live-demo link set. (-10)
      Fix: Add the live demo URL in the About section (or the repo URL if there is no deployment).
  ▲ [warning] No topics set. (-10)
      Fix: Add 5-10 topics (language, framework, domain) in the About section so the repo is discoverable.
  ▲ [warning] No license detected. (-8)
      Fix: Add a LICENSE file (MIT is a good default) so others know how they may use the code.

------------------------------------------------------------
Summary: 1 repo(s) · average score 72.0/100 (grade C) · 0 healthy
Top issues: missing-homepage ×1, missing-topics ×1, missing-license ×1
```

Repos are listed worst-first, so the ones needing attention are at the top.

## Scoring

Each repository starts at **100 points** and loses points for every finding
(see the deductions table above), floored at 0. Info findings (archived,
fork) never deduct. Grades: **A** ≥ 90, **B** ≥ 80, **C** ≥ 70, **D** ≥ 60,
**F** < 60. A repo scoring 90+ counts as "healthy" in the summary. The
summary shows the average score across all audited repos, its grade, the
healthy count, and the most common issues.

Note: GitHub reports repository size in whole kilobytes, so a tiny repo can
report size 0. github-doctor only flags a repo as empty when it also has no
README (or the README check is skipped).

## Rate limits

Unauthenticated GitHub API requests are limited to **60/hour per IP**. A
user audit costs 1 request per 100 repos, plus 1 per repo for the README
check — use `--skip-readme` to stretch the budget, or set a token for
**5,000 requests/hour**:

```bash
export GITHUB_TOKEN=ghp_your_token_here
github-doctor check Abhishek102501
```

A token needs no special scopes for public data. When the limit is hit,
github-doctor tells you when it resets.

## Exit codes

| Code | Meaning |
| ---: | --- |
| 0 | Audit completed (and `--min-score`, if given, was met) |
| 1 | Audit completed but average score is below `--min-score` |
| 2 | Usage error, or user/repository not found |
| 3 | GitHub API rate limit exceeded |
| 4 | Network or other GitHub API error |

## Development

```bash
git clone https://github.com/Abhishek102501/github-doctor.git
cd github-doctor
python3 -m unittest discover -s tests -v
```

Tests use mocked API responses — no network or token needed. CI runs the
suite on Python 3.10, 3.11 and 3.12 for every push and pull request.

Project layout:

```text
github_doctor/
  client.py   # GitHub REST API client (pagination, rate limits, errors)
  audit.py    # health checks, scoring, summary
  report.py   # text / JSON / Markdown rendering
  cli.py      # argument parsing and exit codes
tests/        # unittest suite with mocked API responses
```

## License

[MIT](LICENSE) © 2026 Abhishek Dubey

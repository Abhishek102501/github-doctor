# github-doctor 🩺

**Diagnose. Improve. Stand Out.**

[![CI](https://github.com/Abhishek102501/github-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/Abhishek102501/github-doctor/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Version 2.0.0](https://img.shields.io/badge/version-2.0.0-informational.svg)](CHANGELOG.md)

A zero-dependency Python CLI that audits a GitHub profile the way a busy
recruiter, collaborator, or future you would read it — profile branding,
repository health, documentation, project showcase, and configuration
signals — then turns every finding into a scored, prioritised fix with an
effort/impact estimate, a quick-wins list, and a 7-day improvement roadmap.

- **Contents:** [Key features](#key-features) ·
  [Terminal preview](#terminal-preview) ·
  [HTML dashboard](#html-dashboard) · [Why](#why-github-doctor) ·
  [Installation](#installation) · [Quick start](#quick-start) ·
  [Authentication](#authentication) · [Commands](#commands) ·
  [Report formats](#report-formats) ·
  [Scoring methodology](#scoring-methodology) ·
  [Recommendations & roadmap](#recommendations-quick-wins-and-the-7-day-roadmap) ·
  [Privacy & security](#privacy--security) ·
  [Configuration](#configuration) · [Troubleshooting](#troubleshooting) ·
  [Development](#development) · [Roadmap](#roadmap) ·
  [Contributing](#contributing) · [License](#license)

## Key features

- **Full profile analysis** — bio, avatar, links, pinned/showcase signals,
  and profile README heuristics (clearly labelled as heuristics, not facts).
- **Repository health checks** — descriptions, topics, homepage/live-demo
  links, licenses, staleness, empty/archived/fork status, and optional
  live homepage link checking (`--check-links`).
- **README section heuristics** — detects likely presence of sections such
  as overview, installation, usage, screenshots/demo, features, tech stack,
  and contributing guidance. These are pattern-based heuristics and are
  labelled as such in every report.
- **Community files** — checks for files such as `LICENSE`,
  `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, issue templates,
  and a pull-request template.
- **Project-type detection** — recognises Python, Node, React, Java, Spring,
  and static-site projects so recommendations can be relevant to the stack.
- **Portfolio intelligence** — ranks your top showcase projects using
  transparent, printed criteria (not a black box), and flags weaker or
  stale projects that may be diluting the portfolio.
- **Structured recommendations** — every recommendation carries an effort
  and impact estimate; you also get a quick-wins list, a 7-day roadmap,
  and a *potential score* showing what fixing the findings could reach.
- **Recruiter view** (`recruiter USERNAME`) — an advisory, heuristic
  summary of first-impression signals. It is **not** a hiring prediction.
- **Compare mode** (`compare USER1 USER2`) — side-by-side profile
  comparison. It measures profile presentation, **not** engineering skill.
- **Local scan history & trends** (`history`) — each scan can be recorded
  locally so you can see your score move over time. Nothing is uploaded.
- **ETag caching** — repeat scans revalidate with ETags instead of
  re-downloading everything, which is kind to the GitHub rate limit.
- **Partial results** — if some data cannot be fetched, the scan still
  completes with what it has and reports its coverage percentage.
- **Premium terminal output** — ANSI colour and progress when attached to a
  terminal; automatically plain when piped, and honouring `NO_COLOR`,
  `--no-color`, and `--plain`.
- **Standalone offline HTML dashboard** — a single self-contained file
  (dark/light themes, search, sort, filter, print CSS, a restrictive
  Content-Security-Policy, and escaped untrusted content) that works with
  no network and no external assets.
- **Stable machine-readable output** — versioned JSON schema
  (`schema_version: 2.0`) plus a Markdown report for issues and PRs.
- **Zero runtime dependencies** — Python 3.10+ standard library only.

## Terminal preview

> **Example output (illustrative).** The block below uses fictional
> `@example-dev` data to show the shape of a report. It is not a live scan
> of any real user, and real output varies with the profile scanned and
> the options used.

```text
$ github-doctor check example-dev

  github-doctor 2.0.0 — Diagnose. Improve. Stand Out.
  Profile audit: @example-dev (Example Developer)
  ──────────────────────────────────────────────────────────────
  Overall score   74 / 100   Grade B        Coverage 92%
  Potential score 89 / 100   if the recommendations below are applied

  Category breakdown
    Profile branding                       11 / 15  ██████████░░░░░
    Repository health                      19 / 25  ███████████░░░░
    Documentation                          18 / 25  ██████████░░░░░
    Project showcase                       14 / 20  ██████████░░░░░
    Configuration & security indicators    12 / 15  ████████████░░░

  Top showcase projects (ranked by the printed criteria)
    1. example-dev/task-api        Python · ★ 12 · live demo · README ✓
    2. example-dev/portfolio-site  React  · ★  4 · live demo · README ✓
    3. example-dev/notes-cli       Python · ★  2 · no demo   · README ✓

  Quick wins (low effort, high impact)
    • Add topics to 3 repositories that currently have none.
    • Add a homepage / live-demo link to example-dev/notes-cli.
    • Add a one-line bio mentioning your primary stack.

  Top recommendations
    [high impact · low effort]  Add installation + usage sections to
                                example-dev/task-api README (heuristic:
                                neither section was detected).
    [high impact · medium]      Pin your 3 strongest projects and
                                archive 2 stale tutorial forks.
    [medium · low effort]       Add CONTRIBUTING.md and issue templates
                                to your showcase repositories.

  7-day roadmap: Day 1 quick wins → Day 2-3 READMEs → Day 4-5 showcase
  cleanup → Day 6 community files → Day 7 re-scan and compare history.

  History: previous scan 68/100 → now 74/100 (+6). Keep going.
```

## HTML dashboard

`--format html` (or `--format all`) writes a single standalone HTML file.
It needs no server, no network, and no external assets, so it can be
opened from disk, attached to an issue, or archived with a release. It
includes dark/light themes, client-side search, sorting and filtering of
repositories and recommendations, print-friendly CSS, a restrictive
Content-Security-Policy, and escaping of all untrusted content fetched
from GitHub (descriptions, READMEs, names) so a crafted profile cannot
inject markup into your report.

The following is a **structure sketch** of the dashboard layout — not a
screenshot:

```text
┌──────────────────────────────────────────────────────────────┐
│ github-doctor · @example-dev            [theme] [print]      │
│ Score 74/100 · Grade B · Coverage 92% · Potential 89/100     │
├──────────────────────────────────────────────────────────────┤
│ Category cards: Branding | Repo health | Docs | Showcase |   │
│                 Configuration & security                     │
├──────────────────────────────────────────────────────────────┤
│ Top showcase projects (ranked, criteria shown)               │
├──────────────────────────────────────────────────────────────┤
│ Recommendations  [search…] [filter: impact ▾] [sort ▾]       │
│   • effort / impact badges, affected repo, concrete fix      │
├──────────────────────────────────────────────────────────────┤
│ Repositories     [search…] [filter: status ▾] [sort ▾]       │
│   • per-repo score, findings, README heuristic summary       │
├──────────────────────────────────────────────────────────────┤
│ Quick wins · 7-day roadmap · History trend · Methodology     │
└──────────────────────────────────────────────────────────────┘
```

## Why github-doctor?

Most GitHub profiles are judged in seconds, on presentation signals that
are easy to neglect: a missing bio, repositories with no description or
topics, READMEs without installation steps, no live-demo link, stale
tutorial forks crowding out real projects. github-doctor makes those
signals visible, scores them transparently, and — more importantly —
orders the fixes by effort versus impact so an afternoon of polish goes
where it counts. It is deliberately honest about its limits: heuristic
checks are labelled heuristic, unassessed data is excluded from scoring
rather than counted as failure, and the recruiter/compare views describe
presentation, never a person's skill or hireability.

## Installation

Requires **Python 3.10+**. Zero runtime dependencies (standard library
only).

> github-doctor is **not published on PyPI**. Install it from this
> repository using one of the options below.

Install directly from GitHub:

```bash
pip install git+https://github.com/Abhishek102501/github-doctor.git
```

Or clone and install locally:

```bash
git clone https://github.com/Abhishek102501/github-doctor.git
cd github-doctor
pip install .
```

No install at all? Run it as a module from the cloned directory:

```bash
python -m github_doctor check USERNAME
```

## Quick start

```bash
# Audit a whole profile
github-doctor check USERNAME

# Audit a single repository (either form works)
github-doctor check owner/repo
github-doctor repo owner/repo

# Just the fastest improvements
github-doctor quick-wins USERNAME

# Advisory recruiter-style first-impression summary
github-doctor recruiter USERNAME

# Compare two profiles' presentation side by side
github-doctor compare USER1 USER2

# Write every report format into a directory and open the dashboard
github-doctor check USERNAME --format all --output reports/ --open

# See how your score has moved across local scans
github-doctor history

# Print the version
github-doctor version
```

## Authentication

github-doctor works without authentication against public data, limited
by GitHub to **60 API requests/hour per IP**. A personal access token
raises that to **5,000 requests/hour**. A token needs no special scopes
for public data — never grant it more access than that for this tool.

Set the token for your current terminal session only (replace
`YOUR_TOKEN` with your own token; never commit a real token to a
repository or paste it into an issue):

```bash
# bash / zsh
export GITHUB_TOKEN="YOUR_TOKEN"
github-doctor check USERNAME
```

```bat
:: Windows Command Prompt
set GITHUB_TOKEN=YOUR_TOKEN
github-doctor check USERNAME
```

```powershell
# Windows PowerShell
$env:GITHUB_TOKEN = "YOUR_TOKEN"
github-doctor check USERNAME
```

Alternatively pass `--token YOUR_TOKEN` for a single run. The token is
used only to authenticate GitHub API requests: it is never stored,
printed, logged, or written into any report, cache entry, or history
record. Prefer the environment variable over `--token`, since command
lines can be visible to other processes and shell history. See
[Privacy & security](#privacy--security) and [SECURITY.md](SECURITY.md).

## Commands

| Command | Description |
| --- | --- |
| `github-doctor check USERNAME` | Full profile audit: score, categories, showcase ranking, recommendations, quick wins, roadmap |
| `github-doctor check owner/repo` | Audit a single repository |
| `github-doctor repo OWNER/REPO` | Audit a single repository (explicit form) |
| `github-doctor recruiter USERNAME` | Advisory recruiter-style first-impression view (heuristic; not a hiring prediction) |
| `github-doctor quick-wins USERNAME` | Only the low-effort, high-impact fixes |
| `github-doctor compare USER1 USER2` | Side-by-side presentation comparison (not a measure of skill) |
| `github-doctor history` | Show local scan history and score trends |
| `github-doctor history --clear --yes` | Delete local scan history (refuses without `--yes`) |
| `github-doctor version` | Print the github-doctor version |

Run `github-doctor --help` or `github-doctor <command> --help` for the
authoritative, version-matched help text.

### `check` options

| Option | Description |
| --- | --- |
| `--format terminal\|json\|markdown\|html\|all` | Report format(s) to produce (default: terminal) |
| `--output DIR` | Directory to write report files into |
| `--open` | Open the generated HTML dashboard in your browser |
| `--top N` | Number of top showcase projects / recommendations to highlight |
| `--stale-days N` | Flag repositories with no push in N days as stale (default: 180) |
| `--include-forks` | Include forked repositories (excluded by default) |
| `--include-archived` | Include archived repositories (excluded by default) |
| `--skip-readme` | Skip README fetching/analysis (saves API requests) |
| `--check-links` | Verify each homepage / live-demo URL actually responds |
| `--min-score N` | Exit with code 1 if the overall score is below N (CI gate) |
| `--max-repos N` | Cap the number of repositories analysed |
| `--token TOKEN` | GitHub token for higher rate limits (prefer `GITHUB_TOKEN`) |
| `--timeout SECONDS` | Per-request network timeout |
| `--no-cache` | Bypass the local ETag cache for this run |
| `--cache-dir DIR` | Use a custom cache directory |
| `--no-color` | Disable ANSI colour in terminal output |
| `--no-progress` | Disable progress indicators |
| `--quiet` | Suppress non-essential terminal output |
| `--verbose` | Print extra diagnostic detail (token is still never printed) |
| `--plain` | Plain-text output: no colour, no decorative characters |
| `--no-history` | Do not record this scan in local history |
| `--history-dir DIR` | Use a custom history directory |
| `--json` | Legacy alias for `--format json` |
| `--markdown` | Legacy alias for `--format markdown` |

## Report formats

| Format | Best for | Notes |
| --- | --- | --- |
| `terminal` | Interactive use | Colour/progress aware; plain automatically when piped, `NO_COLOR` is set, or `--plain`/`--no-color` is used |
| `json` | Automation, CI, dashboards | Stable, versioned schema (`schema_version: 2.0`, `scoring_version: 2.0`); includes scores, coverage, findings, recommendations, and metadata |
| `markdown` | Issues, PRs, notes | Self-contained Markdown summary with tables for categories, showcase projects, and recommendations |
| `html` | Sharing and browsing | Single standalone offline file: dark/light, search/sort/filter, print CSS, CSP, escaped untrusted content |
| `all` | Archiving a scan | Writes JSON, Markdown, and HTML (use with `--output DIR`) |

Example — a CI quality gate that also archives machine-readable results:

```bash
github-doctor check USERNAME --format all --output reports/ --min-score 70
echo "exit code: $?"   # 1 if the score is below 70
```

## Scoring methodology

Scores are deterministic: the same GitHub data, options, and
`scoring_version` always produce the same score. The overall score is
out of 100, built from five categories:

| Category | Points | What it covers |
| --- | ---: | --- |
| Profile branding | 15 | Bio, name, avatar, links, profile README presence/quality signals |
| Repository health | 25 | Descriptions, topics, homepage links, licenses, staleness, empty/archived/fork status |
| Documentation | 25 | README presence and section heuristics, community files |
| Project showcase | 20 | Strength and presentation of top projects, pinning/showcase signals, portfolio focus |
| Configuration & security indicators | 15 | Community/security files and repository configuration signals visible via the public API |
| **Total** | **100** | |

Grades:

| Grade | Score |
| --- | --- |
| A+ | 90–100 |
| A | 80–89 |
| B | 70–79 |
| C | 50–69 |
| D | below 50 |

**Coverage.** Every report shows a coverage percentage: how much of the
scoring model could actually be assessed from the data fetched.
Data that could not be assessed (for example a README that failed to
load, or checks skipped with `--skip-readme`) is **excluded from the
denominator** rather than scored as zero, and partial results are
flagged as partial. A high score at low coverage should be read with
more caution than the same score at full coverage.

**Heuristic disclaimer.** README-section detection, profile-README
quality signals, project-type detection, portfolio ranking, the
recruiter view, and compare mode are heuristics over public metadata.
They can be wrong — a README can be excellent without a heading literally
named "Usage", and a sparse profile can belong to an excellent engineer.
Treat scores as a prioritised polish checklist, not a judgement of a
person. Scoring changes bump `scoring_version` (currently `2.0`) and are
documented in [CHANGELOG.md](CHANGELOG.md), so scores are only directly
comparable within the same scoring version.

## Recommendations, quick wins, and the 7-day roadmap

Every finding becomes a structured recommendation with:

- **what** was found and **where** (profile or specific repository),
- a concrete **fix** you can apply,
- an **effort** estimate (low / medium / high) and an **impact** estimate,
- the points it contributes toward the **potential score** — the score
  reachable if the recommendations are applied.

**Quick wins** are the subset with low effort and high impact — start
there (`github-doctor quick-wins USERNAME`). The **7-day roadmap**
sequences the recommendations into a realistic week: quick wins first,
then documentation, showcase cleanup, community files, and a re-scan on
day 7 so `history` can show the movement. Effort/impact values are
estimates to help prioritise, not guarantees.

## Privacy & security

- **Public data by default.** github-doctor reads public GitHub data via
  the GitHub API. It does not need, and should not be given, a token with
  private-repository access.
- **No telemetry, no uploads.** Scan results, history, and reports never
  leave your machine. The only network traffic is to the GitHub API (and,
  with `--check-links`, to the homepage URLs being verified).
- **Token handling.** Your token is used only as an `Authorization`
  header to GitHub. It is never stored, printed, logged, or embedded in
  reports, cache entries, or history — including in `--verbose` output.
- **Local storage only.** The ETag cache lives in
  `~/.cache/github-doctor` and scan history in
  `~/.local/share/github-doctor/history` by default; both are
  configurable and deletable (`history --clear --yes`, `--no-history`,
  `--no-cache`).
- **HTML report safety.** The dashboard escapes all untrusted content,
  ships a restrictive Content-Security-Policy, and loads no external
  assets, so it is safe to open offline and to share.

See [SECURITY.md](SECURITY.md) for supported versions and how to report
a vulnerability privately.

## Configuration

Configuration is via command-line options and a small set of environment
variables — there is no config file to manage.

| Environment variable | Effect |
| --- | --- |
| `GITHUB_TOKEN` | GitHub token for authenticated API requests (5,000/hour instead of 60/hour) |
| `GITHUB_DOCTOR_HISTORY_DIR` | Override the scan-history directory |
| `NO_COLOR` | Disable ANSI colour in terminal output (any value, per [no-color.org](https://no-color.org/)) |

| Local data | Default location | Controls |
| --- | --- | --- |
| ETag cache | `~/.cache/github-doctor` | `--cache-dir DIR`, `--no-cache` |
| Scan history | `~/.local/share/github-doctor/history` | `--history-dir DIR`, `GITHUB_DOCTOR_HISTORY_DIR`, `--no-history`, `history --clear --yes` |

## Exit codes

| Code | Meaning |
| ---: | --- |
| 0 | Success (and `--min-score`, if given, was met) |
| 1 | `--min-score` not met, or `history --clear` refused without `--yes` |
| 2 | Usage error or invalid target |
| 3 | User or repository not found |
| 4 | GitHub API rate limit exceeded |
| 5 | Network or authentication error |
| 6 | Output error (for example, the report directory is not writable) |

## Troubleshooting

**"Rate limit exceeded" (exit code 4).** Unauthenticated scans share
GitHub's 60 requests/hour per IP, which a large profile can exhaust.
Set `GITHUB_TOKEN` (see [Authentication](#authentication)) to raise the
limit to 5,000/hour, reduce the work with `--max-repos` or
`--skip-readme`, or wait for the reset time shown in the error. Repeat
scans are cheaper thanks to the ETag cache — avoid `--no-cache` unless
you suspect stale data.

**"Not found" (exit code 3).** Check the spelling of the username, and
that a repository target is exactly `owner/repo`. Private repositories
and profiles are indistinguishable from non-existent ones via the public
API — github-doctor only audits public data. A malformed target (for
example `owner/repo/extra`) is a usage error (exit code 2) instead.

**Authentication errors (exit code 5).** A token that is expired,
revoked, or mistyped is rejected by GitHub. Re-copy it without surrounding
quotes or whitespace, confirm it has not expired, and remember a token
needs no scopes for public data. To check whether the token is the
problem, unset `GITHUB_TOKEN` and retry unauthenticated — if that works,
replace the token. Never paste a real token into an issue or bug report.

**Garbled characters or colour codes on Windows.** Use a modern terminal
(Windows Terminal or PowerShell) with UTF-8 enabled, or pass `--plain`
(or set `NO_COLOR`) for output with no colour or decorative characters —
also the right choice when redirecting output to a file. Setting
`$env:PYTHONUTF8 = "1"` in PowerShell fixes most legacy code-page issues.

**A homepage is reported broken but works in your browser.** With
`--check-links`, a homepage hosted on a free tier that sleeps when idle
(for example a Render free web service) can time out or return a gateway
error on the first request while it wakes up, producing a false
broken-link finding. Open the URL once to wake the service, then re-run
the scan, or raise `--timeout`. A link that only fails when cold is a
hosting cold-start, not necessarily a broken link — though it is worth
knowing recruiters may hit the same cold start.

**Reports not written (exit code 6).** Check that the `--output`
directory exists or can be created and is writable, and that no report
file is open/locked by another program (common on Windows).

## Development

```bash
git clone https://github.com/Abhishek102501/github-doctor.git
cd github-doctor
pip install -e .          # editable install for development
python -m unittest discover -s tests
```

- Requires Python 3.10+. **Standard library only** — new runtime
  dependencies need explicit justification (see
  [CONTRIBUTING.md](CONTRIBUTING.md)).
- Tests use mocked GitHub API responses: no network or token is needed.
- CI runs the test suite on Python 3.10, 3.11, and 3.12 for every push
  and pull request.

## Roadmap

Directions under consideration (not commitments or release dates):

- Additional project-type detectors and stack-specific recommendations.
- Richer history visualisations in the HTML dashboard.
- Organisation profile audits.
- Exportable badge/summary snippets for profile READMEs.
- Optional configuration file for saved option presets.

Have an idea? Open a
[feature request](https://github.com/Abhishek102501/github-doctor/issues/new/choose).

## Contributing

Contributions are welcome — bug reports, documentation fixes, new
checks, and report improvements alike. Please read
[CONTRIBUTING.md](CONTRIBUTING.md) for setup, the standard-library-only
policy, the scoring-change policy, and the pull-request process, and
follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## License

[MIT](LICENSE) © 2026 Abhishek Dubey

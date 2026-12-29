# Security Policy

## Supported versions

| Version | Supported |
| --- | --- |
| 2.0.x | ✅ |
| 1.0.x | ❌ (please upgrade to 2.0.0) |
| < 1.0 | ❌ |

Only the latest release line receives security fixes.

## Reporting a vulnerability

Please report vulnerabilities **privately** — do not open a public issue
for a security problem.

Use GitHub's private vulnerability reporting for this repository:
**Security tab → Report a vulnerability** (GitHub Security Advisories),
or go directly to
<https://github.com/Abhishek102501/github-doctor/security/advisories/new>.

Please include:

- the github-doctor version (`github-doctor version`), OS, and Python
  version;
- a description of the issue and its impact;
- steps or a minimal example to reproduce it (with any token redacted as
  `YOUR_TOKEN` — never send a real credential);
- any suggested fix, if you have one.

You should receive an acknowledgement through the advisory thread.
Please allow a reasonable window for a fix and a coordinated release
before disclosing publicly. Reports made in good faith are welcome and
will be credited in the release notes unless you prefer otherwise.

## Token-handling guarantees

github-doctor is designed so that using it never puts a credential at
risk:

- The token (from `GITHUB_TOKEN` or `--token`) is used **only** as an
  `Authorization` header on requests to the GitHub API.
- It is **never stored** — not in the ETag cache
  (`~/.cache/github-doctor`), not in scan history
  (`~/.local/share/github-doctor/history`), and not in any generated
  report.
- It is **never printed or logged**, including in `--verbose` output and
  error messages.
- It is never sent anywhere other than GitHub. There is no telemetry and
  no uploading of scan results.
- Only public data is read by default, and a token needs **no scopes**
  for public data. Do not give github-doctor a token with
  private-repository or write access — it does not need it.

Any behaviour that violates these guarantees is a security bug; please
report it via the private channel above.

## What counts as a vulnerability

Examples of issues treated as security vulnerabilities include:

- **Cross-site scripting (XSS) in the HTML report** — any way for
  untrusted GitHub content (profile fields, repository descriptions,
  README text, names, URLs) to break out of escaping and execute script
  or inject markup when the standalone dashboard is opened.
- **Token leakage** — a token appearing in terminal output, logs, error
  messages, cache or history files, generated JSON/Markdown/HTML reports,
  or being sent to any host other than the GitHub API.
- **Unsafe link handling** — for example `--check-links` or the HTML
  dashboard following or embedding dangerous URL schemes from untrusted
  profile data.
- **Path traversal / arbitrary file write** via crafted usernames,
  repository names, or report/output options.
- **Content-Security-Policy bypass** or external-resource loading in the
  HTML dashboard, which is meant to be fully offline and self-contained.

The following are generally **not** vulnerabilities (please use a normal
issue instead): inaccurate scores or heuristic false positives/negatives,
rate-limit handling, cosmetic report issues, and vulnerabilities in
GitHub itself or in a scanned user's own repositories/homepages.

## Safe usage reminders

- Prefer `GITHUB_TOKEN` in your shell session over `--token`, since
  command lines may be visible in process listings and shell history.
- Never commit a real token to a repository or paste one into an issue,
  pull request, or bug report.
- Treat generated reports as containing public profile data; review them
  before sharing if that matters to you.

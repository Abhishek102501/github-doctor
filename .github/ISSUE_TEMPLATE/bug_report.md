---
name: Bug report
about: Report a problem with github-doctor
title: "[Bug] "
labels: bug
assignees: ""
---

## Description

<!-- A clear, concise description of the bug. -->

## Environment

- github-doctor version: <!-- output of `github-doctor version` -->
- Installation method: <!-- pip install . / pip install git+https://… / python -m github_doctor -->
- OS: <!-- e.g. Windows 11, macOS 15, Ubuntu 24.04 -->
- Python version: <!-- output of `python --version` (3.10+ required) -->

## Command run

```bash
# The exact command, e.g.:
github-doctor check USERNAME --format html --output reports/
```

> ⚠️ **Redact any token before submitting.** Replace real credentials
> with `YOUR_TOKEN` everywhere, including in the command above and in
> `--verbose` output below. Never paste a real GitHub token into an
> issue. If you already did, revoke that token on GitHub immediately.

## Expected behaviour

<!-- What you expected to happen. -->

## Actual behaviour

<!-- What actually happened. Include the exit code if you have it
     (`echo $?` on bash/zsh, `echo %ERRORLEVEL%` on Windows CMD). -->

## Verbose output

<!--
Re-run with --verbose and paste the output here, with any token
redacted as YOUR_TOKEN.
-->

```text

```

## Additional context

<!--
Anything else that helps: report format used, approximate profile size,
whether a token was set (yes/no — never the token itself), screenshots
of terminal/HTML output with private data removed, etc.
Security vulnerabilities (e.g. XSS in the HTML report, token leakage)
must NOT be reported here — see SECURITY.md for private reporting.
-->

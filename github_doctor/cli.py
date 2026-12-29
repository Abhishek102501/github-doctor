"""Command-line interface for github-doctor 2.0.

Diagnose. Improve. Stand Out.

Commands:
    check TARGET        Audit a GitHub user, or one ``owner/repo``.
    repo OWNER/REPO     Audit a single repository (alias into ``check``).
    recruiter USERNAME  Recruiter-focused view of a user scan.
    quick-wins USERNAME Highest-impact, lowest-effort fixes for a user.
    compare USER1 USER2 Side-by-side comparison of two users.
    history             Show (or clear) locally recorded scan history.
    version             Print the version (also ``--version``).

Exit codes:
    0  success (and --min-score, if given, was met)
    1  --min-score not met, or history clear refused (missing --yes)
    2  usage error or invalid username/repository format
    3  user or repository not found
    4  GitHub API rate limit exceeded
    5  network, authentication or other GitHub API error
    6  output/write error (report file, history store, ...)

Sibling modules (client/audit/report/history/...) are imported at the top
but each import is guarded: ``--help`` and ``version`` keep working even if
a sibling module is mid-edit, while an actual scan fails with a clear
message if a required module is unavailable.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import traceback
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from . import __version__

# ---------------------------------------------------------------------------
# Exit codes
# ---------------------------------------------------------------------------

EXIT_OK = 0
EXIT_MIN_SCORE = 1
EXIT_HISTORY_CLEAR_REFUSED = 1
EXIT_USAGE = 2
EXIT_NOT_FOUND = 3
EXIT_RATE_LIMIT = 4
EXIT_API_ERROR = 5
EXIT_OUTPUT_ERROR = 6

# ---------------------------------------------------------------------------
# Guarded sibling imports (contract with the core workstream)
# ---------------------------------------------------------------------------

try:  # pragma: no cover - exercised only while siblings are mid-edit
    from .exceptions import (
        AuthError,
        GitHubDoctorError,
        InvalidTargetError,
        NetworkError,
        NotFoundError,
        RateLimitError,
    )
except Exception:  # noqa: BLE001 - help/version must survive a broken sibling

    class GitHubDoctorError(Exception):
        """Fallback base error (real one lives in .exceptions)."""

    class NotFoundError(GitHubDoctorError):
        """Fallback not-found error."""

    class RateLimitError(GitHubDoctorError):
        """Fallback rate-limit error."""

        def __init__(self, message: str = "", reset_at: Any = None) -> None:
            super().__init__(message)
            self.reset_at = reset_at

    class AuthError(GitHubDoctorError):
        """Fallback authentication error."""

    class NetworkError(GitHubDoctorError):
        """Fallback network error."""

    class InvalidTargetError(GitHubDoctorError):
        """Fallback invalid-target error."""


try:
    from .client import GitHubClient
except Exception:  # noqa: BLE001
    GitHubClient = None  # type: ignore[assignment,misc]

try:
    from .audit import run_audit
except Exception:  # noqa: BLE001
    run_audit = None  # type: ignore[assignment]

try:
    from .report import (
        render_compare_terminal,
        render_history_terminal,
        render_json,
        render_markdown,
        render_quick_wins_terminal,
        render_recruiter_terminal,
        render_terminal,
    )
except Exception:  # noqa: BLE001
    render_compare_terminal = None  # type: ignore[assignment]
    render_history_terminal = None  # type: ignore[assignment]
    render_json = None  # type: ignore[assignment]
    render_markdown = None  # type: ignore[assignment]
    render_quick_wins_terminal = None  # type: ignore[assignment]
    render_recruiter_terminal = None  # type: ignore[assignment]
    render_terminal = None  # type: ignore[assignment]

try:
    from .html_report import render_html
except Exception:  # noqa: BLE001
    render_html = None  # type: ignore[assignment]

try:
    from .history import (
        clear_history,
        default_history_dir,
        list_history,
        record_scan,
        trend_for,
    )
except Exception:  # noqa: BLE001
    clear_history = None  # type: ignore[assignment]
    default_history_dir = None  # type: ignore[assignment]
    list_history = None  # type: ignore[assignment]
    record_scan = None  # type: ignore[assignment]
    trend_for = None  # type: ignore[assignment]


class UsageError(Exception):
    """Invalid option combination or value; reported with exit code 2."""


class OutputError(Exception):
    """Report/history write failure; reported with exit code 6."""


# ---------------------------------------------------------------------------
# Target validation (GitHub naming rules, checked before any API call)
# ---------------------------------------------------------------------------

# 1-39 chars, alphanumeric or single hyphens, never leading/trailing hyphen.
_USERNAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
# Repository names: alphanumerics, '.', '_' and '-', up to 100 chars.
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def validate_username(username: str) -> str:
    """Return ``username`` if it is a valid GitHub username, else raise."""
    if not _USERNAME_RE.match(username or ""):
        raise ValueError(
            f"Invalid GitHub username {username!r}. Usernames are 1-39 "
            "characters of letters, digits or single hyphens, and cannot "
            "start or end with a hyphen."
        )
    return username


def validate_repo_name(repo: str) -> str:
    """Return ``repo`` if it is a valid GitHub repository name, else raise."""
    if repo in {".", ".."} or not _REPO_RE.match(repo or ""):
        raise ValueError(
            f"Invalid GitHub repository name {repo!r}. Repository names are "
            "1-100 characters of letters, digits, '.', '_' or '-'."
        )
    return repo


def parse_target(target: str) -> tuple[str, Optional[str]]:
    """Split ``owner/repo`` into (owner, repo); a bare user gives repo=None.

    A leading ``@`` and a trailing ``/`` are tolerated. Raises ValueError
    with an explanation for anything that is not a valid username or
    ``owner/repo`` pair.
    """
    cleaned = (target or "").strip().rstrip("/")
    if cleaned.startswith("@"):
        cleaned = cleaned[1:]
    if not cleaned:
        raise ValueError("Target must not be empty. Use a username or owner/repo.")
    if "://" in cleaned or any(ch.isspace() for ch in cleaned):
        raise ValueError(
            f"Invalid target {target!r}. Use a username (e.g. Abhishek102501) "
            "or owner/repo (e.g. Abhishek102501/github-doctor), not a URL."
        )
    parts = cleaned.split("/")
    if len(parts) == 1:
        return validate_username(parts[0]), None
    if len(parts) == 2 and all(parts):
        return validate_username(parts[0]), validate_repo_name(parts[1])
    raise ValueError(
        f"Invalid target {target!r}. Use a username (e.g. Abhishek102501) "
        "or owner/repo (e.g. Abhishek102501/github-doctor)."
    )


def sanitize_filename_component(value: str) -> str:
    """Make ``value`` safe to embed in a report filename.

    Anything outside ``[A-Za-z0-9._-]`` becomes ``-``, runs of dots are
    collapsed (no ``..`` traversal), leading/trailing dots and hyphens are
    stripped, and the result is capped at 80 characters. Never returns an
    empty string.
    """
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", value or "")
    cleaned = re.sub(r"\.{2,}", ".", cleaned)
    cleaned = cleaned.strip(".-_")[:80].strip(".-_")
    return cleaned or "target"


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------

_EPILOG = """\
examples:
  github-doctor check Abhishek102501
  github-doctor check Abhishek102501/github-doctor --format all --open
  github-doctor repo Abhishek102501/github-doctor --json
  github-doctor recruiter Abhishek102501 --format html --output reports --open
  github-doctor quick-wins Abhishek102501
  github-doctor compare octocat torvalds
  github-doctor history --username Abhishek102501

output:
  terminal reports go to stdout. --format json/markdown/html also go to
  stdout unless --output DIR is given, in which case the report is written
  to DIR/github-doctor-<target>-<timestamp>.<ext> and a short confirmation
  is printed. --format all writes .json, .md and .html files (default
  directory ./reports) plus a terminal summary listing the paths.
  --open opens the generated HTML report in your browser and therefore
  requires --format html or all.

quiet:
  --quiet prints only the score line for terminal output, and only the
  written file path(s) for file output. Requested json/markdown/html on
  stdout is printed in full (that is the output you asked for). Errors are
  always shown.

history:
  successful user checks (not repo mode, not compare) are recorded locally
  unless --no-history is given, so later runs can show a score trend.

exit codes:
  0  success (and --min-score, if given, was met)
  1  --min-score not met, or history clear refused (missing --yes)
  2  usage error or invalid username/repository format
  3  user or repository not found
  4  GitHub API rate limit exceeded
  5  network, authentication or other GitHub API error
  6  output/write error

environment:
  GITHUB_TOKEN  GitHub token for higher rate limits (or pass --token).
                The token is never printed.
  NO_COLOR      Disable coloured output (https://no-color.org).
"""


def _add_scan_options(
    parser: argparse.ArgumentParser,
    *,
    formats: Sequence[str],
    aliases: Sequence[str] = ("json", "markdown"),
    allow_open: bool = True,
) -> None:
    """Add the scan/output options shared by the scanning subcommands."""
    output = parser.add_argument_group("output options")
    output.add_argument(
        "--format",
        dest="format",
        choices=list(formats),
        default=None,
        metavar="FORMAT",
        help="Output format: %(choices)s (default: terminal). "
        "json/markdown/html go to stdout unless --output is given"
        + ("; all writes json+md+html files." if "all" in formats else "."),
    )
    if "json" in aliases:
        output.add_argument(
            "--json",
            action="store_true",
            help="Alias for --format json.",
        )
    if "markdown" in aliases:
        output.add_argument(
            "--markdown",
            action="store_true",
            help="Alias for --format markdown.",
        )
    output.add_argument(
        "--output",
        metavar="DIR",
        default=None,
        help="Write report file(s) into DIR instead of stdout.",
    )
    if allow_open:
        output.add_argument(
            "--open",
            dest="open_browser",
            action="store_true",
            help="Open the generated HTML report in a browser "
            "(requires --format html or all).",
        )
    output.add_argument(
        "--top",
        type=int,
        default=5,
        metavar="N",
        help="Show the top N repositories/recommendations (default: 5).",
    )
    output.add_argument(
        "--quiet",
        action="store_true",
        help="Terminal: print only the score line. File output: print only "
        "the written path(s). Errors are still shown.",
    )
    output.add_argument(
        "--plain",
        action="store_true",
        help="Plain output: no colour, no spinner, ASCII-friendly layout.",
    )
    output.add_argument(
        "--no-color",
        action="store_true",
        help="Disable coloured terminal output (also honours NO_COLOR).",
    )
    output.add_argument(
        "--no-progress",
        action="store_true",
        help="Disable the progress spinner on stderr.",
    )
    output.add_argument(
        "--verbose",
        action="store_true",
        help="Verbose diagnostics on stderr, including tracebacks on error.",
    )

    scan = parser.add_argument_group("scan options")
    scan.add_argument(
        "--stale-days",
        type=int,
        default=180,
        metavar="N",
        help="Flag repos with no push in N days as stale (default: 180).",
    )
    scan.add_argument(
        "--include-forks",
        action="store_true",
        help="Include forked repositories (excluded by default).",
    )
    scan.add_argument(
        "--include-archived",
        action="store_true",
        help="Include archived repositories (excluded by default).",
    )
    scan.add_argument(
        "--skip-readme",
        action="store_true",
        help="Skip README checks (saves API calls).",
    )
    scan.add_argument(
        "--check-links",
        action="store_true",
        help="Verify each repo's homepage URL actually responds.",
    )
    scan.add_argument(
        "--max-repos",
        type=int,
        default=None,
        metavar="N",
        help="Audit at most N repositories.",
    )
    scan.add_argument(
        "--min-score",
        type=float,
        default=None,
        metavar="N",
        help="Exit 1 if the overall score is below N (0-100).",
    )

    api = parser.add_argument_group("GitHub API options")
    api.add_argument(
        "--token",
        default=None,
        metavar="TOKEN",
        help="GitHub token for higher rate limits "
        "(default: $GITHUB_TOKEN; never printed).",
    )
    api.add_argument(
        "--timeout",
        type=float,
        default=20,
        metavar="SECONDS",
        help="Per-request timeout in seconds (default: 20).",
    )
    api.add_argument(
        "--no-cache",
        action="store_true",
        help="Disable the local API response cache.",
    )
    api.add_argument(
        "--cache-dir",
        metavar="DIR",
        default=None,
        help="Directory for the API response cache.",
    )

    history = parser.add_argument_group("history options")
    history.add_argument(
        "--no-history",
        action="store_true",
        help="Do not record this scan in local history.",
    )
    history.add_argument(
        "--history-dir",
        metavar="DIR",
        default=None,
        help="Directory for local scan history.",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser (all subcommands)."""
    parser = argparse.ArgumentParser(
        prog="github-doctor",
        description=(
            "Diagnose. Improve. Stand Out. — professional GitHub profile "
            "and repository health analyzer."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"github-doctor {__version__}"
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)

    check = sub.add_parser(
        "check",
        help="Audit a GitHub user, or one owner/repo.",
        description=(
            "Audit a GitHub user (profile + public repositories) or a "
            "single repository given as owner/repo."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    check.add_argument(
        "target",
        help="GitHub username (e.g. Abhishek102501) or owner/repo "
        "(e.g. Abhishek102501/github-doctor).",
    )
    _add_scan_options(
        check, formats=("terminal", "json", "markdown", "html", "all")
    )

    repo = sub.add_parser(
        "repo",
        help="Audit a single repository (owner/repo).",
        description="Audit one repository. Equivalent to: check owner/repo.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    repo.add_argument(
        "target", metavar="OWNER/REPO", help="Repository as owner/repo."
    )
    _add_scan_options(
        repo, formats=("terminal", "json", "markdown", "html", "all")
    )

    recruiter = sub.add_parser(
        "recruiter",
        help="Recruiter-focused view of a user's profile.",
        description=(
            "Scan a user and present the recruiter-focused summary. "
            "json/markdown/html contain the full scan result."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    recruiter.add_argument("username", help="GitHub username.")
    _add_scan_options(
        recruiter, formats=("terminal", "json", "markdown", "html")
    )

    quick = sub.add_parser(
        "quick-wins",
        help="Highest-impact, lowest-effort fixes for a user.",
        description="Scan a user and list the quick wins, best first.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    quick.add_argument("username", help="GitHub username.")
    _add_scan_options(
        quick,
        formats=("terminal", "json"),
        aliases=("json",),
        allow_open=False,
    )

    compare = sub.add_parser(
        "compare",
        help="Compare two GitHub users side by side.",
        description="Scan two users and compare their scores and profiles.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    compare.add_argument("user1", metavar="USER1", help="First GitHub username.")
    compare.add_argument("user2", metavar="USER2", help="Second GitHub username.")
    _add_scan_options(
        compare,
        formats=("terminal", "json"),
        aliases=("json",),
        allow_open=False,
    )

    history = sub.add_parser(
        "history",
        help="Show or clear locally recorded scan history.",
        description=(
            "List recorded scans, optionally for one user. "
            "Clearing history requires the explicit --yes flag."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    history.add_argument(
        "--username", default=None, help="Only show history for this user."
    )
    history.add_argument(
        "--history-dir",
        metavar="DIR",
        default=None,
        help="Directory for local scan history.",
    )
    history.add_argument(
        "--clear",
        action="store_true",
        help="Delete all recorded history (requires --yes).",
    )
    history.add_argument(
        "--yes",
        action="store_true",
        help="Confirm --clear. Without it, nothing is deleted.",
    )
    history.add_argument("--no-color", action="store_true", help="Disable colour.")
    history.add_argument(
        "--plain", action="store_true", help="Plain, ASCII-friendly output."
    )
    history.add_argument(
        "--quiet",
        action="store_true",
        help="Print only the number of history entries (or the clear result).",
    )
    history.add_argument(
        "--verbose",
        action="store_true",
        help="Verbose diagnostics, including tracebacks on error.",
    )

    sub.add_parser(
        "version",
        help="Print the github-doctor version.",
        description="Print the github-doctor version and exit.",
    )
    return parser


# ---------------------------------------------------------------------------
# Option resolution / validation
# ---------------------------------------------------------------------------


def resolve_format(args: argparse.Namespace) -> str:
    """Resolve --format/--json/--markdown into one format name.

    A redundant alias that agrees with --format is accepted; conflicting
    values are a clear usage error rather than silently picking a winner.
    """
    alias: Optional[str] = None
    if getattr(args, "json", False) and getattr(args, "markdown", False):
        raise UsageError("--json and --markdown cannot be used together.")
    if getattr(args, "json", False):
        alias = "json"
    elif getattr(args, "markdown", False):
        alias = "markdown"
    explicit = getattr(args, "format", None)
    if explicit and alias and explicit != alias:
        raise UsageError(
            f"--format {explicit} conflicts with --{alias}. "
            "Pass only one output format."
        )
    return explicit or alias or "terminal"


def _validate_scan_args(args: argparse.Namespace, fmt: str) -> None:
    """Validate numeric options and option combinations (exit 2 on error)."""
    if args.top < 0:
        raise UsageError("--top must be >= 0.")
    if args.stale_days < 0:
        raise UsageError("--stale-days must be >= 0.")
    if args.max_repos is not None and args.max_repos <= 0:
        raise UsageError("--max-repos must be > 0.")
    if args.timeout <= 0:
        raise UsageError("--timeout must be > 0.")
    if args.min_score is not None and not 0 <= args.min_score <= 100:
        raise UsageError("--min-score must be between 0 and 100.")
    if getattr(args, "open_browser", False) and fmt not in {"html", "all"}:
        raise UsageError(
            "--open needs an HTML report: use --format html or --format all "
            "(add --output DIR to choose where it is written)."
        )


def _color_enabled(args: argparse.Namespace) -> bool:
    if getattr(args, "no_color", False) or getattr(args, "plain", False):
        return False
    if "NO_COLOR" in os.environ:
        return False
    if os.environ.get("TERM") == "dumb":
        return False
    try:
        return bool(sys.stdout.isatty())
    except Exception:  # noqa: BLE001
        return False


def _progress_enabled(args: argparse.Namespace, fmt: str) -> bool:
    if getattr(args, "no_progress", False) or getattr(args, "quiet", False):
        return False
    if getattr(args, "plain", False):
        return False
    # Machine-readable stdout must stay pure; progress goes to stderr, but
    # keep those runs completely clean anyway.
    if fmt in {"json", "markdown", "html"} and not getattr(args, "output", None):
        return False
    try:
        return bool(sys.stderr.isatty())
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------
# Progress spinner (stderr only)
# ---------------------------------------------------------------------------


class _Progress:
    """Tiny stderr spinner; safe to use when disabled (all no-ops)."""

    _FRAMES = "|/-\\"

    def __init__(self, enabled: bool, message: str = "Scanning") -> None:
        self.enabled = enabled
        self.message = message
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def __enter__(self) -> "_Progress":
        if self.enabled:
            self._thread = threading.Thread(target=self._spin, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    def _spin(self) -> None:
        frame = 0
        while not self._stop.wait(0.12):
            sys.stderr.write(
                f"\r{self._FRAMES[frame % len(self._FRAMES)]} {self.message} "
            )
            sys.stderr.flush()
            frame += 1

    def update(self, message: str) -> None:
        if message:
            self.message = message

    def callback(self, *args: Any, **kwargs: Any) -> None:
        """Progress callback handed to GitHubClient; signature-tolerant."""
        message = kwargs.get("message") or kwargs.get("status")
        if not message:
            strings = [a for a in args if isinstance(a, str)]
            message = strings[-1] if strings else None
        if message:
            self.update(str(message))

    def stop(self) -> None:
        if self._thread is not None:
            self._stop.set()
            self._thread.join(timeout=1)
            self._thread = None
            sys.stderr.write("\r" + " " * (len(self.message) + 4) + "\r")
            sys.stderr.flush()


# ---------------------------------------------------------------------------
# Scan plumbing
# ---------------------------------------------------------------------------


def _require(name: str, value: Any) -> Any:
    if value is None:
        raise GitHubDoctorError(
            f"Internal module for {name} is unavailable in this install. "
            "Please reinstall github-doctor."
        )
    return value


def _make_client(
    args: argparse.Namespace, injected: Any, progress: _Progress
) -> Any:
    if injected is not None:
        return injected
    client_cls = _require("the GitHub client", GitHubClient)
    token = args.token or os.environ.get("GITHUB_TOKEN") or None
    return client_cls(
        token=token,
        timeout=args.timeout,
        cache_dir=(
            str(Path(args.cache_dir).expanduser()) if args.cache_dir else None
        ),
        use_cache=not args.no_cache,
        progress=progress.callback if progress.enabled else None,
    )


def _run_scan(
    args: argparse.Namespace,
    target: str,
    injected_client: Any,
    fmt: str,
) -> dict:
    """Run one audit with progress reporting; returns the result dict."""
    audit_fn = _require("the audit engine", run_audit)
    progress = _Progress(
        _progress_enabled(args, fmt), f"Scanning {target}..."
    )
    with progress:
        client = _make_client(args, injected_client, progress)
        if args.verbose:
            auth = getattr(client, "authenticated", None)
            print(
                f"[github-doctor] target={target} format={fmt} "
                f"authenticated={auth} cache={'off' if args.no_cache else 'on'} "
                f"top={args.top} stale_days={args.stale_days}",
                file=sys.stderr,
            )
        result = audit_fn(
            client,
            target,
            stale_days=args.stale_days,
            include_forks=args.include_forks,
            include_archived=args.include_archived,
            skip_readme=args.skip_readme,
            check_links=args.check_links,
            max_repos=args.max_repos,
            top=args.top,
        )
    if not isinstance(result, dict):
        raise GitHubDoctorError("Audit returned an unexpected result type.")
    return result


def _score_value(result: dict) -> Optional[float]:
    score = result.get("score") or {}
    value = score.get("value") if isinstance(score, dict) else None
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _score_line(label: str, result: dict) -> str:
    value = _score_value(result)
    if value is None:
        return f"{label}: score unavailable"
    grade = (result.get("score") or {}).get("grade")
    suffix = f" ({grade})" if grade else ""
    return f"{label}: {value:g}/100{suffix}"


def _min_score_exit(
    args: argparse.Namespace, labelled_results: Sequence[tuple[str, dict]]
) -> int:
    """EXIT_MIN_SCORE (with a stderr explanation) if any score is too low."""
    if args.min_score is None:
        return EXIT_OK
    failed = False
    for label, result in labelled_results:
        value = _score_value(result)
        if value is None or value < args.min_score:
            shown = "unavailable" if value is None else f"{value:g}"
            print(
                f"{label}: score {shown} is below --min-score "
                f"{args.min_score:g}.",
                file=sys.stderr,
            )
            failed = True
    return EXIT_MIN_SCORE if failed else EXIT_OK


# ---------------------------------------------------------------------------
# Output handling
# ---------------------------------------------------------------------------

_EXTENSIONS = {"json": "json", "markdown": "md", "html": "html", "terminal": "txt"}


def _emit(text: str) -> None:
    sys.stdout.write(text if text.endswith("\n") else text + "\n")


def _as_text(rendered: Any) -> str:
    if isinstance(rendered, str):
        return rendered
    if isinstance(rendered, (dict, list)):
        return json.dumps(rendered, indent=2, default=str)
    return str(rendered)


def _allocate_paths(
    output_dir: str, label: str, formats: Sequence[str]
) -> dict[str, Path]:
    """Create ``output_dir`` and pick collision-free report paths in it."""
    directory = Path(output_dir).expanduser()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OutputError(
            f"Cannot create output directory {directory}: {exc}"
        ) from exc
    if not directory.is_dir():
        raise OutputError(f"Output path {directory} is not a directory.")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = f"github-doctor-{sanitize_filename_component(label)}-{stamp}"
    paths: dict[str, Path] = {}
    for fmt in formats:
        ext = _EXTENSIONS[fmt]
        candidate = directory / f"{base}.{ext}"
        counter = 2
        while candidate.exists():
            candidate = directory / f"{base}-{counter}.{ext}"
            counter += 1
        paths[fmt] = candidate
    return paths


def _write_file(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically (temp file + rename)."""
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(
            text if text.endswith("\n") else text + "\n", encoding="utf-8"
        )
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise OutputError(f"Cannot write report to {path}: {exc}") from exc


def _open_in_browser(path: Path) -> None:
    try:
        opened = webbrowser.open(path.resolve().as_uri())
    except Exception:  # noqa: BLE001 - opening is best-effort
        opened = False
    if not opened:
        print(
            f"Could not open a browser automatically. "
            f"Open this file manually: {path}",
            file=sys.stderr,
        )


def _handle_output(
    args: argparse.Namespace,
    fmt: str,
    label: str,
    result: dict,
    renderers: dict[str, Callable[..., str]],
    *,
    quiet_line: str,
    extra_terminal_line: Optional[str] = None,
) -> None:
    """Render one scan result to stdout or file(s) per the format rules.

    ``renderers`` maps format -> callable; the ``terminal`` renderer may
    accept a ``report_paths`` keyword. ``extra_terminal_line`` (the history
    trend) is appended to terminal output only.
    """
    if fmt == "all":
        output_dir = args.output or "reports"
        paths = _allocate_paths(output_dir, label, ("json", "markdown", "html"))
        for file_fmt in ("json", "markdown", "html"):
            _write_file(paths[file_fmt], _as_text(renderers[file_fmt]()))
        if args.quiet:
            for file_fmt in ("json", "markdown", "html"):
                print(paths[file_fmt])
        else:
            summary = _as_text(
                renderers["terminal"](
                    report_paths=[str(paths[f]) for f in ("json", "markdown", "html")]
                )
            )
            _emit(summary)
            if extra_terminal_line:
                print(extra_terminal_line)
        if getattr(args, "open_browser", False):
            _open_in_browser(paths["html"])
        return

    if args.output:
        paths = _allocate_paths(args.output, label, (fmt,))
        path = paths[fmt]
        if fmt == "terminal":
            text = _as_text(renderers["terminal"](report_paths=[str(path)]))
            if extra_terminal_line:
                text = text.rstrip("\n") + "\n" + extra_terminal_line + "\n"
        else:
            text = _as_text(renderers[fmt]())
        _write_file(path, text)
        print(path if args.quiet else f"Wrote {path}")
        if getattr(args, "open_browser", False):
            _open_in_browser(path)
        return

    # Straight to stdout. --open was validated to require a file format
    # with an output directory... except html-to-stdout, handled below.
    if fmt == "terminal":
        if args.quiet:
            print(quiet_line)
        else:
            _emit(_as_text(renderers["terminal"](report_paths=None)))
            if extra_terminal_line:
                print(extra_terminal_line)
    elif fmt == "html" and getattr(args, "open_browser", False):
        # --format html --open without --output: write to ./reports so
        # there is a file to open, instead of dumping HTML to stdout.
        paths = _allocate_paths("reports", label, ("html",))
        _write_file(paths["html"], _as_text(renderers["html"]()))
        print(paths["html"] if args.quiet else f"Wrote {paths['html']}")
        _open_in_browser(paths["html"])
    else:
        _emit(_as_text(renderers[fmt]()))


def _standard_renderers(
    args: argparse.Namespace,
    result: dict,
    *,
    terminal: str = "check",
    fmt: str = "terminal",
) -> dict[str, Callable[..., str]]:
    """Renderer callables for check/repo/recruiter, bound to ``result``."""
    # A terminal report written to a file must not contain ANSI colour.
    color = _color_enabled(args) and not (fmt == "terminal" and args.output)
    plain = bool(args.plain)

    def render_term(report_paths: Optional[Sequence[str]] = None) -> str:
        if terminal == "recruiter":
            fn = _require("the recruiter report", render_recruiter_terminal)
            text = _as_text(fn(result, color=color, plain=plain))
            if report_paths:
                text = (
                    text.rstrip("\n")
                    + "\nReport: "
                    + ", ".join(report_paths)
                    + "\n"
                )
            return text
        fn = _require("the terminal report", render_terminal)
        return _as_text(
            fn(
                result,
                color=color,
                plain=plain,
                verbose=bool(args.verbose),
                top=args.top,
                report_paths=list(report_paths) if report_paths else None,
            )
        )

    return {
        "terminal": render_term,
        "json": lambda: _as_text(
            _require("the JSON report", render_json)(result)
        ),
        "markdown": lambda: _as_text(
            _require("the Markdown report", render_markdown)(
                result, top=args.top
            )
        ),
        "html": lambda: _as_text(
            _require("the HTML report", render_html)(result, top=args.top)
        ),
    }


# ---------------------------------------------------------------------------
# History integration (check command, user mode only)
# ---------------------------------------------------------------------------


def _format_trend(trend: Any, result: dict) -> Optional[str]:
    """One-line trend summary, tolerant of the trend dict's exact shape."""
    if not trend or not isinstance(trend, dict):
        return None
    for key in ("message", "summary", "text"):
        if isinstance(trend.get(key), str) and trend[key].strip():
            return trend[key].strip()
    delta = None
    for key in ("delta", "change", "difference", "score_delta"):
        if isinstance(trend.get(key), (int, float)):
            delta = float(trend[key])
            break
    previous = None
    for key in ("previous_score", "previous", "last_score", "prior_score"):
        if isinstance(trend.get(key), (int, float)):
            previous = float(trend[key])
            break
    current = _score_value(result)
    # history.trend_for sets score_delta=None (plus a compatibility
    # warning) when scores are not comparable; never re-derive a delta
    # from previous/current in that case.
    warning = trend.get("compatibility_warning")
    warning = warning.strip() if isinstance(warning, str) else None
    if delta is None and not warning and previous is not None \
            and current is not None:
        delta = current - previous
    if delta is None:
        return f"History: {warning}" if warning else None
    arrow = "▲" if delta > 0 else "▼" if delta < 0 else "■"
    line = f"{arrow} Trend: {delta:+g} points since your previous scan"
    if previous is not None and current is not None:
        line += f" ({previous:g} → {current:g})"
    when = (
        trend.get("previous_timestamp")
        or trend.get("previous_generated_at")
        or trend.get("previous_at")
    )
    if isinstance(when, str) and when:
        line += f" on {when[:10]}"
    line += "."
    if warning:
        line += f" Warning: {warning}"
    return line


def _record_history(
    args: argparse.Namespace, result: dict
) -> Optional[str]:
    """Trend lookup + record for a user check; never fails the scan."""
    if args.no_history:
        return None
    history_dir = (
        str(Path(args.history_dir).expanduser()) if args.history_dir else None
    )
    trend_line = None
    if trend_for is not None:
        try:
            trend_line = _format_trend(
                trend_for(result, history_dir=history_dir), result
            )
        except Exception as exc:  # noqa: BLE001 - history must not fail scans
            if not args.quiet:
                print(f"Warning: could not read scan history: {exc}",
                      file=sys.stderr)
    if record_scan is not None:
        try:
            record_scan(result, history_dir=history_dir)
        except Exception as exc:  # noqa: BLE001
            if not args.quiet:
                print(f"Warning: could not record scan history: {exc}",
                      file=sys.stderr)
    return trend_line


# ---------------------------------------------------------------------------
# Subcommand implementations
# ---------------------------------------------------------------------------


def _cmd_check(
    args: argparse.Namespace, injected_client: Any, *, repo_only: bool = False
) -> int:
    owner, repo_name = parse_target(args.target)
    if repo_only and not repo_name:
        raise UsageError(
            "The repo command needs OWNER/REPO, e.g. "
            "github-doctor repo Abhishek102501/github-doctor. "
            f"To audit the user, use: github-doctor check {owner}"
        )
    target = f"{owner}/{repo_name}" if repo_name else owner
    fmt = resolve_format(args)
    _validate_scan_args(args, fmt)
    result = _run_scan(args, target, injected_client, fmt)
    trend_line = None
    if not repo_name:  # history: user checks only, never repo mode
        trend_line = _record_history(args, result)
    _handle_output(
        args,
        fmt,
        label=target.replace("/", "-"),
        result=result,
        renderers=_standard_renderers(args, result, fmt=fmt),
        quiet_line=_score_line(target, result),
        extra_terminal_line=trend_line if fmt in {"terminal", "all"} else None,
    )
    return _min_score_exit(args, [(target, result)])


def _cmd_recruiter(args: argparse.Namespace, injected_client: Any) -> int:
    username = validate_username(args.username.strip().lstrip("@"))
    fmt = resolve_format(args)
    _validate_scan_args(args, fmt)
    result = _run_scan(args, username, injected_client, fmt)
    _handle_output(
        args,
        fmt,
        label=username,
        result=result,
        renderers=_standard_renderers(args, result, terminal="recruiter", fmt=fmt),
        quiet_line=_score_line(username, result),
    )
    return _min_score_exit(args, [(username, result)])


def _cmd_quick_wins(args: argparse.Namespace, injected_client: Any) -> int:
    username = validate_username(args.username.strip().lstrip("@"))
    fmt = resolve_format(args)
    _validate_scan_args(args, fmt)
    result = _run_scan(args, username, injected_client, fmt)
    color = _color_enabled(args) and not args.output

    def render_term(report_paths: Optional[Sequence[str]] = None) -> str:
        fn = _require("the quick-wins report", render_quick_wins_terminal)
        text = _as_text(fn(result, color=color, plain=bool(args.plain)))
        if report_paths:
            text = text.rstrip("\n") + "\nReport: " + ", ".join(report_paths) + "\n"
        return text

    def render_json_payload() -> str:
        return json.dumps(
            {
                "username": username,
                "score": result.get("score"),
                "quick_wins": result.get("quick_wins", []),
            },
            indent=2,
            default=str,
        )

    _handle_output(
        args,
        fmt,
        label=username,
        result=result,
        renderers={"terminal": render_term, "json": render_json_payload},
        quiet_line=_score_line(username, result),
    )
    return _min_score_exit(args, [(username, result)])


def _cmd_compare(args: argparse.Namespace, injected_client: Any) -> int:
    user1 = validate_username(args.user1.strip().lstrip("@"))
    user2 = validate_username(args.user2.strip().lstrip("@"))
    fmt = resolve_format(args)
    _validate_scan_args(args, fmt)
    result_a = _run_scan(args, user1, injected_client, fmt)
    result_b = _run_scan(args, user2, injected_client, fmt)

    if fmt == "json":
        text = json.dumps(
            {"users": [result_a, result_b]}, indent=2, default=str
        )
        if args.output:
            paths = _allocate_paths(
                args.output, f"{user1}-vs-{user2}", ("json",)
            )
            _write_file(paths["json"], text)
            print(paths["json"] if args.quiet else f"Wrote {paths['json']}")
        else:
            _emit(text)
    else:
        if args.quiet and not args.output:
            print(_score_line(user1, result_a))
            print(_score_line(user2, result_b))
        else:
            fn = _require("the compare report", render_compare_terminal)
            text = _as_text(
                fn(
                    result_a,
                    result_b,
                    color=_color_enabled(args) and not args.output,
                    plain=bool(args.plain),
                )
            )
            if args.output:
                paths = _allocate_paths(
                    args.output, f"{user1}-vs-{user2}", ("terminal",)
                )
                _write_file(paths["terminal"], text)
                print(
                    paths["terminal"]
                    if args.quiet
                    else f"Wrote {paths['terminal']}"
                )
            else:
                _emit(text)
    return _min_score_exit(args, [(user1, result_a), (user2, result_b)])


def _history_dir_display(args: argparse.Namespace) -> str:
    if args.history_dir:
        return str(Path(args.history_dir).expanduser())
    if default_history_dir is not None:
        try:
            return str(default_history_dir())
        except Exception:  # noqa: BLE001
            pass
    return "the default history directory"


def _cmd_history(args: argparse.Namespace) -> int:
    username = None
    if args.username:
        username = validate_username(args.username.strip().lstrip("@"))
    history_dir = (
        str(Path(args.history_dir).expanduser()) if args.history_dir else None
    )
    display_dir = _history_dir_display(args)

    if args.clear:
        if username:
            raise UsageError(
                "--clear removes all recorded history and cannot be "
                "combined with --username."
            )
        if not args.yes:
            count: Optional[int] = None
            if list_history is not None:
                try:
                    count = len(list_history(history_dir=history_dir))
                except Exception:  # noqa: BLE001 - refusal message still useful
                    count = None
            what = (
                f"{count} recorded scan(s)" if count is not None
                else "all recorded scans"
            )
            print(
                f"Refusing to clear history without confirmation: this "
                f"would delete {what} from {display_dir}.\n"
                "Re-run with --yes to confirm:\n"
                "  github-doctor history --clear --yes"
                + (f" --history-dir {args.history_dir}" if args.history_dir else ""),
                file=sys.stderr,
            )
            return EXIT_HISTORY_CLEAR_REFUSED
        clear_fn = _require("scan history", clear_history)
        try:
            removed = clear_fn(history_dir=history_dir)
        except OSError as exc:
            raise OutputError(
                f"Cannot clear history in {display_dir}: {exc}"
            ) from exc
        print(f"Cleared {removed} history entr{'y' if removed == 1 else 'ies'} "
              f"from {display_dir}.")
        return EXIT_OK

    list_fn = _require("scan history", list_history)
    try:
        entries = list_fn(history_dir=history_dir, username=username)
    except OSError as exc:
        raise OutputError(
            f"Cannot read history in {display_dir}: {exc}"
        ) from exc
    if args.quiet:
        print(len(entries))
        return EXIT_OK
    fn = _require("the history report", render_history_terminal)
    _emit(
        _as_text(
            fn(entries, color=_color_enabled(args), plain=bool(args.plain))
        )
    )
    return EXIT_OK


# ---------------------------------------------------------------------------
# Error reporting
# ---------------------------------------------------------------------------


def _format_reset_time(reset_at: Any) -> Optional[str]:
    if reset_at is None:
        return None
    if isinstance(reset_at, datetime):
        moment = reset_at
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone().strftime("%Y-%m-%d %H:%M %Z")
    if isinstance(reset_at, (int, float)):
        return datetime.fromtimestamp(reset_at).astimezone().strftime(
            "%Y-%m-%d %H:%M %Z"
        )
    text = str(reset_at).strip()
    return text or None


def _report_error(exc: BaseException, *, verbose: bool) -> int:
    """Print an actionable error to stderr and return its exit code."""
    if verbose:
        traceback.print_exception(exc, file=sys.stderr)

    # Name-based fallback keeps classification correct even if a sibling
    # module raised its own copy of an exception class.
    name = type(exc).__name__
    message = str(exc) or name

    if isinstance(exc, UsageError) or isinstance(exc, InvalidTargetError) \
            or name == "InvalidTargetError":
        print(f"Error: {message}", file=sys.stderr)
        print("Run 'github-doctor --help' for usage.", file=sys.stderr)
        return EXIT_USAGE
    if isinstance(exc, ValueError):
        # Target/username validation.
        print(f"Error: {message}", file=sys.stderr)
        return EXIT_USAGE
    if isinstance(exc, NotFoundError) or name == "NotFoundError":
        print(f"Error: {message}", file=sys.stderr)
        print(
            "Check the spelling of the username/repository, and note that "
            "private repositories are not visible without a token that "
            "can access them (set GITHUB_TOKEN or pass --token).",
            file=sys.stderr,
        )
        return EXIT_NOT_FOUND
    if isinstance(exc, RateLimitError) or name == "RateLimitError":
        print(f"Error: {message}", file=sys.stderr)
        reset = _format_reset_time(getattr(exc, "reset_at", None))
        if reset:
            print(f"Rate limit resets at {reset}.", file=sys.stderr)
        print(
            "Suggestions: wait for the reset, set GITHUB_TOKEN (or pass "
            "--token) for a much higher limit, use the cache (drop "
            "--no-cache), or scan fewer repos with --max-repos / "
            "--skip-readme.",
            file=sys.stderr,
        )
        return EXIT_RATE_LIMIT
    if isinstance(exc, AuthError) or name == "AuthError":
        print(f"Error: {message}", file=sys.stderr)
        print(
            "Check that GITHUB_TOKEN / --token is valid and not expired. "
            "The token value is never printed by github-doctor.",
            file=sys.stderr,
        )
        return EXIT_API_ERROR
    if isinstance(exc, NetworkError) or name == "NetworkError":
        print(f"Error: {message}", file=sys.stderr)
        print(
            "Check your internet connection and try again; a larger "
            "--timeout may help on slow networks.",
            file=sys.stderr,
        )
        return EXIT_API_ERROR
    if isinstance(exc, OutputError):
        print(f"Error: {message}", file=sys.stderr)
        print(
            "Check that the output directory exists or can be created "
            "and is writable, then try again.",
            file=sys.stderr,
        )
        return EXIT_OUTPUT_ERROR
    if isinstance(exc, OSError):
        print(f"Error: {message}", file=sys.stderr)
        return EXIT_OUTPUT_ERROR
    if isinstance(exc, GitHubDoctorError) or name == "GitHubDoctorError":
        print(f"Error: {message}", file=sys.stderr)
        return EXIT_API_ERROR
    print(f"Error: {message}", file=sys.stderr)
    if not verbose:
        print(
            "Re-run with --verbose for a full traceback.", file=sys.stderr
        )
    return EXIT_API_ERROR


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(
    argv: Optional[Sequence[str]] = None, client: Any = None
) -> int:
    """CLI entry point. ``client`` may be injected (used by tests)."""
    parser = build_parser()
    args = parser.parse_args(argv)
    verbose = bool(getattr(args, "verbose", False))
    try:
        if args.command == "version":
            print(f"github-doctor {__version__}")
            return EXIT_OK
        if args.command == "check":
            return _cmd_check(args, client)
        if args.command == "repo":
            return _cmd_check(args, client, repo_only=True)
        if args.command == "recruiter":
            return _cmd_recruiter(args, client)
        if args.command == "quick-wins":
            return _cmd_quick_wins(args, client)
        if args.command == "compare":
            return _cmd_compare(args, client)
        if args.command == "history":
            return _cmd_history(args)
        parser.print_help()  # pragma: no cover - argparse enforces command
        return EXIT_USAGE  # pragma: no cover
    except BrokenPipeError:
        # e.g. `github-doctor check user | head` — exit quietly.
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except OSError:
            pass
        return EXIT_OK
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return EXIT_API_ERROR
    except Exception as exc:  # noqa: BLE001 - mapped to exit codes above
        return _report_error(exc, verbose=verbose)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

"""Command-line interface for github-doctor.

Exit codes:
    0  audit completed (and --min-score, if given, was met)
    1  audit completed but average score is below --min-score
    2  usage error, or user/repository not found
    3  GitHub API rate limit exceeded
    4  network or other GitHub API error
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Optional, Sequence

from . import __version__
from .audit import audit_repo, summarize
from .client import (
    GitHubClient,
    GitHubError,
    NetworkError,
    NotFoundError,
    RateLimitError,
)
from .report import render_json, render_markdown, render_text

EXIT_OK = 0
EXIT_MIN_SCORE = 1
EXIT_NOT_FOUND = 2
EXIT_RATE_LIMIT = 3
EXIT_API_ERROR = 4


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="github-doctor",
        description=(
            "Audit GitHub repositories for missing descriptions, topics, "
            "homepages, READMEs, licenses, staleness and more."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"github-doctor {__version__}"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    check = subparsers.add_parser(
        "check",
        help="Audit all public repos of a user, or one owner/repo.",
        description=(
            "Audit a GitHub user (all public repos) or a single "
            "repository given as owner/repo."
        ),
    )
    check.add_argument(
        "target",
        help="GitHub username (e.g. Abhishek102501) or owner/repo "
        "(e.g. Abhishek102501/github-doctor).",
    )
    output = check.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="Output JSON.")
    output.add_argument(
        "--markdown", action="store_true", help="Output a Markdown report."
    )
    check.add_argument(
        "--stale-days",
        type=int,
        default=180,
        metavar="N",
        help="Flag repos with no push in N days as stale (default: 180).",
    )
    check.add_argument(
        "--include-forks",
        action="store_true",
        help="Include forked repositories (excluded by default).",
    )
    check.add_argument(
        "--include-archived",
        action="store_true",
        help="Include archived repositories (excluded by default).",
    )
    check.add_argument(
        "--skip-readme",
        action="store_true",
        help="Skip the README check (saves one API call per repo).",
    )
    check.add_argument(
        "--check-links",
        action="store_true",
        help="Verify each repo's homepage URL actually responds.",
    )
    check.add_argument(
        "--min-score",
        type=float,
        default=None,
        metavar="N",
        help="Exit non-zero if the average score is below N.",
    )
    check.add_argument(
        "--token",
        default=None,
        help="GitHub token for higher rate limits "
        "(default: $GITHUB_TOKEN environment variable).",
    )
    return parser


def parse_target(target: str) -> tuple[str, Optional[str]]:
    """Split ``owner/repo`` into (owner, repo); a bare user gives repo=None."""
    target = target.strip().strip("/")
    if not target:
        raise ValueError("Target must not be empty.")
    parts = target.split("/")
    if len(parts) == 1 and parts[0]:
        return parts[0], None
    if len(parts) == 2 and all(parts):
        return parts[0], parts[1]
    raise ValueError(
        f"Invalid target '{target}'. Use a username or owner/repo."
    )


def run_check(args: argparse.Namespace, client: Any) -> int:
    owner, repo_name = parse_target(args.target)
    if repo_name:
        repos = [client.get_repo(owner, repo_name)]
    else:
        repos = client.list_user_repos(owner)

    skipped = 0
    selected = []
    for repo in repos:
        # A single explicitly requested repo is always audited.
        if not repo_name:
            if repo.get("fork") and not args.include_forks:
                skipped += 1
                continue
            if repo.get("archived") and not args.include_archived:
                skipped += 1
                continue
        selected.append(repo)

    audits = []
    for repo in selected:
        full_name = repo.get("full_name") or f"{owner}/{repo.get('name', '?')}"
        repo_owner, _, repo_short = full_name.partition("/")
        readme_present: Optional[bool] = None
        if not args.skip_readme:
            readme_present = client.has_readme(repo_owner, repo_short)
        homepage_ok: Optional[bool] = None
        homepage_detail = ""
        homepage = (repo.get("homepage") or "").strip()
        if args.check_links and homepage:
            homepage_ok, homepage_detail = client.check_url(homepage)
        audits.append(
            audit_repo(
                repo,
                stale_days=args.stale_days,
                readme_present=readme_present,
                homepage_ok=homepage_ok,
                homepage_detail=homepage_detail,
            )
        )

    summary = summarize(audits)
    if args.json:
        print(render_json(args.target, audits, summary, skipped))
    elif args.markdown:
        print(render_markdown(args.target, audits, summary, skipped))
    else:
        print(render_text(args.target, audits, summary, skipped))

    if args.min_score is not None and summary.average_score < args.min_score:
        print(
            f"Average score {summary.average_score:.1f} is below "
            f"--min-score {args.min_score:g}.",
            file=sys.stderr,
        )
        return EXIT_MIN_SCORE
    return EXIT_OK


def main(
    argv: Optional[Sequence[str]] = None, client: Any = None
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "check":
        if args.stale_days < 0:
            parser.error("--stale-days must be >= 0")
        if client is None:
            token = args.token or os.environ.get("GITHUB_TOKEN")
            client = GitHubClient(token=token)
        try:
            return run_check(args, client)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return EXIT_NOT_FOUND
        except NotFoundError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return EXIT_NOT_FOUND
        except RateLimitError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return EXIT_RATE_LIMIT
        except (NetworkError, GitHubError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return EXIT_API_ERROR
    parser.print_help()  # pragma: no cover - argparse enforces subcommand
    return EXIT_NOT_FOUND  # pragma: no cover


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

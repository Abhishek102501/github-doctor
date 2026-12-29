"""Audit orchestration: fetch within budget, analyse, score, advise.

API-call budget strategy (anonymous limit is 60 requests/hour):
- Profile: 1 call (``/users/{u}``) + 1 social-accounts + 1 profile
  README = 3 calls, plus 1 paginated repository list.
- Per repository at most 3 calls: README, root contents listing, and
  the community profile *only* when it can resolve ambiguity (a
  ``.github``/``docs`` directory exists, or the root listing failed).
  When the root listing shows neither directory, community files can
  only live at the root, which is already known.
- Endpoint failures degrade to ``not_assessed`` checks plus scan
  warnings and ``partial=True``; one repository never crashes the
  audit. An exhausted rate limit stops further optional calls.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .analyzers import (
    analyze_repository,
    build_portfolio,
    build_profile,
    decode_readme,
    needs_community_profile,
)
from .exceptions import (
    AuthError,
    GitHubDoctorError,
    InvalidTargetError,
    NetworkError,
    NotFoundError,
    RateLimitError,
)
from .models import (
    SCHEMA_VERSION,
    SCORING_VERSION,
    TOOL_VERSION,
    clean_str,
    is_plausible_url,
    is_valid_repo_name,
    is_valid_username,
    iso_utc,
    parse_github_datetime,
)
from .recommendations import (
    build_recruiter,
    build_recommendations,
    build_roadmap,
    quick_wins_from,
)
from .scoring import compute_score, grade_for

__all__ = [
    "run_audit",
    "parse_target",
    "grade_for",
    # v1 compatibility shims
    "Finding",
    "RepoAudit",
    "Summary",
    "audit_repo",
    "summarize",
    "DEDUCTIONS",
    "SHORT_DESCRIPTION_LENGTH",
]


def parse_target(target: str) -> tuple[str, str, Optional[str]]:
    """Parse ``user`` or ``owner/repo`` -> (type, username, repo|None).

    Raises InvalidTargetError before any API call on bad format.
    A leading ``@`` and a ``github.com/`` URL prefix are tolerated.
    """
    if not isinstance(target, str) or not target.strip():
        raise InvalidTargetError(
            "Target must be a GitHub username or 'owner/repo'."
        )
    text = target.strip()
    for prefix in ("https://github.com/", "http://github.com/", "github.com/"):
        if text.lower().startswith(prefix):
            text = text[len(prefix):]
            break
    text = text.strip("/").lstrip("@")
    if text.endswith(".git") and "/" in text:
        text = text[: -len(".git")]
    parts = text.split("/")
    if len(parts) == 1:
        username = parts[0]
        if not is_valid_username(username):
            raise InvalidTargetError(
                f"'{target}' is not a valid GitHub username."
            )
        return "user", username, None
    if len(parts) == 2:
        owner, repo = parts
        if not is_valid_username(owner) or not is_valid_repo_name(repo):
            raise InvalidTargetError(
                f"'{target}' is not a valid 'owner/repo' target."
            )
        return "repo", owner, repo
    raise InvalidTargetError(
        f"'{target}' is not a valid GitHub username or 'owner/repo'."
    )


class _ScanState:
    """Mutable bookkeeping for one audit run."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.coverage_notes: list[str] = []
        self.partial = False
        self.rate_limited = False
        self.network_failures = 0

    @property
    def skip_optional_calls(self) -> bool:
        return self.rate_limited or self.network_failures >= 2

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def note(self, message: str) -> None:
        if message not in self.coverage_notes:
            self.coverage_notes.append(message)


def _progress(client: Any, message: str) -> None:
    callback = getattr(client, "progress", None)
    if callable(callback):
        try:
            callback(message)
        except Exception:
            pass


def _safe_get(
    client: Any, path: str, state: _ScanState, what: str
) -> tuple[Optional[int], Any]:
    """GET an optional endpoint; failures become (None, None) + warning.

    AuthError propagates (bad credentials should stop the scan).
    """
    try:
        status, data = client.get_json(path)
        return status, data
    except NotFoundError:
        return 404, None
    except RateLimitError as exc:
        state.rate_limited = True
        state.partial = True
        state.warn(
            f"GitHub API rate limit exhausted while fetching {what}; "
            f"remaining checks were skipped. {exc}"
        )
        return None, None
    except NetworkError as exc:
        state.network_failures += 1
        state.partial = True
        state.warn(f"Network error fetching {what}: {exc}")
        return None, None
    except GitHubDoctorError as exc:
        state.partial = True
        state.warn(f"Could not fetch {what}: {exc}")
        return None, None


def _fetch_profile_data(
    client: Any, username: str
) -> dict[str, Any]:
    """Fetch /users/{u}; raises NotFoundError/Auth/RateLimit/Network."""
    try:
        status, data = client.get_json(f"/users/{username}")
    except NotFoundError as exc:
        raise NotFoundError(f"GitHub user '{username}' not found.") from exc
    if status == 404:
        raise NotFoundError(f"GitHub user '{username}' not found.")
    if status != 200 or not isinstance(data, dict):
        raise GitHubDoctorError(
            f"GitHub API error {status} fetching user '{username}'."
        )
    return data


def _fetch_social_links(
    client: Any, username: str, state: _ScanState
) -> tuple[list[str], bool]:
    if state.skip_optional_calls:
        return [], False
    status, data = _safe_get(
        client, f"/users/{username}/social_accounts", state,
        "social accounts",
    )
    if status == 200 and isinstance(data, list):
        links = [
            entry["url"]
            for entry in data
            if isinstance(entry, dict) and isinstance(entry.get("url"), str)
        ]
        return links, True
    if status is not None:
        state.warn(
            f"Social accounts could not be assessed (HTTP {status})."
        )
        state.partial = True
    return [], False


def _fetch_readme(
    client: Any,
    owner: str,
    repo: str,
    state: _ScanState,
    skip_readme: bool,
) -> tuple[str, Optional[str], int]:
    """-> (state, text, size); state is exists|absent|not_assessed."""
    if skip_readme or state.skip_optional_calls:
        return "not_assessed", None, 0
    status, data = _safe_get(
        client, f"/repos/{owner}/{repo}/readme", state,
        f"README for {owner}/{repo}",
    )
    if status == 200 and isinstance(data, dict):
        size = data.get("size") if isinstance(data.get("size"), int) else 0
        return "exists", decode_readme(data), size
    if status == 404:
        return "absent", None, 0
    if status is not None:
        state.warn(
            f"README for {owner}/{repo} could not be assessed "
            f"(HTTP {status})."
        )
        state.partial = True
    return "not_assessed", None, 0


def _check_link(
    client: Any, url: Optional[str], check_links: bool, state: _ScanState
) -> tuple[Optional[bool], bool]:
    """-> (ok, checked)."""
    if not check_links or not url or not is_plausible_url(url):
        return None, False
    head_ok = getattr(client, "head_ok", None)
    if not callable(head_ok):
        state.note("Link checking was requested but is unavailable.")
        return None, False
    try:
        return bool(head_ok(url)), True
    except Exception:
        return None, True


def run_audit(
    client: Any,
    target: str,
    *,
    stale_days: int = 180,
    include_forks: bool = False,
    include_archived: bool = False,
    skip_readme: bool = False,
    check_links: bool = False,
    max_repos: Optional[int] = None,
    top: int = 5,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Audit a GitHub user (``"user"``) or repository (``"owner/repo"``).

    Returns the v2 schema dict (JSON-serializable). ``top`` caps the
    quick-win / needs-improvement repository lists. Two audits may run
    sequentially with the same client; scan counters are per-audit
    deltas.
    """
    target_type, username, repo_name = parse_target(target)
    now = now or datetime.now(timezone.utc)
    started = time.monotonic()
    state = _ScanState()
    requests_before = getattr(client, "request_count", 0) or 0
    cache_before = getattr(client, "cache_hits", 0) or 0

    single_repo: Optional[dict[str, Any]] = None
    if target_type == "repo":
        _progress(client, f"Fetching repository {username}/{repo_name}…")
        try:
            status, data = client.get_json(f"/repos/{username}/{repo_name}")
        except NotFoundError as exc:
            raise NotFoundError(
                f"Repository '{username}/{repo_name}' not found "
                "(or it is private)."
            ) from exc
        if status == 404:
            raise NotFoundError(
                f"Repository '{username}/{repo_name}' not found "
                "(or it is private)."
            )
        if status != 200 or not isinstance(data, dict):
            raise GitHubDoctorError(
                f"GitHub API error {status} fetching "
                f"'{username}/{repo_name}'."
            )
        single_repo = data
        # Owner profile is best-effort in repo mode.
        _progress(client, f"Fetching profile for {username}…")
        try:
            profile_data = _fetch_profile_data(client, username)
            profile_assessed = True
        except NotFoundError:
            profile_data = {"login": username}
            profile_assessed = False
            state.partial = True
            state.warn(f"Profile for '{username}' could not be fetched.")
    else:
        _progress(client, f"Fetching profile for {username}…")
        profile_data = _fetch_profile_data(client, username)
        profile_assessed = True

    login = clean_str(profile_data.get("login")) or username
    social_links, social_assessed = ([], False)
    if profile_assessed:
        social_links, social_assessed = _fetch_social_links(
            client, login, state
        )
    readme_state, readme_text, _size = _fetch_readme(
        client, login, login, state, skip_readme
    )
    website_ok, website_checked = _check_link(
        client, clean_str(profile_data.get("blog")), check_links, state
    )
    profile = build_profile(
        profile_data,
        assessed=profile_assessed,
        social_links=social_links,
        social_assessed=social_assessed,
        readme_state=readme_state,
        readme_text=readme_text,
        website_link_ok=website_ok,
        link_checked=website_checked,
    )

    # --- repository list ---------------------------------------------
    if single_repo is not None:
        raw_repos = [single_repo]
    else:
        _progress(client, f"Listing repositories for {username}…")
        raw_repos = []
        try:
            paginate = getattr(client, "paginate", None)
            if callable(paginate):
                fetched = paginate(
                    f"/users/{username}/repos?per_page=100&type=owner"
                )
            else:
                status, fetched = client.get_json(
                    f"/users/{username}/repos?per_page=100&type=owner"
                )
                if status == 404:
                    raise NotFoundError(
                        f"GitHub user '{username}' not found."
                    )
                if status != 200:
                    raise GitHubDoctorError(
                        f"GitHub API error {status} listing repositories."
                    )
            raw_repos = [r for r in fetched if isinstance(r, dict)]
        except NotFoundError as exc:
            raise NotFoundError(
                f"GitHub user '{username}' not found."
            ) from exc
        except AuthError:
            raise
        except RateLimitError as exc:
            state.rate_limited = True
            state.partial = True
            state.errors.append(
                f"Repository list could not be fetched: {exc}"
            )
        except (NetworkError, GitHubDoctorError) as exc:
            state.partial = True
            state.errors.append(
                f"Repository list could not be fetched: {exc}"
            )

    # --- filtering / ordering -----------------------------------------
    if single_repo is None:
        excluded_forks = 0
        excluded_archived = 0
        kept: list[dict[str, Any]] = []
        for repo in raw_repos:
            if repo.get("fork") and not include_forks:
                excluded_forks += 1
                continue
            if repo.get("archived") and not include_archived:
                excluded_archived += 1
                continue
            kept.append(repo)
        if excluded_forks:
            state.note(
                f"Excluded {excluded_forks} fork(s) from analysis "
                "(use include_forks to include them)."
            )
        if excluded_archived:
            state.note(
                f"Excluded {excluded_archived} archived "
                "repositories from analysis "
                "(use include_archived to include them)."
            )
        # Most recently pushed first; name tie-break for determinism.
        kept.sort(key=lambda r: str(r.get("name") or "").lower())
        kept.sort(key=lambda r: str(r.get("pushed_at") or ""), reverse=True)
        if max_repos is not None and len(kept) > max_repos:
            state.note(
                f"Analysed the {max_repos} most recently pushed of "
                f"{len(kept)} repositories (max_repos limit)."
            )
            kept = kept[:max_repos]
        raw_repos = kept

    # --- per-repository analysis --------------------------------------
    repositories: list[dict[str, Any]] = []
    for index, repo in enumerate(raw_repos, start=1):
        full_name = str(repo.get("full_name") or repo.get("name") or "?")
        _progress(
            client,
            f"Analyzing {full_name} ({index}/{len(raw_repos)})…",
        )
        owner, _, name = full_name.partition("/")
        if not name:
            owner, name = username, full_name
        try:
            repositories.append(
                _analyze_one(
                    client, repo, owner, name, state,
                    skip_readme=skip_readme,
                    check_links=check_links,
                    stale_days=stale_days,
                    now=now,
                )
            )
        except AuthError:
            raise
        except Exception as exc:  # never crash the whole audit
            state.partial = True
            state.errors.append(
                f"Analysis failed for {full_name}: "
                f"{type(exc).__name__}: {exc}"
            )
            try:
                repositories.append(
                    analyze_repository(
                        repo, stale_days=stale_days, now=now
                    )
                )
            except Exception:
                continue

    # --- scoring / advice ---------------------------------------------
    score = compute_score(profile["checks"], repositories)
    portfolio = build_portfolio(repositories, top=top)
    recommendations = build_recommendations(profile, repositories, score)
    roadmap = build_roadmap(recommendations, portfolio, repositories)
    recruiter = build_recruiter(
        profile, repositories, portfolio, recommendations,
        stale_days=stale_days,
    )

    # --- coverage notes ------------------------------------------------
    if skip_readme:
        state.note(
            "README checks were skipped (skip_readme), so "
            "documentation and profile-README checks are not assessed."
        )
    if not check_links:
        state.note(
            "Homepage/website links were not checked "
            "(enable link checking to verify they respond)."
        )
    state.note(
        "Pinned repositories cannot be read via the GitHub REST API "
        "and were not assessed."
    )
    if any(
        check["id"] == "repo_ci" and check["status"] == "not_assessed"
        for repo in repositories
        for check in repo["checks"]
    ):
        state.note(
            "CI presence inside existing .github directories was not "
            "verified within the API-call budget."
        )
    if state.rate_limited:
        state.note(
            "The GitHub API rate limit was exhausted during the scan; "
            "set GITHUB_TOKEN for a higher limit and re-run for full "
            "coverage."
        )
    if not repositories and single_repo is None and not state.errors:
        state.note("No repositories matched the analysis filters.")

    rate_limit = getattr(client, "rate_limit", None) or {}
    scan = {
        "duration_seconds": round(time.monotonic() - started, 3),
        "api_requests": max(
            0, (getattr(client, "request_count", 0) or 0) - requests_before
        ),
        "cache_hits": max(
            0, (getattr(client, "cache_hits", 0) or 0) - cache_before
        ),
        "authenticated": bool(getattr(client, "authenticated", False)),
        "partial": state.partial,
        "rate_limit": {
            "limit": rate_limit.get("limit"),
            "remaining": rate_limit.get("remaining"),
            "reset_at": rate_limit.get("reset_at"),
        },
        "coverage_notes": state.coverage_notes,
        "errors": state.errors,
        "warnings": state.warnings,
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "scoring_version": SCORING_VERSION,
        "tool_version": TOOL_VERSION,
        "generated_at": iso_utc(now),
        "target": {
            "type": target_type,
            "username": username,
            "repo": repo_name,
        },
        "profile": profile,
        "score": score,
        "repositories": repositories,
        "portfolio": portfolio,
        "recommendations": recommendations,
        "quick_wins": quick_wins_from(recommendations),
        "roadmap": roadmap,
        "recruiter": recruiter,
        "scan": scan,
    }


def _analyze_one(
    client: Any,
    repo: dict[str, Any],
    owner: str,
    name: str,
    state: _ScanState,
    *,
    skip_readme: bool,
    check_links: bool,
    stale_days: int,
    now: datetime,
) -> dict[str, Any]:
    readme_state, readme_text, readme_size = _fetch_readme(
        client, owner, name, state, skip_readme
    )

    root_entries: Optional[list[dict[str, Any]]] = None
    if not state.skip_optional_calls:
        status, data = _safe_get(
            client, f"/repos/{owner}/{name}/contents", state,
            f"contents of {owner}/{name}",
        )
        if status == 200 and isinstance(data, list):
            root_entries = [e for e in data if isinstance(e, dict)]
        elif status == 404:
            root_entries = []  # empty repository: known to have no files
        elif status is not None:
            state.warn(
                f"Contents of {owner}/{name} could not be listed "
                f"(HTTP {status}); configuration checks are not assessed."
            )
            state.partial = True

    community_profile: Optional[dict[str, Any]] = None
    if not state.skip_optional_calls and needs_community_profile(root_entries):
        status, data = _safe_get(
            client, f"/repos/{owner}/{name}/community/profile", state,
            f"community profile of {owner}/{name}",
        )
        if status == 200 and isinstance(data, dict):
            community_profile = data
        elif status not in (None, 404):
            state.warn(
                f"Community profile of {owner}/{name} could not be "
                f"fetched (HTTP {status})."
            )
            state.partial = True

    homepage_ok, homepage_checked = _check_link(
        client, clean_str(repo.get("homepage")), check_links, state
    )
    return analyze_repository(
        repo,
        readme_state=readme_state,
        readme_text=readme_text,
        readme_size=readme_size,
        root_entries=root_entries,
        community_profile=community_profile,
        homepage_link_ok=homepage_ok,
        link_checked=homepage_checked,
        stale_days=stale_days,
        now=now,
    )


# ----------------------------------------------------------------------
# v1 compatibility shims (deduction-based per-repo audit)
# ----------------------------------------------------------------------

SHORT_DESCRIPTION_LENGTH = 20

DEDUCTIONS = {
    "empty": 40,
    "missing-readme": 20,
    "missing-description": 15,
    "broken-homepage": 15,
    "missing-homepage": 10,
    "missing-topics": 10,
    "stale": 10,
    "missing-license": 8,
    "short-description": 7,
    "archived": 0,
    "fork": 0,
}


@dataclass
class Finding:
    code: str
    severity: str  # critical | error | warning | info (v1 vocabulary)
    message: str
    fix: str
    deduction: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "fix": self.fix,
            "deduction": self.deduction,
        }


@dataclass
class RepoAudit:
    name: str
    full_name: str
    url: str
    description: Optional[str]
    homepage: Optional[str]
    language: Optional[str]
    stars: int
    forks: int
    archived: bool
    fork: bool
    pushed_at: Optional[str]
    findings: list[Finding] = field(default_factory=list)

    @property
    def score(self) -> int:
        return max(0, 100 - sum(f.deduction for f in self.findings))

    @property
    def grade(self) -> str:
        return grade_for(self.score)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "full_name": self.full_name,
            "url": self.url,
            "description": self.description,
            "homepage": self.homepage,
            "language": self.language,
            "stars": self.stars,
            "forks": self.forks,
            "archived": self.archived,
            "fork": self.fork,
            "pushed_at": self.pushed_at,
            "score": self.score,
            "grade": self.grade,
            "findings": [f.to_dict() for f in self.findings],
        }


def _finding(code: str, severity: str, message: str, fix: str) -> Finding:
    return Finding(
        code=code, severity=severity, message=message, fix=fix,
        deduction=DEDUCTIONS[code],
    )


def audit_repo(
    repo: dict[str, Any],
    stale_days: int = 180,
    readme_present: Optional[bool] = None,
    homepage_ok: Optional[bool] = None,
    homepage_detail: str = "",
    now: Optional[datetime] = None,
) -> RepoAudit:
    """v1 per-repository audit (kept for compatibility)."""
    now = now or datetime.now(timezone.utc)
    findings: list[Finding] = []
    name = repo.get("name", "?")

    if repo.get("archived"):
        findings.append(_finding(
            "archived", "info", "Repository is archived (read-only).",
            "Unarchive it if the project is active again, or leave it "
            "archived so visitors know it is finished.",
        ))
    if repo.get("fork"):
        findings.append(_finding(
            "fork", "info", "Repository is a fork.",
            "Keep the fork in sync with upstream, or note in the README "
            "what you changed.",
        ))
    if (repo.get("size") or 0) == 0 and readme_present is not True:
        findings.append(_finding(
            "empty", "critical",
            "Repository is empty (no code pushed).",
            "Push the project code, or delete the placeholder repository.",
        ))
    description = (repo.get("description") or "").strip()
    if not description:
        findings.append(_finding(
            "missing-description", "error", "No description set.",
            "Add a one-line description in the repo's About section: "
            "what it does and the main tech used.",
        ))
    elif len(description) < SHORT_DESCRIPTION_LENGTH:
        findings.append(_finding(
            "short-description", "warning",
            f"Description is very short ({len(description)} characters).",
            "Expand the description to say what the project does and "
            "who it is for.",
        ))
    homepage = (repo.get("homepage") or "").strip()
    if not homepage:
        findings.append(_finding(
            "missing-homepage", "warning",
            "No homepage / live-demo link set.",
            "Add the live demo URL in the About section (or the repo "
            "URL if there is no deployment).",
        ))
    elif homepage_ok is False:
        findings.append(_finding(
            "broken-homepage", "error",
            f"Homepage link does not respond "
            f"({homepage_detail or 'error'}): {homepage}",
            "Fix the deployment or update the homepage URL in the "
            "About section.",
        ))
    if not repo.get("topics"):
        findings.append(_finding(
            "missing-topics", "warning", "No topics set.",
            "Add 5-10 topics (language, framework, domain) in the "
            "About section so the repo is discoverable.",
        ))
    if readme_present is False:
        findings.append(_finding(
            "missing-readme", "error", "No README found.",
            "Add a README.md with what the project is, screenshots or "
            "a demo link, tech stack, and how to run it.",
        ))
    if not repo.get("license"):
        findings.append(_finding(
            "missing-license", "warning", "No license detected.",
            "Add a LICENSE file (MIT is a good default) so others know "
            "how they may use the code.",
        ))
    pushed_at = parse_github_datetime(repo.get("pushed_at"))
    if pushed_at is not None and not repo.get("archived"):
        age = now - pushed_at
        if age > timedelta(days=stale_days):
            findings.append(_finding(
                "stale", "warning",
                f"No push in {age.days} days "
                f"(stale threshold: {stale_days}).",
                "Push an update, or archive the repo if the project is "
                "finished.",
            ))

    return RepoAudit(
        name=name,
        full_name=repo.get("full_name") or name,
        url=repo.get("html_url") or "",
        description=repo.get("description"),
        homepage=repo.get("homepage"),
        language=repo.get("language"),
        stars=repo.get("stargazers_count") or 0,
        forks=repo.get("forks_count") or 0,
        archived=bool(repo.get("archived")),
        fork=bool(repo.get("fork")),
        pushed_at=repo.get("pushed_at"),
        findings=findings,
    )


@dataclass
class Summary:
    total: int
    average_score: float
    grade: str
    healthy: int  # score >= 90
    issue_counts: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_repos": self.total,
            "average_score": round(self.average_score, 1),
            "grade": self.grade,
            "healthy_repos": self.healthy,
            "issue_counts": dict(
                sorted(self.issue_counts.items(), key=lambda kv: -kv[1])
            ),
        }


def summarize(audits: list[RepoAudit]) -> Summary:
    if not audits:
        return Summary(
            total=0, average_score=0.0, grade=grade_for(0),
            healthy=0, issue_counts={},
        )
    average = sum(a.score for a in audits) / len(audits)
    counts: dict[str, int] = {}
    for audit in audits:
        for finding in audit.findings:
            if finding.severity != "info":
                counts[finding.code] = counts.get(finding.code, 0) + 1
    return Summary(
        total=len(audits),
        average_score=average,
        grade=grade_for(average),
        healthy=sum(1 for a in audits if a.score >= 90),
        issue_counts=counts,
    )

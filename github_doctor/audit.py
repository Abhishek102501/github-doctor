"""Repository health checks and scoring.

Every check produces a :class:`Finding` with a severity, a plain-language
message, a concrete fix suggestion and a point deduction. A repository
starts at 100 and loses points per finding, floored at 0.

Deductions (documented in the README):
    empty repo ......... 40   missing README ..... 20
    missing description  15   broken homepage .... 15
    missing homepage ... 10   missing topics ..... 10
    stale .............. 10   missing license ....  8
    short description ..  7   archived / fork ....  0 (info only)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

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
    severity: str  # critical | error | warning | info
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


def grade_for(score: float) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"


def _finding(code: str, severity: str, message: str, fix: str) -> Finding:
    return Finding(
        code=code,
        severity=severity,
        message=message,
        fix=fix,
        deduction=DEDUCTIONS[code],
    )


def _parse_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None


def audit_repo(
    repo: dict[str, Any],
    stale_days: int = 180,
    readme_present: Optional[bool] = None,
    homepage_ok: Optional[bool] = None,
    homepage_detail: str = "",
    now: Optional[datetime] = None,
) -> RepoAudit:
    """Audit one repository dict as returned by the GitHub API.

    ``readme_present`` / ``homepage_ok`` are ``None`` when that check was
    not performed (``--skip-readme`` / no ``--check-links``); the check is
    then skipped entirely rather than assumed to pass or fail.
    """
    now = now or datetime.now(timezone.utc)
    findings: list[Finding] = []
    name = repo.get("name", "?")

    if repo.get("archived"):
        findings.append(
            _finding(
                "archived",
                "info",
                "Repository is archived (read-only).",
                "Unarchive it if the project is active again, or leave it "
                "archived so visitors know it is finished.",
            )
        )
    if repo.get("fork"):
        findings.append(
            _finding(
                "fork",
                "info",
                "Repository is a fork.",
                "Keep the fork in sync with upstream, or note in the README "
                "what you changed.",
            )
        )

    # GitHub reports size in whole KB, so a tiny repo can report 0; a
    # present README proves it is not empty.
    if (repo.get("size") or 0) == 0 and readme_present is not True:
        findings.append(
            _finding(
                "empty",
                "critical",
                "Repository is empty (no code pushed).",
                "Push the project code, or delete the placeholder repository.",
            )
        )

    description = (repo.get("description") or "").strip()
    if not description:
        findings.append(
            _finding(
                "missing-description",
                "error",
                "No description set.",
                "Add a one-line description in the repo's About section: "
                "what it does and the main tech used.",
            )
        )
    elif len(description) < SHORT_DESCRIPTION_LENGTH:
        findings.append(
            _finding(
                "short-description",
                "warning",
                f"Description is very short ({len(description)} characters).",
                "Expand the description to say what the project does and "
                "who it is for.",
            )
        )

    homepage = (repo.get("homepage") or "").strip()
    if not homepage:
        findings.append(
            _finding(
                "missing-homepage",
                "warning",
                "No homepage / live-demo link set.",
                "Add the live demo URL in the About section (or the repo "
                "URL if there is no deployment).",
            )
        )
    elif homepage_ok is False:
        findings.append(
            _finding(
                "broken-homepage",
                "error",
                f"Homepage link does not respond ({homepage_detail or 'error'}): {homepage}",
                "Fix the deployment or update the homepage URL in the "
                "About section.",
            )
        )

    if not repo.get("topics"):
        findings.append(
            _finding(
                "missing-topics",
                "warning",
                "No topics set.",
                "Add 5-10 topics (language, framework, domain) in the "
                "About section so the repo is discoverable.",
            )
        )

    if readme_present is False:
        findings.append(
            _finding(
                "missing-readme",
                "error",
                "No README found.",
                "Add a README.md with what the project is, screenshots or "
                "a demo link, tech stack, and how to run it.",
            )
        )

    if not repo.get("license"):
        findings.append(
            _finding(
                "missing-license",
                "warning",
                "No license detected.",
                "Add a LICENSE file (MIT is a good default) so others know "
                "how they may use the code.",
            )
        )

    pushed_at = _parse_datetime(repo.get("pushed_at"))
    if pushed_at is not None and not repo.get("archived"):
        age = now - pushed_at
        if age > timedelta(days=stale_days):
            findings.append(
                _finding(
                    "stale",
                    "warning",
                    f"No push in {age.days} days (stale threshold: {stale_days}).",
                    "Push an update, or archive the repo if the project is "
                    "finished.",
                )
            )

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
        return Summary(total=0, average_score=0.0, grade="F", healthy=0, issue_counts={})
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

"""Structured recommendations, quick wins, roadmap and recruiter view.

Recommendations are deduplicated across repositories: one entry per
issue type, listing every affected repository. ``potential_impact``
estimates the headline-score gain (points) if the issue were fixed
everywhere it occurs, computed from the scoring rules.
"""

from __future__ import annotations

from typing import Any, Optional

from .models import CATEGORIES

_DOCS = "https://docs.github.com/en"
_PROFILE_DOCS = f"{_DOCS}/account-and-profile/setting-up-and-managing-your-github-profile/customizing-your-profile"

# check/group id -> (title, why, fix_steps, effort, docs_url, confidence)
_TEMPLATES: dict[str, tuple[str, str, list[str], str, Optional[str], str]] = {
    "profile_name": (
        "Set your display name",
        "A real name makes the profile recognisable to people who "
        "received your resume or application.",
        ["Open GitHub profile settings.", "Set your full name and save."],
        "15 minutes", f"{_PROFILE_DOCS}/about-your-profile", "high",
    ),
    "profile_bio": (
        "Write a clear one-line bio",
        "The bio is the first thing visitors read; it should say your "
        "role, main skills and what you build.",
        [
            "Open GitHub profile settings.",
            "Write a bio like 'MCA student | Java, Spring Boot, AI | "
            "building Studix & Inquora'.",
        ],
        "15 minutes", f"{_PROFILE_DOCS}/about-your-profile", "high",
    ),
    "profile_avatar": (
        "Add a profile avatar",
        "A recognisable avatar makes the profile look complete and "
        "consistent across platforms.",
        ["Upload a clear photo or avatar in profile settings."],
        "15 minutes", f"{_PROFILE_DOCS}/about-your-profile", "high",
    ),
    "profile_location": (
        "Add your location",
        "Location helps recruiters and collaborators gauge timezone "
        "and relocation fit.",
        ["Add your city and country in profile settings."],
        "15 minutes", f"{_PROFILE_DOCS}/about-your-profile", "high",
    ),
    "profile_website": (
        "Link your portfolio website",
        "A portfolio link gives visitors one place to see your work, "
        "resume and contact details.",
        [
            "Deploy or choose a portfolio page.",
            "Paste its full https:// URL into the profile Website field.",
        ],
        "15 minutes", f"{_PROFILE_DOCS}/about-your-profile", "high",
    ),
    "profile_website_link": (
        "Fix the broken website link",
        "A dead portfolio link is worse than none: visitors hit an "
        "error instead of your work.",
        [
            "Check the deployment is running.",
            "Update the Website field if the URL changed.",
        ],
        "30 minutes", None, "high",
    ),
    "profile_social": (
        "Add social links (LinkedIn/Twitter)",
        "Social links let recruiters cross-check your experience and "
        "contact you outside GitHub.",
        ["Add LinkedIn/Twitter URLs in profile settings or the profile README."],
        "15 minutes", f"{_PROFILE_DOCS}/about-your-profile", "high",
    ),
    "profile_readme_exists": (
        "Create a profile README",
        "The profile README is your GitHub landing page: intro, "
        "skills, featured projects and contact in one place.",
        [
            "Create a public repository named exactly your username.",
            "Add a README.md with intro, skills, featured projects "
            "and contact sections.",
        ],
        "1-2 hours", f"{_PROFILE_DOCS}/managing-your-profile-readme", "high",
    ),
    "profile_readme_content": (
        "Complete the profile README sections",
        "Intro, skills, projects and contact sections answer the "
        "questions a visitor has in the first minute.",
        [
            "Add an intro line (role + focus).",
            "List core skills/tech stack.",
            "Feature 3-4 projects with links and one-line outcomes.",
            "Add contact links; remove placeholder text.",
        ],
        "1-2 hours", f"{_PROFILE_DOCS}/managing-your-profile-readme", "medium",
    ),
    "profile_pinned_repos": (
        "Pin your strongest projects",
        "Pinned repositories control what visitors see first. "
        "(Pinned items cannot be read via the REST API, so this is a "
        "reminder, not a finding.)",
        [
            "Open your GitHub profile page.",
            "Pin 4-6 original projects with READMEs and demos.",
        ],
        "15 minutes", f"{_PROFILE_DOCS}/pinning-items-to-your-profile", "low",
    ),
    "repo_not_empty": (
        "Fill or remove empty repositories",
        "Empty repositories look like abandoned placeholders and "
        "dilute the portfolio.",
        [
            "Push the project code, or",
            "delete/rename placeholder repositories you will not use.",
        ],
        "1-2 hours", None, "high",
    ),
    "repo_description": (
        "Add meaningful repository descriptions",
        "Descriptions appear in search, profile lists and link "
        "previews; without one, visitors must open the repo to "
        "understand it.",
        [
            "Open each repository's About section (gear icon).",
            "Write one line: what it does + main tech used.",
        ],
        "15 minutes",
        f"{_DOCS}/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-repositories",
        "high",
    ),
    "repo_staleness": (
        "Refresh or clearly close stale repositories",
        "Repositories not updated in a long time raise questions "
        "about whether a project is finished, paused or abandoned; "
        "a short status note answers it.",
        [
            "Push a small update if the project is active, or",
            "add a status note to the README, or archive finished projects.",
        ],
        "1-2 hours", None, "medium",
    ),
    "repo_default_branch": (
        "Ensure repositories have a default branch",
        "A missing default branch usually means no code was pushed.",
        ["Push an initial commit."],
        "30 minutes", None, "high",
    ),
    "repo_readme_exists": (
        "Add READMEs to repositories without one",
        "The README is the project's front page: what it is, how it "
        "looks, and how to run it.",
        [
            "Create README.md in each affected repository.",
            "Include overview, features, tech stack, setup, usage "
            "and a demo link/screenshot.",
        ],
        "1-2 hours",
        f"{_DOCS}/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes",
        "high",
    ),
    "repo_readme_length": (
        "Expand thin READMEs",
        "Very short READMEs do not give visitors enough context to "
        "evaluate or run the project.",
        [
            "Add overview, features, tech stack, installation and "
            "usage sections.",
            "Remove placeholder/TODO text.",
        ],
        "1-2 hours",
        f"{_DOCS}/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes",
        "medium",
    ),
    "repo_readme_sections": (
        "Complete missing README sections",
        "Standard sections (overview, features, tech stack, setup, "
        "usage, demo) let readers evaluate a project quickly. "
        "Section detection is heuristic, so verify before editing.",
        [
            "Check which sections each README is missing.",
            "Add the missing headings with real content (screenshots "
            "or a demo link help most).",
        ],
        "1-2 hours",
        f"{_DOCS}/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes",
        "medium",
    ),
    "repo_homepage": (
        "Add live demo / homepage links",
        "A working demo is the fastest proof a project runs; the "
        "homepage field surfaces it in the About section.",
        [
            "Deploy the project (or record a demo).",
            "Paste the URL into the repository About > Website field.",
        ],
        "30 minutes",
        f"{_DOCS}/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-repositories",
        "medium",
    ),
    "repo_homepage_link": (
        "Fix broken homepage/demo links",
        "A demo link that errors undermines confidence in the project.",
        [
            "Check the deployment status and logs.",
            "Redeploy or update the homepage URL.",
        ],
        "30 minutes", None, "high",
    ),
    "repo_topics": (
        "Add repository topics",
        "Topics make repositories discoverable in GitHub search and "
        "signal the stack at a glance.",
        [
            "Open each repository's About section.",
            "Add 5-10 topics: language, framework, domain.",
        ],
        "15 minutes",
        f"{_DOCS}/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/classifying-your-repository-with-topics",
        "high",
    ),
    "repo_license": (
        "Add a license to unlicensed repositories",
        "Without a license, others legally cannot reuse the code, "
        "and the project looks unfinished.",
        [
            "Add a LICENSE file (MIT is a good default) via "
            "'Add file > Create new file > LICENSE'.",
        ],
        "15 minutes",
        f"{_DOCS}/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository",
        "high",
    ),
    "repo_gitignore": (
        "Add .gitignore files",
        "A .gitignore keeps build output, dependencies and secrets "
        "out of the repository.",
        ["Add a .gitignore from GitHub's template for your stack."],
        "15 minutes",
        f"{_DOCS}/get-started/getting-started-with-git/ignoring-files",
        "high",
    ),
    "repo_manifest": (
        "Declare dependencies with a build manifest",
        "Without a manifest (package.json, pom.xml, pyproject.toml, "
        "…), others cannot install dependencies or build the project.",
        [
            "Add the standard manifest for the stack.",
            "List direct dependencies with versions.",
        ],
        "30 minutes", None, "high",
    ),
    "repo_ci": (
        "Consider adding CI workflows",
        "A small GitHub Actions workflow that builds/tests on push "
        "signals the project is maintained. This is a bonus, not a "
        "requirement.",
        ["Add .github/workflows/ci.yml with build/test steps."],
        "1-2 hours", f"{_DOCS}/actions", "medium",
    ),
    "community_files": (
        "Add community files (contributing, security, templates)",
        "Community files (CONTRIBUTING, SECURITY, issue/PR "
        "templates, code of conduct) make a project look maintained "
        "and welcoming to contributors.",
        [
            "Add CONTRIBUTING.md with setup steps.",
            "Add SECURITY.md and issue/PR templates under .github/.",
        ],
        "1-2 hours",
        f"{_DOCS}/communities/setting-up-your-project-for-healthy-contributions",
        "medium",
    ),
}

_SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}
_PRIORITY_RANK = {
    "Critical": 4, "High": 3, "Medium": 2, "Low": 1, "Informational": 0,
}
_LOW_EFFORT = {"15 minutes", "30 minutes"}


def _group_id(check_id: str) -> str:
    if check_id.startswith("repo_readme_section_"):
        return "repo_readme_sections"
    if check_id.startswith("community_"):
        return "community_files"
    return check_id


def _priority(severity: str, impact: float) -> str:
    if severity == "critical" or impact >= 8:
        return "Critical"
    if severity == "high" or impact >= 4:
        return "High"
    if severity == "medium" or impact >= 1.5:
        return "Medium"
    if severity == "info" and impact <= 0:
        return "Informational"
    return "Low"


def _assessed_possible(checks: list[dict[str, Any]], category: str) -> float:
    return sum(
        c["points_possible"]
        for c in checks
        if c["category"] == category and c["status"] != "not_assessed"
    )


def build_recommendations(
    profile: dict[str, Any],
    repositories: list[dict[str, Any]],
    score: dict[str, Any],
) -> list[dict[str, Any]]:
    assessed_max_total = sum(
        c["max_points"] for c in score["categories"] if c["assessed"]
    ) or 100.0

    # group id -> aggregate
    groups: dict[str, dict[str, Any]] = {}

    def bucket(group: str, category: str) -> dict[str, Any]:
        return groups.setdefault(
            group,
            {
                "category": category,
                "severity": "info",
                "affected": [],
                "lost_fraction_sum": 0.0,  # repo groups: sum of per-repo fractions
                "profile_lost": 0.0,
                "evidence": [],
                "sub_counts": {},
            },
        )

    profile_checks = profile.get("checks", [])
    profile_possible = _assessed_possible(profile_checks, "profile_branding")
    for check in profile_checks:
        if check["status"] not in ("fail", "warn"):
            continue
        group = _group_id(check["id"])
        entry = bucket(group, check["category"])
        if _SEVERITY_RANK[check["severity"]] > _SEVERITY_RANK[entry["severity"]]:
            entry["severity"] = check["severity"]
        lost = check["points_possible"] - check["points_earned"]
        if profile_possible > 0:
            entry["profile_lost"] += lost / profile_possible
        entry["evidence"].append(check["evidence"])

    # Per-repo category denominators (matching scoring: mean of fractions)
    repo_category_possible: list[dict[str, float]] = []
    category_repo_count: dict[str, int] = {}
    for repo in repositories:
        possible = {
            category: _assessed_possible(repo["checks"], category)
            for category in CATEGORIES
            if category != "profile_branding"
        }
        repo_category_possible.append(possible)
        for category, value in possible.items():
            if value > 0:
                category_repo_count[category] = (
                    category_repo_count.get(category, 0) + 1
                )

    for index, repo in enumerate(repositories):
        lost_by_group: dict[str, float] = {}
        for check in repo["checks"]:
            if check["status"] not in ("fail", "warn"):
                continue
            group = _group_id(check["id"])
            entry = bucket(group, check["category"])
            if _SEVERITY_RANK[check["severity"]] > _SEVERITY_RANK[entry["severity"]]:
                entry["severity"] = check["severity"]
            if repo["name"] not in entry["affected"]:
                entry["affected"].append(repo["name"])
            entry["sub_counts"][check["id"]] = (
                entry["sub_counts"].get(check["id"], 0) + 1
            )
            lost = check["points_possible"] - check["points_earned"]
            possible = repo_category_possible[index].get(check["category"], 0.0)
            if possible > 0:
                lost_by_group[group] = lost_by_group.get(group, 0.0) + (
                    lost / possible
                )
        for group, fraction in lost_by_group.items():
            groups[group]["lost_fraction_sum"] += fraction

    recommendations: list[dict[str, Any]] = []
    for group, entry in groups.items():
        template = _TEMPLATES.get(group)
        if template is None:
            continue
        title, why, fix_steps, effort, docs_url, confidence = template
        category = entry["category"]
        max_points = CATEGORIES[category][1]
        if category == "profile_branding":
            points_delta = entry["profile_lost"] * max_points
        else:
            count = category_repo_count.get(category, 0)
            mean_fraction = (
                entry["lost_fraction_sum"] / count if count else 0.0
            )
            points_delta = mean_fraction * max_points
        impact = round(points_delta / assessed_max_total * 100, 1)
        affected = sorted(entry["affected"], key=str.lower)
        if affected:
            shown = ", ".join(affected[:5])
            extra = (
                f" and {len(affected) - 5} more" if len(affected) > 5 else ""
            )
            evidence = (
                f"{len(affected)} "
                f"{'repository' if len(affected) == 1 else 'repositories'} "
                f"affected: {shown}{extra}."
            )
            if group == "repo_readme_sections" and entry["sub_counts"]:
                missing = sorted(
                    entry["sub_counts"].items(), key=lambda kv: -kv[1]
                )
                evidence += " Most-missing sections: " + ", ".join(
                    f"{key.replace('repo_readme_section_', '')} ({count})"
                    for key, count in missing[:4]
                ) + " (heuristic)."
        else:
            evidence = " ".join(entry["evidence"][:2])
        recommendations.append(
            {
                "id": group,
                "title": title,
                "category": category,
                "severity": entry["severity"],
                "priority": _priority(entry["severity"], impact),
                "evidence": evidence,
                "affected_repositories": affected,
                "why": why,
                "fix_steps": list(fix_steps),
                "effort": effort,
                "potential_impact": impact,
                "confidence": confidence,
                "docs_url": docs_url,
            }
        )

    # Pinned repos: informational reminder (not assessable via REST).
    title, why, fix_steps, effort, docs_url, confidence = _TEMPLATES[
        "profile_pinned_repos"
    ]
    recommendations.append(
        {
            "id": "profile_pinned_repos",
            "title": title,
            "category": "profile_branding",
            "severity": "info",
            "priority": "Informational",
            "evidence": "Pinned repositories cannot be read through the "
            "GitHub REST API, so they were not assessed.",
            "affected_repositories": [],
            "why": why,
            "fix_steps": list(fix_steps),
            "effort": effort,
            "potential_impact": 0.0,
            "confidence": confidence,
            "docs_url": docs_url,
        }
    )

    recommendations.sort(
        key=lambda r: (
            -_PRIORITY_RANK[r["priority"]],
            -r["potential_impact"],
            r["id"],
        )
    )
    return recommendations


def quick_wins_from(recommendations: list[dict[str, Any]]) -> list[str]:
    """Low-effort recommendations with meaningful impact."""
    wins = [
        r
        for r in recommendations
        if r["effort"] in _LOW_EFFORT
        and (
            r["potential_impact"] >= 1.0
            or (
                r["potential_impact"] >= 0.5
                and len(r["affected_repositories"]) >= 3
            )
        )
    ]
    wins.sort(key=lambda r: (-r["potential_impact"], r["id"]))
    return [r["id"] for r in wins[:8]]


def _action_for(rec: dict[str, Any]) -> str:
    affected = rec["affected_repositories"]
    if affected:
        shown = ", ".join(affected[:4])
        extra = f" +{len(affected) - 4} more" if len(affected) > 4 else ""
        return f"{rec['title']} ({shown}{extra})"
    return rec["title"]


def build_roadmap(
    recommendations: list[dict[str, Any]],
    portfolio: dict[str, Any],
    repositories: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """A dynamic 7-day plan derived from the actual recommendations."""
    by_id = {r["id"]: r for r in recommendations}
    used: set[str] = set()

    def take(predicate: Any, limit: int = 4) -> list[str]:
        actions = []
        for rec in recommendations:
            if rec["id"] in used or rec["priority"] == "Informational":
                continue
            if predicate(rec):
                actions.append(_action_for(rec))
                used.add(rec["id"])
                if len(actions) >= limit:
                    break
        return actions

    days: list[tuple[str, list[str], str]] = []

    days.append((
        "Critical fixes",
        take(lambda r: r["priority"] in ("Critical", "High")),
        "No critical/high-priority issues found — use today to "
        "re-check deployments and demo links.",
    ))
    days.append((
        "Profile branding",
        take(lambda r: r["category"] == "profile_branding"),
        "Profile branding looks complete — review the profile README "
        "for outdated projects or links.",
    ))
    days.append((
        "README upgrades",
        take(lambda r: r["category"] == "documentation"),
        "Documentation looks complete — add screenshots or a short "
        "demo GIF to your strongest project.",
    ))
    days.append((
        "Descriptions, topics & demos",
        take(
            lambda r: r["id"]
            in ("repo_description", "repo_topics", "repo_homepage",
                "repo_homepage_link")
        ),
        "Descriptions, topics and demo links look complete — verify "
        "each demo still loads.",
    ))

    showcase_actions = take(
        lambda r: r["category"] == "project_showcase"
    )
    pins = portfolio.get("top_presentation") or []
    if pins:
        showcase_actions.append(
            "Pin your strongest projects on your profile: "
            + ", ".join(pins[:6])
            + "."
        )
    if portfolio.get("possible_duplicates"):
        pairs = portfolio["possible_duplicates"][:3]
        showcase_actions.append(
            "Review possible duplicate repositories (similar names/"
            "descriptions): "
            + "; ".join(f"{a} / {b}" for a, b in pairs)
            + "."
        )
    days.append((
        "Showcase & pinning",
        showcase_actions,
        "Showcase looks strong — consider a short demo video for "
        "your top project.",
    ))
    days.append((
        "Configuration & community files",
        take(lambda r: r["category"] == "configuration"),
        "Configuration looks complete — review dependency updates "
        "and CI status.",
    ))

    remaining = [
        r for r in recommendations
        if r["id"] not in used and r["priority"] != "Informational"
    ]
    review_actions = [
        "Re-run github-doctor and compare the score with this scan.",
        "Verify fixed demo/website links load correctly.",
    ]
    if remaining:
        review_actions.append(
            f"Work through the {len(remaining)} remaining "
            f"recommendation(s), starting with: {remaining[0]['title']}."
        )
    if portfolio.get("needs_improvement"):
        review_actions.append(
            "Decide the fate of the weakest repositories (improve, "
            "archive, or delete): "
            + ", ".join(portfolio["needs_improvement"][:5])
            + "."
        )
    days.append(("Review & re-scan", review_actions, ""))

    roadmap = []
    for index, (title, actions, fallback) in enumerate(days, start=1):
        if not actions and fallback:
            actions = [fallback]
        roadmap.append(
            {"day": index, "title": title, "actions": actions}
        )
    return roadmap


# ----------------------------------------------------------------------
# Recruiter view (evidence-based, no hiring predictions)
# ----------------------------------------------------------------------


def _check_status(profile: dict[str, Any], check_id: str) -> Optional[str]:
    for check in profile.get("checks", []):
        if check["id"] == check_id:
            return check["status"]
    return None


def _share_status(share: Optional[float], good: float, ok: float) -> str:
    if share is None:
        return "not_assessed"
    if share >= good:
        return "pass"
    if share >= ok:
        return "warn"
    return "fail"


def build_recruiter(
    profile: dict[str, Any],
    repositories: list[dict[str, Any]],
    portfolio: dict[str, Any],
    recommendations: list[dict[str, Any]],
    stale_days: int = 180,
) -> dict[str, Any]:
    checklist: list[dict[str, str]] = []

    name_status = _check_status(profile, "profile_name")
    bio_status = _check_status(profile, "profile_bio")
    if name_status == "not_assessed" or bio_status == "not_assessed":
        status = "not_assessed"
    elif name_status == "pass" and bio_status == "pass":
        status = "pass"
    elif name_status == "fail" and bio_status == "fail":
        status = "fail"
    else:
        status = "warn"
    checklist.append({
        "label": "Name and bio explain who you are",
        "status": status,
        "detail": f"Name: {profile.get('name') or 'not set'}; "
        f"bio: {'set' if profile.get('bio') else 'not set'}.",
    })

    readme = profile.get("profile_readme", {})
    if not readme.get("assessed"):
        status = "not_assessed"
        detail = "Profile README was not assessed in this scan."
    elif not readme.get("exists"):
        status = "fail"
        detail = "No profile README found."
    else:
        sections = readme.get("sections", {})
        present = sum(1 for v in sections.values() if v)
        status = "pass" if present >= 3 else "warn"
        detail = (
            f"Profile README present with {present}/4 heuristic "
            "sections (intro/skills/projects/contact)."
        )
    checklist.append({
        "label": "Profile README introduces skills and projects",
        "status": status, "detail": detail,
    })

    social_status = _check_status(profile, "profile_social")
    email_status = _check_status(profile, "profile_email")
    if social_status == "pass" or email_status == "pass":
        status = "pass"
    elif social_status == "not_assessed" and email_status == "not_assessed":
        status = "not_assessed"
    else:
        status = "warn"
    checklist.append({
        "label": "Contact / social links visible",
        "status": status,
        "detail": f"{len(profile.get('social_links') or [])} social "
        f"link(s); public email "
        f"{'shown' if profile.get('email') else 'not shown'}.",
    })

    total = len(repositories)
    original_active = [
        r for r in repositories if not r["fork"] and not r["archived"]
    ]

    def repo_item(
        label: str,
        numerator: int,
        denominator: int,
        good: float,
        ok: float,
        noun: str,
    ) -> None:
        share = numerator / denominator if denominator else None
        checklist.append({
            "label": label,
            "status": _share_status(share, good, ok),
            "detail": (
                f"{numerator}/{denominator} {noun}."
                if denominator
                else "No repositories were analysed."
            ),
        })

    repo_item(
        "Repositories have descriptions",
        portfolio["with_description"], total, 0.8, 0.5,
        "repositories have a description",
    )
    readme_assessed = sum(
        1 for r in repositories if r["documentation"]["readme_assessed"]
    )
    repo_item(
        "Repositories have READMEs",
        portfolio["documented"], readme_assessed, 0.8, 0.5,
        "assessed repositories have a README",
    )
    repo_item(
        "Projects link to a live demo",
        sum(1 for r in original_active if r["homepage"]),
        len(original_active), 0.5, 0.01,
        "original active projects link to a demo/homepage",
    )
    repo_item(
        "Repositories declare a license",
        portfolio["with_license"], total, 0.8, 0.5,
        "repositories have a detected license",
    )
    repo_item(
        "Repositories use topics",
        sum(1 for r in repositories if len(r["topics"]) >= 3),
        total, 0.8, 0.5,
        "repositories have 3+ topics",
    )

    recent = [
        r["days_since_push"]
        for r in repositories
        if r["days_since_push"] is not None
    ]
    if not recent:
        status, detail = "not_assessed", "No push timestamps available."
    elif min(recent) <= stale_days:
        status = "pass"
        detail = f"Most recent push was {min(recent)} day(s) ago."
    else:
        status = "warn"
        detail = (
            f"Most recent push was {min(recent)} days ago "
            f"(threshold: {stale_days})."
        )
    checklist.append({
        "label": "Recent activity visible", "status": status, "detail": detail,
    })

    originals = portfolio["original"]
    if total == 0:
        status = "not_assessed"
    elif originals >= 3:
        status = "pass"
    elif originals >= 1:
        status = "warn"
    else:
        status = "fail"
    checklist.append({
        "label": "Original projects to review",
        "status": status,
        "detail": f"{originals} original of {total} analysed repositories.",
    })

    missing_context = [
        r["name"]
        for r in repositories
        if not r["description"]
        or (
            r["documentation"]["readme_assessed"]
            and not r["documentation"]["readme_exists"]
        )
    ]
    no_demo = [r["name"] for r in original_active if not r["homepage"]]
    eligible = original_active or list(repositories)
    suggested_pins = [
        r["name"]
        for r in sorted(
            eligible,
            key=lambda r: (
                -r["score"], -r["showcase"]["score"], r["name"].lower()
            ),
        )[:6]
    ]
    top_actions = [
        r["title"]
        for r in recommendations
        if r["priority"] != "Informational"
    ][:5]

    return {
        "checklist": checklist,
        "strongest_projects": list(portfolio.get("top_showcase") or []),
        "missing_context": missing_context,
        "no_demo": no_demo,
        "suggested_pins": suggested_pins,
        "top_actions": top_actions,
    }

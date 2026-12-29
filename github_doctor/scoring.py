"""Scoring v2: deterministic, coverage-aware, repo-count neutral.

Categories (100 points total):
    profile_branding    15   (profile checks)
    repository_health   25   (mean of per-repo fractions)
    documentation       25   (mean of per-repo fractions)
    project_showcase    20   (mean of per-repo fractions)
    configuration       15   (mean of per-repo fractions)

Rules:
- ``not_assessed`` checks are excluded from score denominators.
- The headline value is normalised over the categories that could be
  assessed, so missing data lowers *coverage*, not the score itself.
- Repository categories average per-repository fractions, so having
  more repositories does not by itself raise or lower the score.
- Grades: 90+ A+, 80+ A, 70+ B, 50+ C, otherwise D.
- The potential score simulates fixing every fail/warn check while
  leaving not-assessed checks excluded (so it is 100 whenever any
  assessed check is fixable; the *gain* is the useful number).
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

from .models import CATEGORIES


def grade_for(score: float) -> str:
    if score >= 90:
        return "A+"
    if score >= 80:
        return "A"
    if score >= 70:
        return "B"
    if score >= 50:
        return "C"
    return "D"


def _fraction(checks: Iterable[dict[str, Any]]) -> Optional[float]:
    """Earned/possible over assessed checks; None if none assessed."""
    possible = 0.0
    earned = 0.0
    for check in checks:
        if check["status"] == "not_assessed":
            continue
        possible += check["points_possible"]
        earned += check["points_earned"]
    if possible <= 0:
        return None
    return earned / possible


def _coverage_fraction(checks: list[dict[str, Any]]) -> Optional[float]:
    """Assessed possible / total possible; None if no checks at all."""
    total = sum(c["points_possible"] for c in checks)
    if total <= 0:
        return None
    assessed = sum(
        c["points_possible"] for c in checks if c["status"] != "not_assessed"
    )
    return assessed / total


def repo_score(checks: list[dict[str, Any]]) -> float:
    """Per-repository 0-100 score from its checks (profile excluded).

    Weighted by category max points, normalised over the categories
    that could be assessed for this repository.
    """
    earned_points = 0.0
    assessed_max = 0.0
    for category, (_label, max_points) in CATEGORIES.items():
        if category == "profile_branding":
            continue
        fraction = _fraction(c for c in checks if c["category"] == category)
        if fraction is None:
            continue
        earned_points += fraction * max_points
        assessed_max += max_points
    if assessed_max <= 0:
        return 0.0
    return round(earned_points / assessed_max * 100, 1)


def _status_counts(checks: Iterable[dict[str, Any]]) -> dict[str, int]:
    counts = {"pass": 0, "fail": 0, "warn": 0, "not_assessed": 0}
    for check in checks:
        counts[check["status"]] = counts.get(check["status"], 0) + 1
    return counts


def compute_score(
    profile_checks: list[dict[str, Any]],
    repositories: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the ``score`` section of the audit result."""
    categories: list[dict[str, Any]] = []
    total_points = 0.0
    assessed_max_total = 0.0
    coverage_points = 0.0  # sum of max_points * coverage_fraction

    for category, (label, max_points) in CATEGORIES.items():
        if category == "profile_branding":
            fraction = _fraction(profile_checks)
            coverage = _coverage_fraction(profile_checks)
            counts = _status_counts(profile_checks)
            evidence = [
                f"{counts['pass']} passed, {counts['warn']} warnings, "
                f"{counts['fail']} failed, "
                f"{counts['not_assessed']} not assessed "
                f"(profile checks)."
            ]
        else:
            per_repo_fractions: list[float] = []
            per_repo_coverage: list[float] = []
            all_checks: list[dict[str, Any]] = []
            for repo in repositories:
                repo_checks = [
                    c for c in repo.get("checks", []) if c["category"] == category
                ]
                all_checks.extend(repo_checks)
                fraction = _fraction(repo_checks)
                if fraction is not None:
                    per_repo_fractions.append(fraction)
                cov = _coverage_fraction(repo_checks)
                if cov is not None:
                    per_repo_coverage.append(cov)
            fraction = (
                sum(per_repo_fractions) / len(per_repo_fractions)
                if per_repo_fractions
                else None
            )
            coverage = (
                sum(per_repo_coverage) / len(per_repo_coverage)
                if per_repo_coverage
                else None
            )
            counts = _status_counts(all_checks)
            if repositories:
                evidence = [
                    f"Average across {len(per_repo_fractions)} of "
                    f"{len(repositories)} repositories; "
                    f"{counts['pass']} checks passed, "
                    f"{counts['warn']} warnings, {counts['fail']} failed, "
                    f"{counts['not_assessed']} not assessed."
                ]
            else:
                evidence = ["No repositories were analysed."]

        assessed = fraction is not None
        points = round(fraction * max_points, 1) if assessed else 0.0
        coverage_pct = round(coverage * 100, 1) if coverage is not None else 0.0
        if assessed:
            total_points += points
            assessed_max_total += max_points
        if coverage is not None:
            coverage_points += max_points * coverage
        categories.append(
            {
                "id": category,
                "label": label,
                "points": points,
                "max_points": max_points,
                "assessed": assessed,
                "coverage": coverage_pct,
                "evidence": evidence,
            }
        )

    if assessed_max_total > 0:
        value = round(total_points / assessed_max_total * 100, 1)
    else:
        value = 0.0
    coverage_total = round(coverage_points, 1)  # max points sum to 100

    # Potential: every assessed fail/warn fixed -> full marks on the
    # assessed categories. Gain is what matters.
    potential_value = 100.0 if assessed_max_total > 0 else 0.0
    potential = {
        "value": potential_value,
        "gain": round(max(0.0, potential_value - value), 1),
    }

    return {
        "value": value,
        "grade": grade_for(value),
        "coverage": coverage_total,
        "categories": categories,
        "potential": potential,
    }

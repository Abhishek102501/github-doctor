"""Local scan history: record, list, clear, and trend comparison.

Only a small summary is stored per scan — username, timestamp, score,
category points, coverage, scoring version, repository count and
issue counts. No tokens or profile data are ever written.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .models import iso_utc

_ENV_VAR = "GITHUB_DOCTOR_HISTORY_DIR"
_COVERAGE_WARNING_THRESHOLD = 10.0  # percentage points


def default_history_dir() -> Path:
    """History directory: env override or ~/.local/share/github-doctor/history."""
    override = os.environ.get(_ENV_VAR)
    if override:
        return Path(override).expanduser()
    return Path.home() / ".local" / "share" / "github-doctor" / "history"


def _resolve(history_dir: Optional[Any]) -> Path:
    return Path(history_dir).expanduser() if history_dir else default_history_dir()


def _summarize(result: dict[str, Any]) -> dict[str, Any]:
    score = result.get("score") or {}
    categories = {
        category["id"]: category["points"]
        for category in score.get("categories", [])
        if isinstance(category, dict) and "id" in category
    }
    issue_counts: dict[str, int] = {}
    checks: list[dict[str, Any]] = list(
        (result.get("profile") or {}).get("checks", [])
    )
    for repo in result.get("repositories", []):
        checks.extend(repo.get("checks", []))
    for check in checks:
        if check.get("status") in ("fail", "warn"):
            issue_counts[check["id"]] = issue_counts.get(check["id"], 0) + 1
    target = result.get("target") or {}
    return {
        "username": target.get("username")
        or (result.get("profile") or {}).get("login")
        or "",
        "timestamp": result.get("generated_at")
        or iso_utc(datetime.now(timezone.utc)),
        "score": score.get("value", 0.0),
        "categories": categories,
        "coverage": score.get("coverage", 0.0),
        "scoring_version": result.get("scoring_version", ""),
        "repo_count": len(result.get("repositories", [])),
        "issue_counts": dict(sorted(issue_counts.items())),
    }


def record_scan(
    result: dict[str, Any], history_dir: Optional[Any] = None
) -> Path:
    """Persist a summary of ``result``; returns the file written."""
    directory = _resolve(history_dir)
    directory.mkdir(parents=True, exist_ok=True)
    summary = _summarize(result)
    stamp = (
        str(summary["timestamp"])
        .replace("-", "")
        .replace(":", "")
        .replace("T", "-")
        .replace("Z", "")
    )
    # Filename components are sanitised so a crafted username/timestamp
    # in a result dict can never escape the history directory.
    username = re.sub(
        r"[^A-Za-z0-9._-]+", "-", str(summary["username"] or "unknown")
    ).strip(".-") or "unknown"
    stamp = re.sub(r"[^A-Za-z0-9._-]+", "-", stamp).strip(".-") or "scan"
    filename = f"{username}-{stamp}-{uuid.uuid4().hex[:6]}.json"
    path = directory / filename
    path.write_text(
        json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8"
    )
    return path


def list_history(
    history_dir: Optional[Any] = None,
    username: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Stored scan summaries, newest first. Corrupt files are skipped.

    Each entry is the stored summary plus a ``path`` key pointing at
    the file it came from.
    """
    directory = _resolve(history_dir)
    if not directory.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    for path in directory.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or "timestamp" not in data:
            continue
        if username is not None and data.get("username") != username:
            continue
        entries.append({**data, "path": str(path)})
    entries.sort(
        key=lambda e: (str(e.get("timestamp", "")), e["path"]), reverse=True
    )
    return entries


def clear_history(history_dir: Optional[Any] = None) -> int:
    """Delete all stored scan summaries; returns how many were removed."""
    directory = _resolve(history_dir)
    if not directory.is_dir():
        return 0
    removed = 0
    for path in directory.glob("*.json"):
        try:
            path.unlink()
            removed += 1
        except OSError:
            continue
    return removed


def trend_for(
    result: dict[str, Any], history_dir: Optional[Any] = None
) -> Optional[dict[str, Any]]:
    """Compare ``result`` with the previous scan of the same user.

    Prefers the newest previous scan with the same scoring version.
    When only a different-version scan exists, deltas are ``None`` and
    ``compatibility_warning`` explains why. A large coverage change
    also produces a warning (deltas are still computed). Returns
    ``None`` when there is no previous scan for the user.
    """
    current = _summarize(result)
    username = current["username"]
    if not username:
        return None
    previous = [
        entry
        for entry in list_history(history_dir, username=username)
        if str(entry.get("timestamp", "")) < str(current["timestamp"])
    ]
    if not previous:
        return None

    same_version = [
        e for e in previous
        if e.get("scoring_version") == current["scoring_version"]
    ]
    warning: Optional[str] = None
    if same_version:
        prior = same_version[0]
        coverage_delta = round(
            float(current["coverage"]) - float(prior.get("coverage", 0.0)), 1
        )
        if abs(coverage_delta) >= _COVERAGE_WARNING_THRESHOLD:
            warning = (
                f"Coverage changed by {coverage_delta:+.1f} points "
                f"({prior.get('coverage', 0.0)}% -> {current['coverage']}%), "
                "so scores are not perfectly comparable."
            )
        category_deltas = {
            category: round(
                float(points)
                - float((prior.get("categories") or {}).get(category, 0.0)),
                1,
            )
            for category, points in current["categories"].items()
        }
        score_delta: Optional[float] = round(
            float(current["score"]) - float(prior.get("score", 0.0)), 1
        )
    else:
        prior = previous[0]
        warning = (
            f"Scoring version changed "
            f"({prior.get('scoring_version') or 'unknown'} -> "
            f"{current['scoring_version']}), so score deltas are not "
            "comparable."
        )
        coverage_delta = round(
            float(current["coverage"]) - float(prior.get("coverage", 0.0)), 1
        )
        category_deltas = {}
        score_delta = None

    return {
        "username": username,
        "previous_timestamp": prior.get("timestamp"),
        "current_timestamp": current["timestamp"],
        "previous_score": prior.get("score"),
        "current_score": current["score"],
        "score_delta": score_delta,
        "category_deltas": category_deltas,
        "coverage_delta": coverage_delta,
        "previous_coverage": prior.get("coverage"),
        "current_coverage": current["coverage"],
        "scoring_version": current["scoring_version"],
        "previous_scoring_version": prior.get("scoring_version"),
        "repo_count_delta": int(current["repo_count"])
        - int(prior.get("repo_count", 0)),
        "compatibility_warning": warning,
    }

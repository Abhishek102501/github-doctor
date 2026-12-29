"""Shared data-model helpers for the v2 audit schema.

The audit result is a plain JSON-serializable ``dict`` (see the shared
contract in the project docs). This module provides the small building
blocks every other module uses to construct pieces of that dict —
chiefly :func:`make_check` — plus parsing/validation helpers.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlparse

SCHEMA_VERSION = "2.0"
SCORING_VERSION = "2.0"
TOOL_VERSION = "2.0.0"

# Scoring categories: id -> (label, max points). Total is 100.
CATEGORIES: dict[str, tuple[str, float]] = {
    "profile_branding": ("Profile & branding", 15.0),
    "repository_health": ("Repository health", 25.0),
    "documentation": ("Documentation", 25.0),
    "project_showcase": ("Project showcase", 20.0),
    "configuration": ("Configuration & community", 15.0),
}

CHECK_STATUSES = ("pass", "fail", "warn", "not_assessed")
SEVERITIES = ("critical", "high", "medium", "low", "info")

# GitHub usernames: alphanumeric or single hyphens, may not begin/end
# with a hyphen, max 39 chars.
_USERNAME_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$"
)
# Repository names: alphanumerics, '-', '_', '.'; not '.' or '..'.
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def is_valid_username(username: str) -> bool:
    return bool(username) and bool(_USERNAME_RE.match(username))


def is_valid_repo_name(name: str) -> bool:
    return bool(name) and name not in (".", "..") and bool(_REPO_RE.match(name))


def make_check(
    check_id: str,
    label: str,
    status: str,
    severity: str,
    evidence: str,
    fix: str,
    category: str,
    points_possible: float,
    points_earned: float,
) -> dict[str, Any]:
    """Build one Check dict, clamping points into a sane range."""
    if status not in CHECK_STATUSES:
        raise ValueError(f"invalid check status: {status!r}")
    if severity not in SEVERITIES:
        raise ValueError(f"invalid severity: {severity!r}")
    possible = max(0.0, float(points_possible))
    earned = min(possible, max(0.0, float(points_earned)))
    if status == "not_assessed":
        earned = 0.0
    return {
        "id": check_id,
        "label": label,
        "status": status,
        "severity": severity,
        "evidence": evidence,
        "fix": fix,
        "category": category,
        "points_possible": round(possible, 2),
        "points_earned": round(earned, 2),
    }


def parse_github_datetime(value: Optional[str]) -> Optional[datetime]:
    """Parse a GitHub ISO-8601 timestamp; ``None`` when unparseable."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    try:  # last resort: fromisoformat with Z normalised
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def iso_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def days_since(value: Optional[str], now: datetime) -> Optional[int]:
    parsed = parse_github_datetime(value)
    if parsed is None:
        return None
    return max(0, (now - parsed).days)


def is_plausible_url(value: Optional[str]) -> bool:
    """Syntax-only URL check (no network). Requires http(s) + a host."""
    if not value or not isinstance(value, str):
        return False
    text = value.strip()
    if not text or any(ch.isspace() for ch in text):
        return False
    try:
        parts = urlparse(text)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https"):
        return False
    host = parts.hostname or ""
    return bool(host) and "." in host


def clean_str(value: Any) -> Optional[str]:
    """Return a stripped string, or ``None`` for empty/non-string input."""
    if isinstance(value, str):
        text = value.strip()
        return text or None
    return None


def as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default

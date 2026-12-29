"""Exception types for github-doctor.

All errors raised by the client/audit layers derive from
:class:`GitHubDoctorError` so callers can catch one base class.
No exception message ever contains an access token.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional


class GitHubDoctorError(Exception):
    """Base class for all github-doctor failures."""


# Backwards-compatible alias (v1 name).
GitHubError = GitHubDoctorError


class NotFoundError(GitHubDoctorError):
    """The requested user or repository does not exist (or is private)."""


class RateLimitError(GitHubDoctorError):
    """GitHub API rate limit exhausted.

    ``reset_at`` is a timezone-aware UTC :class:`datetime` (or ``None``
    when GitHub did not tell us). ``reset_at_iso`` is the same instant
    as an ISO-8601 string, handy for JSON output.
    """

    def __init__(
        self, message: str, reset_at: Optional[datetime] = None
    ) -> None:
        super().__init__(message)
        self.reset_at = reset_at

    @property
    def reset_at_iso(self) -> Optional[str]:
        if self.reset_at is None:
            return None
        return self.reset_at.strftime("%Y-%m-%dT%H:%M:%SZ")


class AuthError(GitHubDoctorError):
    """Authentication failed (HTTP 401): the token is invalid/expired."""


class NetworkError(GitHubDoctorError):
    """A network-level failure talking to GitHub (after bounded retries)."""


class InvalidTargetError(GitHubDoctorError):
    """The audit target is not a valid GitHub username or owner/repo."""


__all__ = [
    "GitHubDoctorError",
    "GitHubError",
    "NotFoundError",
    "RateLimitError",
    "AuthError",
    "NetworkError",
    "InvalidTargetError",
]

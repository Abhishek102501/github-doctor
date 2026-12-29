"""Minimal GitHub REST API client built on the standard library only."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, Optional

API_BASE = "https://api.github.com"
USER_AGENT = "github-doctor/1.0.0 (+https://github.com/Abhishek102501/github-doctor)"


class GitHubError(Exception):
    """Base class for GitHub API failures."""


class NotFoundError(GitHubError):
    """The requested user or repository does not exist (or is private)."""


class RateLimitError(GitHubError):
    """GitHub API rate limit exhausted."""

    def __init__(self, message: str, reset_at: Optional[datetime] = None) -> None:
        super().__init__(message)
        self.reset_at = reset_at


class NetworkError(GitHubError):
    """A network-level failure talking to GitHub."""


class GitHubClient:
    """Small synchronous client for the endpoints github-doctor needs.

    ``opener`` is injectable for tests: a callable taking a
    ``urllib.request.Request`` and a timeout, returning a response object
    with ``read()``, ``headers`` and ``status`` attributes, usable as a
    context manager.
    """

    def __init__(
        self,
        token: Optional[str] = None,
        base_url: str = API_BASE,
        timeout: float = 15.0,
        opener: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.token = token or None
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._opener = opener or urllib.request.urlopen

    # -- low level -----------------------------------------------------
    def _request(self, url: str) -> tuple[Any, dict[str, str]]:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(url, headers=headers)
        try:
            with self._opener(request, timeout=self.timeout) as response:
                body = response.read()
                response_headers = {
                    key.lower(): value for key, value in response.headers.items()
                }
        except urllib.error.HTTPError as exc:
            self._raise_for_http_error(exc, url)
            raise AssertionError("unreachable")  # pragma: no cover
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise NetworkError(f"Network error contacting GitHub: {exc}") from exc
        try:
            data = json.loads(body.decode("utf-8")) if body else None
        except (ValueError, UnicodeDecodeError) as exc:
            raise GitHubError(f"GitHub returned invalid JSON for {url}") from exc
        return data, response_headers

    def _raise_for_http_error(self, exc: urllib.error.HTTPError, url: str) -> None:
        headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
        remaining = headers.get("x-ratelimit-remaining")
        if exc.code in (403, 429) and (remaining == "0" or exc.code == 429):
            reset_at = None
            reset = headers.get("x-ratelimit-reset")
            if reset:
                try:
                    reset_at = datetime.fromtimestamp(int(reset), tz=timezone.utc)
                except (ValueError, OverflowError, OSError):
                    reset_at = None
            hint = (
                " Set GITHUB_TOKEN (or pass --token) for a higher limit."
                if not self.token
                else ""
            )
            when = (
                f" Limit resets at {reset_at.strftime('%Y-%m-%d %H:%M UTC')}."
                if reset_at
                else ""
            )
            raise RateLimitError(
                f"GitHub API rate limit exceeded.{when}{hint}", reset_at=reset_at
            ) from exc
        if exc.code == 404:
            raise NotFoundError(f"Not found: {url}") from exc
        raise GitHubError(f"GitHub API error {exc.code} for {url}") from exc

    @staticmethod
    def _next_link(link_header: Optional[str]) -> Optional[str]:
        if not link_header:
            return None
        for part in link_header.split(","):
            match = re.match(r'\s*<([^>]+)>\s*;\s*rel="next"', part)
            if match:
                return match.group(1)
        return None

    # -- endpoints -----------------------------------------------------
    def list_user_repos(self, username: str) -> list[dict[str, Any]]:
        """Return all public repositories owned by ``username`` (paginated)."""
        url: Optional[str] = (
            f"{self.base_url}/users/{username}/repos?per_page=100&type=owner"
        )
        repos: list[dict[str, Any]] = []
        while url:
            try:
                data, headers = self._request(url)
            except NotFoundError as exc:
                raise NotFoundError(
                    f"GitHub user '{username}' not found."
                ) from exc
            if not isinstance(data, list):
                raise GitHubError(f"Unexpected response listing repos for {username}")
            repos.extend(data)
            url = self._next_link(headers.get("link"))
        return repos

    def get_repo(self, owner: str, repo: str) -> dict[str, Any]:
        """Return a single repository."""
        try:
            data, _ = self._request(f"{self.base_url}/repos/{owner}/{repo}")
        except NotFoundError as exc:
            raise NotFoundError(
                f"Repository '{owner}/{repo}' not found (or it is private)."
            ) from exc
        if not isinstance(data, dict):
            raise GitHubError(f"Unexpected response for {owner}/{repo}")
        return data

    def has_readme(self, owner: str, repo: str) -> bool:
        """True if the repository has a README GitHub can render."""
        try:
            self._request(f"{self.base_url}/repos/{owner}/{repo}/readme")
        except NotFoundError:
            return False
        return True

    def check_url(self, url: str) -> tuple[bool, str]:
        """Check that ``url`` responds. Returns ``(ok, detail)``."""
        for method in ("HEAD", "GET"):
            request = urllib.request.Request(
                url, method=method, headers={"User-Agent": USER_AGENT}
            )
            try:
                with self._opener(request, timeout=self.timeout) as response:
                    status = getattr(response, "status", 200)
                return (200 <= status < 400, f"HTTP {status}")
            except urllib.error.HTTPError as exc:
                if method == "HEAD" and exc.code in (403, 405, 501):
                    continue  # some servers reject HEAD; retry with GET
                return (False, f"HTTP {exc.code}")
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                return (False, str(exc))
        return (False, "no response")  # pragma: no cover

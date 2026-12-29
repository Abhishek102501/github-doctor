"""GitHub REST API client built on the standard library only.

Features (v2):
- ``get_json(path) -> (status, data)``; HTTP error statuses are
  returned, not raised, except for exhausted rate limits
  (:class:`RateLimitError`) and bad credentials (:class:`AuthError`).
  Transport failures raise :class:`NetworkError` after bounded retries
  (transient 5xx / network only, max 2 retries, exponential backoff;
  an exhausted rate limit is never retried).
- ``paginate(path)`` follows ``Link: rel="next"`` headers.
- ``head_ok(url)`` link checking (HEAD with GET fallback).
- On-disk JSON cache with TTL + ETag conditional requests
  (``If-None-Match`` / 304). Corrupted cache entries are ignored.
- Token from the constructor argument or ``GITHUB_TOKEN``; it is never
  logged, printed, or written to the cache.
- ``request_count`` / ``cache_hits`` / ``rate_limit`` bookkeeping.

The v1 convenience methods (``list_user_repos``, ``get_repo``,
``has_readme``, ``check_url``) are preserved on top of the new core.
``opener`` remains injectable for tests.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from .exceptions import (
    AuthError,
    GitHubDoctorError,
    GitHubError,
    NetworkError,
    NotFoundError,
    RateLimitError,
)

__all__ = [
    "GitHubClient",
    "GitHubDoctorError",
    "GitHubError",
    "NotFoundError",
    "RateLimitError",
    "AuthError",
    "NetworkError",
    "API_BASE",
    "USER_AGENT",
]

API_BASE = "https://api.github.com"
USER_AGENT = "github-doctor/2.0.0 (+https://github.com/Abhishek102501/github-doctor)"

_MAX_RETRIES = 2
_BACKOFF_BASE = 0.5  # seconds; doubled per retry


def _default_cache_dir() -> Path:
    return Path.home() / ".cache" / "github-doctor"


class GitHubClient:
    """Synchronous GitHub REST client.

    Parameters beyond the public contract (``base_url``, ``opener``,
    ``sleep``) exist for tests and self-hosted GitHub Enterprise.
    """

    def __init__(
        self,
        token: Optional[str] = None,
        timeout: float = 20,
        cache_dir: Optional[Any] = None,
        cache_ttl: float = 3600,
        use_cache: Optional[bool] = None,
        progress: Optional[Callable[[str], None]] = None,
        base_url: str = API_BASE,
        opener: Optional[Callable[..., Any]] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        # token=None means "use GITHUB_TOKEN env"; an explicit empty
        # string means "definitely anonymous".
        if token is None:
            token = os.environ.get("GITHUB_TOKEN") or None
        self._token = token or None
        self.timeout = timeout
        self.cache_dir = Path(cache_dir) if cache_dir else _default_cache_dir()
        self.cache_ttl = cache_ttl
        # Cache is on by default, except when a custom opener is
        # injected (tests): fake responses must not pollute or be
        # served from the real on-disk cache. Pass use_cache=True
        # explicitly to override.
        if use_cache is None:
            use_cache = opener is None or cache_dir is not None
        self.use_cache = use_cache
        self.progress = progress
        self.base_url = base_url.rstrip("/")
        self._opener = opener or urllib.request.urlopen
        self._sleep = sleep

        self.request_count = 0
        self.cache_hits = 0
        self.rate_limit: dict[str, Any] = {
            "limit": None,
            "remaining": None,
            "reset_at": None,
        }

    # -- introspection -------------------------------------------------
    @property
    def authenticated(self) -> bool:
        return self._token is not None

    # Kept for v1 compatibility; never include this in output/logs.
    @property
    def token(self) -> Optional[str]:
        return self._token

    def _progress(self, message: str) -> None:
        if self.progress is not None:
            try:
                self.progress(message)
            except Exception:
                pass  # progress reporting must never break a scan

    # -- URL / headers --------------------------------------------------
    def _absolute(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return self.base_url + "/" + path.lstrip("/")

    def _headers(self, etag: Optional[str] = None) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        if etag:
            headers["If-None-Match"] = etag
        return headers

    def _update_rate_limit(self, headers: dict[str, str]) -> None:
        def _int(name: str) -> Optional[int]:
            raw = headers.get(name)
            try:
                return int(raw) if raw is not None else None
            except (TypeError, ValueError):
                return None

        limit = _int("x-ratelimit-limit")
        remaining = _int("x-ratelimit-remaining")
        reset = _int("x-ratelimit-reset")
        if limit is not None:
            self.rate_limit["limit"] = limit
        if remaining is not None:
            self.rate_limit["remaining"] = remaining
        if reset is not None:
            try:
                moment = datetime.fromtimestamp(reset, tz=timezone.utc)
                self.rate_limit["reset_at"] = moment.strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
            except (OverflowError, OSError, ValueError):
                pass

    # -- cache ----------------------------------------------------------
    def _cache_path(self, url: str) -> Path:
        # Key includes an auth fingerprint so private (authenticated)
        # responses are never served to a different/no token. Only the
        # hash is stored, never the token itself.
        if self._token:
            fingerprint = hashlib.sha256(self._token.encode()).hexdigest()
        else:
            fingerprint = "anonymous"
        digest = hashlib.sha256(f"{url}\0{fingerprint}".encode()).hexdigest()
        return self.cache_dir / f"{digest}.json"

    def _cache_read(self, url: str) -> Optional[dict[str, Any]]:
        if not self.use_cache:
            return None
        try:
            raw = self._cache_path(url).read_text(encoding="utf-8")
            entry = json.loads(raw)
        except (OSError, ValueError):
            return None  # missing or corrupted: ignore gracefully
        if not isinstance(entry, dict) or "data" not in entry:
            return None
        if not isinstance(entry.get("fetched_at"), (int, float)):
            return None
        return entry

    def _cache_write(
        self,
        url: str,
        status: int,
        data: Any,
        headers: dict[str, str],
    ) -> None:
        if not self.use_cache:
            return
        entry = {
            "url": url,
            "status": status,
            "data": data,
            "etag": headers.get("etag"),
            "link": headers.get("link"),
            "fetched_at": time.time(),
        }
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path = self._cache_path(url)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(entry), encoding="utf-8")
            tmp.replace(path)
        except (OSError, ValueError, TypeError):
            pass  # cache is best-effort

    # -- low level ------------------------------------------------------
    def _raw_request(
        self, url: str, etag: Optional[str] = None
    ) -> tuple[int, Any, dict[str, str]]:
        """One HTTP attempt. Returns (status, parsed_json, headers).

        Raises NetworkError on transport failure; HTTP error statuses
        are returned for the caller to interpret.
        """
        request = urllib.request.Request(url, headers=self._headers(etag))
        self.request_count += 1
        try:
            with self._opener(request, timeout=self.timeout) as response:
                body = response.read()
                status = int(getattr(response, "status", 200))
                headers = {
                    str(k).lower(): str(v)
                    for k, v in (response.headers or {}).items()
                }
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            headers = {
                str(k).lower(): str(v) for k, v in (exc.headers or {}).items()
            }
            try:
                body = exc.read() if exc.fp is not None else b""
            except Exception:
                body = b""
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise NetworkError(
                f"Network error contacting GitHub: {exc}"
            ) from exc
        self._update_rate_limit(headers)
        if status == 304 or not body:
            return status, None, headers
        try:
            data = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            data = None
        return status, data, headers

    def _is_rate_limited(self, status: int, headers: dict[str, str]) -> bool:
        if status == 429:
            return True
        if status == 403:
            if headers.get("x-ratelimit-remaining") == "0":
                return True
            if "retry-after" in headers:  # secondary rate limit
                return True
        return False

    def _raise_for_auth_or_rate_limit(
        self, status: int, headers: dict[str, str]
    ) -> None:
        if status == 401:
            raise AuthError(
                "GitHub authentication failed (HTTP 401). "
                "Check that GITHUB_TOKEN is valid and not expired."
            )
        if self._is_rate_limited(status, headers):
            reset_at = None
            raw_reset = headers.get("x-ratelimit-reset")
            if raw_reset:
                try:
                    reset_at = datetime.fromtimestamp(
                        int(raw_reset), tz=timezone.utc
                    )
                except (ValueError, OverflowError, OSError):
                    reset_at = None
            hint = (
                " Set GITHUB_TOKEN (or pass --token) for a higher limit."
                if not self._token
                else ""
            )
            when = (
                f" Limit resets at {reset_at.strftime('%Y-%m-%d %H:%M UTC')}."
                if reset_at
                else ""
            )
            raise RateLimitError(
                f"GitHub API rate limit exceeded.{when}{hint}",
                reset_at=reset_at,
            )

    def _get_full(self, path: str) -> tuple[int, Any, dict[str, str]]:
        """GET with cache, ETag revalidation and bounded retries."""
        url = self._absolute(path)
        cached = self._cache_read(url)
        if cached is not None and self.cache_ttl > 0:
            age = time.time() - float(cached["fetched_at"])
            if age < self.cache_ttl:
                self.cache_hits += 1
                headers: dict[str, str] = {}
                if cached.get("link"):
                    headers["link"] = cached["link"]
                return int(cached.get("status", 200)), cached["data"], headers

        etag = cached.get("etag") if cached else None
        attempt = 0
        while True:
            try:
                status, data, headers = self._raw_request(url, etag=etag)
            except NetworkError:
                if attempt >= _MAX_RETRIES:
                    raise
                attempt += 1
                self._progress(
                    f"Network error; retrying ({attempt}/{_MAX_RETRIES})…"
                )
                self._sleep(_BACKOFF_BASE * (2 ** (attempt - 1)))
                continue

            if status == 304 and cached is not None:
                # Not modified: refresh freshness, serve cached body.
                self.cache_hits += 1
                merged = dict(headers)
                if cached.get("link") and "link" not in merged:
                    merged["link"] = cached["link"]
                self._cache_write(
                    url,
                    int(cached.get("status", 200)),
                    cached["data"],
                    {**merged, "etag": etag},
                )
                return int(cached.get("status", 200)), cached["data"], merged

            # Exhausted rate limits / bad auth: raise immediately,
            # never retry.
            self._raise_for_auth_or_rate_limit(status, headers)

            if 500 <= status < 600 and attempt < _MAX_RETRIES:
                attempt += 1
                self._progress(
                    f"GitHub returned HTTP {status}; "
                    f"retrying ({attempt}/{_MAX_RETRIES})…"
                )
                self._sleep(_BACKOFF_BASE * (2 ** (attempt - 1)))
                continue

            if status == 200:
                self._cache_write(url, status, data, headers)
            return status, data, headers

    # -- public API -----------------------------------------------------
    def get_json(self, path: str) -> tuple[int, Any]:
        """GET ``path`` (e.g. ``/users/octocat``) -> ``(status, data)``.

        HTTP statuses (including 404) are returned. Raises
        :class:`RateLimitError` on an exhausted rate limit,
        :class:`AuthError` on HTTP 401, and :class:`NetworkError`
        after bounded retries on transport failure.
        """
        status, data, _ = self._get_full(path)
        return status, data

    @staticmethod
    def _next_link(link_header: Optional[str]) -> Optional[str]:
        if not link_header:
            return None
        for part in link_header.split(","):
            match = re.match(r'\s*<([^>]+)>\s*;\s*rel="next"', part)
            if match:
                return match.group(1)
        return None

    def paginate(self, path: str) -> list[Any]:
        """GET a list endpoint, following pagination. Returns all items."""
        items: list[Any] = []
        url: Optional[str] = path
        while url:
            status, data, headers = self._get_full(url)
            if status == 404:
                raise NotFoundError(f"Not found: {self._absolute(url)}")
            if status != 200:
                raise GitHubDoctorError(
                    f"GitHub API error {status} for {self._absolute(url)}"
                )
            if not isinstance(data, list):
                raise GitHubDoctorError(
                    "Unexpected response (expected a list) for "
                    f"{self._absolute(url)}"
                )
            items.extend(data)
            url = self._next_link(headers.get("link"))
        return items

    def head_ok(self, url: str) -> bool:
        """True if ``url`` responds with a success/redirect status.

        Tries HEAD first, falls back to GET for servers that reject
        HEAD. Never raises.
        """
        ok, _detail = self.check_url(url)
        return ok

    # -- v1 compatibility ----------------------------------------------
    def list_user_repos(self, username: str) -> list[dict[str, Any]]:
        """Return all public repositories owned by ``username``."""
        try:
            repos = self.paginate(
                f"/users/{username}/repos?per_page=100&type=owner"
            )
        except NotFoundError as exc:
            raise NotFoundError(
                f"GitHub user '{username}' not found."
            ) from exc
        return [r for r in repos if isinstance(r, dict)]

    def get_repo(self, owner: str, repo: str) -> dict[str, Any]:
        """Return a single repository."""
        status, data = self.get_json(f"/repos/{owner}/{repo}")
        if status == 404:
            raise NotFoundError(
                f"Repository '{owner}/{repo}' not found (or it is private)."
            )
        if status != 200 or not isinstance(data, dict):
            raise GitHubDoctorError(
                f"GitHub API error {status} for {owner}/{repo}"
            )
        return data

    def has_readme(self, owner: str, repo: str) -> bool:
        """True if the repository has a README GitHub can render."""
        status, _ = self.get_json(f"/repos/{owner}/{repo}/readme")
        return status == 200

    def check_url(self, url: str) -> tuple[bool, str]:
        """Check that ``url`` responds. Returns ``(ok, detail)``."""
        if not url or not isinstance(url, str):
            return (False, "empty URL")
        for method in ("HEAD", "GET"):
            try:
                request = urllib.request.Request(
                    url, method=method, headers={"User-Agent": USER_AGENT}
                )
            except ValueError as exc:  # malformed URL
                return (False, str(exc))
            self.request_count += 1
            try:
                with self._opener(request, timeout=self.timeout) as response:
                    status = int(getattr(response, "status", 200))
                return (200 <= status < 400, f"HTTP {status}")
            except urllib.error.HTTPError as exc:
                if method == "HEAD" and exc.code in (403, 405, 501):
                    continue  # some servers reject HEAD; retry with GET
                return (False, f"HTTP {exc.code}")
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                return (False, str(exc))
            except ValueError as exc:
                return (False, str(exc))
        return (False, "no response")  # pragma: no cover

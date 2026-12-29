"""Shared fixtures for github-doctor v2 tests.

Everything here is offline: :class:`FakeClient` implements the exact
surface ``audit.run_audit`` consumes (``get_json`` / ``paginate`` /
``head_ok`` plus the bookkeeping attributes), and the CLI tests inject
it via ``cli.main(argv, client=...)``.
"""

from __future__ import annotations

import base64
import copy
import io
import os
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest import mock

from github_doctor.exceptions import NotFoundError
from github_doctor.models import make_check

NOW = datetime(2026, 12, 29, tzinfo=timezone.utc)
FAKE_TOKEN = "fake-token-do-not-leak-12345"

PROFILE_README = (
    "# Hi, I am Octo\n\n"
    + "I build developer tools and open source projects that help other "
      "developers ship reliable software with confidence. " * 3
    + "\n\n## Skills\n\nPython, Java, Spring Boot, CLI tooling.\n"
      "\n## Projects\n\n- demo: a useful demo project.\n"
      "\n## Contact\n\nhttps://linkedin.com/in/octo\n"
)

REPO_README = (
    "# Demo\n\n"
    + "This project does useful things for developers who want a clear, "
      "well-documented example of a small Python command line tool. " * 4
    + "\n\n## Features\n\n- Fast\n- Tested\n- Documented\n"
      "\n## Tech Stack\n\nPython 3.10+, standard library only.\n"
      "\n## Installation\n\n```bash\npip install demo\n```\n"
      "\n## Usage\n\n```bash\ndemo run --help\n```\n"
      "\n## Demo\n\n![screenshot](screenshot.png)\n\nLive demo: https://demo.example.com\n"
      "\n## Contributing\n\nPull requests are welcome; see CONTRIBUTING.md.\n"
      "\n## License\n\nMIT License.\n"
)


def iso_days_ago(days: int) -> str:
    return (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_user(login: str = "octocat", **overrides):
    user = {
        "login": login,
        "name": "Octo Cat",
        "bio": "Developer building useful open source tools in Python.",
        "avatar_url": "https://avatars.example.com/octocat.png",
        "location": "Ghaziabad, India",
        "blog": "https://octocat.example.com",
        "email": "octo@example.com",
        "twitter_username": "octocat",
        "public_repos": 1,
        "followers": 10,
        "following": 2,
        "created_at": "2020-01-01T00:00:00Z",
    }
    user.update(overrides)
    return user


def make_repo(owner: str = "octocat", **overrides):
    repo = {
        "name": "demo",
        "full_name": f"{owner}/demo",
        "html_url": f"https://github.com/{owner}/demo",
        "description": "A demo project that does useful things with Python.",
        "homepage": "https://demo.example.com",
        "topics": ["python", "cli", "demo"],
        "language": "Python",
        "stargazers_count": 5,
        "forks_count": 1,
        "size": 123,
        "archived": False,
        "fork": False,
        "license": {"key": "mit", "name": "MIT License", "spdx_id": "MIT"},
        "default_branch": "main",
        "pushed_at": iso_days_ago(10),
    }
    repo.update(overrides)
    if "name" in overrides and "full_name" not in overrides:
        repo["full_name"] = f"{owner}/{overrides['name']}"
    if "name" in overrides and "html_url" not in overrides:
        repo["html_url"] = f"https://github.com/{repo['full_name']}"
    return repo


def make_bad_repo(owner: str = "octocat", **overrides):
    defaults = dict(
        name="bad",
        description=None,
        homepage=None,
        topics=[],
        license=None,
        language=None,
        stargazers_count=0,
        pushed_at=iso_days_ago(400),
    )
    defaults.update(overrides)
    return make_repo(owner, **defaults)


def contents_entries(*names, dirs=()):
    return (
        [{"name": name, "type": "file"} for name in names]
        + [{"name": name, "type": "dir"} for name in dirs]
    )


def good_contents(manifest: str = "pyproject.toml"):
    return contents_entries(
        "README.md", "LICENSE", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md",
        "SECURITY.md", ".gitignore", manifest,
        "issue_template.md", "pull_request_template.md",
    )


def encode_readme(text: str):
    return {
        "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
        "encoding": "base64",
        "size": len(text.encode("utf-8")),
    }


class FakeClient:
    """In-memory stand-in for GitHubClient (no network, ever).

    ``errors`` / ``statuses`` map a path (exact match when the key
    starts with ``/``, substring otherwise) to an exception to raise
    or a ``(status, data)`` tuple to return, checked before routing.
    ``readmes`` maps ``owner/repo`` to README text, ``None`` (absent),
    a ``(status, data)`` tuple, or an exception. ``contents`` and
    ``community`` follow the same convention per ``owner/repo``.
    """

    def __init__(
        self,
        *,
        users=None,
        repos=None,
        single_repos=None,
        readmes=None,
        contents=None,
        community=None,
        social=None,
        errors=None,
        statuses=None,
        link_ok=True,
        authenticated=False,
    ):
        self.users = users if users is not None else {"octocat": make_user()}
        if repos is None:
            repos = {"octocat": [make_repo()]}
        elif isinstance(repos, list):
            repos = {"octocat": repos}
        self.repos = repos
        self.single_repos = single_repos or {}
        self.readmes = (
            readmes
            if readmes is not None
            else {
                "octocat/octocat": PROFILE_README,
                "octocat/demo": REPO_README,
            }
        )
        self.contents = contents or {}
        self.community = community or {}
        self.social = social
        self.errors = errors or {}
        self.statuses = statuses or {}
        self.link_ok = link_ok
        self.authenticated = authenticated
        self.request_count = 0
        self.cache_hits = 0
        self.rate_limit = {"limit": 60, "remaining": 55, "reset_at": None}
        self.progress = None
        self.calls = []
        self.paginate_calls = []
        self.head_calls = []

    def _override(self, path):
        for key, exc in self.errors.items():
            if path == key or (not key.startswith("/") and key in path):
                raise exc
        for key, value in self.statuses.items():
            if path == key or (not key.startswith("/") and key in path):
                return value
        return None

    @staticmethod
    def _resolve(value, default):
        if isinstance(value, BaseException):
            raise value
        if isinstance(value, tuple):
            return value
        return default(value)

    def get_json(self, path):
        self.calls.append(path)
        self.request_count += 1
        override = self._override(path)
        if override is not None:
            return override
        parts = [p for p in path.split("?")[0].split("/") if p]
        if len(parts) == 2 and parts[0] == "users":
            user = self.users.get(parts[1])
            if user is None:
                return 404, {"message": "Not Found"}
            return self._resolve(user, lambda u: (200, copy.deepcopy(u)))
        if len(parts) == 3 and parts[0] == "users" and parts[2] == "social_accounts":
            if self.social is not None:
                value = self.social.get(parts[1], [])
                return self._resolve(value, lambda v: (200, copy.deepcopy(v)))
            return 200, [{"url": "https://linkedin.com/in/octo"}]
        if len(parts) >= 3 and parts[0] == "repos":
            full = f"{parts[1]}/{parts[2]}"
            if len(parts) == 3:
                repo = self.single_repos.get(full)
                if repo is None:
                    for repos in self.repos.values():
                        for candidate in repos:
                            if candidate.get("full_name") == full:
                                repo = candidate
                                break
                if repo is None:
                    return 404, {"message": "Not Found"}
                return self._resolve(repo, lambda r: (200, copy.deepcopy(r)))
            if parts[3] == "readme" and len(parts) == 4:
                if full not in self.readmes:
                    return 404, {"message": "Not Found"}
                value = self.readmes[full]
                if value is None:
                    return 404, {"message": "Not Found"}
                return self._resolve(value, lambda t: (200, encode_readme(t)))
            if parts[3] == "contents" and len(parts) == 4:
                if full not in self.contents:
                    return 200, good_contents()
                value = self.contents[full]
                return self._resolve(value, lambda v: (200, copy.deepcopy(v)))
            if parts[3:] == ["community", "profile"]:
                if full not in self.community:
                    return 404, {"message": "Not Found"}
                value = self.community[full]
                return self._resolve(value, lambda v: (200, copy.deepcopy(v)))
        return 404, {"message": "Not Found"}

    def paginate(self, path):
        self.paginate_calls.append(path)
        self.request_count += 1
        override = self._override(path)
        if override is not None:
            status, data = override
            if status == 404:
                raise NotFoundError(f"Not found: {path}")
            return copy.deepcopy(data)
        parts = [p for p in path.split("?")[0].split("/") if p]
        username = parts[1] if len(parts) >= 2 else ""
        if username not in self.repos and username not in self.users:
            raise NotFoundError(f"Not found: {path}")
        return copy.deepcopy(self.repos.get(username, []))

    def head_ok(self, url):
        self.head_calls.append(url)
        self.request_count += 1
        value = self.link_ok
        if callable(value):
            value = value(url)
        elif isinstance(value, dict):
            value = value.get(url, True)
        if isinstance(value, BaseException):
            raise value
        return bool(value)


def sample_result(client=None, target="octocat", **kwargs):
    """A full v2 audit result from the good fixture (deterministic)."""
    from github_doctor.audit import run_audit

    kwargs.setdefault("now", NOW)
    return run_audit(client or FakeClient(), target, **kwargs)


def bad_result(**kwargs):
    """Audit of a sparse profile with one neglected repository."""
    client = FakeClient(
        users={
            "octocat": make_user(
                name=None, bio=None, avatar_url=None, location=None,
                blog=None, email=None, twitter_username=None,
            )
        },
        repos=[make_bad_repo()],
        readmes={"octocat/octocat": None, "octocat/bad": None},
        contents={"octocat/bad": contents_entries("main.py")},
        social={"octocat": []},
    )
    return sample_result(client, **kwargs)


def minimal_result(**overrides):
    """Small hand-built schema-shaped result for renderer edge cases."""
    result = {
        "schema_version": "2.0",
        "scoring_version": "2.0",
        "tool_version": "2.0.0",
        "generated_at": "2026-12-29T00:00:00Z",
        "target": {"type": "user", "username": "octocat", "repo": None},
        "profile": {
            "login": "octocat", "name": "Octo Cat", "bio": "Builds tools.",
            "avatar_url": "https://avatars.example.com/secret-avatar.png",
            "location": None, "website": None, "email": None,
            "twitter": None, "social_links": [], "public_repos": 0,
            "followers": 0, "following": 0, "created_at": None,
            "profile_readme": {
                "exists": False, "assessed": True, "length_chars": 0,
                "sections": {"intro": False, "skills": False,
                             "projects": False, "contact": False},
            },
            "checks": [], "not_assessed": [],
        },
        "score": {
            "value": 42.0, "grade": "D", "coverage": 80.0,
            "categories": [], "potential": {"value": 100.0, "gain": 58.0},
        },
        "repositories": [],
        "portfolio": {"total": 0},
        "recommendations": [],
        "quick_wins": [],
        "roadmap": [],
        "recruiter": {"checklist": []},
        "scan": {"partial": False, "coverage_notes": [], "errors": [],
                 "warnings": []},
    }
    result.update(overrides)
    return result


def check(check_id, category="documentation", status="fail", possible=2.0,
          earned=0.0, severity="medium"):
    return make_check(
        check_id, check_id.replace("_", " ").title(), status, severity,
        f"evidence for {check_id}", f"fix {check_id}", category,
        possible, earned,
    )


def make_rec(rec_id="repo_topics", priority="High", impact=3.0,
             effort="15 minutes", affected=("demo",), category="project_showcase"):
    return {
        "id": rec_id,
        "title": rec_id.replace("_", " ").title(),
        "category": category,
        "severity": "medium",
        "priority": priority,
        "evidence": "evidence",
        "affected_repositories": list(affected),
        "why": "why",
        "fix_steps": ["do it"],
        "effort": effort,
        "potential_impact": impact,
        "confidence": "high",
        "docs_url": None,
    }


class FakeTTY(io.StringIO):
    def isatty(self):
        return True


def run_cli(argv, client=None, env=None, tty=False):
    """Run cli.main capturing stdout/stderr; SystemExit becomes its code.

    ``GITHUB_TOKEN`` / ``NO_COLOR`` / ``TERM`` are scrubbed unless the
    caller passes them via ``env`` so tests are hermetic.
    """
    from github_doctor.cli import main

    out = FakeTTY() if tty else io.StringIO()
    err = io.StringIO()
    with mock.patch.dict(os.environ, {}, clear=False):
        for key in ("GITHUB_TOKEN", "NO_COLOR", "TERM",
                    "GITHUB_DOCTOR_HISTORY_DIR"):
            os.environ.pop(key, None)
        if env:
            os.environ.update(env)
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = main(list(argv), client=client)
            except SystemExit as exc:  # argparse --help/--version/errors
                code = exc.code if isinstance(exc.code, int) else 0
    return code, out.getvalue(), err.getvalue()


class FakeResponse:
    """urllib response stand-in for GitHubClient opener injection."""

    def __init__(self, payload=None, headers=None, status=200, body=None):
        if body is not None:
            self._body = body
        elif payload is not None:
            import json

            self._body = json.dumps(payload).encode("utf-8")
        else:
            self._body = b""
        self.headers = headers or {}
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_error(code, headers=None, url="https://api.github.com/x"):
    return urllib.error.HTTPError(
        url, code, "error", hdrs=headers or {}, fp=io.BytesIO(b"{}")
    )

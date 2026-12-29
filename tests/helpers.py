"""Shared fixtures for github-doctor tests."""

from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 12, 29, tzinfo=timezone.utc)


def make_repo(**overrides):
    repo = {
        "name": "demo",
        "full_name": "octocat/demo",
        "html_url": "https://github.com/octocat/demo",
        "description": "A demo project that does useful things with Python.",
        "homepage": "https://demo.example.com",
        "topics": ["python", "cli", "demo"],
        "language": "Python",
        "stargazers_count": 5,
        "forks_count": 1,
        "size": 123,
        "archived": False,
        "fork": False,
        "license": {"key": "mit", "name": "MIT License"},
        "pushed_at": (NOW - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    repo.update(overrides)
    return repo

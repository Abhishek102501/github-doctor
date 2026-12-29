import io
import json
import unittest
import urllib.error

from github_doctor.client import (
    GitHubClient,
    NetworkError,
    NotFoundError,
    RateLimitError,
)


class FakeResponse:
    def __init__(self, payload, headers=None, status=200):
        self._body = json.dumps(payload).encode() if payload is not None else b""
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


class TestClient(unittest.TestCase):
    def test_list_user_repos_paginates(self):
        pages = [
            FakeResponse(
                [{"name": "a"}],
                headers={
                    "Link": '<https://api.github.com/users/o/repos?page=2>; rel="next", '
                    '<https://api.github.com/users/o/repos?page=2>; rel="last"'
                },
            ),
            FakeResponse([{"name": "b"}]),
        ]
        calls = []

        def opener(request, timeout=None):
            calls.append(request.full_url)
            return pages.pop(0)

        client = GitHubClient(opener=opener)
        repos = client.list_user_repos("octocat")
        self.assertEqual([r["name"] for r in repos], ["a", "b"])
        self.assertEqual(len(calls), 2)
        self.assertIn("per_page=100", calls[0])

    def test_user_not_found(self):
        def opener(request, timeout=None):
            raise http_error(404)

        client = GitHubClient(opener=opener)
        with self.assertRaises(NotFoundError) as ctx:
            client.list_user_repos("no-such-user-xyz")
        self.assertIn("no-such-user-xyz", str(ctx.exception))

    def test_repo_not_found(self):
        def opener(request, timeout=None):
            raise http_error(404)

        client = GitHubClient(opener=opener)
        with self.assertRaises(NotFoundError):
            client.get_repo("octocat", "nope")

    def test_rate_limit_with_reset_time(self):
        def opener(request, timeout=None):
            raise http_error(
                403,
                headers={
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": "1798600000",
                },
            )

        client = GitHubClient(opener=opener)
        with self.assertRaises(RateLimitError) as ctx:
            client.list_user_repos("octocat")
        self.assertIsNotNone(ctx.exception.reset_at)
        self.assertIn("rate limit", str(ctx.exception).lower())
        self.assertIn("GITHUB_TOKEN", str(ctx.exception))

    def test_network_error(self):
        def opener(request, timeout=None):
            raise urllib.error.URLError("connection refused")

        client = GitHubClient(opener=opener)
        with self.assertRaises(NetworkError):
            client.get_repo("octocat", "demo")

    def test_token_sent_as_bearer(self):
        seen = {}

        def opener(request, timeout=None):
            seen.update(request.headers)
            return FakeResponse({"name": "demo"})

        client = GitHubClient(token="secret-token", opener=opener)
        client.get_repo("octocat", "demo")
        self.assertEqual(seen.get("Authorization"), "Bearer secret-token")

    def test_has_readme_true_and_false(self):
        client = GitHubClient(opener=lambda req, timeout=None: FakeResponse({}))
        self.assertTrue(client.has_readme("octocat", "demo"))

        def opener(request, timeout=None):
            raise http_error(404)

        client = GitHubClient(opener=opener)
        self.assertFalse(client.has_readme("octocat", "demo"))

    def test_check_url_ok_and_broken(self):
        client = GitHubClient(
            opener=lambda req, timeout=None: FakeResponse(None, status=200)
        )
        ok, detail = client.check_url("https://example.com")
        self.assertTrue(ok)
        self.assertIn("200", detail)

        def opener(request, timeout=None):
            raise http_error(404, url="https://example.com/gone")

        client = GitHubClient(opener=opener)
        ok, detail = client.check_url("https://example.com/gone")
        self.assertFalse(ok)
        self.assertIn("404", detail)

    def test_check_url_head_fallback_to_get(self):
        methods = []

        def opener(request, timeout=None):
            methods.append(request.get_method())
            if request.get_method() == "HEAD":
                raise http_error(405)
            return FakeResponse(None, status=200)

        client = GitHubClient(opener=opener)
        ok, _ = client.check_url("https://example.com")
        self.assertTrue(ok)
        self.assertEqual(methods, ["HEAD", "GET"])


if __name__ == "__main__":
    unittest.main()

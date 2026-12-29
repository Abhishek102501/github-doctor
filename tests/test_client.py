"""GitHubClient tests: pagination, errors, retries, ETag cache, tokens.

All network access is replaced by an injected opener; sleep is a
recording stub so retry tests are instant.
"""

import json
import os
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from github_doctor.client import GitHubClient
from github_doctor.exceptions import (
    AuthError,
    GitHubDoctorError,
    NetworkError,
    NotFoundError,
    RateLimitError,
)
from tests.helpers import FAKE_TOKEN, FakeResponse, http_error


def scripted_opener(script, calls):
    """Opener returning/raising script items in order, recording requests."""
    items = list(script)

    def opener(request, timeout=None):
        calls.append(request)
        item = items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    return opener


class ClientTestCase(unittest.TestCase):
    def make_client(self, script, calls=None, **kwargs):
        calls = calls if calls is not None else []
        kwargs.setdefault("token", "")  # hermetic: ignore ambient env
        kwargs.setdefault("sleep", lambda _s: None)
        client = GitHubClient(opener=scripted_opener(script, calls), **kwargs)
        return client, calls


class TestPagination(ClientTestCase):
    def test_paginate_follows_next_link(self):
        client, calls = self.make_client([
            FakeResponse(
                [{"name": "a"}],
                headers={
                    "Link": '<https://api.github.com/users/o/repos?page=2>; rel="next", '
                            '<https://api.github.com/users/o/repos?page=2>; rel="last"'
                },
            ),
            FakeResponse([{"name": "b"}]),
        ])
        repos = client.list_user_repos("octocat")
        self.assertEqual([r["name"] for r in repos], ["a", "b"])
        self.assertEqual(len(calls), 2)
        self.assertIn("per_page=100", calls[0].full_url)
        self.assertIn("page=2", calls[1].full_url)
        self.assertEqual(client.request_count, 2)

    def test_paginate_single_page_no_link_header(self):
        client, calls = self.make_client([FakeResponse([{"name": "a"}])])
        self.assertEqual(len(client.paginate("/users/octocat/repos")), 1)
        self.assertEqual(len(calls), 1)

    def test_paginate_404_raises_not_found(self):
        client, _ = self.make_client([http_error(404)])
        with self.assertRaises(NotFoundError):
            client.paginate("/users/nope/repos")

    def test_list_user_repos_404_names_user(self):
        client, _ = self.make_client([http_error(404)])
        with self.assertRaises(NotFoundError) as ctx:
            client.list_user_repos("no-such-user-xyz")
        self.assertIn("no-such-user-xyz", str(ctx.exception))

    def test_paginate_non_list_raises(self):
        client, _ = self.make_client([FakeResponse({"message": "weird"})])
        with self.assertRaises(GitHubDoctorError):
            client.paginate("/users/octocat/repos")

    def test_paginate_server_error_after_retries_raises(self):
        client, calls = self.make_client([http_error(500)] * 3)
        with self.assertRaises(GitHubDoctorError):
            client.paginate("/users/octocat/repos")
        self.assertEqual(len(calls), 3)  # initial + 2 retries


class TestStatusHandling(ClientTestCase):
    def test_get_json_404_is_returned_not_raised(self):
        client, calls = self.make_client([http_error(404)])
        status, data = client.get_json("/users/nope")
        self.assertEqual(status, 404)
        self.assertEqual(len(calls), 1)  # never retried

    def test_get_repo_404_raises(self):
        client, _ = self.make_client([http_error(404)])
        with self.assertRaises(NotFoundError):
            client.get_repo("octocat", "nope")

    def test_403_plain_forbidden_returned_no_retry(self):
        client, calls = self.make_client([
            http_error(403, headers={"X-RateLimit-Remaining": "42"})
        ])
        status, _ = client.get_json("/users/octocat")
        self.assertEqual(status, 403)
        self.assertEqual(len(calls), 1)

    def test_403_rate_limit_raises_no_retry_with_reset(self):
        client, calls = self.make_client([
            http_error(403, headers={
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": "1798600000",
                "X-RateLimit-Limit": "60",
            })
        ])
        with self.assertRaises(RateLimitError) as ctx:
            client.get_json("/users/octocat")
        self.assertEqual(len(calls), 1)  # exhausted limit: never retried
        self.assertIsNotNone(ctx.exception.reset_at)
        self.assertTrue(ctx.exception.reset_at_iso.endswith("Z"))
        self.assertIn("rate limit", str(ctx.exception).lower())
        self.assertIn("GITHUB_TOKEN", str(ctx.exception))  # anonymous hint
        self.assertEqual(client.rate_limit["remaining"], 0)
        self.assertEqual(client.rate_limit["limit"], 60)
        self.assertIsNotNone(client.rate_limit["reset_at"])

    def test_403_secondary_rate_limit_retry_after(self):
        client, calls = self.make_client([
            http_error(403, headers={"Retry-After": "60"})
        ])
        with self.assertRaises(RateLimitError):
            client.get_json("/users/octocat")
        self.assertEqual(len(calls), 1)

    def test_429_is_rate_limit(self):
        client, calls = self.make_client([http_error(429)])
        with self.assertRaises(RateLimitError):
            client.get_json("/users/octocat")
        self.assertEqual(len(calls), 1)

    def test_401_auth_error_no_retry(self):
        client, calls = self.make_client([http_error(401)], token=FAKE_TOKEN)
        with self.assertRaises(AuthError) as ctx:
            client.get_json("/users/octocat")
        self.assertEqual(len(calls), 1)
        self.assertNotIn(FAKE_TOKEN, str(ctx.exception))

    def test_rate_limit_message_omits_token_hint_when_authenticated(self):
        client, _ = self.make_client(
            [http_error(403, headers={"X-RateLimit-Remaining": "0"})],
            token=FAKE_TOKEN,
        )
        with self.assertRaises(RateLimitError) as ctx:
            client.get_json("/users/octocat")
        self.assertNotIn(FAKE_TOKEN, str(ctx.exception))


class TestRetries(ClientTestCase):
    def test_5xx_retried_then_success(self):
        sleeps = []
        client, calls = self.make_client(
            [http_error(502), http_error(500), FakeResponse({"login": "octocat"})],
            sleep=sleeps.append,
        )
        status, data = client.get_json("/users/octocat")
        self.assertEqual((status, data["login"]), (200, "octocat"))
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleeps, [0.5, 1.0])  # exponential backoff

    def test_5xx_exhausted_returns_status(self):
        client, calls = self.make_client([http_error(500)] * 3)
        status, _ = client.get_json("/users/octocat")
        self.assertEqual(status, 500)
        self.assertEqual(len(calls), 3)

    def test_network_error_retried_then_success(self):
        client, calls = self.make_client([
            urllib.error.URLError("connection reset"),
            FakeResponse({"login": "octocat"}),
        ])
        status, _ = client.get_json("/users/octocat")
        self.assertEqual(status, 200)
        self.assertEqual(len(calls), 2)

    def test_network_error_exhausted_raises(self):
        sleeps = []
        client, calls = self.make_client(
            [urllib.error.URLError("connection refused")] * 3,
            sleep=sleeps.append,
        )
        with self.assertRaises(NetworkError):
            client.get_repo("octocat", "demo")
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(sleeps), 2)

    def test_timeout_is_network_error(self):
        client, _ = self.make_client([TimeoutError("timed out")] * 3)
        with self.assertRaises(NetworkError):
            client.get_json("/users/octocat")


class TestHeadersAndToken(ClientTestCase):
    def test_token_sent_as_bearer_with_api_headers(self):
        client, calls = self.make_client(
            [FakeResponse({"name": "demo"})], token=FAKE_TOKEN)
        client.get_repo("octocat", "demo")
        headers = calls[0].headers
        self.assertEqual(headers.get("Authorization"), f"Bearer {FAKE_TOKEN}")
        self.assertEqual(headers.get("Accept"), "application/vnd.github+json")
        self.assertIn("github-doctor/2.0.0", headers.get("User-agent", ""))
        self.assertTrue(client.authenticated)

    def test_anonymous_sends_no_authorization(self):
        client, calls = self.make_client([FakeResponse({})])
        client.get_json("/users/octocat")
        self.assertNotIn("Authorization", calls[0].headers)
        self.assertFalse(client.authenticated)

    def test_token_from_environment(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": FAKE_TOKEN}):
            client, calls = self.make_client([FakeResponse({})], token=None)
            client.get_json("/users/octocat")
        self.assertEqual(
            calls[0].headers.get("Authorization"), f"Bearer {FAKE_TOKEN}")

    def test_explicit_empty_token_overrides_environment(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": FAKE_TOKEN}):
            client, calls = self.make_client([FakeResponse({})], token="")
            client.get_json("/users/octocat")
        self.assertNotIn("Authorization", calls[0].headers)

    def test_check_url_never_sends_token_to_homepage(self):
        client, calls = self.make_client(
            [FakeResponse(None, status=200)], token=FAKE_TOKEN)
        ok, _ = client.check_url("https://demo.example.com")
        self.assertTrue(ok)
        self.assertNotIn("Authorization", calls[0].headers)


class TestCache(ClientTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache_dir = Path(self.tmp.name) / "cache"

    def cached_client(self, script, calls=None, **kwargs):
        kwargs.setdefault("cache_dir", str(self.cache_dir))
        kwargs.setdefault("use_cache", True)
        return self.make_client(script, calls, **kwargs)

    def test_second_request_served_from_cache_within_ttl(self):
        client, calls = self.cached_client([
            FakeResponse({"login": "octocat"}, headers={"ETag": '"abc"'})
        ])
        self.assertEqual(client.get_json("/users/octocat")[0], 200)
        status, data = client.get_json("/users/octocat")
        self.assertEqual((status, data["login"]), (200, "octocat"))
        self.assertEqual(len(calls), 1)  # no second network request
        self.assertEqual(client.cache_hits, 1)

    def test_etag_revalidation_304_serves_cached_body(self):
        client, calls = self.cached_client(
            [
                FakeResponse({"login": "octocat"}, headers={"ETag": '"abc"'}),
                FakeResponse(None, status=304),
            ],
            cache_ttl=0,  # force revalidation
        )
        client.get_json("/users/octocat")
        status, data = client.get_json("/users/octocat")
        self.assertEqual((status, data["login"]), (200, "octocat"))
        self.assertEqual(calls[1].headers.get("If-none-match"), '"abc"')
        self.assertEqual(client.cache_hits, 1)

    def test_cache_ttl_expiry_refetches(self):
        client, calls = self.cached_client([
            FakeResponse({"login": "old"}),
            FakeResponse({"login": "new"}),
        ])
        client.get_json("/users/octocat")
        # Age the cache entry beyond the TTL.
        for path in self.cache_dir.glob("*.json"):
            entry = json.loads(path.read_text())
            entry["fetched_at"] = time.time() - 7200
            path.write_text(json.dumps(entry))
        _, data = client.get_json("/users/octocat")
        self.assertEqual(data["login"], "new")
        self.assertEqual(len(calls), 2)

    def test_corrupted_cache_entry_ignored(self):
        client, calls = self.cached_client([
            FakeResponse({"login": "octocat"}),
            FakeResponse({"login": "octocat"}),
        ], cache_ttl=0)
        client.get_json("/users/octocat")
        for path in self.cache_dir.glob("*.json"):
            path.write_text("{not json!!")
        status, data = client.get_json("/users/octocat")
        self.assertEqual((status, data["login"]), (200, "octocat"))
        self.assertEqual(len(calls), 2)

    def test_cache_disabled_writes_nothing(self):
        client, calls = self.make_client(
            [FakeResponse({}), FakeResponse({})],
            cache_dir=str(self.cache_dir), use_cache=False,
        )
        client.get_json("/users/octocat")
        client.get_json("/users/octocat")
        self.assertEqual(len(calls), 2)
        self.assertFalse(self.cache_dir.exists())

    def test_token_never_stored_in_cache_files(self):
        client, _ = self.cached_client(
            [FakeResponse({"login": "octocat"})], token=FAKE_TOKEN)
        client.get_json("/users/octocat")
        files = list(self.cache_dir.glob("*.json"))
        self.assertEqual(len(files), 1)
        for path in files:
            self.assertNotIn(FAKE_TOKEN, path.read_text())
            self.assertNotIn(FAKE_TOKEN, path.name)

    def test_cache_not_shared_across_tokens(self):
        authed, _ = self.cached_client(
            [FakeResponse({"login": "private-view"})], token=FAKE_TOKEN)
        authed.get_json("/users/octocat")
        anon, calls = self.cached_client([FakeResponse({"login": "public"})])
        _, data = anon.get_json("/users/octocat")
        self.assertEqual(data["login"], "public")  # refetched, not served
        self.assertEqual(len(calls), 1)


class TestLinkChecking(ClientTestCase):
    def test_has_readme_true_and_false(self):
        client, _ = self.make_client([FakeResponse({})])
        self.assertTrue(client.has_readme("octocat", "demo"))
        client, _ = self.make_client([http_error(404)])
        self.assertFalse(client.has_readme("octocat", "demo"))

    def test_check_url_ok_and_broken(self):
        client, _ = self.make_client([FakeResponse(None, status=200)])
        ok, detail = client.check_url("https://example.com")
        self.assertTrue(ok)
        self.assertIn("200", detail)
        client, _ = self.make_client(
            [http_error(404, url="https://example.com/gone")])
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

        client = GitHubClient(token="", opener=opener, sleep=lambda _s: None)
        ok, _ = client.check_url("https://example.com")
        self.assertTrue(ok)
        self.assertEqual(methods, ["HEAD", "GET"])

    def test_check_url_network_failure_is_false_not_raise(self):
        client, _ = self.make_client(
            [urllib.error.URLError("dns failed")])
        ok, _detail = client.check_url("https://example.com")
        self.assertFalse(ok)

    def test_check_url_empty(self):
        client, calls = self.make_client([])
        self.assertEqual(client.check_url(""), (False, "empty URL"))
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()

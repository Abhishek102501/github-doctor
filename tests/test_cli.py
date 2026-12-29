import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout

from github_doctor.cli import main, parse_target
from github_doctor.client import NetworkError, NotFoundError, RateLimitError
from tests.helpers import make_repo


class FakeClient:
    def __init__(self, repos=None, repo=None, readme=True, link=(True, "HTTP 200"),
                 error=None):
        self._repos = repos if repos is not None else [make_repo()]
        self._repo = repo or make_repo()
        self._readme = readme
        self._link = link
        self._error = error
        self.readme_calls = 0
        self.link_calls = 0

    def list_user_repos(self, username):
        if self._error:
            raise self._error
        return list(self._repos)

    def get_repo(self, owner, repo):
        if self._error:
            raise self._error
        return dict(self._repo)

    def has_readme(self, owner, repo):
        self.readme_calls += 1
        return self._readme

    def check_url(self, url):
        self.link_calls += 1
        return self._link


def run(argv, client):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv, client=client)
    return code, out.getvalue(), err.getvalue()


class TestParseTarget(unittest.TestCase):
    def test_user(self):
        self.assertEqual(parse_target("octocat"), ("octocat", None))

    def test_owner_repo(self):
        self.assertEqual(parse_target("octocat/demo"), ("octocat", "demo"))

    def test_invalid(self):
        for bad in ("", "a/b/c", "/"):
            with self.assertRaises(ValueError):
                parse_target(bad)


class TestCli(unittest.TestCase):
    def test_check_user_text(self):
        code, out, _ = run(["check", "octocat"], FakeClient())
        self.assertEqual(code, 0)
        self.assertIn("octocat/demo", out)
        self.assertIn("Summary:", out)

    def test_check_single_repo(self):
        client = FakeClient()
        code, out, _ = run(["check", "octocat/demo"], client)
        self.assertEqual(code, 0)
        self.assertIn("octocat/demo", out)

    def test_single_repo_audited_even_if_fork_and_archived(self):
        client = FakeClient(repo=make_repo(fork=True, archived=True))
        code, out, _ = run(["check", "octocat/demo"], client)
        self.assertEqual(code, 0)
        self.assertIn("octocat/demo", out)

    def test_forks_and_archived_skipped_by_default(self):
        repos = [
            make_repo(),
            make_repo(name="forked", full_name="octocat/forked", fork=True),
            make_repo(name="old", full_name="octocat/old", archived=True),
        ]
        code, out, _ = run(["check", "octocat"], FakeClient(repos=repos))
        self.assertEqual(code, 0)
        self.assertIn("Skipped 2", out)
        self.assertNotIn("octocat/forked", out)

    def test_include_flags(self):
        repos = [
            make_repo(),
            make_repo(name="forked", full_name="octocat/forked", fork=True),
            make_repo(name="old", full_name="octocat/old", archived=True),
        ]
        code, out, _ = run(
            ["check", "octocat", "--include-forks", "--include-archived"],
            FakeClient(repos=repos),
        )
        self.assertEqual(code, 0)
        self.assertIn("octocat/forked", out)
        self.assertIn("octocat/old", out)

    def test_json_output(self):
        code, out, _ = run(["check", "octocat", "--json"], FakeClient())
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["summary"]["total_repos"], 1)

    def test_markdown_output(self):
        code, out, _ = run(["check", "octocat", "--markdown"], FakeClient())
        self.assertEqual(code, 0)
        self.assertIn("# github-doctor report", out)

    def test_skip_readme_avoids_api_calls(self):
        client = FakeClient()
        code, _, _ = run(["check", "octocat", "--skip-readme"], client)
        self.assertEqual(code, 0)
        self.assertEqual(client.readme_calls, 0)

    def test_check_links_flag(self):
        client = FakeClient(link=(False, "HTTP 404"))
        code, out, _ = run(["check", "octocat", "--check-links"], client)
        self.assertEqual(code, 0)
        self.assertEqual(client.link_calls, 1)
        self.assertIn("does not respond", out)

    def test_min_score_pass_and_fail(self):
        code, _, _ = run(["check", "octocat", "--min-score", "50"], FakeClient())
        self.assertEqual(code, 0)
        bad = FakeClient(repos=[make_repo(description=None, topics=[],
                                          homepage=None, license=None)])
        code, _, err = run(["check", "octocat", "--min-score", "90"], bad)
        self.assertEqual(code, 1)
        self.assertIn("below --min-score", err)

    def test_not_found_exit_code(self):
        client = FakeClient(error=NotFoundError("GitHub user 'x' not found."))
        code, _, err = run(["check", "x"], client)
        self.assertEqual(code, 2)
        self.assertIn("not found", err)

    def test_rate_limit_exit_code(self):
        client = FakeClient(error=RateLimitError("GitHub API rate limit exceeded."))
        code, _, err = run(["check", "octocat"], client)
        self.assertEqual(code, 3)
        self.assertIn("rate limit", err)

    def test_network_error_exit_code(self):
        client = FakeClient(error=NetworkError("Network error contacting GitHub"))
        code, _, _ = run(["check", "octocat"], client)
        self.assertEqual(code, 4)

    def test_invalid_target_exit_code(self):
        code, _, err = run(["check", "a/b/c"], FakeClient())
        self.assertEqual(code, 2)
        self.assertIn("Invalid target", err)


if __name__ == "__main__":
    unittest.main()

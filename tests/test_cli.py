"""CLI tests: commands, formats, exit codes, history, token hygiene.

Every scan injects a FakeClient (no network) and points history at a
temp directory (or --no-history) so tests never touch the real home.
"""

import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from github_doctor import __version__
from github_doctor.cli import (
    EXIT_API_ERROR,
    EXIT_MIN_SCORE,
    EXIT_NOT_FOUND,
    EXIT_OK,
    EXIT_OUTPUT_ERROR,
    EXIT_RATE_LIMIT,
    EXIT_USAGE,
    parse_target,
    sanitize_filename_component,
    validate_repo_name,
    validate_username,
)
from github_doctor.exceptions import (
    AuthError,
    GitHubDoctorError,
    NetworkError,
    NotFoundError,
    RateLimitError,
)
from github_doctor.history import list_history, record_scan
from tests.helpers import (
    FAKE_TOKEN,
    PROFILE_README,
    REPO_README,
    FakeClient,
    contents_entries,
    make_bad_repo,
    make_repo,
    make_user,
    minimal_result,
    run_cli,
)

ANSI = "\033["


def bad_client():
    return FakeClient(
        users={"octocat": make_user(
            name=None, bio=None, avatar_url=None, location=None, blog=None,
            email=None, twitter_username=None)},
        repos=[make_bad_repo()],
        readmes={"octocat/octocat": None, "octocat/bad": None},
        contents={"octocat/bad": contents_entries("main.py")},
        social={"octocat": []},
    )


def compare_client():
    return FakeClient(
        users={"octocat": make_user(), "hubot": make_user("hubot", name="Hubot")},
        repos={
            "octocat": [make_repo()],
            "hubot": [make_repo("hubot")],
        },
        readmes={
            "octocat/octocat": PROFILE_README, "octocat/demo": REPO_README,
            "hubot/hubot": PROFILE_README, "hubot/demo": REPO_README,
        },
    )


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.history_dir = self.root / "history"
        self.out_dir = self.root / "reports"
        self.hist = ["--history-dir", str(self.history_dir)]

    def invoke(self, argv, client=None, **kwargs):
        return run_cli(argv, client=client or FakeClient(), **kwargs)

    def check(self, *extra, client=None, **kwargs):
        return self.invoke(
            ["check", "octocat", "--no-history", *extra],
            client=client, **kwargs)


class TestParsingHelpers(unittest.TestCase):
    def test_parse_target(self):
        self.assertEqual(parse_target("octocat"), ("octocat", None))
        self.assertEqual(parse_target("octocat/demo"), ("octocat", "demo"))
        self.assertEqual(parse_target("@octocat/"), ("octocat", None))

    def test_parse_target_invalid(self):
        for bad in ("", "a/b/c", "/", "-x", "x-", "a b",
                    "https://github.com/octocat"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_target(bad)

    def test_validators(self):
        self.assertEqual(validate_username("Abhishek102501"), "Abhishek102501")
        self.assertEqual(validate_repo_name("github-doctor"), "github-doctor")
        with self.assertRaises(ValueError):
            validate_username("no spaces")
        with self.assertRaises(ValueError):
            validate_repo_name("..")

    def test_sanitize_filename_component(self):
        self.assertEqual(sanitize_filename_component("../../etc/passwd"),
                         "etc-passwd")
        self.assertEqual(sanitize_filename_component(""), "target")
        self.assertNotIn("/", sanitize_filename_component("a/b"))
        self.assertLessEqual(len(sanitize_filename_component("x" * 200)), 80)

    def test_exit_code_constants(self):
        self.assertEqual(
            (EXIT_OK, EXIT_MIN_SCORE, EXIT_USAGE, EXIT_NOT_FOUND,
             EXIT_RATE_LIMIT, EXIT_API_ERROR, EXIT_OUTPUT_ERROR),
            (0, 1, 2, 3, 4, 5, 6))


class TestHelpAndVersion(CliTestCase):
    def test_help(self):
        code, out, _ = run_cli(["--help"])
        self.assertEqual(code, 0)
        self.assertIn("usage: github-doctor", out)
        for command in ("check", "repo", "recruiter", "quick-wins",
                        "compare", "history", "version"):
            self.assertIn(command, out)
        self.assertIn("exit codes:", out)

    def test_subcommand_help(self):
        for command in ("check", "repo", "recruiter", "quick-wins",
                        "compare", "history", "version"):
            with self.subTest(command=command):
                code, out, _ = run_cli([command, "--help"])
                self.assertEqual(code, 0)
                self.assertIn(f"usage: github-doctor {command}", out)

    def test_version_command_and_flag(self):
        for argv in (["version"], ["--version"]):
            code, out, _ = run_cli(argv)
            self.assertEqual(code, 0)
            self.assertEqual(out.strip(), f"github-doctor {__version__}")
            self.assertEqual(__version__, "2.0.0")

    def test_no_command_is_usage_error(self):
        code, _, err = run_cli([])
        self.assertEqual(code, 2)
        self.assertIn("usage:", err)

    def test_unknown_command_and_option(self):
        self.assertEqual(run_cli(["frobnicate"])[0], 2)
        self.assertEqual(self.check("--frobnicate")[0], 2)
        self.assertEqual(run_cli(["check"])[0], 2)


class TestCheckCommand(CliTestCase):
    def test_check_user_terminal(self):
        code, out, err = self.check()
        self.assertEqual(code, 0, err)
        self.assertIn("GITHUB DOCTOR", out)
        self.assertIn("Octo Cat (@octocat)", out)
        self.assertIn("Grade A+", out)
        self.assertIn("demo", out)

    def test_check_owner_repo(self):
        code, out, _ = self.invoke(
            ["check", "octocat/demo", "--no-history"])
        self.assertEqual(code, 0)
        self.assertIn("demo", out)

    def test_repo_alias(self):
        code, out, _ = self.invoke(["repo", "octocat/demo", "--no-history"])
        self.assertEqual(code, 0)
        self.assertIn("demo", out)

    def test_repo_alias_requires_owner_repo(self):
        code, _, err = self.invoke(["repo", "octocat", "--no-history"])
        self.assertEqual(code, 2)
        self.assertIn("OWNER/REPO", err)

    def test_at_prefix_and_trailing_slash(self):
        for target in ("@octocat", "octocat/"):
            code, _, _ = self.invoke(["check", target, "--no-history"])
            self.assertEqual(code, 0, target)

    def test_single_repo_fork_archived_still_audited(self):
        client = FakeClient(repos=[make_repo(fork=True, archived=True)])
        code, out, _ = self.invoke(
            ["check", "octocat/demo", "--no-history"], client=client)
        self.assertEqual(code, 0)
        self.assertIn("demo", out)

    def test_forks_archived_skipped_and_include_flags(self):
        repos = [make_repo(), make_repo(name="forked", fork=True),
                 make_repo(name="old", archived=True)]
        code, out, _ = self.check(client=FakeClient(repos=repos))
        self.assertEqual(code, 0)
        self.assertNotIn("forked", out)
        code, out, _ = self.check(
            "--include-forks", "--include-archived", "--top", "10",
            client=FakeClient(repos=repos))
        self.assertEqual(code, 0)
        self.assertIn("forked", out)
        self.assertIn("old", out)

    def test_skip_readme_and_check_links_flags(self):
        client = FakeClient()
        code, _, _ = self.check("--skip-readme", client=client)
        self.assertEqual(code, 0)
        self.assertFalse(any(c.endswith("/readme") for c in client.calls))
        client = FakeClient(link_ok=False)
        code, out, _ = self.check("--check-links", client=client)
        self.assertEqual(code, 0)
        self.assertTrue(client.head_calls)

    def test_invalid_option_values_exit_2(self):
        for extra in (["--top", "-1"], ["--stale-days", "-1"],
                      ["--max-repos", "0"], ["--timeout", "0"],
                      ["--min-score", "101"], ["--min-score", "-1"]):
            with self.subTest(extra=extra):
                code, _, err = self.check(*extra)
                self.assertEqual(code, 2)
                self.assertIn("Error:", err)


class TestOtherCommands(CliTestCase):
    def test_recruiter_terminal_and_formats(self):
        code, out, _ = self.invoke(["recruiter", "octocat", "--no-history"])
        self.assertEqual(code, 0)
        self.assertIn("RECRUITER VIEW", out)
        code, out, _ = self.invoke(
            ["recruiter", "octocat", "--no-history", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["target"]["username"], "octocat")
        code, out, _ = self.invoke(
            ["recruiter", "octocat", "--no-history", "--format", "html"])
        self.assertEqual(code, 0)
        self.assertIn("<!DOCTYPE html>", out)
        code, out, _ = self.invoke(
            ["recruiter", "octocat", "--no-history", "--markdown"])
        self.assertEqual(code, 0)
        self.assertIn("# GitHub Doctor Report", out)

    def test_quick_wins_terminal_and_json(self):
        code, out, _ = self.invoke(
            ["quick-wins", "octocat", "--no-history"], client=bad_client())
        self.assertEqual(code, 0)
        self.assertIn("QUICK WINS", out)
        code, out, _ = self.invoke(
            ["quick-wins", "octocat", "--no-history", "--json"],
            client=bad_client())
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["username"], "octocat")
        self.assertIn("score", payload)
        self.assertTrue(payload["quick_wins"])
        # markdown/html are not quick-wins formats
        code, _, _ = self.invoke(
            ["quick-wins", "octocat", "--format", "markdown"],
            client=bad_client())
        self.assertEqual(code, 2)

    def test_compare_terminal_json_quiet(self):
        client = compare_client()
        code, out, _ = self.invoke(
            ["compare", "octocat", "hubot", "--no-history"], client=client)
        self.assertEqual(code, 0)
        self.assertIn("COMPARISON", out)
        code, out, err = self.invoke(
            ["compare", "octocat", "hubot", "--no-history", "--json"],
            client=compare_client())
        self.assertEqual(code, 0)
        payload = json.loads(out)  # pure JSON on stdout
        self.assertEqual(
            [u["target"]["username"] for u in payload["users"]],
            ["octocat", "hubot"])
        code, out, _ = self.invoke(
            ["compare", "octocat", "hubot", "--no-history", "--quiet"],
            client=compare_client())
        self.assertEqual(code, 0)
        self.assertEqual(len(out.strip().splitlines()), 2)
        self.assertIn("octocat:", out)
        self.assertIn("hubot:", out)

    def test_compare_min_score(self):
        code, _, err = self.invoke(
            ["compare", "octocat", "hubot", "--no-history",
             "--min-score", "99.9"], client=compare_client())
        self.assertEqual(code, 1)
        self.assertIn("below --min-score", err)


class TestFormatsAndOutput(CliTestCase):
    def test_json_pure_stdout(self):
        code, out, err = self.check("--json")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["schema_version"], "2.0")
        self.assertEqual(payload["portfolio"]["total"], 1)
        self.assertEqual(err, "")

    def test_markdown_stdout(self):
        code, out, _ = self.check("--markdown")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("# GitHub Doctor Report — octocat"))

    def test_html_stdout(self):
        code, out, _ = self.check("--format", "html")
        self.assertEqual(code, 0)
        self.assertIn("<!DOCTYPE html>", out)
        self.assertIn("Content-Security-Policy", out)

    def test_format_all_writes_three_files(self):
        code, out, _ = self.check(
            "--format", "all", "--output", str(self.out_dir))
        self.assertEqual(code, 0)
        files = sorted(self.out_dir.iterdir())
        self.assertEqual(
            sorted(f.suffix for f in files), [".html", ".json", ".md"])
        for path in files:
            self.assertIn(str(path), out)  # terminal summary lists paths
            self.assertIn("github-doctor-octocat-", path.name)
        payload = json.loads(
            next(f for f in files if f.suffix == ".json").read_text())
        self.assertEqual(payload["target"]["username"], "octocat")
        self.assertIn("# GitHub Doctor Report",
                      next(f for f in files if f.suffix == ".md").read_text())
        self.assertIn("<!DOCTYPE html>",
                      next(f for f in files if f.suffix == ".html").read_text())

    def test_format_all_quiet_prints_only_paths(self):
        code, out, _ = self.check(
            "--format", "all", "--output", str(self.out_dir), "--quiet")
        self.assertEqual(code, 0)
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 3)
        for line in lines:
            self.assertTrue(Path(line).exists(), line)

    def test_html_output_file(self):
        code, out, _ = self.check(
            "--format", "html", "--output", str(self.out_dir))
        self.assertEqual(code, 0)
        files = list(self.out_dir.glob("*.html"))
        self.assertEqual(len(files), 1)
        self.assertIn(f"Wrote {files[0]}", out)
        self.assertIn("Content-Security-Policy", files[0].read_text())

    def test_terminal_output_file_has_no_ansi(self):
        code, out, _ = self.check("--output", str(self.out_dir), tty=True)
        self.assertEqual(code, 0)
        files = list(self.out_dir.glob("*.txt"))
        self.assertEqual(len(files), 1)
        self.assertNotIn(ANSI, files[0].read_text())

    def test_json_output_file_quiet_path_only(self):
        code, out, _ = self.check(
            "--json", "--output", str(self.out_dir), "--quiet")
        self.assertEqual(code, 0)
        path = Path(out.strip())
        self.assertTrue(path.exists())
        json.loads(path.read_text())

    def test_output_collision_gets_suffix(self):
        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

        with mock.patch("github_doctor.cli.datetime", FixedDateTime):
            self.check("--json", "--output", str(self.out_dir))
            self.check("--json", "--output", str(self.out_dir))
        names = sorted(f.name for f in self.out_dir.iterdir())
        self.assertEqual(len(names), 2)
        self.assertTrue(any(name.endswith("-2.json") for name in names))

    def test_format_conflicts_exit_2(self):
        for extra in (["--format", "json", "--markdown"],
                      ["--json", "--markdown"],
                      ["--format", "html", "--json"],
                      ["--open"],
                      ["--format", "json", "--open"]):
            with self.subTest(extra=extra):
                code, _, err = self.check(*extra)
                self.assertEqual(code, 2)
                self.assertIn("Error:", err)

    def test_redundant_alias_agreeing_with_format_ok(self):
        code, out, _ = self.check("--format", "json", "--json")
        self.assertEqual(code, 0)
        json.loads(out)

    def test_open_html_opens_browser(self):
        with mock.patch("github_doctor.cli.webbrowser.open",
                        return_value=True) as opener:
            code, _, _ = self.check(
                "--format", "html", "--output", str(self.out_dir), "--open")
        self.assertEqual(code, 0)
        opener.assert_called_once()
        self.assertTrue(opener.call_args[0][0].startswith("file://"))

    def test_open_html_without_output_writes_reports_dir(self):
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            with mock.patch("github_doctor.cli.webbrowser.open",
                            return_value=True):
                code, out, _ = self.check("--format", "html", "--open")
        finally:
            os.chdir(cwd)
        self.assertEqual(code, 0)
        self.assertEqual(len(list((self.root / "reports").glob("*.html"))), 1)


class TestExitCodes(CliTestCase):
    def test_invalid_username_and_repo_exit_2_no_api_calls(self):
        for argv in (["check", "a/b/c"], ["check", "-bad"],
                     ["check", "octo cat"], ["check", "octocat/.."],
                     ["recruiter", "bad name"], ["quick-wins", "-x"],
                     ["compare", "octocat", "bad/name"]):
            with self.subTest(argv=argv):
                client = FakeClient()
                code, _, err = self.invoke([*argv, "--no-history"], client=client)
                self.assertEqual(code, 2)
                self.assertEqual(client.calls, [])
                # Leading-dash names are rejected by argparse itself.
                self.assertTrue("Error:" in err or "error:" in err, err)

    def test_not_found_exit_3(self):
        code, _, err = self.invoke(
            ["check", "ghost", "--no-history"],
            client=FakeClient(users={}, repos={}))
        self.assertEqual(code, 3)
        self.assertIn("not found", err)
        code, _, err = self.invoke(["check", "octocat/nope", "--no-history"])
        self.assertEqual(code, 3)
        self.assertIn("not found", err)

    def test_rate_limit_exit_4_with_reset(self):
        reset = datetime(2026, 12, 29, 18, 0, tzinfo=timezone.utc)
        client = FakeClient(errors={
            "/users/octocat": RateLimitError("limit exceeded", reset_at=reset)})
        code, _, err = self.check(client=client)
        self.assertEqual(code, 4)
        self.assertIn("Rate limit resets at", err)
        self.assertIn("GITHUB_TOKEN", err)

    def test_network_and_auth_exit_5(self):
        for exc in (NetworkError("dns failed"), AuthError("bad credentials"),
                    GitHubDoctorError("api exploded")):
            with self.subTest(exc=type(exc).__name__):
                client = FakeClient(errors={"/users/octocat": exc})
                code, _, err = self.check(client=client)
                self.assertEqual(code, 5)
                self.assertIn("Error:", err)

    def test_output_error_exit_6(self):
        blocker = self.root / "a-file"
        blocker.write_text("not a directory")
        code, _, err = self.check(
            "--format", "json", "--output", str(blocker))
        self.assertEqual(code, 6)
        self.assertIn("Error:", err)
        code, _, _ = self.check(
            "--format", "json", "--output", str(blocker / "sub"))
        self.assertEqual(code, 6)

    def test_min_score_pass_and_fail(self):
        code, _, _ = self.check("--min-score", "50")
        self.assertEqual(code, 0)
        code, out, err = self.check("--min-score", "99.9")
        self.assertEqual(code, 1)
        self.assertIn("below --min-score", err)
        self.assertIn("GITHUB DOCTOR", out)  # report still printed

    def test_min_score_fail_json_stdout_stays_pure(self):
        code, out, err = self.check("--json", "--min-score", "99.9")
        self.assertEqual(code, 1)
        json.loads(out)
        self.assertIn("below --min-score", err)


class TestQuietPlainColor(CliTestCase):
    def test_quiet_score_line_only(self):
        code, out, _ = self.check("--quiet")
        self.assertEqual(code, 0)
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^octocat: [\d.]+/100 \(A\+\)$")

    def test_quiet_json_printed_in_full(self):
        code, out, _ = self.check("--quiet", "--json")
        self.assertEqual(code, 0)
        json.loads(out)

    def test_plain_no_ansi_on_tty(self):
        code, out, _ = self.check("--plain", tty=True)
        self.assertEqual(code, 0)
        self.assertNotIn(ANSI, out)
        self.assertIn("[OK]", out)

    def test_color_on_tty(self):
        code, out, _ = self.check(tty=True)
        self.assertEqual(code, 0)
        self.assertIn(ANSI, out)

    def test_no_color_env_and_flag(self):
        code, out, _ = self.check(tty=True, env={"NO_COLOR": "1"})
        self.assertNotIn(ANSI, out)
        code, out, _ = self.check("--no-color", tty=True)
        self.assertNotIn(ANSI, out)
        code, out, _ = self.check(tty=True, env={"TERM": "dumb"})
        self.assertNotIn(ANSI, out)

    def test_verbose_diagnostics_on_stderr(self):
        code, out, err = self.check("--verbose")
        self.assertEqual(code, 0)
        self.assertIn("target=octocat", err)
        self.assertIn("authenticated=False", err)
        self.assertIn("Fix:", out)  # verbose terminal report


class TestHistoryCommand(CliTestCase):
    def test_check_records_history(self):
        code, _, _ = self.invoke(["check", "octocat", *self.hist])
        self.assertEqual(code, 0)
        entries = list_history(history_dir=self.history_dir)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["username"], "octocat")

    def test_no_history_flag_and_non_check_commands_do_not_record(self):
        self.invoke(["check", "octocat", "--no-history", *self.hist])
        self.invoke(["repo", "octocat/demo", *self.hist])
        self.invoke(["recruiter", "octocat", *self.hist])
        self.invoke(["quick-wins", "octocat", *self.hist])
        self.invoke(["compare", "octocat", "hubot", *self.hist],
                 client=compare_client())
        self.assertEqual(list_history(history_dir=self.history_dir), [])

    def test_history_list_and_filter_and_quiet(self):
        self.invoke(["check", "octocat", *self.hist])
        code, out, _ = run_cli(["history", *self.hist])
        self.assertEqual(code, 0)
        self.assertIn("SCAN HISTORY", out)
        self.assertIn("202", out)
        code, out, _ = run_cli(
            ["history", "--username", "octocat", *self.hist])
        self.assertEqual(code, 0)
        self.assertIn("SCAN HISTORY", out)
        code, out, _ = run_cli(["history", "--quiet", *self.hist])
        self.assertEqual((code, out.strip()), (0, "1"))

    def test_history_list_empty(self):
        code, out, _ = run_cli(["history", *self.hist])
        self.assertEqual(code, 0)
        self.assertIn("No previous scans", out)

    def test_history_clear_refused_without_yes(self):
        self.invoke(["check", "octocat", *self.hist])
        code, _, err = run_cli(["history", "--clear", *self.hist])
        self.assertEqual(code, 1)
        self.assertIn("Refusing to clear", err)
        self.assertIn("--yes", err)
        self.assertEqual(len(list_history(history_dir=self.history_dir)), 1)

    def test_history_clear_with_yes(self):
        self.invoke(["check", "octocat", *self.hist])
        code, out, _ = run_cli(["history", "--clear", "--yes", *self.hist])
        self.assertEqual(code, 0)
        self.assertIn("Cleared 1 history entry", out)
        self.assertEqual(list_history(history_dir=self.history_dir), [])

    def test_history_clear_with_username_is_usage_error(self):
        code, _, _ = run_cli(
            ["history", "--clear", "--yes", "--username", "octocat",
             *self.hist])
        self.assertEqual(code, 2)

    def seed_history(self, score=50.0, coverage=95.0, scoring="2.0"):
        data = minimal_result(
            generated_at="2020-01-01T00:00:00Z", scoring_version=scoring,
            score={"value": score, "grade": "C", "coverage": coverage,
                   "categories": [{"id": "documentation", "points": 10.0}],
                   "potential": {"value": 100.0, "gain": 50.0}},
        )
        record_scan(data, history_dir=self.history_dir)

    def test_trend_line_shown_on_next_check(self):
        self.seed_history(score=50.0)
        code, out, _ = self.invoke(["check", "octocat", *self.hist])
        self.assertEqual(code, 0)
        self.assertIn("Trend:", out)
        self.assertIn("points since your previous scan", out)
        self.assertIn("on 2020-01-01", out)

    def test_trend_incompatible_scoring_version_warns_without_delta(self):
        self.seed_history(score=50.0, scoring="1.0")
        code, out, _ = self.invoke(["check", "octocat", *self.hist])
        self.assertEqual(code, 0)
        self.assertIn("Scoring version changed", out)
        self.assertNotIn("points since your previous scan", out)

    def test_trend_coverage_warning(self):
        self.seed_history(score=50.0, coverage=10.0)
        code, out, _ = self.invoke(["check", "octocat", *self.hist])
        self.assertEqual(code, 0)
        self.assertIn("Coverage changed", out)


class TestTokenHygiene(CliTestCase):
    def test_token_absent_from_output_files_and_history(self):
        code, out, err = self.invoke([
            "check", "octocat", "--token", FAKE_TOKEN, "--verbose",
            "--format", "all", "--output", str(self.out_dir), *self.hist,
        ])
        self.assertEqual(code, 0)
        self.assertNotIn(FAKE_TOKEN, out)
        self.assertNotIn(FAKE_TOKEN, err)
        for path in list(self.out_dir.iterdir()) + \
                list(self.history_dir.iterdir()):
            self.assertNotIn(FAKE_TOKEN, path.read_text(), path.name)
            self.assertNotIn(FAKE_TOKEN, path.name)

    def test_token_absent_on_error_paths(self):
        client = FakeClient(errors={"/users/octocat": AuthError("bad token")})
        code, out, err = self.invoke(
            ["check", "octocat", "--token", FAKE_TOKEN, "--verbose",
             "--no-history"], client=client)
        self.assertEqual(code, 5)
        self.assertNotIn(FAKE_TOKEN, out + err)

    def test_env_token_passed_to_client_but_not_printed(self):
        captured = {}

        def factory(**kwargs):
            captured.update(kwargs)
            return FakeClient(authenticated=True)

        with mock.patch("github_doctor.cli.GitHubClient", factory):
            code, out, err = run_cli(
                ["check", "octocat", "--no-history", "--verbose"],
                env={"GITHUB_TOKEN": FAKE_TOKEN})
        self.assertEqual(code, 0)
        self.assertEqual(captured["token"], FAKE_TOKEN)
        self.assertNotIn(FAKE_TOKEN, out + err)
        self.assertIn("authenticated=True", err)

    def test_token_flag_overrides_env_and_client_options(self):
        captured = {}

        def factory(**kwargs):
            captured.update(kwargs)
            return FakeClient()

        with mock.patch("github_doctor.cli.GitHubClient", factory):
            code, _, _ = run_cli(
                ["check", "octocat", "--no-history", "--token", FAKE_TOKEN,
                 "--timeout", "7", "--no-cache",
                 "--cache-dir", str(self.root / "cache")],
                env={"GITHUB_TOKEN": "env-token-should-not-win"})
        self.assertEqual(code, 0)
        self.assertEqual(captured["token"], FAKE_TOKEN)
        self.assertEqual(captured["timeout"], 7)
        self.assertFalse(captured["use_cache"])
        self.assertTrue(captured["cache_dir"].endswith("cache"))


if __name__ == "__main__":
    unittest.main()

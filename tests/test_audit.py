"""Audit orchestration + analyzers tests (fake client, no network)."""

import base64
import json
import unittest
from datetime import timedelta

from github_doctor.analyzers import (
    analyze_repository,
    build_profile,
    decode_readme,
    derive_community,
    detect_project_type,
    needs_community_profile,
    profile_readme_sections,
    readme_meta,
    readme_sections,
)
from github_doctor.audit import audit_repo, grade_for, parse_target, run_audit, summarize
from github_doctor.exceptions import (
    AuthError,
    InvalidTargetError,
    NetworkError,
    NotFoundError,
    RateLimitError,
)
from tests.helpers import (
    NOW,
    PROFILE_README,
    REPO_README,
    FakeClient,
    bad_result,
    contents_entries,
    good_contents,
    iso_days_ago,
    make_bad_repo,
    make_repo,
    make_user,
    sample_result,
)


def checks_by_id(checks):
    return {c["id"]: c for c in checks}


class TestParseTarget(unittest.TestCase):
    def test_user_and_repo(self):
        self.assertEqual(parse_target("octocat"), ("user", "octocat", None))
        self.assertEqual(
            parse_target("octocat/demo"), ("repo", "octocat", "demo"))

    def test_tolerated_forms(self):
        self.assertEqual(parse_target("@octocat")[1], "octocat")
        self.assertEqual(parse_target("octocat/")[1], "octocat")
        self.assertEqual(
            parse_target("https://github.com/octocat/demo"),
            ("repo", "octocat", "demo"))
        self.assertEqual(
            parse_target("github.com/octocat/demo.git"),
            ("repo", "octocat", "demo"))

    def test_invalid_targets_raise_before_any_call(self):
        client = FakeClient()
        for bad in ("", "  ", "a/b/c", "-octocat", "octocat-", "octo--cat",
                    "octo cat", "octocat/..", "x" * 40):
            with self.subTest(bad=bad):
                with self.assertRaises(InvalidTargetError):
                    run_audit(client, bad, now=NOW)
        self.assertEqual(client.calls, [])


class TestRunAuditSchema(unittest.TestCase):
    def test_top_level_schema_keys_and_versions(self):
        result = sample_result()
        self.assertEqual(
            list(result.keys()),
            ["schema_version", "scoring_version", "tool_version",
             "generated_at", "target", "profile", "score", "repositories",
             "portfolio", "recommendations", "quick_wins", "roadmap",
             "recruiter", "scan"],
        )
        self.assertEqual(result["schema_version"], "2.0")
        self.assertEqual(result["scoring_version"], "2.0")
        self.assertEqual(result["tool_version"], "2.0.0")
        self.assertEqual(result["generated_at"], "2026-12-29T00:00:00Z")
        self.assertEqual(
            result["target"],
            {"type": "user", "username": "octocat", "repo": None})

    def test_result_is_json_serializable(self):
        payload = json.dumps(sample_result())
        self.assertEqual(json.loads(payload)["target"]["username"], "octocat")
        json.dumps(bad_result())

    def test_nested_schema_shapes(self):
        result = sample_result()
        self.assertEqual(
            [c["id"] for c in result["score"]["categories"]],
            ["profile_branding", "repository_health", "documentation",
             "project_showcase", "configuration"])
        self.assertEqual(
            sum(c["max_points"] for c in result["score"]["categories"]), 100)
        repo = result["repositories"][0]
        for key in ("name", "full_name", "url", "description", "homepage",
                    "language", "topics", "license", "stars", "forks",
                    "size_kb", "fork", "archived", "default_branch",
                    "pushed_at", "days_since_push", "project_type", "score",
                    "grade", "checks", "documentation", "community",
                    "showcase"):
            self.assertIn(key, repo)
        for check in result["profile"]["checks"] + repo["checks"]:
            self.assertEqual(
                set(check),
                {"id", "label", "status", "severity", "evidence", "fix",
                 "category", "points_possible", "points_earned"})
            self.assertIn(
                check["status"], ("pass", "fail", "warn", "not_assessed"))
            self.assertLessEqual(
                check["points_earned"], check["points_possible"])
        self.assertEqual(len(result["roadmap"]), 7)
        self.assertEqual(
            [d["day"] for d in result["roadmap"]], list(range(1, 8)))
        self.assertTrue(result["recruiter"]["checklist"])

    def test_good_fixture_scores_high(self):
        result = sample_result()
        self.assertGreaterEqual(result["score"]["value"], 90)
        self.assertEqual(result["score"]["grade"], "A+")
        self.assertFalse(result["scan"]["partial"])
        self.assertEqual(result["portfolio"]["total"], 1)
        self.assertEqual(result["repositories"][0]["project_type"], "Python")

    def test_bad_fixture_scores_low_with_recommendations(self):
        result = bad_result()
        self.assertLess(result["score"]["value"], 50)
        self.assertEqual(result["score"]["grade"], "D")
        rec_ids = [r["id"] for r in result["recommendations"]]
        for expected in ("profile_bio", "profile_readme_exists",
                         "repo_description", "repo_readme_exists",
                         "repo_topics", "repo_license"):
            self.assertIn(expected, rec_ids)
        self.assertTrue(result["quick_wins"])

    def test_determinism_two_runs_identical(self):
        first, second = sample_result(), sample_result()
        for key in ("score", "recommendations", "quick_wins", "roadmap",
                    "recruiter", "portfolio", "profile", "repositories"):
            self.assertEqual(first[key], second[key], key)

    def test_scan_bookkeeping(self):
        client = FakeClient()
        result = run_audit(client, "octocat", now=NOW)
        self.assertEqual(result["scan"]["api_requests"], client.request_count)
        self.assertEqual(result["scan"]["rate_limit"]["remaining"], 55)
        self.assertFalse(result["scan"]["authenticated"])
        notes = " ".join(result["scan"]["coverage_notes"])
        self.assertIn("Pinned repositories", notes)


class TestProfileChecks(unittest.TestCase):
    def profile_checks(self, client=None, **kwargs):
        result = sample_result(client, **kwargs)
        return checks_by_id(result["profile"]["checks"]), result

    def test_complete_profile_passes(self):
        checks, result = self.profile_checks()
        for check_id in ("profile_name", "profile_bio", "profile_avatar",
                         "profile_location", "profile_website",
                         "profile_email", "profile_social",
                         "profile_readme_exists", "profile_readme_content"):
            self.assertEqual(checks[check_id]["status"], "pass", check_id)
        self.assertTrue(result["profile"]["profile_readme"]["exists"])
        self.assertEqual(
            result["profile"]["profile_readme"]["sections"],
            {"intro": True, "skills": True, "projects": True,
             "contact": True})

    def test_sparse_profile_fails_and_warns(self):
        checks, _ = self.profile_checks(
            FakeClient(
                users={"octocat": make_user(
                    name=None, bio=None, avatar_url=None, location=None,
                    blog=None, email=None, twitter_username=None)},
                readmes={"octocat/octocat": None, "octocat/demo": REPO_README},
                social={"octocat": []},
            ))
        self.assertEqual(checks["profile_name"]["status"], "fail")
        self.assertEqual(checks["profile_bio"]["status"], "fail")
        self.assertEqual(checks["profile_avatar"]["status"], "warn")
        self.assertEqual(checks["profile_website"]["status"], "warn")
        # Private email is unknowable via the API: not assessed, not failed.
        self.assertEqual(checks["profile_email"]["status"], "not_assessed")
        self.assertEqual(checks["profile_social"]["status"], "warn")
        self.assertEqual(checks["profile_readme_exists"]["status"], "fail")
        self.assertEqual(checks["profile_readme_content"]["status"], "fail")
        self.assertEqual(checks["profile_pinned_repos"]["status"], "not_assessed")
        self.assertEqual(checks["profile_pinned_repos"]["points_possible"], 0)

    def test_short_bio_and_invalid_website_warn(self):
        checks, _ = self.profile_checks(FakeClient(users={
            "octocat": make_user(bio="hi", blog="not-a-url")}))
        self.assertEqual(checks["profile_bio"]["status"], "warn")
        self.assertEqual(checks["profile_website"]["status"], "warn")
        self.assertEqual(checks["profile_website"]["points_earned"], 1)

    def test_profile_readme_placeholder_content_capped(self):
        text = PROFILE_README + "\nTODO: finish this\n"
        checks, _ = self.profile_checks(FakeClient(readmes={
            "octocat/octocat": text, "octocat/demo": REPO_README}))
        content = checks["profile_readme_content"]
        self.assertEqual(content["status"], "warn")
        self.assertLessEqual(content["points_earned"], 1.5)
        self.assertIn("Placeholder", content["evidence"])

    def test_social_fetch_failure_not_assessed(self):
        checks, result = self.profile_checks(FakeClient(
            users={"octocat": make_user(twitter_username=None)},
            statuses={"/users/octocat/social_accounts": (500, {})},
        ))
        self.assertEqual(checks["profile_social"]["status"], "not_assessed")
        self.assertTrue(result["scan"]["partial"])

    def test_build_profile_unassessed(self):
        profile = build_profile({"login": "octocat"}, assessed=False)
        self.assertTrue(all(
            c["status"] == "not_assessed" for c in profile["checks"]))
        self.assertEqual(profile["login"], "octocat")


class TestRepositoryFiltering(unittest.TestCase):
    def three_repos(self):
        return [
            make_repo(),
            make_repo(name="forked", fork=True),
            make_repo(name="old", archived=True),
        ]

    def test_forks_and_archived_excluded_by_default(self):
        result = sample_result(FakeClient(repos=self.three_repos()))
        self.assertEqual(
            [r["name"] for r in result["repositories"]], ["demo"])
        notes = " ".join(result["scan"]["coverage_notes"])
        self.assertIn("Excluded 1 fork", notes)
        self.assertIn("Excluded 1 archived", notes)

    def test_include_flags(self):
        result = sample_result(
            FakeClient(repos=self.three_repos()),
            include_forks=True, include_archived=True)
        self.assertEqual(
            sorted(r["name"] for r in result["repositories"]),
            ["demo", "forked", "old"])
        self.assertEqual(result["portfolio"]["forks"], 1)
        self.assertEqual(result["portfolio"]["archived"], 1)

    def test_zero_repos_still_scores_profile(self):
        result = sample_result(FakeClient(repos=[]))
        self.assertEqual(result["repositories"], [])
        self.assertEqual(result["portfolio"]["total"], 0)
        self.assertGreater(result["score"]["value"], 0)
        categories = {c["id"]: c for c in result["score"]["categories"]}
        self.assertTrue(categories["profile_branding"]["assessed"])
        self.assertFalse(categories["documentation"]["assessed"])
        self.assertIn("No repositories matched",
                      " ".join(result["scan"]["coverage_notes"]))

    def test_all_forks_filtered_to_zero(self):
        repos = [make_repo(name="a", fork=True), make_repo(name="b", fork=True)]
        result = sample_result(FakeClient(repos=repos))
        self.assertEqual(result["repositories"], [])
        self.assertIn("Excluded 2 fork",
                      " ".join(result["scan"]["coverage_notes"]))

    def test_max_repos_keeps_most_recently_pushed(self):
        repos = [
            make_repo(name="stale", pushed_at=iso_days_ago(300)),
            make_repo(name="fresh", pushed_at=iso_days_ago(1)),
            make_repo(name="mid", pushed_at=iso_days_ago(50)),
        ]
        result = sample_result(FakeClient(repos=repos), max_repos=2)
        self.assertEqual(
            [r["name"] for r in result["repositories"]], ["fresh", "mid"])
        self.assertIn("max_repos",
                      " ".join(result["scan"]["coverage_notes"]))

    def test_single_repo_audited_even_if_fork_and_archived(self):
        repo = make_repo(fork=True, archived=True)
        result = sample_result(
            FakeClient(repos=[repo]), target="octocat/demo")
        self.assertEqual(result["target"]["type"], "repo")
        self.assertEqual(len(result["repositories"]), 1)
        self.assertTrue(result["repositories"][0]["fork"])
        self.assertTrue(result["repositories"][0]["archived"])

    def test_repo_mode_owner_profile_missing_is_partial(self):
        client = FakeClient(users={}, repos=[make_repo()])
        result = sample_result(client, target="octocat/demo")
        self.assertTrue(result["scan"]["partial"])
        self.assertTrue(all(
            c["status"] == "not_assessed"
            for c in result["profile"]["checks"]))


class TestAuditErrorsAndPartial(unittest.TestCase):
    def test_user_not_found_raises(self):
        with self.assertRaises(NotFoundError):
            run_audit(FakeClient(users={}, repos={}), "ghost", now=NOW)

    def test_repo_not_found_raises(self):
        with self.assertRaises(NotFoundError):
            run_audit(FakeClient(), "octocat/nope", now=NOW)

    def test_auth_error_propagates(self):
        client = FakeClient(errors={"/users/octocat": AuthError("bad token")})
        with self.assertRaises(AuthError):
            run_audit(client, "octocat", now=NOW)

    def test_rate_limit_on_profile_propagates(self):
        client = FakeClient(
            errors={"/users/octocat": RateLimitError("limit exceeded")})
        with self.assertRaises(RateLimitError):
            run_audit(client, "octocat", now=NOW)

    def test_network_error_on_profile_propagates(self):
        client = FakeClient(
            errors={"/users/octocat": NetworkError("dns failed")})
        with self.assertRaises(NetworkError):
            run_audit(client, "octocat", now=NOW)

    def test_repo_list_failure_is_partial_not_fatal(self):
        client = FakeClient(errors={"repos?per_page": NetworkError("down")})
        result = run_audit(client, "octocat", now=NOW)
        self.assertTrue(result["scan"]["partial"])
        self.assertEqual(result["repositories"], [])
        self.assertTrue(result["scan"]["errors"])
        self.assertGreater(result["score"]["value"], 0)  # profile scored

    def test_contents_failure_mid_scan_partial(self):
        repos = [make_repo(), make_repo(name="two")]
        client = FakeClient(
            repos=repos,
            readmes={"octocat/octocat": PROFILE_README,
                     "octocat/demo": REPO_README, "octocat/two": REPO_README},
            statuses={"/repos/octocat/two/contents": (500, {})},
        )
        result = run_audit(client, "octocat", now=NOW)
        self.assertTrue(result["scan"]["partial"])
        two = next(r for r in result["repositories"] if r["name"] == "two")
        checks = checks_by_id(two["checks"])
        self.assertEqual(checks["repo_gitignore"]["status"], "not_assessed")
        self.assertEqual(checks["repo_manifest"]["status"], "not_assessed")
        demo = next(r for r in result["repositories"] if r["name"] == "demo")
        self.assertEqual(
            checks_by_id(demo["checks"])["repo_gitignore"]["status"], "pass")

    def test_readme_fetch_failure_not_assessed(self):
        client = FakeClient(statuses={"/repos/octocat/demo/readme": (500, {})})
        result = run_audit(client, "octocat", now=NOW)
        checks = checks_by_id(result["repositories"][0]["checks"])
        self.assertEqual(checks["repo_readme_exists"]["status"], "not_assessed")
        self.assertTrue(result["scan"]["partial"])

    def test_rate_limit_mid_scan_stops_optional_calls(self):
        repos = [make_repo(name=f"r{i}") for i in range(4)]
        client = FakeClient(
            repos=repos,
            errors={"/repos/octocat/r0/readme": RateLimitError("limit")},
        )
        result = run_audit(client, "octocat", now=NOW)
        self.assertTrue(result["scan"]["partial"])
        self.assertEqual(len(result["repositories"]), 4)
        readme_calls = [c for c in client.calls if c.endswith("/readme")]
        # Profile README + first repo only; the rest were skipped.
        self.assertEqual(len(readme_calls), 2)
        self.assertIn("rate limit",
                      " ".join(result["scan"]["warnings"]).lower())

    def test_malformed_repo_does_not_crash_audit(self):
        repos = [make_repo(), make_repo(name="broken", topics=123)]
        result = sample_result(FakeClient(repos=repos))
        self.assertTrue(result["scan"]["partial"])
        self.assertEqual(
            [r["name"] for r in result["repositories"]], ["demo"])

    def test_skip_readme_avoids_readme_calls_and_lowers_coverage(self):
        client = FakeClient()
        result = run_audit(client, "octocat", now=NOW, skip_readme=True)
        self.assertFalse(any(c.endswith("/readme") for c in client.calls))
        checks = checks_by_id(result["repositories"][0]["checks"])
        self.assertEqual(checks["repo_readme_exists"]["status"], "not_assessed")
        self.assertLess(
            result["score"]["coverage"], sample_result()["score"]["coverage"])

    def test_check_links_broken_homepage_fails(self):
        client = FakeClient(link_ok=False)
        result = run_audit(client, "octocat", now=NOW, check_links=True)
        checks = checks_by_id(result["repositories"][0]["checks"])
        self.assertEqual(checks["repo_homepage_link"]["status"], "fail")
        profile_checks = checks_by_id(result["profile"]["checks"])
        self.assertEqual(
            profile_checks["profile_website_link"]["status"], "fail")
        self.assertTrue(client.head_calls)

    def test_check_links_off_by_default(self):
        client = FakeClient()
        result = run_audit(client, "octocat", now=NOW)
        self.assertEqual(client.head_calls, [])
        checks = checks_by_id(result["repositories"][0]["checks"])
        self.assertEqual(
            checks["repo_homepage_link"]["status"], "not_assessed")


class TestAnalyzers(unittest.TestCase):
    def analyze(self, repo=None, **kwargs):
        kwargs.setdefault("now", NOW)
        kwargs.setdefault("readme_state", "exists")
        kwargs.setdefault("readme_text", REPO_README)
        kwargs.setdefault("root_entries", good_contents())
        return analyze_repository(repo or make_repo(), **kwargs)

    def test_readme_sections_all_detected(self):
        sections = readme_sections(REPO_README)
        self.assertTrue(all(sections.values()), sections)
        self.assertEqual(
            set(sections),
            {"overview", "features", "tech_stack", "installation", "usage",
             "demo", "contributing", "license"})

    def test_readme_sections_sparse(self):
        sections = readme_sections("# Hi\n\nshort\n")
        self.assertFalse(any(sections.values()))

    def test_profile_readme_sections(self):
        sections = profile_readme_sections(PROFILE_README)
        self.assertTrue(all(sections.values()), sections)
        self.assertFalse(any(profile_readme_sections("hi").values()))

    def test_readme_meta_placeholders_and_links(self):
        meta = readme_meta("TODO replace your-username, see https://x.example.com")
        self.assertTrue(meta["placeholders"])
        self.assertGreaterEqual(meta["link_count"], 1)

    def test_decode_readme_variants(self):
        encoded = base64.b64encode("héllo".encode()).decode()
        self.assertEqual(
            decode_readme({"content": encoded, "encoding": "base64"}),
            "héllo")
        self.assertEqual(
            decode_readme({"content": "plain", "encoding": "utf-8"}), "plain")
        self.assertIsNone(decode_readme({"content": "", "encoding": "base64"}))
        self.assertIsNone(decode_readme(None))
        self.assertIsNone(decode_readme({"nope": 1}))

    def test_project_type_detection(self):
        cases = [
            (make_repo(), ["pyproject.toml"], "Python"),
            (make_repo(language="JavaScript"), ["package.json"], "Node.js"),
            (make_repo(language="JavaScript", topics=["react"]),
             ["package.json"], "React"),
            (make_repo(language="TypeScript", topics=["nextjs"]),
             ["package.json"], "Next.js"),
            (make_repo(language="Java"), ["pom.xml"], "Java"),
            (make_repo(language="Java", description="Spring Boot service app"),
             ["build.gradle"], "Spring Boot"),
            (make_repo(language="Go"), ["go.mod"], "Go"),
            (make_repo(language="Rust"), ["Cargo.toml"], "Rust"),
            (make_repo(language="HTML", name="site"), [], "Static website"),
            (make_repo(language=None, name="octocat.github.io"), [],
             "Static website"),
            (make_repo(language=None), [], "Unknown"),
        ]
        for repo, manifests, expected in cases:
            with self.subTest(expected=expected, manifests=manifests):
                self.assertEqual(
                    detect_project_type(repo, manifests, False), expected)
        self.assertEqual(
            detect_project_type(make_repo(language=None), [], True),
            "Documentation")

    def test_community_files_from_root(self):
        community = derive_community(good_contents(), None)
        for key in ("contributing", "code_of_conduct", "security",
                    "issue_templates", "pr_template", "gitignore"):
            self.assertTrue(community[key], key)
        self.assertFalse(community["workflows"])
        self.assertEqual(community["manifests"], ["pyproject.toml"])
        self.assertFalse(needs_community_profile(good_contents()))

    def test_community_ambiguous_with_github_dir(self):
        entries = contents_entries("README.md", dirs=(".github",))
        self.assertTrue(needs_community_profile(entries))
        community = derive_community(entries, None)
        self.assertIsNone(community["contributing"])
        self.assertIsNone(community["workflows"])
        self.assertFalse(community["gitignore"])

    def test_community_profile_resolves_ambiguity(self):
        entries = contents_entries("README.md", dirs=(".github", "docs"))
        profile = {"files": {
            "contributing": {"url": "x"}, "code_of_conduct": None,
            "issue_template": {"url": "y"}, "pull_request_template": None,
        }}
        community = derive_community(entries, profile)
        self.assertTrue(community["contributing"])
        self.assertFalse(community["code_of_conduct"])
        self.assertTrue(community["issue_templates"])
        self.assertFalse(community["pr_template"])
        # Security policy is not reported by the community profile.
        self.assertIsNone(community["security"])

    def test_empty_repo_checks(self):
        repo = self.analyze(
            make_repo(size=0, default_branch=None),
            readme_state="absent", readme_text=None, root_entries=[])
        checks = checks_by_id(repo["checks"])
        self.assertEqual(checks["repo_not_empty"]["status"], "fail")
        self.assertEqual(checks["repo_not_empty"]["severity"], "critical")
        self.assertEqual(checks["repo_readme_exists"]["status"], "fail")
        self.assertEqual(checks["repo_default_branch"]["status"], "warn")

    def test_tiny_repo_with_readme_not_empty(self):
        repo = self.analyze(make_repo(size=0))
        self.assertEqual(
            checks_by_id(repo["checks"])["repo_not_empty"]["status"], "pass")

    def test_stale_and_archived(self):
        stale = self.analyze(make_repo(pushed_at=iso_days_ago(400)))
        self.assertEqual(
            checks_by_id(stale["checks"])["repo_staleness"]["status"], "warn")
        archived = self.analyze(
            make_repo(archived=True, pushed_at=iso_days_ago(900)))
        checks = checks_by_id(archived["checks"])
        self.assertNotIn("repo_staleness", checks)
        self.assertEqual(checks["repo_archived"]["points_possible"], 0)

    def test_homepage_and_topics_tiers(self):
        checks = checks_by_id(self.analyze(
            make_repo(homepage="not a url", topics=["only"]))["checks"])
        self.assertEqual(checks["repo_homepage"]["status"], "warn")
        self.assertEqual(checks["repo_topics"]["status"], "warn")
        self.assertEqual(checks["repo_topics"]["points_earned"], 1.5)
        checks = checks_by_id(self.analyze(
            make_repo(homepage=None, topics=[]))["checks"])
        self.assertEqual(checks["repo_homepage"]["points_earned"], 0)
        self.assertEqual(checks["repo_topics"]["points_earned"], 0)

    def test_license_variants(self):
        noassertion = make_repo(
            license={"key": "other", "name": "Other", "spdx_id": "NOASSERTION"})
        repo = self.analyze(noassertion)
        self.assertEqual(
            checks_by_id(repo["checks"])["repo_license"]["status"], "warn")
        self.assertIsNone(repo["license"])
        repo = self.analyze(make_repo(license=None))
        self.assertEqual(
            checks_by_id(repo["checks"])["repo_license"]["points_earned"], 0)

    def test_manifest_missing_for_python(self):
        repo = self.analyze(root_entries=contents_entries("README.md"))
        checks = checks_by_id(repo["checks"])
        self.assertEqual(checks["repo_manifest"]["status"], "warn")
        self.assertEqual(checks["repo_gitignore"]["status"], "warn")

    def test_readme_length_tiers(self):
        short = self.analyze(readme_text="# Demo\n\ntiny\n")
        self.assertEqual(
            checks_by_id(short["checks"])["repo_readme_length"]["status"],
            "fail")
        medium = self.analyze(readme_text="# Demo\n\n" + "word " * 40)
        self.assertEqual(
            checks_by_id(medium["checks"])["repo_readme_length"]["status"],
            "warn")


class TestV1CompatibilityShims(unittest.TestCase):
    """v1 audit_repo/summarize survive, but with v2 grades (A+/A/B/C/D)."""

    def audit(self, repo=None, **kwargs):
        kwargs.setdefault("now", NOW)
        kwargs.setdefault("readme_present", True)
        return audit_repo(repo or make_repo(), **kwargs)

    def test_healthy_repo_scores_100_grade_a_plus(self):
        audit = self.audit()
        self.assertEqual(audit.score, 100)
        self.assertEqual(audit.grade, "A+")
        self.assertEqual(audit.findings, [])

    def test_grade_boundaries_v2(self):
        for score, grade in [(100, "A+"), (90, "A+"), (89, "A"), (80, "A"),
                             (79, "B"), (70, "B"), (69, "C"), (50, "C"),
                             (49, "D"), (0, "D")]:
            self.assertEqual(grade_for(score), grade, score)

    def test_findings_and_deductions(self):
        audit = self.audit(
            make_repo(size=0, description=None, homepage=None, topics=[],
                      license=None,
                      pushed_at=(NOW - timedelta(days=999)).strftime(
                          "%Y-%m-%dT%H:%M:%SZ")),
            readme_present=False)
        codes = [f.code for f in audit.findings]
        for code in ("empty", "missing-description", "missing-homepage",
                     "missing-topics", "missing-readme", "missing-license",
                     "stale"):
            self.assertIn(code, codes)
        self.assertEqual(audit.score, 0)
        self.assertEqual(audit.grade, "D")
        for finding in audit.findings:
            self.assertTrue(finding.message)
            self.assertTrue(finding.fix)

    def test_summary(self):
        good = self.audit()
        bad = self.audit(make_repo(name="bad", description=None, topics=[]))
        summary = summarize([good, bad])
        self.assertEqual(summary.total, 2)
        self.assertEqual(summary.healthy, 1)
        self.assertEqual(summary.issue_counts["missing-description"], 1)
        empty = summarize([])
        self.assertEqual((empty.total, empty.average_score), (0, 0.0))


if __name__ == "__main__":
    unittest.main()

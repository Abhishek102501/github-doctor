"""Scoring + models tests: grades, coverage normalisation, potential."""

import unittest
from datetime import datetime, timezone

from github_doctor.models import (
    CATEGORIES,
    days_since,
    is_plausible_url,
    is_valid_repo_name,
    is_valid_username,
    make_check,
    parse_github_datetime,
)
from github_doctor.scoring import compute_score, grade_for, repo_score
from tests.helpers import NOW, check


def repo_with(checks, name="demo"):
    return {"name": name, "checks": checks}


class TestGrades(unittest.TestCase):
    def test_grade_boundaries(self):
        cases = [
            (100, "A+"), (90, "A+"), (89.9, "A"), (80, "A"), (79.9, "B"),
            (70, "B"), (69.9, "C"), (50, "C"), (49.9, "D"), (0, "D"),
        ]
        for score, grade in cases:
            with self.subTest(score=score):
                self.assertEqual(grade_for(score), grade)


class TestComputeScore(unittest.TestCase):
    def test_categories_total_100(self):
        self.assertEqual(sum(m for _l, m in CATEGORIES.values()), 100)
        score = compute_score([], [])
        self.assertEqual(
            [c["id"] for c in score["categories"]], list(CATEGORIES))

    def test_no_data_scores_zero(self):
        score = compute_score([], [])
        self.assertEqual(score["value"], 0.0)
        self.assertEqual(score["grade"], "D")
        self.assertEqual(score["coverage"], 0.0)
        self.assertEqual(score["potential"], {"value": 0.0, "gain": 0.0})
        self.assertTrue(all(not c["assessed"] for c in score["categories"]))

    def test_coverage_normalisation_profile_only(self):
        # Half the profile points earned, nothing else assessed: the
        # headline is 50 (normalised), coverage is only the profile slice.
        profile = [
            check("a", "profile_branding", "pass", 10, 10),
            check("b", "profile_branding", "fail", 10, 0),
        ]
        score = compute_score(profile, [])
        self.assertEqual(score["value"], 50.0)
        self.assertEqual(score["grade"], "C")
        self.assertEqual(score["coverage"], 15.0)

    def test_not_assessed_excluded_from_denominator(self):
        profile = [
            check("a", "profile_branding", "pass", 10, 10),
            check("b", "profile_branding", "not_assessed", 10, 0),
        ]
        score = compute_score(profile, [])
        self.assertEqual(score["value"], 100.0)  # not dragged to 50
        category = score["categories"][0]
        self.assertEqual(category["coverage"], 50.0)
        self.assertEqual(score["coverage"], 7.5)  # 15 * 50%

    def test_zero_repos_repo_categories_unassessed(self):
        profile = [check("a", "profile_branding", "pass", 10, 10)]
        score = compute_score(profile, [])
        for category in score["categories"][1:]:
            self.assertFalse(category["assessed"])
            self.assertEqual(category["points"], 0.0)
            self.assertIn("No repositories", category["evidence"][0])

    def test_repo_count_neutrality(self):
        checks = [check("doc", "documentation", "warn", 10, 5)]
        one = compute_score([], [repo_with(checks)])
        two = compute_score(
            [], [repo_with(checks, "a"), repo_with(list(checks), "b")])
        self.assertEqual(one["value"], two["value"])
        self.assertEqual(one["value"], 50.0)

    def test_per_repo_mean_not_pooled(self):
        # Repo A: 1/1 documentation. Repo B: 0/9. Mean of fractions is
        # 50%, pooled would be 10% — scoring must use the mean so a
        # repo with more checks cannot dominate.
        a = repo_with([check("x", "documentation", "pass", 1, 1)], "a")
        b = repo_with([check("y", "documentation", "fail", 9, 0)], "b")
        score = compute_score([], [a, b])
        self.assertEqual(score["value"], 50.0)

    def test_potential_gain(self):
        profile = [check("a", "profile_branding", "warn", 10, 8)]
        score = compute_score(profile, [])
        self.assertEqual(score["value"], 80.0)
        self.assertEqual(score["potential"]["value"], 100.0)
        self.assertEqual(score["potential"]["gain"], 20.0)

    def test_perfect_score_no_gain(self):
        profile = [check("a", "profile_branding", "pass", 10, 10)]
        score = compute_score(profile, [])
        self.assertEqual(score["potential"]["gain"], 0.0)


class TestRepoScore(unittest.TestCase):
    def test_weighted_by_category_and_normalised(self):
        checks = [
            check("d", "documentation", "pass", 10, 10),       # 25 pts full
            check("c", "configuration", "fail", 10, 0),        # 15 pts zero
            check("p", "profile_branding", "fail", 10, 0),     # excluded
        ]
        # (25 + 0) / (25 + 15) = 62.5
        self.assertEqual(repo_score(checks), 62.5)

    def test_not_assessed_category_excluded(self):
        checks = [
            check("d", "documentation", "pass", 10, 10),
            check("c", "configuration", "not_assessed", 10, 0),
        ]
        self.assertEqual(repo_score(checks), 100.0)

    def test_no_assessed_checks_zero(self):
        self.assertEqual(repo_score([]), 0.0)
        self.assertEqual(
            repo_score([check("d", "documentation", "not_assessed", 5, 0)]),
            0.0)


class TestModels(unittest.TestCase):
    def test_make_check_clamps_points(self):
        c = make_check("x", "X", "pass", "low", "e", "f", "documentation",
                       2, 99)
        self.assertEqual(c["points_earned"], 2)
        c = make_check("x", "X", "fail", "low", "e", "f", "documentation",
                       2, -5)
        self.assertEqual(c["points_earned"], 0)

    def test_make_check_not_assessed_earns_zero(self):
        c = make_check("x", "X", "not_assessed", "info", "e", "f",
                       "documentation", 2, 2)
        self.assertEqual(c["points_earned"], 0)

    def test_make_check_rejects_bad_status_and_severity(self):
        with self.assertRaises(ValueError):
            make_check("x", "X", "bogus", "low", "e", "f", "documentation",
                       1, 0)
        with self.assertRaises(ValueError):
            make_check("x", "X", "pass", "bogus", "e", "f", "documentation",
                       1, 0)

    def test_username_validation(self):
        for good in ("octocat", "a", "Abhishek102501", "a-b-c", "x" * 39):
            self.assertTrue(is_valid_username(good), good)
        for bad in ("", "-a", "a-", "a--b", "a b", "a/b", "x" * 40, None):
            self.assertFalse(is_valid_username(bad), bad)

    def test_repo_name_validation(self):
        for good in ("demo", "my.repo_1-x", ".github"):
            self.assertTrue(is_valid_repo_name(good), good)
        for bad in ("", ".", "..", "a/b", "a b", None):
            self.assertFalse(is_valid_repo_name(bad), bad)

    def test_parse_github_datetime(self):
        parsed = parse_github_datetime("2026-12-29T10:00:00Z")
        self.assertEqual(
            parsed, datetime(2026, 12, 29, 10, tzinfo=timezone.utc))
        self.assertIsNone(parse_github_datetime("not a date"))
        self.assertIsNone(parse_github_datetime(None))
        self.assertEqual(days_since("2026-12-19T00:00:00Z", NOW), 10)
        self.assertIsNone(days_since(None, NOW))

    def test_plausible_url(self):
        for good in ("https://example.com", "http://sub.example.co.in/x?y=1"):
            self.assertTrue(is_plausible_url(good), good)
        for bad in ("", None, "example.com", "javascript:alert(1)",
                    "ftp://example.com", "https://nodot", "https://exa mple.com"):
            self.assertFalse(is_plausible_url(bad), bad)


if __name__ == "__main__":
    unittest.main()

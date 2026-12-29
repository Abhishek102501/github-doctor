"""Recommendations / quick wins / roadmap / recruiter tests."""

import unittest

from github_doctor.recommendations import (
    build_recommendations,
    build_recruiter,
    build_roadmap,
    quick_wins_from,
)
from github_doctor.scoring import compute_score
from tests.helpers import bad_result, check, make_rec, sample_result

PRIORITY_RANK = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1,
                 "Informational": 0}


def repo(name, checks):
    return {"name": name, "checks": checks}


class TestBuildRecommendations(unittest.TestCase):
    def build(self, profile_checks, repos):
        profile = {"checks": profile_checks}
        score = compute_score(profile_checks, repos)
        return build_recommendations(profile, repos, score)

    def test_dedup_across_repos(self):
        repos = [
            repo(name, [check("repo_topics", "project_showcase", "warn", 3, 0)])
            for name in ("zeta", "alpha", "mid")
        ]
        recs = self.build([], repos)
        topics = [r for r in recs if r["id"] == "repo_topics"]
        self.assertEqual(len(topics), 1)
        self.assertEqual(
            topics[0]["affected_repositories"], ["alpha", "mid", "zeta"])
        self.assertIn("3 repositories affected", topics[0]["evidence"])

    def test_readme_sections_grouped_into_one_rec(self):
        checks = [
            check("repo_readme_section_features", "documentation", "warn", 1, 0),
            check("repo_readme_section_usage", "documentation", "warn", 1, 0),
            check("repo_readme_section_demo", "documentation", "warn", 1, 0),
        ]
        recs = self.build([], [repo("demo", checks)])
        grouped = [r for r in recs if r["id"] == "repo_readme_sections"]
        self.assertEqual(len(grouped), 1)
        self.assertIn("Most-missing sections", grouped[0]["evidence"])

    def test_community_files_grouped(self):
        checks = [
            check("community_contributing", "configuration", "warn", 1, 0),
            check("community_security", "configuration", "warn", 0.5, 0),
        ]
        recs = self.build([], [repo("demo", checks)])
        self.assertEqual(
            [r["id"] for r in recs if r["id"] == "community_files"],
            ["community_files"])

    def test_passing_and_not_assessed_checks_produce_no_rec(self):
        repos = [repo("demo", [
            check("repo_topics", "project_showcase", "pass", 3, 3),
            check("repo_license", "configuration", "not_assessed", 3, 0),
        ])]
        recs = self.build([], repos)
        self.assertEqual([r["id"] for r in recs], ["profile_pinned_repos"])

    def test_pinned_repos_informational_reminder_always_present(self):
        recs = self.build([], [])
        self.assertEqual(len(recs), 1)
        pinned = recs[0]
        self.assertEqual(pinned["id"], "profile_pinned_repos")
        self.assertEqual(pinned["priority"], "Informational")
        self.assertEqual(pinned["potential_impact"], 0.0)

    def test_priority_ordering(self):
        result = bad_result()
        recs = result["recommendations"]
        keys = [(-PRIORITY_RANK[r["priority"]], -r["potential_impact"])
                for r in recs]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(recs[-1]["priority"], "Informational")

    def test_rec_shape(self):
        for rec in bad_result()["recommendations"]:
            self.assertEqual(
                set(rec),
                {"id", "title", "category", "severity", "priority",
                 "evidence", "affected_repositories", "why", "fix_steps",
                 "effort", "potential_impact", "confidence", "docs_url"})
            self.assertTrue(rec["title"])
            self.assertTrue(rec["fix_steps"])
            self.assertGreaterEqual(rec["potential_impact"], 0)


class TestQuickWins(unittest.TestCase):
    def test_selection_thresholds(self):
        recs = [
            make_rec("big_easy", impact=3.0, effort="15 minutes"),
            make_rec("small_easy", impact=0.6, effort="30 minutes",
                     affected=("a", "b", "c")),
            make_rec("tiny_easy", impact=0.6, effort="15 minutes",
                     affected=("a",)),          # below impact, few repos
            make_rec("big_hard", impact=9.0, effort="1-2 hours"),
            make_rec("negligible", impact=0.1, effort="15 minutes"),
        ]
        self.assertEqual(
            quick_wins_from(recs), ["big_easy", "small_easy"])

    def test_sorted_by_impact_and_capped(self):
        recs = [make_rec(f"r{i}", impact=float(i)) for i in range(12)]
        wins = quick_wins_from(recs)
        self.assertEqual(len(wins), 8)
        self.assertEqual(wins[0], "r11")

    def test_empty(self):
        self.assertEqual(quick_wins_from([]), [])


class TestRoadmap(unittest.TestCase):
    def test_seven_days_with_titles(self):
        result = bad_result()
        roadmap = result["roadmap"]
        self.assertEqual(len(roadmap), 7)
        self.assertEqual([d["day"] for d in roadmap], list(range(1, 8)))
        for day in roadmap:
            self.assertTrue(day["title"])
            self.assertTrue(day["actions"])

    def test_roadmap_derived_from_recommendations(self):
        recs = [
            make_rec("repo_readme_exists", priority="High",
                     category="documentation"),
            make_rec("profile_bio", priority="Medium",
                     category="profile_branding"),
            make_rec("profile_pinned_repos", priority="Informational",
                     category="profile_branding"),
        ]
        roadmap = build_roadmap(recs, {"top_presentation": ["demo"]}, [])
        all_actions = " ".join(
            action for day in roadmap for action in day["actions"])
        self.assertIn("Repo Readme Exists", all_actions)
        self.assertNotIn("Profile Pinned Repos", all_actions)
        self.assertIn("Pin your strongest projects", all_actions)
        self.assertIn("Re-run github-doctor", roadmap[-1]["actions"][0])

    def test_roadmap_fallbacks_when_nothing_wrong(self):
        roadmap = build_roadmap([], {}, [])
        self.assertEqual(len(roadmap), 7)
        self.assertTrue(all(day["actions"] for day in roadmap))


class TestRecruiter(unittest.TestCase):
    def test_good_profile_checklist(self):
        recruiter = sample_result()["recruiter"]
        statuses = {item["label"]: item["status"]
                    for item in recruiter["checklist"]}
        self.assertEqual(
            statuses["Name and bio explain who you are"], "pass")
        self.assertEqual(
            statuses["Profile README introduces skills and projects"],
            "pass")
        self.assertEqual(recruiter["strongest_projects"], ["demo"])
        self.assertEqual(recruiter["suggested_pins"], ["demo"])
        self.assertEqual(recruiter["missing_context"], [])
        self.assertEqual(recruiter["no_demo"], [])

    def test_bad_profile_checklist(self):
        recruiter = bad_result()["recruiter"]
        statuses = {item["label"]: item["status"]
                    for item in recruiter["checklist"]}
        self.assertEqual(
            statuses["Name and bio explain who you are"], "fail")
        self.assertEqual(
            statuses["Profile README introduces skills and projects"],
            "fail")
        self.assertIn("bad", recruiter["missing_context"])
        self.assertIn("bad", recruiter["no_demo"])
        self.assertTrue(recruiter["top_actions"])

    def test_zero_repos_not_assessed_items(self):
        profile = {"checks": [], "profile_readme": {"assessed": False},
                   "social_links": []}
        portfolio = {"with_description": 0, "documented": 0,
                     "with_license": 0, "original": 0, "top_showcase": []}
        recruiter = build_recruiter(profile, [], portfolio, [])
        statuses = [item["status"] for item in recruiter["checklist"]]
        self.assertIn("not_assessed", statuses)


if __name__ == "__main__":
    unittest.main()

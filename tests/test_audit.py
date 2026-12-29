import unittest
from datetime import timedelta

from github_doctor.audit import audit_repo, grade_for, summarize
from tests.helpers import NOW, make_repo


def codes(audit):
    return [f.code for f in audit.findings]


class TestAuditChecks(unittest.TestCase):
    def audit(self, repo=None, **kwargs):
        kwargs.setdefault("now", NOW)
        kwargs.setdefault("readme_present", True)
        return audit_repo(repo or make_repo(), **kwargs)

    def test_healthy_repo_scores_100(self):
        audit = self.audit()
        self.assertEqual(audit.score, 100)
        self.assertEqual(audit.grade, "A")
        self.assertEqual(audit.findings, [])

    def test_empty_repo(self):
        audit = self.audit(make_repo(size=0), readme_present=False)
        self.assertIn("empty", codes(audit))
        finding = next(f for f in audit.findings if f.code == "empty")
        self.assertEqual(finding.severity, "critical")
        self.assertEqual(finding.deduction, 40)
        self.assertTrue(finding.fix)

    def test_tiny_repo_with_readme_is_not_empty(self):
        audit = self.audit(make_repo(size=0), readme_present=True)
        self.assertNotIn("empty", codes(audit))

    def test_missing_description(self):
        audit = self.audit(make_repo(description=None))
        self.assertIn("missing-description", codes(audit))
        self.assertEqual(audit.score, 85)

    def test_short_description(self):
        audit = self.audit(make_repo(description="cool app"))
        self.assertIn("short-description", codes(audit))
        self.assertNotIn("missing-description", codes(audit))

    def test_missing_homepage(self):
        audit = self.audit(make_repo(homepage=""))
        self.assertIn("missing-homepage", codes(audit))

    def test_broken_homepage_only_when_checked(self):
        unchecked = self.audit()
        self.assertNotIn("broken-homepage", codes(unchecked))
        broken = self.audit(homepage_ok=False, homepage_detail="HTTP 404")
        self.assertIn("broken-homepage", codes(broken))
        ok = self.audit(homepage_ok=True, homepage_detail="HTTP 200")
        self.assertNotIn("broken-homepage", codes(ok))

    def test_missing_topics(self):
        audit = self.audit(make_repo(topics=[]))
        self.assertIn("missing-topics", codes(audit))

    def test_missing_readme(self):
        audit = self.audit(readme_present=False)
        self.assertIn("missing-readme", codes(audit))
        self.assertEqual(audit.score, 80)

    def test_readme_check_skipped_when_none(self):
        audit = self.audit(readme_present=None)
        self.assertNotIn("missing-readme", codes(audit))

    def test_missing_license(self):
        audit = self.audit(make_repo(license=None))
        self.assertIn("missing-license", codes(audit))

    def test_stale_repo(self):
        old = (NOW - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")
        audit = self.audit(make_repo(pushed_at=old))
        self.assertIn("stale", codes(audit))

    def test_stale_threshold_configurable(self):
        old = (NOW - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")
        audit = self.audit(make_repo(pushed_at=old), stale_days=500)
        self.assertNotIn("stale", codes(audit))

    def test_archived_is_info_and_not_stale(self):
        old = (NOW - timedelta(days=900)).strftime("%Y-%m-%dT%H:%M:%SZ")
        audit = self.audit(make_repo(archived=True, pushed_at=old))
        self.assertIn("archived", codes(audit))
        self.assertNotIn("stale", codes(audit))
        self.assertEqual(audit.score, 100)  # info findings do not deduct

    def test_fork_is_info(self):
        audit = self.audit(make_repo(fork=True))
        self.assertIn("fork", codes(audit))
        self.assertEqual(audit.score, 100)

    def test_score_floors_at_zero(self):
        audit = audit_repo(
            make_repo(
                size=0, description=None, homepage=None, topics=[],
                license=None,
                pushed_at=(NOW - timedelta(days=999)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
            ),
            readme_present=False, now=NOW,
        )
        self.assertEqual(audit.score, 0)
        self.assertEqual(audit.grade, "F")

    def test_every_finding_has_fix_and_severity(self):
        audit = audit_repo(
            make_repo(size=0, description=None, homepage=None, topics=[],
                      license=None, archived=True, fork=True),
            readme_present=False, now=NOW,
        )
        for finding in audit.findings:
            self.assertIn(
                finding.severity, ("critical", "error", "warning", "info")
            )
            self.assertTrue(finding.message)
            self.assertTrue(finding.fix)


class TestGradesAndSummary(unittest.TestCase):
    def test_grade_boundaries(self):
        self.assertEqual(grade_for(100), "A")
        self.assertEqual(grade_for(90), "A")
        self.assertEqual(grade_for(89), "B")
        self.assertEqual(grade_for(80), "B")
        self.assertEqual(grade_for(70), "C")
        self.assertEqual(grade_for(60), "D")
        self.assertEqual(grade_for(59), "F")
        self.assertEqual(grade_for(0), "F")

    def test_summary_average_and_counts(self):
        good = audit_repo(make_repo(), readme_present=True, now=NOW)
        bad = audit_repo(
            make_repo(name="bad", full_name="octocat/bad", description=None,
                      topics=[]),
            readme_present=True, now=NOW,
        )
        summary = summarize([good, bad])
        self.assertEqual(summary.total, 2)
        self.assertEqual(summary.average_score, (100 + 75) / 2)
        self.assertEqual(summary.healthy, 1)
        self.assertEqual(summary.issue_counts["missing-description"], 1)
        self.assertEqual(summary.issue_counts["missing-topics"], 1)

    def test_summary_empty(self):
        summary = summarize([])
        self.assertEqual(summary.total, 0)
        self.assertEqual(summary.average_score, 0.0)


if __name__ == "__main__":
    unittest.main()

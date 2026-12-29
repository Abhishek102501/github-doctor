import json
import unittest

from github_doctor.audit import audit_repo, summarize
from github_doctor.report import render_json, render_markdown, render_text
from tests.helpers import NOW, make_repo


def sample():
    good = audit_repo(make_repo(), readme_present=True, now=NOW)
    bad = audit_repo(
        make_repo(name="bad", full_name="octocat/bad", description=None,
                  homepage=None, topics=[], license=None),
        readme_present=False, now=NOW,
    )
    audits = [good, bad]
    return audits, summarize(audits)


class TestReports(unittest.TestCase):
    def test_text_report(self):
        audits, summary = sample()
        text = render_text("octocat", audits, summary, skipped=2)
        self.assertIn("octocat/demo", text)
        self.assertIn("octocat/bad", text)
        self.assertIn("100/100", text)
        self.assertIn("Summary:", text)
        self.assertIn("Skipped 2", text)
        self.assertIn("Fix:", text)
        self.assertIn("Top issues:", text)
        # Worst repo listed first.
        self.assertLess(text.index("octocat/bad"), text.index("octocat/demo"))

    def test_text_report_empty(self):
        text = render_text("octocat", [], summarize([]))
        self.assertIn("No repositories", text)

    def test_json_report_valid_and_complete(self):
        audits, summary = sample()
        payload = json.loads(render_json("octocat", audits, summary, skipped=1))
        self.assertEqual(payload["tool"], "github-doctor")
        self.assertEqual(payload["target"], "octocat")
        self.assertEqual(payload["skipped_repos"], 1)
        self.assertEqual(payload["summary"]["total_repos"], 2)
        self.assertIn("average_score", payload["summary"])
        self.assertIn("issue_counts", payload["summary"])
        self.assertEqual(len(payload["repos"]), 2)
        bad = next(r for r in payload["repos"] if r["name"] == "bad")
        codes = [f["code"] for f in bad["findings"]]
        self.assertIn("missing-readme", codes)
        for finding in bad["findings"]:
            self.assertTrue(finding["fix"])
            self.assertIn("severity", finding)
            self.assertIn("deduction", finding)

    def test_markdown_report(self):
        audits, summary = sample()
        md = render_markdown("octocat", audits, summary)
        self.assertIn("# github-doctor report — octocat", md)
        self.assertIn("| Repo | Score | Grade | Issues |", md)
        self.assertIn("[octocat/demo](https://github.com/octocat/demo)", md)
        self.assertIn("## Findings", md)
        self.assertIn("`missing-readme`", md)
        self.assertIn("## Top issues", md)


if __name__ == "__main__":
    unittest.main()

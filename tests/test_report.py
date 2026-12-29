"""Terminal / JSON / Markdown / compare / history renderer tests."""

import copy
import json
import unittest

from github_doctor.report import (
    render_compare_terminal,
    render_history_terminal,
    render_json,
    render_markdown,
    render_quick_wins_terminal,
    render_recruiter_terminal,
    render_terminal,
)
from tests.helpers import bad_result, minimal_result, sample_result

ANSI = "\033["


class TestTerminal(unittest.TestCase):
    def test_plain_report_contents_no_ansi(self):
        text = render_terminal(sample_result(), color=False, plain=True)
        self.assertNotIn(ANSI, text)
        self.assertIn("GITHUB DOCTOR", text)
        self.assertIn("Diagnose. Improve. Stand Out.", text)
        self.assertIn("Octo Cat (@octocat)", text)
        self.assertIn("Grade A+", text)
        self.assertIn("demo", text)
        self.assertIn("[OK]", text)  # ASCII glyphs in plain mode
        self.assertIn("not a measure of developer skill", text)

    def test_color_report_has_ansi(self):
        text = render_terminal(sample_result(), color=True, plain=False)
        self.assertIn(ANSI, text)
        self.assertIn("✔", text)

    def test_color_disabled_no_ansi_but_unicode_glyphs(self):
        text = render_terminal(sample_result(), color=False, plain=False)
        self.assertNotIn(ANSI, text)
        self.assertIn("✔", text)

    def test_plain_overrides_color(self):
        text = render_terminal(sample_result(), color=True, plain=True)
        self.assertNotIn(ANSI, text)

    def test_verbose_includes_evidence_and_fixes(self):
        text = render_terminal(
            bad_result(), color=False, plain=True, verbose=True)
        self.assertIn("Fix:", text)
        self.assertIn("No description set.", text)

    def test_top_limits_repository_rows(self):
        result = sample_result()
        result["repositories"] = [
            dict(result["repositories"][0], name=f"repo{i}", score=float(i))
            for i in range(6)
        ]
        text = render_terminal(result, color=False, plain=True, top=2)
        self.assertIn("+4 more repositories", text)

    def test_report_paths_listed(self):
        text = render_terminal(
            sample_result(), color=False, plain=True,
            report_paths=["/tmp/a.json", "/tmp/a.html"])
        self.assertIn("/tmp/a.json", text)
        self.assertIn("/tmp/a.html", text)

    def test_empty_result_renders(self):
        for result in ({}, minimal_result()):
            text = render_terminal(result, color=False, plain=True)
            self.assertIn("GITHUB DOCTOR", text)
            self.assertIn("No repositories were assessed", text)

    def test_unicode_preserved(self):
        result = minimal_result()
        result["profile"]["name"] = "अभिषेक दुबे 🚀"
        result["profile"]["bio"] = "Développeur — café ☕"
        text = render_terminal(result, color=False, plain=True)
        self.assertIn("अभिषेक दुबे", text)
        self.assertIn("café", text)

    def test_partial_scan_warnings_shown(self):
        result = minimal_result()
        result["scan"] = {
            "partial": True, "coverage_notes": ["a note"],
            "errors": ["an error"], "warnings": ["a warning"],
        }
        text = render_terminal(result, color=False, plain=True)
        self.assertIn("Partial scan", text)
        self.assertIn("a warning", text)


class TestJsonReport(unittest.TestCase):
    def test_valid_json_roundtrip(self):
        result = sample_result()
        payload = json.loads(render_json(result))
        self.assertEqual(payload["target"]["username"], "octocat")
        self.assertEqual(payload["score"]["value"], result["score"]["value"])

    def test_top_level_key_order_is_schema_order(self):
        result = sample_result()
        shuffled = dict(reversed(list(result.items())))
        payload = json.loads(render_json(shuffled))
        self.assertEqual(
            list(payload.keys()),
            ["schema_version", "scoring_version", "tool_version",
             "generated_at", "target", "profile", "score", "repositories",
             "portfolio", "recommendations", "quick_wins", "roadmap",
             "recruiter", "scan"])

    def test_nested_key_order(self):
        payload = json.loads(render_json(sample_result()))
        self.assertEqual(
            list(payload["score"].keys()),
            ["value", "grade", "coverage", "categories", "potential"])
        self.assertEqual(
            list(payload["target"].keys()), ["type", "username", "repo"])

    def test_unicode_not_escaped_and_trailing_newline(self):
        result = minimal_result()
        result["profile"]["name"] = "café"
        text = render_json(result)
        self.assertIn("café", text)
        self.assertTrue(text.endswith("\n"))

    def test_empty_result(self):
        self.assertEqual(json.loads(render_json({})), {})


class TestMarkdown(unittest.TestCase):
    def test_report_structure_and_tables(self):
        md = render_markdown(sample_result())
        self.assertIn("# GitHub Doctor Report — octocat", md)
        self.assertIn("- **User:** Octo Cat @octocat", md)
        self.assertIn("## Overall score", md)
        self.assertIn("| Category | Points | Max | Coverage | Status |", md)
        self.assertIn(
            "| Repository | Language | Score | Grade | Stars | Top issue |",
            md)
        self.assertIn("[demo](https://github.com/octocat/demo)", md)
        self.assertIn("## 7-day roadmap", md)
        self.assertIn("| Day | Focus | Actions |", md)
        self.assertIn("## Recruiter summary", md)
        self.assertIn("## Limitations and coverage", md)

    def test_pipe_escaping_in_tables_and_text(self):
        result = sample_result()
        result["profile"]["bio"] = "a | b | c"
        result["repositories"][0]["language"] = "Py|thon"
        result["repositories"][0]["description"] = "x | y"
        md = render_markdown(result)
        self.assertIn(r"a \| b \| c", md)
        self.assertIn(r"Py\|thon", md)
        # No unescaped pipe inside the language cell.
        repo_row = next(
            line for line in md.splitlines() if line.startswith("| [demo]"))
        self.assertEqual(repo_row.replace(r"\|", "").count("|"), 7)
        self.assertIn(r"\|", repo_row)

    def test_javascript_url_not_linked(self):
        result = sample_result()
        result["repositories"][0]["url"] = "javascript:alert(1)"
        md = render_markdown(result)
        self.assertNotIn("](javascript:", md)

    def test_empty_result_renders(self):
        md = render_markdown({})
        self.assertIn("# GitHub Doctor Report", md)
        self.assertIn("No repositories were assessed", md)
        md = render_markdown(minimal_result())
        self.assertIn("## Overall score", md)

    def test_unicode_preserved(self):
        result = minimal_result()
        result["profile"]["bio"] = "नमस्ते दुनिया"
        self.assertIn("नमस्ते दुनिया", render_markdown(result))


class TestRecruiterAndQuickWins(unittest.TestCase):
    def test_recruiter_terminal(self):
        text = render_recruiter_terminal(
            sample_result(), color=False, plain=True)
        self.assertIn("RECRUITER VIEW", text)
        self.assertIn("First-impression checklist".upper(), text)
        self.assertIn("demo", text)
        self.assertNotIn(ANSI, text)

    def test_recruiter_empty(self):
        text = render_recruiter_terminal({}, color=False, plain=True)
        self.assertIn("No recruiter-view data", text)

    def test_quick_wins_terminal(self):
        text = render_quick_wins_terminal(
            bad_result(), color=False, plain=True)
        self.assertIn("QUICK WINS", text)
        self.assertIn("effort:", text)

    def test_quick_wins_none(self):
        text = render_quick_wins_terminal(
            minimal_result(), color=False, plain=True)
        self.assertIn("No quick wins identified", text)


class TestCompare(unittest.TestCase):
    def make(self, username, value, coverage):
        result = minimal_result(
            target={"type": "user", "username": username, "repo": None},
            score={"value": value, "grade": "B", "coverage": coverage,
                   "categories": [{
                       "id": "documentation", "label": "Documentation",
                       "points": value / 4, "max_points": 25.0,
                       "assessed": True, "coverage": coverage,
                       "evidence": [],
                   }],
                   "potential": {"value": 100.0, "gain": 0.0}},
            portfolio={"total": 3, "documented": 3},
        )
        return result

    def test_compare_rows_and_leader(self):
        text = render_compare_terminal(
            self.make("alice", 60.0, 90.0), self.make("bob", 80.0, 92.0),
            color=False, plain=True)
        self.assertIn("@ALICE VS @BOB", text)
        self.assertIn("Overall score", text)
        self.assertIn("@bob +20.0", text)
        self.assertIn("stronger on", text)
        self.assertNotIn(ANSI, text)

    def test_compare_coverage_warning(self):
        text = render_compare_terminal(
            self.make("alice", 60.0, 50.0), self.make("bob", 80.0, 95.0),
            color=False, plain=True)
        self.assertIn("Coverage differs by 45 points", text)
        self.assertIn("treat this comparison with caution", text)

    def test_compare_similar_coverage_no_warning(self):
        text = render_compare_terminal(
            self.make("alice", 60.0, 90.0), self.make("bob", 80.0, 95.0),
            color=False, plain=True)
        self.assertNotIn("Coverage differs", text)

    def test_compare_empty_results(self):
        text = render_compare_terminal({}, {}, color=False, plain=True)
        self.assertIn("COMPARISON", text)


class TestHistoryRendering(unittest.TestCase):
    ENTRIES = [  # newest first, as history.list_history returns
        {"username": "octocat", "timestamp": "2026-12-29T00:00:00Z",
         "score": 80.0, "coverage": 90.0, "repo_count": 2,
         "scoring_version": "2.0"},
        {"username": "octocat", "timestamp": "2026-12-01T00:00:00Z",
         "score": 60.0, "coverage": 88.0, "repo_count": 2,
         "scoring_version": "2.0"},
    ]

    def test_history_rows_and_trend_direction(self):
        text = render_history_terminal(
            copy.deepcopy(self.ENTRIES), color=False, plain=True)
        self.assertIn("SCAN HISTORY", text)
        self.assertIn("2026-12-29", text)
        # Trend reads oldest -> newest even though rows are newest-first.
        self.assertIn("Trend: 60.0 -> 80.0 (+20.0, up across 2 scans)", text)
        self.assertNotIn(ANSI, text)

    def test_history_downward_trend(self):
        entries = [dict(self.ENTRIES[0], score=40.0), self.ENTRIES[1]]
        text = render_history_terminal(entries, color=False, plain=True)
        self.assertIn("down across 2 scans", text)

    def test_history_empty(self):
        text = render_history_terminal([], color=False, plain=True)
        self.assertIn("No previous scans recorded yet.", text)

    def test_history_single_entry_no_trend(self):
        text = render_history_terminal(
            [self.ENTRIES[0]], color=False, plain=True)
        self.assertNotIn("Trend:", text)


if __name__ == "__main__":
    unittest.main()

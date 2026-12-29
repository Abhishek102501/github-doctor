"""History store tests: record/list/trend/clear in temp directories."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from github_doctor.history import (
    clear_history,
    default_history_dir,
    list_history,
    record_scan,
    trend_for,
)
from tests.helpers import FAKE_TOKEN, minimal_result

ALLOWED_KEYS = {
    "username", "timestamp", "score", "categories", "coverage",
    "scoring_version", "repo_count", "issue_counts",
}


def result(score=50.0, coverage=90.0, generated="2026-12-29T00:00:00Z",
           username="octocat", scoring="2.0", categories=None):
    data = minimal_result(
        generated_at=generated,
        scoring_version=scoring,
        target={"type": "user", "username": username, "repo": None},
        score={
            "value": score, "grade": "C", "coverage": coverage,
            "categories": categories or [
                {"id": "documentation", "points": 10.0},
                {"id": "profile_branding", "points": 12.0},
            ],
            "potential": {"value": 100.0, "gain": 100.0 - score},
        },
        repositories=[{"name": "demo", "checks": [
            {"id": "repo_topics", "status": "warn"},
            {"id": "repo_license", "status": "pass"},
        ]}],
    )
    return data


class HistoryTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "history"


class TestRecordAndList(HistoryTestCase):
    def test_roundtrip_newest_first(self):
        record_scan(result(score=40, generated="2026-12-01T00:00:00Z"),
                    history_dir=self.dir)
        record_scan(result(score=70, generated="2026-12-29T00:00:00Z"),
                    history_dir=self.dir)
        entries = list_history(history_dir=self.dir)
        self.assertEqual([e["score"] for e in entries], [70, 40])
        self.assertEqual(entries[0]["username"], "octocat")
        self.assertEqual(entries[0]["repo_count"], 1)
        self.assertEqual(entries[0]["issue_counts"], {"repo_topics": 1})
        self.assertIn("path", entries[0])

    def test_stored_keys_exactly_allowed_set(self):
        path = record_scan(result(), history_dir=self.dir)
        stored = json.loads(path.read_text())
        self.assertEqual(set(stored), ALLOWED_KEYS)

    def test_no_token_or_profile_data_stored(self):
        data = result()
        data["token"] = FAKE_TOKEN
        data["profile"]["bio"] = f"bio containing {FAKE_TOKEN}"
        path = record_scan(data, history_dir=self.dir)
        self.assertNotIn(FAKE_TOKEN, path.read_text())
        self.assertNotIn(FAKE_TOKEN, path.name)

    def test_list_filters_by_username(self):
        record_scan(result(username="octocat"), history_dir=self.dir)
        record_scan(result(username="hubot"), history_dir=self.dir)
        self.assertEqual(
            len(list_history(history_dir=self.dir, username="hubot")), 1)
        self.assertEqual(len(list_history(history_dir=self.dir)), 2)

    def test_list_missing_dir_is_empty(self):
        self.assertEqual(list_history(history_dir=self.dir), [])

    def test_corrupt_and_foreign_files_skipped(self):
        record_scan(result(), history_dir=self.dir)
        (self.dir / "broken.json").write_text("{nope")
        (self.dir / "list.json").write_text("[1, 2]")
        (self.dir / "no-timestamp.json").write_text('{"score": 1}')
        (self.dir / "notes.txt").write_text("hello")
        self.assertEqual(len(list_history(history_dir=self.dir)), 1)

    def test_filename_cannot_escape_history_dir(self):
        data = result(username="../../evil")
        path = record_scan(data, history_dir=self.dir)
        self.assertEqual(path.parent, self.dir)
        self.assertTrue(path.exists())

    def test_clear_removes_only_json_entries(self):
        record_scan(result(), history_dir=self.dir)
        record_scan(result(generated="2026-12-28T00:00:00Z"),
                    history_dir=self.dir)
        (self.dir / "keep.txt").write_text("keep")
        self.assertEqual(clear_history(history_dir=self.dir), 2)
        self.assertEqual(list_history(history_dir=self.dir), [])
        self.assertTrue((self.dir / "keep.txt").exists())

    def test_clear_missing_dir_is_zero(self):
        self.assertEqual(clear_history(history_dir=self.dir), 0)

    def test_env_var_overrides_default_dir(self):
        with mock.patch.dict(
                os.environ, {"GITHUB_DOCTOR_HISTORY_DIR": str(self.dir)}):
            self.assertEqual(default_history_dir(), self.dir)
            record_scan(result())
            self.assertEqual(len(list_history()), 1)


class TestTrend(HistoryTestCase):
    def test_no_previous_scan_returns_none(self):
        self.assertIsNone(trend_for(result(), history_dir=self.dir))
        record_scan(result(username="someone-else"), history_dir=self.dir)
        self.assertIsNone(trend_for(result(), history_dir=self.dir))

    def test_same_version_delta_and_categories(self):
        record_scan(
            result(score=50, generated="2026-12-01T00:00:00Z",
                   categories=[{"id": "documentation", "points": 8.0},
                               {"id": "profile_branding", "points": 12.0}]),
            history_dir=self.dir)
        trend = trend_for(
            result(score=65, generated="2026-12-29T00:00:00Z"),
            history_dir=self.dir)
        self.assertEqual(trend["score_delta"], 15.0)
        self.assertEqual(trend["previous_score"], 50)
        self.assertEqual(trend["category_deltas"]["documentation"], 2.0)
        self.assertIsNone(trend["compatibility_warning"])
        self.assertEqual(trend["previous_timestamp"], "2026-12-01T00:00:00Z")

    def test_scoring_version_incompatibility(self):
        record_scan(
            result(score=50, generated="2026-12-01T00:00:00Z",
                   scoring="1.0"),
            history_dir=self.dir)
        trend = trend_for(result(score=65), history_dir=self.dir)
        self.assertIsNone(trend["score_delta"])
        self.assertEqual(trend["category_deltas"], {})
        self.assertIn("Scoring version changed",
                      trend["compatibility_warning"])

    def test_prefers_same_version_over_newer_other_version(self):
        record_scan(result(score=40, generated="2026-11-01T00:00:00Z"),
                    history_dir=self.dir)
        record_scan(result(score=99, generated="2026-12-20T00:00:00Z",
                           scoring="1.0"),
                    history_dir=self.dir)
        trend = trend_for(result(score=60), history_dir=self.dir)
        self.assertEqual(trend["previous_score"], 40)
        self.assertEqual(trend["score_delta"], 20.0)

    def test_coverage_change_warning_but_delta_computed(self):
        record_scan(result(score=50, coverage=60,
                           generated="2026-12-01T00:00:00Z"),
                    history_dir=self.dir)
        trend = trend_for(result(score=55, coverage=95),
                          history_dir=self.dir)
        self.assertEqual(trend["score_delta"], 5.0)
        self.assertIn("Coverage changed", trend["compatibility_warning"])

    def test_same_timestamp_is_not_previous(self):
        record_scan(result(score=50), history_dir=self.dir)
        self.assertIsNone(trend_for(result(score=60), history_dir=self.dir))


if __name__ == "__main__":
    unittest.main()

"""Tests for lessonlog. Run: py test_lessonlog.py"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import lessonlog  # noqa: E402


def run(tmp, *argv):
    return lessonlog.main(["--file", str(tmp), *argv])


class TestLessonlog(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.log = Path(self.dir.name) / "lessons.json"

    def tearDown(self):
        self.dir.cleanup()

    def read(self):
        return json.loads(self.log.read_text(encoding="utf-8"))

    def test_add_then_duplicate_bumps_not_appends(self):
        run(self.log, "add", "never trust defaults", "--system", "ffmpeg")
        for _ in range(28):
            run(self.log, "add", "never trust defaults")
        d = self.read()
        self.assertEqual(len(d["lessons"]), 1)          # the 29x bug, prevented
        self.assertEqual(d["lessons"][0]["occurrences"], 29)

    def test_distinct_lessons_all_kept(self):
        for t in ("a", "b", "c"):
            run(self.log, "add", f"lesson {t}")
        self.assertEqual(len(self.read()["lessons"]), 3)

    def test_check_finds_and_exit_codes(self):
        run(self.log, "add", "quote ffmpeg drawtext text via textfile")
        self.assertEqual(run(self.log, "check", "drawtext"), 0)
        self.assertEqual(run(self.log, "check", "nonexistent-zzz"), 1)

    def test_resolve_refuted_leaves_record_but_not_advice(self):
        run(self.log, "add", "increase MarginV")
        run(self.log, "resolve", "1", "--refuted", "check was invalid")
        e = self.read()["lessons"][0]
        self.assertEqual(e["status"], "refuted")
        self.assertEqual(e["resolution"], "check was invalid")
        # refuted entries don't show in open-only checks
        self.assertEqual(run(self.log, "check", "MarginV", "--open-only"), 1)

    def test_nag_flags_recurring_open_only(self):
        run(self.log, "add", "recurring thing")
        run(self.log, "add", "recurring thing")
        run(self.log, "add", "one-off thing")
        self.assertEqual(run(self.log, "nag", "--min", "2"), 1)  # something hot
        run(self.log, "resolve", "1", "--note", "fixed at last")
        self.assertEqual(run(self.log, "nag", "--min", "2"), 0)  # healthy now

    def test_migrates_adhoc_list_dedupes_and_drops_junk(self):
        legacy = [
            {"id": "LL-001", "lesson": "same text", "date": "2026-05-30"},
            {"id": "LL-002", "lesson": "same text", "date": "2026-06-01"},
            {"id": "LL-003", "rule": "rule-style entry", "date": "2026-06-02"},
            "a stray string note",
        ]
        self.log.write_text(json.dumps(legacy), encoding="utf-8")
        run(self.log, "stats")  # any command triggers migration on load
        run(self.log, "add", "post-migration lesson")
        d = self.read()
        texts = [e["lesson"] for e in d["lessons"]]
        self.assertEqual(len(texts), 3)                 # 2 legacy distinct + 1 new
        self.assertEqual(d["lessons"][0]["occurrences"], 2)

    def test_atomic_save_never_leaves_tmp(self):
        run(self.log, "add", "x")
        self.assertFalse(self.log.with_suffix(".tmp").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)

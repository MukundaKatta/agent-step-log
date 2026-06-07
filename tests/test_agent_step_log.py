"""Tests for agent-step-log.

Uses only the Python standard library ``unittest`` so the suite runs with::

    python3 -m unittest discover -s tests

No third-party test dependencies are required.
"""

import json
import os
import sys
import tempfile
import unittest

# This project uses a ``src/`` layout. Ensure ``src`` is importable so the
# suite runs straight from a clone with no install step (``python3 -m unittest
# discover -s tests``). Harmless if the package is already installed.
_SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from agent_step_log import (  # noqa: E402
    LogSummary,
    StepEntry,
    StepLogger,
    StepStatus,
    read_log,
    summarize_log,
)


class LogBasicsTests(unittest.TestCase):
    def test_log_basic(self):
        log = StepLogger()
        entry = log.log("llm_call", {"model": "claude"})
        self.assertEqual(entry.kind, "llm_call")
        self.assertEqual(entry.status, StepStatus.OK)
        self.assertEqual(entry.step, 1)

    def test_step_increments(self):
        log = StepLogger()
        log.log("a")
        log.log("b")
        self.assertEqual(log.step_count, 2)
        self.assertEqual(log.entries[1].step, 2)

    def test_entries_count(self):
        log = StepLogger()
        log.log("a")
        log.log("b")
        log.log("c")
        self.assertEqual(len(log.entries), 3)

    def test_entries_property_returns_copy(self):
        log = StepLogger()
        log.log("a")
        snapshot = log.entries
        snapshot.clear()
        # mutating the returned list must not affect the logger's own state
        self.assertEqual(len(log.entries), 1)

    def test_default_data_is_empty_dict(self):
        log = StepLogger()
        entry = log.log("a")
        self.assertEqual(entry.data, {})


class StatusTests(unittest.TestCase):
    def test_log_error_status(self):
        log = StepLogger()
        entry = log.log("err", status=StepStatus.ERROR)
        self.assertEqual(entry.status, StepStatus.ERROR)

    def test_log_error_helper(self):
        log = StepLogger()
        entry = log.log_error("tool_call", ValueError("oops"))
        self.assertEqual(entry.status, StepStatus.ERROR)
        self.assertIn("oops", entry.data["error"])
        self.assertEqual(entry.data["error_type"], "ValueError")

    def test_log_error_helper_extra_kwargs(self):
        log = StepLogger()
        entry = log.log_error("tool_call", ValueError("oops"), attempt=3)
        self.assertEqual(entry.data["attempt"], 3)

    def test_by_status(self):
        log = StepLogger()
        log.log("a", status=StepStatus.OK)
        log.log("b", status=StepStatus.ERROR)
        self.assertEqual(len(log.by_status(StepStatus.ERROR)), 1)

    def test_errors_helper(self):
        log = StepLogger()
        log.log("a")
        log.log("b", status=StepStatus.ERROR)
        self.assertEqual(len(log.errors()), 1)

    def test_skipped_status(self):
        log = StepLogger()
        entry = log.log("a", status=StepStatus.SKIPPED)
        self.assertEqual(entry.status, StepStatus.SKIPPED)
        self.assertEqual(log.summary()["statuses"]["skipped"], 1)


class FilterAndSummaryTests(unittest.TestCase):
    def test_by_kind(self):
        log = StepLogger()
        log.log("llm_call")
        log.log("tool_call")
        log.log("llm_call")
        self.assertEqual(len(log.by_kind("llm_call")), 2)

    def test_summary(self):
        log = StepLogger()
        log.log("llm_call")
        log.log("tool_call", status=StepStatus.ERROR)
        s = log.summary()
        self.assertEqual(s["total_steps"], 2)
        self.assertEqual(s["kinds"]["llm_call"], 1)
        self.assertEqual(s["statuses"]["error"], 1)

    def test_clear(self):
        log = StepLogger()
        log.log("a")
        log.clear()
        self.assertEqual(log.step_count, 0)
        self.assertEqual(len(log.entries), 0)


class MetadataTests(unittest.TestCase):
    def test_run_id_attached(self):
        log = StepLogger(run_id="run-123")
        entry = log.log("step")
        self.assertEqual(entry.run_id, "run-123")

    def test_tags_attached(self):
        log = StepLogger(tags=["prod"])
        entry = log.log("step")
        self.assertIn("prod", entry.tags)

    def test_per_log_tags(self):
        log = StepLogger()
        entry = log.log("step", tags=["debug"])
        self.assertIn("debug", entry.tags)

    def test_logger_tags_not_mutated_by_per_log_tags(self):
        log = StepLogger(tags=["prod"])
        log.log("step", tags=["debug"])
        # the second call must not have inherited the first call's per-log tags
        entry = log.log("step")
        self.assertEqual(entry.tags, ["prod"])

    def test_duration_ms(self):
        log = StepLogger()
        entry = log.log("step", duration_ms=42.5)
        self.assertEqual(entry.duration_ms, 42.5)

    def test_timestamp_set(self):
        log = StepLogger()
        entry = log.log("a")
        self.assertGreater(entry.timestamp, 0)


class SerializationTests(unittest.TestCase):
    def test_to_json(self):
        log = StepLogger()
        entry = log.log("step", {"key": "value"})
        j = entry.to_json()
        self.assertIn('"step"', j)
        self.assertIn('"key"', j)
        # must be valid JSON
        json.loads(j)

    def test_to_dict(self):
        log = StepLogger()
        entry = log.log("step", {"x": 1})
        d = entry.to_dict()
        self.assertEqual(d["x"], 1)
        self.assertEqual(d["kind"], "step")

    def test_structural_fields_win_on_collision(self):
        # data keys that collide with structural fields must not corrupt the
        # record: the structural step/kind/status take precedence.
        log = StepLogger()
        entry = log.log("real_kind", {"step": 999, "kind": "fake", "x": 1})
        d = entry.to_dict()
        self.assertEqual(d["step"], 1)
        self.assertEqual(d["kind"], "real_kind")
        self.assertEqual(d["x"], 1)


class FileWriteTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.tmp = self._dir.name

    def test_file_write(self):
        path = os.path.join(self.tmp, "run.jsonl")
        log = StepLogger(path=path)
        log.log("a")
        log.log("b")
        with open(path) as fh:
            lines = fh.readlines()
        self.assertEqual(len(lines), 2)

    def test_file_write_creates_parent_dir(self):
        path = os.path.join(self.tmp, "nested", "deep", "run.jsonl")
        log = StepLogger(path=path)
        log.log("a")
        self.assertTrue(os.path.exists(path))

    def test_file_lines_are_valid_json(self):
        path = os.path.join(self.tmp, "run.jsonl")
        log = StepLogger(path=path)
        log.log("a", {"n": 1})
        log.log("b", {"n": 2})
        with open(path) as fh:
            for line in fh:
                json.loads(line)


class ReadBackTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.tmp = self._dir.name

    def _write_sample(self):
        path = os.path.join(self.tmp, "run.jsonl")
        log = StepLogger(run_id="r1", path=path, tags=["prod"])
        log.log("llm_call", {"model": "claude", "tokens": 200}, duration_ms=12.0)
        log.log("tool_call", {"tool": "search"}, duration_ms=8.0)
        log.log_error("tool_call", TimeoutError("boom"))
        return path

    def test_read_log_roundtrip(self):
        path = self._write_sample()
        entries = read_log(path)
        self.assertEqual(len(entries), 3)
        self.assertIsInstance(entries[0], StepEntry)
        self.assertEqual(entries[0].kind, "llm_call")
        self.assertEqual(entries[0].data, {"model": "claude", "tokens": 200})
        self.assertEqual(entries[0].run_id, "r1")
        self.assertEqual(entries[0].tags, ["prod"])
        self.assertEqual(entries[0].duration_ms, 12.0)
        self.assertEqual(entries[2].status, StepStatus.ERROR)
        self.assertEqual(entries[2].data["error_type"], "TimeoutError")

    def test_read_log_skips_blank_and_bad_lines(self):
        path = os.path.join(self.tmp, "messy.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('{"step": 1, "kind": "a", "status": "ok"}\n')
            fh.write("\n")
            fh.write("not json at all\n")
            fh.write("[1, 2, 3]\n")  # valid json but not a dict
            fh.write('{"step": 2, "kind": "b", "status": "ok"}\n')
        entries = read_log(path)
        self.assertEqual(len(entries), 2)
        self.assertEqual([e.kind for e in entries], ["a", "b"])

    def test_read_log_tolerates_unknown_status(self):
        path = os.path.join(self.tmp, "weird.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('{"step": 1, "kind": "a", "status": "bogus"}\n')
        entries = read_log(path)
        self.assertEqual(entries[0].status, StepStatus.OK)

    def test_summarize_log(self):
        path = self._write_sample()
        s = summarize_log(path)
        self.assertIsInstance(s, LogSummary)
        self.assertEqual(s.total_steps, 3)
        self.assertEqual(s.error_count, 1)
        self.assertEqual(s.kinds, {"llm_call": 1, "tool_call": 2})
        self.assertEqual(s.statuses, {"ok": 2, "error": 1})
        self.assertAlmostEqual(s.total_duration_ms, 20.0)

    def test_summary_to_dict(self):
        path = self._write_sample()
        d = summarize_log(path).to_dict()
        self.assertEqual(d["total_steps"], 3)
        self.assertEqual(d["error_count"], 1)
        # must be JSON serializable
        json.loads(json.dumps(d))


if __name__ == "__main__":
    unittest.main()

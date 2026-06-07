"""Tests for agent-step-log."""

import json

from agent_step_log import StepEntry, StepLogger, StepStatus


def test_log_basic():
    log = StepLogger()
    entry = log.log("llm_call", {"model": "claude"})
    assert entry.kind == "llm_call"
    assert entry.status == StepStatus.OK
    assert entry.step == 1


def test_step_increments():
    log = StepLogger()
    log.log("a")
    log.log("b")
    assert log.step_count == 2
    assert log.entries[1].step == 2


def test_entries_count():
    log = StepLogger()
    log.log("a")
    log.log("b")
    log.log("c")
    assert len(log.entries) == 3


def test_log_error_status():
    log = StepLogger()
    entry = log.log("err", status=StepStatus.ERROR)
    assert entry.status == StepStatus.ERROR


def test_log_error_helper():
    log = StepLogger()
    entry = log.log_error("tool_call", ValueError("oops"))
    assert entry.status == StepStatus.ERROR
    assert "oops" in entry.data["error"]
    assert entry.data["error_type"] == "ValueError"


def test_by_kind():
    log = StepLogger()
    log.log("llm_call")
    log.log("tool_call")
    log.log("llm_call")
    assert len(log.by_kind("llm_call")) == 2


def test_by_status():
    log = StepLogger()
    log.log("a", status=StepStatus.OK)
    log.log("b", status=StepStatus.ERROR)
    assert len(log.by_status(StepStatus.ERROR)) == 1


def test_errors_helper():
    log = StepLogger()
    log.log("a")
    log.log("b", status=StepStatus.ERROR)
    assert len(log.errors()) == 1


def test_summary():
    log = StepLogger()
    log.log("llm_call")
    log.log("tool_call", status=StepStatus.ERROR)
    s = log.summary()
    assert s["total_steps"] == 2
    assert s["kinds"]["llm_call"] == 1
    assert s["statuses"]["error"] == 1


def test_run_id_attached():
    log = StepLogger(run_id="run-123")
    entry = log.log("step")
    assert entry.run_id == "run-123"


def test_tags_attached():
    log = StepLogger(tags=["prod"])
    entry = log.log("step")
    assert "prod" in entry.tags


def test_per_log_tags():
    log = StepLogger()
    entry = log.log("step", tags=["debug"])
    assert "debug" in entry.tags


def test_duration_ms():
    log = StepLogger()
    entry = log.log("step", duration_ms=42.5)
    assert entry.duration_ms == 42.5


def test_to_json():
    log = StepLogger()
    entry = log.log("step", {"key": "value"})
    j = entry.to_json()
    assert '"step"' in j
    assert '"key"' in j


def test_to_dict():
    log = StepLogger()
    entry = log.log("step", {"x": 1})
    d = entry.to_dict()
    assert d["x"] == 1
    assert d["kind"] == "step"


def test_file_write(tmp_path):
    path = str(tmp_path / "run.jsonl")
    log = StepLogger(path=path)
    log.log("a")
    log.log("b")
    lines = open(path).readlines()
    assert len(lines) == 2


def test_clear():
    log = StepLogger()
    log.log("a")
    log.clear()
    assert log.step_count == 0
    assert len(log.entries) == 0


def test_timestamp_set():
    log = StepLogger()
    entry = log.log("a")
    assert entry.timestamp > 0


def test_log_returns_step_entry():
    log = StepLogger()
    entry = log.log("a")
    assert isinstance(entry, StepEntry)


def test_skipped_status():
    log = StepLogger()
    entry = log.log("a", status=StepStatus.SKIPPED)
    assert entry.status == StepStatus.SKIPPED
    assert log.summary()["statuses"]["skipped"] == 1


def test_file_write_is_valid_jsonl(tmp_path):
    path = str(tmp_path / "run.jsonl")
    log = StepLogger(run_id="run-1", path=path)
    log.log("llm_call", {"model": "claude"})
    with open(path, encoding="utf-8") as fh:
        line = fh.readline()
    record = json.loads(line)
    assert record["kind"] == "llm_call"
    assert record["model"] == "claude"
    assert record["run_id"] == "run-1"

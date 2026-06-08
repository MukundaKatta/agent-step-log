"""Tests for agent-step-log."""

import json

import pytest

from agent_step_log import (
    RunLogger,
    Step,
    StepEntry,
    StepLogger,
    StepStatus,
    Summary,
    read_log,
    summarize_log,
)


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


# ---- RunLogger / Step / read_log / summarize_log ----


def test_runlogger_step_writes_one_line_per_step(tmp_path):
    path = tmp_path / "run.jsonl"
    with RunLogger(path, run_id="run-1") as log:
        with log.step("llm_call") as step:
            step.model = "claude"
        with log.step("tool_call") as step:
            step.tool_name = "search"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["name"] == "llm_call"
    assert first["model"] == "claude"
    assert first["run_id"] == "run-1"
    assert first["duration_ms"] >= 0.0


def test_runlogger_generates_run_id(tmp_path):
    with RunLogger(tmp_path / "run.jsonl") as log:
        assert log.run_id  # uuid4 hex auto-generated


def test_runlogger_creates_parent_dir(tmp_path):
    path = tmp_path / "nested" / "deeper" / "run.jsonl"
    with RunLogger(path) as log:
        with log.step("a"):
            pass
    assert path.exists()


def test_runlogger_close_is_idempotent(tmp_path):
    log = RunLogger(tmp_path / "run.jsonl")
    log.close()
    assert log.closed is True
    log.close()  # must not raise
    assert log.closed is True


def test_runlogger_step_after_close_raises(tmp_path):
    log = RunLogger(tmp_path / "run.jsonl")
    log.close()
    with pytest.raises(RuntimeError):
        with log.step("a"):
            pass


def test_runlogger_step_exception_path(tmp_path):
    path = tmp_path / "run.jsonl"
    with RunLogger(path, run_id="run-err") as log:
        with pytest.raises(ValueError):
            with log.step("boom") as step:
                step.model = "claude"
                raise ValueError("kaboom")
        # a successful step after the failing one still gets logged
        with log.step("recover"):
            pass

    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    errored = json.loads(lines[0])
    assert errored["name"] == "boom"
    assert errored["error"] == "ValueError: kaboom"
    assert errored["model"] == "claude"
    assert errored["duration_ms"] >= 0.0
    assert json.loads(lines[1])["error"] is None


def test_runlogger_step_keeps_caller_error(tmp_path):
    path = tmp_path / "run.jsonl"
    with RunLogger(path) as log:
        with pytest.raises(RuntimeError):
            with log.step("explicit") as step:
                step.error = "custom message"
                raise RuntimeError("ignored for error field")
    record = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert record["error"] == "custom message"


def test_read_log_roundtrip(tmp_path):
    path = tmp_path / "run.jsonl"
    with RunLogger(path, run_id="run-1") as log:
        with log.step("llm_call") as step:
            step.cost_usd = 0.01
        with log.step("tool_call") as step:
            step.tool_name = "search"

    steps = read_log(path)
    assert len(steps) == 2
    assert all(isinstance(s, Step) for s in steps)
    assert steps[0].name == "llm_call"
    assert steps[0].cost_usd == 0.01
    assert steps[1].tool_name == "search"
    assert steps[1].run_id == "run-1"


def test_read_log_skips_bad_lines(tmp_path):
    path = tmp_path / "run.jsonl"
    path.write_text(
        '{"name": "ok"}\n'
        "not json at all\n"
        "\n"
        "[1, 2, 3]\n"  # valid json, but not a dict
        '{"name": "ok2"}\n',
        encoding="utf-8",
    )
    steps = read_log(path)
    assert [s.name for s in steps] == ["ok", "ok2"]


def test_read_log_preserves_unknown_fields_in_meta(tmp_path):
    path = tmp_path / "run.jsonl"
    path.write_text('{"name": "x", "weird_field": 7}\n', encoding="utf-8")
    step = read_log(path)[0]
    assert step.meta["weird_field"] == 7


def test_summarize_log_totals(tmp_path):
    path = tmp_path / "run.jsonl"
    with RunLogger(path) as log:
        with log.step("llm_call") as step:
            step.cost_usd = 0.02
        with log.step("llm_call") as step:
            step.cost_usd = 0.03
        with pytest.raises(ValueError):
            with log.step("tool_call"):
                raise ValueError("fail")

    summary = summarize_log(path)
    assert isinstance(summary, Summary)
    assert summary.step_count == 3
    assert summary.total_cost_usd == pytest.approx(0.05)
    assert summary.by_step_name == {"llm_call": 2, "tool_call": 1}
    assert summary.error_count == 1
    assert summary.total_duration_ms >= 0.0


def test_summarize_empty_log(tmp_path):
    path = tmp_path / "run.jsonl"
    path.write_text("", encoding="utf-8")
    summary = summarize_log(path)
    assert summary.step_count == 0
    assert summary.total_cost_usd == 0.0
    assert summary.error_count == 0
    assert summary.by_step_name == {}

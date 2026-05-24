"""Tests for agent_step_log.StepLogger and helpers."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from unittest import mock

import pytest

from agent_step_log import (
    Step,
    StepLogger,
    Summary,
    read_log,
    summarize_log,
)

# ---------- helpers ----------


def _read_lines(path: Path) -> list[dict]:
    raw = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in raw if line.strip()]


# ---------- basic writing ----------


def test_writes_one_jsonl_line_per_step(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    log = StepLogger(p)
    with log.step("plan") as step:
        step.output = "hello"
    with log.step("act") as step:
        step.output = "world"
    log.close()
    lines = _read_lines(p)
    assert len(lines) == 2
    assert lines[0]["name"] == "plan"
    assert lines[1]["name"] == "act"


def test_each_line_is_valid_json(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    with StepLogger(p) as log:
        for i in range(5):
            with log.step(f"step-{i}") as step:
                step.cost_usd = 0.01 * i
    text = p.read_text(encoding="utf-8")
    for line in text.splitlines():
        if not line.strip():
            continue
        # must round-trip through json.loads cleanly
        obj = json.loads(line)
        assert isinstance(obj, dict)
        assert "name" in obj
        assert "duration_ms" in obj
        assert "started_at" in obj


def test_duration_ms_is_populated_and_reasonable(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    with StepLogger(p) as log, log.step("sleep") as step:
        time.sleep(0.05)
        step.output = "ok"
    line = _read_lines(p)[0]
    # 50ms +/- generous slop for slow CI
    assert 30.0 <= line["duration_ms"] <= 5000.0


def test_started_at_is_iso8601_utc(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    with StepLogger(p) as log, log.step("x"):
        pass
    line = _read_lines(p)[0]
    # 2026-05-24T12:34:56.123456Z
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$", line["started_at"])


# ---------- exception handling ----------


def test_exception_is_captured_and_reraised(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    log = StepLogger(p)
    with pytest.raises(ValueError, match="boom"), log.step("fail") as step:
        step.input = "bad"
        raise ValueError("boom")
    log.close()
    line = _read_lines(p)[0]
    assert line["name"] == "fail"
    assert line["input"] == "bad"
    assert line["error"] == "ValueError: boom"
    # duration should still be set
    assert line["duration_ms"] >= 0.0


def test_explicit_error_field_is_not_overwritten(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    log = StepLogger(p)
    with pytest.raises(RuntimeError), log.step("custom") as step:
        step.error = "operator-set"
        raise RuntimeError("ignored-by-us")
    log.close()
    line = _read_lines(p)[0]
    assert line["error"] == "operator-set"


# ---------- run_id ----------


def test_run_id_is_stable_per_logger_instance(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    log = StepLogger(p)
    rid = log.run_id
    with log.step("a"):
        pass
    with log.step("b"):
        pass
    log.close()
    lines = _read_lines(p)
    assert lines[0]["run_id"] == rid
    assert lines[1]["run_id"] == rid


def test_run_id_can_be_supplied(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    log = StepLogger(p, run_id="run-xyz")
    assert log.run_id == "run-xyz"
    with log.step("a"):
        pass
    log.close()
    assert _read_lines(p)[0]["run_id"] == "run-xyz"


def test_run_id_auto_generated_when_missing(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    log = StepLogger(p)
    assert log.run_id
    # uuid4 hex is 32 chars
    assert len(log.run_id) == 32
    log.close()


# ---------- fsync ----------


def test_fsync_true_invokes_os_fsync(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    log = StepLogger(p, fsync=True)
    with mock.patch("agent_step_log.logger.os.fsync") as m_fsync:
        with log.step("a"):
            pass
        # at least the per-step write fsync was issued
        assert m_fsync.call_count >= 1
    log.close()


def test_fsync_false_does_not_invoke_os_fsync(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    log = StepLogger(p, fsync=False)
    with mock.patch("agent_step_log.logger.os.fsync") as m_fsync:
        with log.step("a"):
            pass
        log.close()
        m_fsync.assert_not_called()


def test_fsync_swallows_unsupported_target(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    log = StepLogger(p, fsync=True)
    with mock.patch(
        "agent_step_log.logger.os.fsync", side_effect=OSError("not a real fd")
    ):
        # should not raise out to caller
        with log.step("a"):
            pass
        log.close()


# ---------- read_log / round-trip ----------


def test_read_log_round_trips(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    with StepLogger(p, run_id="r1") as log:
        with log.step("plan") as step:
            step.input = "hi"
            step.output = "hello"
            step.cost_usd = 0.001
            step.model = "claude-sonnet-4.6"
            step.tokens_in = 100
            step.tokens_out = 50
        with log.step("act") as step:
            step.tool_name = "search"
            step.tool_args = {"q": "weather"}
            step.tool_output = "sunny"
            step.cost_usd = 0.0
    steps = read_log(p)
    assert len(steps) == 2
    assert all(isinstance(s, Step) for s in steps)
    assert steps[0].name == "plan"
    assert steps[0].input == "hi"
    assert steps[0].cost_usd == 0.001
    assert steps[0].model == "claude-sonnet-4.6"
    assert steps[0].run_id == "r1"
    assert steps[1].tool_args == {"q": "weather"}


def test_read_log_handles_blank_and_garbage_lines(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    p.write_text(
        '{"name": "ok", "duration_ms": 1.0}\n'
        "\n"
        "not-json-at-all\n"
        '{"name": "ok2", "duration_ms": 2.0}\n',
        encoding="utf-8",
    )
    steps = read_log(p)
    assert [s.name for s in steps] == ["ok", "ok2"]


def test_read_log_expands_user_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    target = tmp_path / "run.jsonl"
    target.write_text('{"name": "ok", "duration_ms": 1.0}\n', encoding="utf-8")
    steps = read_log("~/run.jsonl")
    assert steps[0].name == "ok"


# ---------- summarize_log ----------


def test_summarize_log_totals(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    with StepLogger(p) as log:
        with log.step("plan") as step:
            step.cost_usd = 0.01
        with log.step("act") as step:
            step.cost_usd = 0.02
        with log.step("act") as step:
            step.cost_usd = 0.03
    summary = summarize_log(p)
    assert isinstance(summary, Summary)
    assert summary.step_count == 3
    assert summary.total_cost_usd == pytest.approx(0.06)
    assert summary.total_duration_ms > 0.0
    assert summary.by_step_name == {"plan": 1, "act": 2}
    assert summary.error_count == 0


def test_summarize_log_counts_errors(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    log = StepLogger(p)
    with log.step("ok") as step:
        step.cost_usd = 0.005
    with pytest.raises(ValueError), log.step("bad"):
        raise ValueError("nope")
    with pytest.raises(KeyError), log.step("bad2"):
        raise KeyError("alsofail")
    log.close()
    summary = summarize_log(p)
    assert summary.step_count == 3
    assert summary.error_count == 2


def test_summarize_log_ignores_missing_cost(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    with StepLogger(p) as log:
        with log.step("plan"):
            pass  # cost_usd left as None
        with log.step("act") as step:
            step.cost_usd = 0.04
    summary = summarize_log(p)
    assert summary.total_cost_usd == pytest.approx(0.04)


# ---------- custom meta ----------


def test_custom_meta_is_preserved(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    with StepLogger(p) as log, log.step("plan") as step:
        step.meta["session_id"] = "abc"
        step.meta["nested"] = {"a": 1, "b": [1, 2, 3]}
    line = _read_lines(p)[0]
    assert line["meta"]["session_id"] == "abc"
    assert line["meta"]["nested"] == {"a": 1, "b": [1, 2, 3]}
    # round-trip through read_log
    steps = read_log(p)
    assert steps[0].meta["session_id"] == "abc"


def test_unknown_fields_in_file_land_in_meta(tmp_path: Path) -> None:
    """Forward-compat: a future field can still be read into Step.meta."""
    p = tmp_path / "run.jsonl"
    p.write_text(
        '{"name": "x", "duration_ms": 1.0, "future_field": 42, "meta": {"k": "v"}}\n',
        encoding="utf-8",
    )
    steps = read_log(p)
    assert steps[0].name == "x"
    assert steps[0].meta == {"k": "v", "future_field": 42}


# ---------- path handling ----------


def test_path_expansion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    log = StepLogger("~/run.jsonl")
    assert log.path == tmp_path / "run.jsonl"
    with log.step("a"):
        pass
    log.close()
    assert (tmp_path / "run.jsonl").exists()


def test_creates_parent_directory(tmp_path: Path) -> None:
    nested = tmp_path / "deep" / "nested" / "run.jsonl"
    assert not nested.parent.exists()
    log = StepLogger(nested)
    with log.step("a"):
        pass
    log.close()
    assert nested.exists()


def test_appends_to_existing_file(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    p.write_text('{"name": "preexisting", "duration_ms": 0.0}\n', encoding="utf-8")
    log = StepLogger(p)
    with log.step("new"):
        pass
    log.close()
    lines = _read_lines(p)
    assert [line["name"] for line in lines] == ["preexisting", "new"]


# ---------- lifecycle ----------


def test_logger_context_manager_closes_file(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    with StepLogger(p) as log:
        with log.step("a"):
            pass
        assert not log.closed
    assert log.closed


def test_step_on_closed_logger_raises(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    log = StepLogger(p)
    log.close()
    with pytest.raises(RuntimeError), log.step("a"):
        pass


def test_close_is_idempotent(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    log = StepLogger(p)
    log.close()
    log.close()  # should not raise


# ---------- multiple steps + nested context manager ----------


def test_many_sequential_steps(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"
    with StepLogger(p) as log:
        for i in range(20):
            with log.step("loop") as step:
                step.meta["i"] = i
    lines = _read_lines(p)
    assert len(lines) == 20
    assert [line["meta"]["i"] for line in lines] == list(range(20))


def test_nested_logger_then_step_then_assertions(tmp_path: Path) -> None:
    """Logger as outer CM, step as inner CM. Tail of the file should be
    flushed and readable while the outer logger is still open."""
    p = tmp_path / "run.jsonl"
    with StepLogger(p) as log:
        with log.step("first") as step:
            step.output = "ok"
        # readable mid-run
        partial = _read_lines(p)
        assert len(partial) == 1
        assert partial[0]["output"] == "ok"
        with log.step("second") as step:
            step.output = "ok2"
        partial = _read_lines(p)
        assert len(partial) == 2


# ---------- serialization edge cases ----------


def test_non_json_native_values_fall_back_to_repr(tmp_path: Path) -> None:
    p = tmp_path / "run.jsonl"

    class Weird:
        def __repr__(self) -> str:
            return "<Weird obj>"

    with StepLogger(p) as log, log.step("x") as step:
        step.tool_output = Weird()
    line = _read_lines(p)[0]
    # default=repr should have rendered the object as its repr string
    assert line["tool_output"] == "<Weird obj>"


def test_file_is_flushed_after_each_step(tmp_path: Path) -> None:
    """Even with fsync=False, the per-step write should have hit disk
    enough that another reader can see it before we close."""
    p = tmp_path / "run.jsonl"
    log = StepLogger(p, fsync=False)
    with log.step("a"):
        pass
    # do NOT close yet
    assert os.path.exists(p)
    assert len(_read_lines(p)) == 1
    log.close()

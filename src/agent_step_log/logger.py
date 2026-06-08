"""Context-manager run logger: RunLogger / Step / read_log / summarize_log.

This module provides the context-manager-based ``RunLogger`` (one logger per
run, one file per run, ``with logger.step(name) as step:`` blocks) and the
read-back helpers ``read_log`` / ``summarize_log``. It is distinct from the
in-memory :class:`agent_step_log.StepLogger`, which uses a ``.log(kind, data)``
API; the two are independent and write different JSONL shapes.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    """Return current UTC time as an ISO 8601 string with trailing Z."""
    # use microsecond precision and a Z suffix, since downstream tools
    # mostly choke on "+00:00".
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


@dataclass
class Step:
    """One step in an agent run.

    Required fields (`name`, `started_at`, `duration_ms`, `run_id`) are
    populated by `RunLogger` automatically. All other fields are open-ended
    attributes the caller can set on the live `Step` object while inside the
    `with logger.step(...)` block. Anything not in the named fields can go in
    `meta`.
    """

    name: str
    started_at: str = ""
    duration_ms: float = 0.0
    run_id: str = ""

    # open-ended attributes; all optional
    input: Any = None
    output: Any = None
    cost_usd: float | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    model: str | None = None
    tool_name: str | None = None
    tool_args: Any = None
    tool_output: Any = None
    error: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


class RunLogger:
    """Append-as-you-go JSONL logger for an agent run.

    One `RunLogger` instance corresponds to one run and writes to one file.
    Each `with logger.step(name) as step:` block emits exactly one JSONL line
    on context exit, capturing duration and any attributes the caller set on
    the live `Step`.

    Args:
      path: filesystem path. `~` is expanded. Parent directory is created
        if missing. The file is opened in append mode so re-running is safe.
      run_id: stable id for this run. If None, a uuid4 hex is generated.
      fsync: if True, fsync the file after each step write. Trades throughput
        for crash safety; use it on real agent runs where the process might
        die mid-loop.

    Use as a context manager (`with RunLogger(...) as log:`) to close the
    file handle automatically.
    """

    def __init__(
        self,
        path: str | Path,
        run_id: str | None = None,
        fsync: bool = False,
    ) -> None:
        self._path = Path(path).expanduser()
        # create parent dir on demand so callers can pass a fresh dated path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # line-buffered text mode; we still call .flush() explicitly because
        # the buffer setting is advisory across platforms. The file is owned
        # by the StepLogger and closed in `.close()` / __exit__.
        self._fh = open(self._path, "a", buffering=1, encoding="utf-8")  # noqa: SIM115
        self.run_id = run_id if run_id is not None else uuid.uuid4().hex
        self._fsync = fsync
        self._closed = False

    # ---- file lifecycle ----

    def __enter__(self) -> RunLogger:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        """Flush and close the underlying file handle. Idempotent."""
        if self._closed:
            return
        try:
            self._fh.flush()
            if self._fsync:
                # best-effort fsync on close too
                with suppress(OSError):
                    os.fsync(self._fh.fileno())
        finally:
            self._fh.close()
            self._closed = True

    @property
    def path(self) -> Path:
        return self._path

    @property
    def closed(self) -> bool:
        return self._closed

    # ---- step context manager ----

    @contextmanager
    def step(self, name: str) -> Iterator[Step]:
        """Begin a step. Yields a mutable `Step` for the caller to fill in.

        On normal exit the step is written to the JSONL file. On exception,
        `step.error = str(exc)` is captured, the step is still written, and
        the exception is re-raised so the caller's outer handler sees it.
        """
        if self._closed:
            raise RuntimeError("StepLogger is closed")
        step = Step(name=name, started_at=_utc_now_iso(), run_id=self.run_id)
        t0 = time.perf_counter()
        try:
            yield step
        except BaseException as exc:
            step.duration_ms = (time.perf_counter() - t0) * 1000.0
            # only set error if the caller didn't already set one explicitly
            if step.error is None:
                step.error = f"{type(exc).__name__}: {exc}"
            self._write(step)
            raise
        else:
            step.duration_ms = (time.perf_counter() - t0) * 1000.0
            self._write(step)

    # ---- internals ----

    def _write(self, step: Step) -> None:
        # asdict gives us a plain dict, which json.dumps can serialize as long
        # as values are JSON-friendly. We let the caller's exotic objects fall
        # back to repr() rather than crashing the run.
        payload = asdict(step)
        line = json.dumps(payload, ensure_ascii=False, default=repr)
        self._fh.write(line + "\n")
        self._fh.flush()
        if self._fsync:
            # some platforms (e.g. /dev/null) don't support fsync. Don't
            # blow up the agent run over a syscall that's purely a
            # durability hint.
            with suppress(OSError):
                os.fsync(self._fh.fileno())


# ---- read-back helpers ----


def read_log(path: str | Path) -> list[Step]:
    """Read a JSONL log written by `RunLogger` back into a list of `Step`s.

    Lines that fail to parse are skipped silently; this is a forensic reader,
    not a validator.
    """
    p = Path(path).expanduser()
    out: list[Step] = []
    with open(p, encoding="utf-8") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict):
                continue
            out.append(_step_from_dict(data))
    return out


def _step_from_dict(data: dict[str, Any]) -> Step:
    """Build a Step from a dict, tolerant of missing/extra fields."""
    known = {f for f in Step.__dataclass_fields__}
    extras = {k: v for k, v in data.items() if k not in known}
    base: dict[str, Any] = {k: v for k, v in data.items() if k in known}
    # `name` is required for Step(); default to "" if a stray line is missing it.
    base.setdefault("name", "")
    # meta should always be a dict, even if the file is corrupt.
    if not isinstance(base.get("meta"), dict):
        base["meta"] = {}
    if extras:
        # preserve unknown fields under meta so they're not lost
        base["meta"] = {**base["meta"], **extras}
    return Step(**base)


@dataclass(frozen=True)
class Summary:
    """Aggregate view of a JSONL log. Returned by `summarize_log()`."""

    step_count: int
    total_cost_usd: float
    total_duration_ms: float
    by_step_name: dict[str, int]
    error_count: int


def summarize_log(path: str | Path) -> Summary:
    """Roll up totals from a JSONL log file."""
    steps = read_log(path)
    total_cost = 0.0
    total_duration = 0.0
    by_name: dict[str, int] = defaultdict(int)
    errors = 0
    for s in steps:
        if s.cost_usd is not None:
            total_cost += s.cost_usd
        total_duration += s.duration_ms
        by_name[s.name] += 1
        if s.error is not None:
            errors += 1
    return Summary(
        step_count=len(steps),
        total_cost_usd=total_cost,
        total_duration_ms=total_duration,
        by_step_name=dict(by_name),
        error_count=errors,
    )


__all__ = ["RunLogger", "Step", "Summary", "read_log", "summarize_log"]

"""
agent-step-log: Per-step JSONL logger for agent runs.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class StepStatus(str, Enum):
    """Outcome of a single step.

    Subclasses ``str`` so the values serialize directly to JSON and compare
    equal to their string form (``StepStatus.OK == "ok"``).
    """

    OK = "ok"
    ERROR = "error"
    SKIPPED = "skipped"


@dataclass
class StepEntry:
    """One recorded step in an agent run.

    Attributes:
        step: 1-based index of this step within its logger.
        kind: Free-form category, e.g. ``"llm_call"`` or ``"tool_call"``.
        status: One of :class:`StepStatus`.
        data: Arbitrary JSON-serializable payload for this step.
        timestamp: Unix epoch seconds when the entry was created.
        duration_ms: Optional wall-clock duration of the step in milliseconds.
        run_id: Optional id of the run this step belongs to.
        tags: Logger-level tags plus any per-call tags.
    """

    step: int
    kind: str
    status: StepStatus
    data: dict[str, Any]
    timestamp: float = field(default_factory=time.time)
    duration_ms: Optional[float] = None
    run_id: Optional[str] = None
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Flatten this entry into a single JSON-serializable dict.

        The free-form ``data`` payload is merged in alongside the structural
        fields. Structural fields (``step``, ``kind``, ``status``, ...) always
        take precedence: if ``data`` happens to contain a colliding key it is
        dropped from the top level so the on-disk record stays well formed and
        round-trips cleanly through :func:`agent_step_log.read_log`.
        """
        structural = {
            "step": self.step,
            "kind": self.kind,
            "status": self.status.value,
            "timestamp": self.timestamp,
            "duration_ms": self.duration_ms,
            "run_id": self.run_id,
            "tags": self.tags,
        }
        # ``data`` first so that structural fields win on key collisions.
        return {**self.data, **structural}

    def to_json(self) -> str:
        """Return :meth:`to_dict` serialized as a JSON string."""
        return json.dumps(self.to_dict(), ensure_ascii=False)


class StepLogger:
    """
    Log each agent step to an in-memory list and optionally a JSONL file.

    Usage::

        log = StepLogger(run_id="run-123", path="/tmp/run.jsonl")
        log.log("llm_call", {"model": "claude", "tokens": 200})
        log.log("tool_call", {"tool": "search", "query": "python"}, status=StepStatus.OK)
        log.log("error", {"error": "timeout"}, status=StepStatus.ERROR)

        for entry in log.entries:
            print(entry.kind, entry.status)
    """

    def __init__(
        self,
        run_id: Optional[str] = None,
        path: Optional[str] = None,
        tags: Optional[list[str]] = None,
    ) -> None:
        """Create a logger.

        Args:
            run_id: Stable id attached to every entry from this logger.
            path: If set, each step is also appended to this file as JSONL.
                Parent directories are created automatically.
            tags: Tags attached to every entry; per-call tags are added on top.
        """
        self._run_id = run_id
        self._path = path
        self._tags = tags or []
        self._entries: list[StepEntry] = []
        self._step = 0
        if path:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

    def log(
        self,
        kind: str,
        data: Optional[dict[str, Any]] = None,
        *,
        status: StepStatus = StepStatus.OK,
        duration_ms: Optional[float] = None,
        tags: Optional[list[str]] = None,
    ) -> StepEntry:
        """Record a step and return the created :class:`StepEntry`.

        Args:
            kind: Free-form category for the step.
            data: Arbitrary JSON-serializable payload (defaults to ``{}``).
            status: Outcome of the step; defaults to ``StepStatus.OK``.
            duration_ms: Optional wall-clock duration in milliseconds.
            tags: Extra tags for this step, added on top of the logger's tags.

        If the logger was created with a ``path``, the entry is also appended
        to that file as one JSONL line.
        """
        self._step += 1
        entry = StepEntry(
            step=self._step,
            kind=kind,
            status=status,
            data=data or {},
            duration_ms=duration_ms,
            run_id=self._run_id,
            tags=list(self._tags) + (tags or []),
        )
        self._entries.append(entry)
        if self._path:
            with open(self._path, "a", encoding="utf-8") as fh:
                fh.write(entry.to_json() + "\n")
        return entry

    def log_error(self, kind: str, error: Exception, **extra: Any) -> StepEntry:
        """Record a step with ``status=ERROR`` built from an exception.

        Captures ``str(error)`` under ``"error"`` and the exception class name
        under ``"error_type"``. Any keyword arguments are merged into the step's
        ``data`` payload.
        """
        return self.log(
            kind,
            {"error": str(error), "error_type": type(error).__name__, **extra},
            status=StepStatus.ERROR,
        )

    @property
    def entries(self) -> list[StepEntry]:
        """A shallow copy of all recorded entries, in order."""
        return list(self._entries)

    @property
    def step_count(self) -> int:
        """Number of steps recorded so far."""
        return self._step

    def by_kind(self, kind: str) -> list[StepEntry]:
        """Return all entries whose ``kind`` equals ``kind``."""
        return [e for e in self._entries if e.kind == kind]

    def by_status(self, status: StepStatus) -> list[StepEntry]:
        """Return all entries whose ``status`` equals ``status``."""
        return [e for e in self._entries if e.status == status]

    def errors(self) -> list[StepEntry]:
        """Return all entries with ``status=StepStatus.ERROR``."""
        return self.by_status(StepStatus.ERROR)

    def summary(self) -> dict[str, Any]:
        """Return totals: ``total_steps`` plus counts by ``kind`` and status."""
        kinds: dict[str, int] = {}
        statuses: dict[str, int] = {}
        for e in self._entries:
            kinds[e.kind] = kinds.get(e.kind, 0) + 1
            statuses[e.status.value] = statuses.get(e.status.value, 0) + 1
        return {"total_steps": self._step, "kinds": kinds, "statuses": statuses}

    def clear(self) -> None:
        """Drop all in-memory entries and reset the step counter.

        Does not touch or truncate the on-disk log file, if any.
        """
        self._entries.clear()
        self._step = 0


# Read-back / summarization helpers live in `logger.py` and are re-exported
# here for convenience. The import is deliberately placed at the end of the
# module so that `logger.py` can import the symbols defined above without a
# circular-import error.
from agent_step_log.logger import (  # noqa: E402
    LogSummary,
    read_log,
    summarize_log,
)

__all__ = [
    "StepLogger",
    "StepEntry",
    "StepStatus",
    "read_log",
    "summarize_log",
    "LogSummary",
]

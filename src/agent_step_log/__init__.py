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

from .logger import RunLogger, Step, Summary, read_log, summarize_log


class StepStatus(str, Enum):
    OK = "ok"
    ERROR = "error"
    SKIPPED = "skipped"


@dataclass
class StepEntry:
    step: int
    kind: str
    status: StepStatus
    data: dict[str, Any]
    timestamp: float = field(default_factory=time.time)
    duration_ms: Optional[float] = None
    run_id: Optional[str] = None
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "kind": self.kind,
            "status": self.status.value,
            "timestamp": self.timestamp,
            "duration_ms": self.duration_ms,
            "run_id": self.run_id,
            "tags": self.tags,
            **self.data,
        }

    def to_json(self) -> str:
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
        return self.log(
            kind,
            {"error": str(error), "error_type": type(error).__name__, **extra},
            status=StepStatus.ERROR,
        )

    @property
    def entries(self) -> list[StepEntry]:
        return list(self._entries)

    @property
    def step_count(self) -> int:
        return self._step

    def by_kind(self, kind: str) -> list[StepEntry]:
        return [e for e in self._entries if e.kind == kind]

    def by_status(self, status: StepStatus) -> list[StepEntry]:
        return [e for e in self._entries if e.status == status]

    def errors(self) -> list[StepEntry]:
        return self.by_status(StepStatus.ERROR)

    def summary(self) -> dict[str, Any]:
        kinds: dict[str, int] = {}
        statuses: dict[str, int] = {}
        for e in self._entries:
            kinds[e.kind] = kinds.get(e.kind, 0) + 1
            statuses[e.status.value] = statuses.get(e.status.value, 0) + 1
        return {"total_steps": self._step, "kinds": kinds, "statuses": statuses}

    def clear(self) -> None:
        self._entries.clear()
        self._step = 0


__all__ = [
    "StepLogger",
    "StepEntry",
    "StepStatus",
    "RunLogger",
    "Step",
    "Summary",
    "read_log",
    "summarize_log",
]

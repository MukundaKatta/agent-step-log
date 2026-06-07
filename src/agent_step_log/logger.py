"""Read-back and summarization helpers for JSONL logs.

These helpers consume the newline-delimited JSON written by
:class:`agent_step_log.StepLogger` and reconstruct :class:`StepEntry`
objects, or roll a whole file up into aggregate totals. They are useful for
post-hoc analysis of an agent run after the process that produced the log has
exited.

The reader is intentionally forgiving: malformed lines are skipped rather than
raising, so a partially written log (for example, from a run that crashed
mid-step) can still be inspected.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_step_log import StepEntry, StepStatus

# The named fields produced by ``StepEntry.to_dict()``. Everything else in a
# serialized line belongs to the free-form ``data`` payload.
_NAMED_FIELDS = (
    "step",
    "kind",
    "status",
    "timestamp",
    "duration_ms",
    "run_id",
    "tags",
)


def _entry_from_dict(record: dict[str, Any]) -> StepEntry:
    """Reconstruct a :class:`StepEntry` from one parsed JSONL record.

    ``StepEntry.to_dict()`` flattens the free-form ``data`` payload alongside
    the named fields, so this reverses that: any key that is not a named field
    is collected back into ``data``.

    The reader is tolerant of missing or malformed values so that corrupt or
    truncated lines do not crash analysis of an otherwise-valid log.
    """
    data = {k: v for k, v in record.items() if k not in _NAMED_FIELDS}

    raw_status = record.get("status", StepStatus.OK.value)
    try:
        status = StepStatus(raw_status)
    except ValueError:
        # unknown status string -> default to OK rather than raising
        status = StepStatus.OK

    raw_step = record.get("step", 0)
    step = raw_step if isinstance(raw_step, int) else 0

    tags = record.get("tags") or []
    if not isinstance(tags, list):
        tags = []

    return StepEntry(
        step=step,
        kind=str(record.get("kind", "")),
        status=status,
        data=data,
        timestamp=float(record.get("timestamp") or 0.0),
        duration_ms=record.get("duration_ms"),
        run_id=record.get("run_id"),
        tags=tags,
    )


def read_log(path: str | Path) -> list[StepEntry]:
    """Read a JSONL log written by :class:`StepLogger` back into entries.

    Args:
        path: Path to a ``.jsonl`` file. ``~`` is expanded.

    Returns:
        A list of :class:`StepEntry` in file order. Blank lines and lines that
        are not valid JSON objects are skipped silently; this is a forensic
        reader, not a validator.

    Example::

        from agent_step_log.logger import read_log

        for entry in read_log("/tmp/run.jsonl"):
            print(entry.step, entry.kind, entry.status)
    """
    p = Path(path).expanduser()
    out: list[StepEntry] = []
    with open(p, encoding="utf-8") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            try:
                record = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue
            out.append(_entry_from_dict(record))
    return out


@dataclass(frozen=True)
class LogSummary:
    """Aggregate view of a JSONL log file. Returned by :func:`summarize_log`."""

    total_steps: int
    kinds: dict[str, int]
    statuses: dict[str, int]
    error_count: int
    total_duration_ms: float

    def to_dict(self) -> dict[str, Any]:
        """Return the summary as a plain JSON-serializable dict."""
        return {
            "total_steps": self.total_steps,
            "kinds": dict(self.kinds),
            "statuses": dict(self.statuses),
            "error_count": self.error_count,
            "total_duration_ms": self.total_duration_ms,
        }


def summarize_log(path: str | Path) -> LogSummary:
    """Roll up totals from a JSONL log file.

    Reads ``path`` with :func:`read_log` and aggregates step counts by kind and
    status, the number of error entries, and the total recorded duration (steps
    with no ``duration_ms`` contribute nothing).

    Args:
        path: Path to a ``.jsonl`` file written by :class:`StepLogger`.

    Returns:
        A :class:`LogSummary`.

    Example::

        from agent_step_log.logger import summarize_log

        s = summarize_log("/tmp/run.jsonl")
        print(s.total_steps, s.error_count)
    """
    entries = read_log(path)
    kinds: dict[str, int] = {}
    statuses: dict[str, int] = {}
    error_count = 0
    total_duration_ms = 0.0
    for e in entries:
        kinds[e.kind] = kinds.get(e.kind, 0) + 1
        statuses[e.status.value] = statuses.get(e.status.value, 0) + 1
        if e.status == StepStatus.ERROR:
            error_count += 1
        if e.duration_ms is not None:
            total_duration_ms += e.duration_ms
    return LogSummary(
        total_steps=len(entries),
        kinds=kinds,
        statuses=statuses,
        error_count=error_count,
        total_duration_ms=total_duration_ms,
    )


__all__ = ["read_log", "summarize_log", "LogSummary"]

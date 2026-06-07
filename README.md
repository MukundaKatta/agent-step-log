# agent-step-log

Per-step JSONL logger for agent runs. Record every tool call, LLM request, and
error from an agent loop as one structured, newline-delimited JSON line — then
read it back and roll it up afterwards.

- **Zero dependencies.** Pure standard library.
- **Append-only JSONL.** One line per step; safe to tail and easy to grep.
- **Structured, but open-ended.** A handful of structural fields (step number,
  kind, status, timestamp, duration, run id, tags) plus an arbitrary `data`
  payload per step.
- **Read it back.** `read_log()` reconstructs typed entries; `summarize_log()`
  rolls a whole file up into counts, error totals, and total duration.

## Install

From source (the package is not yet published to PyPI):

```bash
pip install git+https://github.com/MukundaKatta/agent-step-log.git
```

Or clone and install in editable mode for development:

```bash
git clone https://github.com/MukundaKatta/agent-step-log.git
cd agent-step-log
pip install -e .
```

Requires Python 3.10+.

## Usage

```python
from agent_step_log import StepLogger, StepStatus

# Pass a path to also append each step to a JSONL file on disk.
log = StepLogger(run_id="run-123", path="/tmp/run.jsonl", tags=["prod"])

log.log("llm_call", {"model": "claude", "tokens": 200}, duration_ms=812.4)
log.log("tool_call", {"tool": "search", "query": "python"})

# Record a failure straight from an exception object:
try:
    raise TimeoutError("search timed out")
except TimeoutError as exc:
    log.log_error("tool_call", exc)

# A step you decided to skip:
log.log("tool_call", {"tool": "cache"}, status=StepStatus.SKIPPED)

print(log.summary())
# {'total_steps': 4,
#  'kinds': {'llm_call': 1, 'tool_call': 3},
#  'statuses': {'ok': 2, 'error': 1, 'skipped': 1}}

print(log.errors())          # [StepEntry(..., status=StepStatus.ERROR)]
print(log.by_kind("tool_call"))
```

Each step is written as a single JSON object. The free-form `data` payload is
flattened alongside the structural fields:

```json
{"step": 1, "kind": "llm_call", "status": "ok", "timestamp": 1730000000.0, "duration_ms": 812.4, "run_id": "run-123", "tags": ["prod"], "model": "claude", "tokens": 200}
```

### Reading a log back

After a run (even one that crashed mid-loop), read the file back into typed
entries or summarize it:

```python
from agent_step_log import read_log, summarize_log

for entry in read_log("/tmp/run.jsonl"):
    print(entry.step, entry.kind, entry.status.value, entry.data)

summary = summarize_log("/tmp/run.jsonl")
print(summary.total_steps, summary.error_count, summary.total_duration_ms)
print(summary.to_dict())
```

`read_log()` is deliberately forgiving: blank lines, malformed JSON, and lines
that are not JSON objects are skipped, so a partially written log can still be
inspected.

## API

### `StepLogger(run_id=None, path=None, tags=None)`

In-memory list of steps, optionally mirrored to a JSONL file.

| Argument | Description |
| --- | --- |
| `run_id` | Stable id attached to every entry from this logger. |
| `path` | If set, each step is appended to this file as JSONL. Parent directories are created automatically. |
| `tags` | Tags attached to every entry; per-call tags are added on top. |

Methods and properties:

- `log(kind, data=None, *, status=StepStatus.OK, duration_ms=None, tags=None) -> StepEntry`
  — record a step and return the created entry.
- `log_error(kind, error, **extra) -> StepEntry` — record a step with
  `status=ERROR`, capturing `str(error)` and the exception type, plus any extra
  fields.
- `entries -> list[StepEntry]` — a copy of all recorded entries.
- `step_count -> int` — number of steps recorded so far.
- `by_kind(kind) -> list[StepEntry]` — entries matching a kind.
- `by_status(status) -> list[StepEntry]` — entries matching a status.
- `errors() -> list[StepEntry]` — shortcut for `by_status(StepStatus.ERROR)`.
- `summary() -> dict` — totals: `total_steps`, `kinds`, `statuses`.
- `clear()` — drop all in-memory entries and reset the step counter.

### `StepEntry`

Dataclass holding one step: `step`, `kind`, `status`, `data`, `timestamp`,
`duration_ms`, `run_id`, `tags`.

- `to_dict() -> dict` — flatten to a single dict (structural fields always take
  precedence over colliding `data` keys, so the record stays well formed).
- `to_json() -> str` — `to_dict()` serialized as a JSON string.

### `StepStatus`

String enum: `OK` (`"ok"`), `ERROR` (`"error"`), `SKIPPED` (`"skipped"`).

### `read_log(path) -> list[StepEntry]`

Read a JSONL log written by `StepLogger` back into `StepEntry` objects.
Unparseable lines are skipped.

### `summarize_log(path) -> LogSummary`

Roll a JSONL file up into a `LogSummary` dataclass with `total_steps`, `kinds`,
`statuses`, `error_count`, and `total_duration_ms`. Call `.to_dict()` for a
plain serializable dict.

## Development

Run the test suite with the standard library only — no third-party test
dependencies are required:

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT. See [LICENSE](LICENSE).

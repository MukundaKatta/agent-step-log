# agent-step-log

Per-step JSONL logger for agent runs. Log each tool call, LLM request, and error with metadata.

Writes newline-delimited JSON. Zero dependencies.

## `StepLogger` — explicit, in-memory + optional file

Keeps every step in memory (queryable via `entries`, `by_kind`, `errors`,
`summary`) and optionally mirrors each one to a JSONL file. You call `.log(...)`
once per step.

```python
from agent_step_log import StepLogger, StepStatus

log = StepLogger(run_id="run-123", path="/tmp/run.jsonl")
log.log("llm_call", {"model": "claude", "tokens": 200})
log.log("tool_call", {"tool": "search"})
log.log_error("tool_call", TimeoutError("search timed out"))

print(log.summary())       # {"total_steps": 3, "kinds": {...}, "statuses": {...}}
print(log.errors())        # [StepEntry with status=ERROR]
```

## `RunLogger` — context-manager, streams straight to a file

One logger per run, one file per run. Each `with logger.step(name) as step:`
block times itself and writes exactly one JSONL line on exit — including when
the block raises (the error is captured, the line is still written, and the
exception re-raised). Read a finished run back with `read_log` / `summarize_log`.

```python
from agent_step_log import RunLogger, read_log, summarize_log

with RunLogger("/tmp/run.jsonl", run_id="run-123") as log:
    with log.step("llm_call") as step:
        step.model = "claude"
        step.tokens_in, step.tokens_out = 120, 80
        step.cost_usd = 0.004
    with log.step("tool_call") as step:
        step.tool_name = "search"
        step.tool_args = {"query": "python"}

steps = read_log("/tmp/run.jsonl")          # list[Step]
summary = summarize_log("/tmp/run.jsonl")   # Summary(step_count=2, total_cost_usd=0.004, ...)
print(summary.step_count, summary.total_cost_usd, summary.error_count)
```

Pass `fsync=True` to `RunLogger` to fsync after every step on real runs where
the process might die mid-loop.

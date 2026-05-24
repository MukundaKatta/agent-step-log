# agent-step-log

[![PyPI](https://img.shields.io/pypi/v/agent-step-log.svg)](https://pypi.org/project/agent-step-log/)
[![Python](https://img.shields.io/pypi/pyversions/agent-step-log.svg)](https://pypi.org/project/agent-step-log/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**Append-as-you-go JSONL logger for per-step agent loops.**

One file per run, one line per step. Each `with logger.step(name)` block
writes a structured record when it exits, capturing duration, cost, tokens,
tool calls, model, errors, and anything else you stash on the step. The file
is tailable while the agent is still running and easy to parse back later.

## Install

```bash
pip install agent-step-log
```

## Use

```python
from agent_step_log import StepLogger

log = StepLogger("~/agent-runs/run-2026-05-24.jsonl")

with log.step("plan") as step:
    step.input = "Find me the weather in Tokyo"
    step.output = "I will call the weather tool"
    step.cost_usd = 0.0012
    step.model = "claude-sonnet-4.6"
    step.tokens_in = 380
    step.tokens_out = 42

with log.step("tool_call") as step:
    step.tool_name = "get_weather"
    step.tool_args = {"city": "Tokyo"}
    step.tool_output = "22C sunny"
    step.cost_usd = 0.0  # tool, free
```

The JSONL file now contains one line per step with `started_at`,
`duration_ms`, `run_id`, and whatever fields the caller filled in. Duration
is captured automatically on context exit.

## Crash safety

Pass `fsync=True` to force a flush + fsync after each write. Slower, but if
the process dies mid-loop the file on disk still reflects every committed
step.

```python
log = StepLogger("~/agent-runs/run.jsonl", fsync=True)
```

Use the logger itself as a context manager to close the file handle when
you are done:

```python
with StepLogger("~/agent-runs/run.jsonl") as log:
    with log.step("plan") as step:
        ...
```

## Exceptions are captured and re-raised

If an exception fires inside a `with log.step(...)` block, the step record
is still written with `error = "<ExcType>: message"`, and then the
exception is re-raised so your outer handler sees it normally.

```python
with log.step("tool_call") as step:
    step.tool_name = "get_weather"
    raise TimeoutError("upstream timed out")
# step record on disk has error="TimeoutError: upstream timed out"
# and the TimeoutError propagates out of the with block.
```

## Custom metadata

Anything not in the named fields goes in `meta: dict`:

```python
with log.step("plan") as step:
    step.meta["session_id"] = "abc123"
    step.meta["user"] = "mukunda"
```

## Read back + summarize

```python
from agent_step_log import read_log, summarize_log

steps = read_log("~/agent-runs/run-2026-05-24.jsonl")
total = sum(s.cost_usd or 0.0 for s in steps)

summary = summarize_log("~/agent-runs/run-2026-05-24.jsonl")
summary.step_count
summary.total_cost_usd
summary.total_duration_ms
summary.by_step_name        # {"plan": 1, "tool_call": 3}
summary.error_count
```

## Pairs with agenttrace

`agent-step-log` is the live per-step writer. For whole-run aggregation
(total cost, p50/p95 latency, by-model breakdown across many runs) use
[`agenttrace`](https://pypi.org/project/agenttrace/) or its Rust sibling
[`agenttrace-rs`](https://crates.io/crates/agenttrace).

## Siblings

- [`agenttrace`](https://pypi.org/project/agenttrace/) -- whole-run cost and
  latency aggregation.
- [`agentsnap`](https://pypi.org/project/agentsnap/) -- Jest-style snapshot
  tests for agent runs.
- [`agenttap`](https://pypi.org/project/agenttap/) -- wire-level capture of
  the exact JSON sent to model providers.

## What it does NOT do

- No HTTP. Doesn't talk to any LLM provider.
- No cost calculation. Pass `step.cost_usd = ...` from whatever calculator
  you use.
- No log rotation. Pick a new path per run (a date or a uuid is enough).
- No async I/O. Writes are plain blocking `file.write()` calls, which is
  fine for a per-step cadence agent loop.

## License

MIT

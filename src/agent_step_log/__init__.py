"""agent-step-log - append-as-you-go JSONL logger for per-step agent loops.

One file per run, one line per step. Crash-safe with optional fsync, captures
and re-raises exceptions, has read-back and summary helpers for post-hoc
analysis.

    from agent_step_log import StepLogger

    log = StepLogger("~/agent-runs/run-2026-05-24.jsonl")
    with log.step("plan") as step:
        step.input = "weather in Tokyo"
        step.output = "I will call the weather tool"
        step.cost_usd = 0.0012
    with log.step("tool_call") as step:
        step.tool_name = "get_weather"
        step.tool_args = {"city": "Tokyo"}
        step.tool_output = "22C sunny"

Pairs with `agenttrace` (whole-run aggregation), `agentsnap` (snapshot
eval), and `agenttap` (wire-level capture).
"""

from agent_step_log.logger import (
    Step,
    StepLogger,
    Summary,
    read_log,
    summarize_log,
)

__version__ = "0.1.0"

__all__ = [
    "Step",
    "StepLogger",
    "Summary",
    "__version__",
    "read_log",
    "summarize_log",
]

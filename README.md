# agent-step-log

Per-step JSONL logger for agent runs. Log each tool call, LLM request, and error with metadata.

```python
from agent_step_log import StepLogger, StepStatus

log = StepLogger(run_id="run-123", path="/tmp/run.jsonl")
log.log("llm_call", {"model": "claude", "tokens": 200})
log.log("tool_call", {"tool": "search"})
log.log_error("tool_call", TimeoutError("search timed out"))

print(log.summary())       # {"total_steps": 3, "kinds": {...}, "statuses": {...}}
print(log.errors())        # [StepEntry with status=ERROR]
```

Writes newline-delimited JSON. Zero dependencies.

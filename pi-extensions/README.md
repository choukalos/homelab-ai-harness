# Pi Extensions — Client-Side Instrumentation

Extensions for pi that instrument client-side activity and feed the harness KPI system (P2-1).

## execution-tracer.ts

Tracks pi session lifecycle, model usage, tool calls, errors, and skill activations.

### What it tracks

- **Session lifecycle**: start/shutdown, duration, model, cwd
- **Model changes**: when you switch models mid-session
- **Tool execution**: every tool call, duration, errors
- **Skill activations**: heuristic detection of skill tool calls
- **Agent runs**: start/end boundaries for accurate session timing

### Exclusion

Sessions with "eval" or "benchmark" in the cwd or session name are excluded from production metrics (flow-next lesson from harness_todo P2-1).

### Output

`~/.pi/metrics.jsonl` — one JSON object per line, append-only.

Example events:
```json
{"timestamp":"2026-12-12T18:30:00.000Z","event_type":"session_start","session_id":"abc123","model":"anthropic/claude-sonnet-4-5","cwd":"/home/chuck/homelab"}
{"timestamp":"2026-12-12T18:30:05.000Z","event_type":"tool_execution_start","session_id":"abc123","tool_name":"bash","tool_call_id":"xyz789"}
{"timestamp":"2026-12-12T18:30:07.000Z","event_type":"tool_execution_end","session_id":"abc123","tool_name":"bash","tool_call_id":"xyz789","duration_ms":2000,"is_error":false}
{"timestamp":"2026-12-12T18:35:00.000Z","event_type":"session_shutdown","session_id":"abc123","duration_ms":300000,"reason":"quit"}
```

### Installation

1. **Global install** (all projects):
   ```bash
   cp pi-extensions/execution-tracer.ts ~/.pi/agent/extensions/
   ```

2. **Project-local install** (this project only):
   ```bash
   mkdir -p .pi/extensions/
   cp pi-extensions/execution-tracer.ts .pi/extensions/
   ```

3. **Reload pi**:
   ```bash
   # In pi, run:
   /reload
   ```

4. **Verify**:
   ```bash
   # Start a new session, then check:
   tail ~/.pi/metrics.jsonl
   ```

### Integration with harness KPI

The metrics.jsonl file can be:
- **Collected centrally**: rsync/scp from client machines to a central collector
- **Parsed and aggregated**: a script that reads the JSONL and computes statistics
- **Fed to Prometheus**: a pushgateway or exporter that reads the JSONL

Future work: build an aggregator that reads metrics.jsonl and exposes the client-side metrics alongside the server-side kanban metrics (execution_metrics.py) for a unified view.

### Privacy

The extension tracks:
- ✅ Session metadata (id, name, duration, model)
- ✅ Tool names and durations
- ✅ Error flags (not full error messages in production — only for debugging)
- ✅ Working directory (for exclusion logic)

The extension does NOT track:
- ❌ Conversation content
- ❌ File contents
- ❌ Secrets or credentials
- ❌ Full tool inputs/outputs (only metadata)

All data stays local on the client machine until you choose to aggregate it.
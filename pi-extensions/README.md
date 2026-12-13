# pi-extensions

Client-side pi instrumentation for the harness measurement surfaces
(harness_todo P2-1 / P1-3a C1).

## context-budget.ts — first-turn composition (P1-3a C1)

Logs ONE line per session at the first agent run to `~/.pi/metrics.jsonl`
(rides the P2-1 metrics sink): system-prompt tokens, tool-definition
count + snippet tokens, skill-catalog (name+description) tokens, and
context-file (AGENTS.md & friends) tokens. Token figures are labelled
estimates (`ceil(chars/4)`); exact tokenizer numbers come from the
provider side. This is the pi column of the C1 context budget report
(`docs/harness/CONTEXT_BUDGET.md`) — the gate that says **no C2 scoping
cut may be proposed before measured numbers exist** (measure → scope,
never guess).

Privacy: counts and token estimates only — never prompt text, tool
bodies, skill bodies, context-file contents, or secrets. Eval/benchmark
sessions (cwd or session name containing `eval`/`benchmark`) are excluded
(flow-next lesson, harness_todo P2-1).

### Installation (Chuck-side — not performed by the harness tasks)

```bash
cp pi-extensions/context-budget.ts ~/.pi/agent/extensions/
# then in any pi session: /reload
```

After the first session, inspect:

```bash
grep '"event_type":"context_budget"' ~/.pi/metrics.jsonl | tail -5
```

### History

- `execution-tracer.ts` (P2-1 client-side tracer) was built in `c6e5c76`
  and **removed** 2026-12-12 in favour of the gateway telemetry callback
  (`litellm/homelab_telemetry.py`, staged inert) — one server-side
  callback covers all clients with zero client software (harness_todo
  P2-1 reversal record). The context-budget extension is the narrow C1
  exception: first-turn *composition* is only observable client-side.
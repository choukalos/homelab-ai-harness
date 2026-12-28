---
name: ai-landscape-local-ai-brief
description: "Monthly AI landscape and local-AI brief — deterministic, well-sourced frontier-lab, open-weight model, media-model, hardware, pricing, compatibility and agentic-evaluation snapshot with private Markdown/HTML/JSON artifacts and sanitized public publishing after automated QA."
---

# AI landscape and local-AI brief

Run the deterministic `ai_landscape_local_ai` skill-runner job for the monthly
AI landscape and local-AI brief. The job collects bounded public-source
captures, normalizes them into a versioned snapshot, validates provenance,
renders accessible Markdown/HTML/JSON artifacts, and retains private runtime
history. It does **not** ask an LLM to invent factual claims.

## Invoke through the runner

Use the existing LiteLLM MCP skill gateway (`run_skill`) with:

```json
{
  "name": "ai_landscape_local_ai",
  "params": {"publish": false}
}
```

Manual invocation defaults to a private run. The scheduled entry—not this
manual example—sets `publish: true` after the manual cutover. A thin local pi
wrapper is also available at `skills/ai_landscape_local_ai/pi_wrapper.py`; it
delegates to the same runner contract and does not duplicate collection logic.

For a private fixture dry-run, use the CLI instead:

```bash
python3 skills/ai_landscape_local_ai/skill.py \
  --dry-run --fixture current --previous-fixture previous
```

The dry-run writes only to a temporary private artifact directory and never
publishes. A normal run defaults to no public write; `publish: true` is the
scheduled publishing mode after automated schema, provenance, sanitization,
and render QA passes.

## Data and privacy boundaries

- Raw captures and runtime snapshots are private under
  `/home/chuck/data/media/ai_landscape_local_ai/` and are not committed to git.
- Public output is only the sanitized approved HTML brief, with `latest.html`
  and a dated `YYYY-MM.html` copy under
  `/home/chuck/data/media/public/briefs/ai-landscape-local-ai/`.
- Raw captures, snapshot history, host paths, credentials, private memory/KB
  content, and unredacted responses are excluded. Sanitization or QA failure
  blocks publication.
- Popularity/proxy signals, evaluation scores, workflow signals, and hardware
  compatibility are separate dimensions. There is no composite hotness score.
- Unknown, paywalled, blocked, and unverifiable values remain explicit; no
  prices, compatibility, or historical values are interpolated.

## Cadence and schedule

The scheduler entry is `monthly-ai-landscape-local-ai-brief`, cron
`0 10 1 * *`, timezone `America/Chicago`, with scheduled `publish: true`.
It is **disabled until the manual Thor cutover** in
[the cutover runbook](../../docs/operations/ai-landscape-local-ai-cutover.md).
After cutover, scheduled briefs auto-publish without a separate per-run human
approval gate; the reviewed watchlist/schema and passing automated QA are the
approval boundary.

Rollback is to disable the schedule and restore or remove the prior public
brief. No Caddy reload is required because publishing uses the existing
`/files/` static route.

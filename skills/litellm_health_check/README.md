# litellm_health_check — LiteLLM proxy outage poller

Scheduled health probe for the LiteLLM proxy (tier2-litellm-health-visibility,
2026-11-19). Request metrics only show model health while traffic flows, so a
dead upstream (e.g. the macstudio OMLX outage of 2026-11-17+) can sit
undetected for days. This skill closes that gap.

**2026-11-30 (v1.1):**
- Alert file moved OUT of the public blog drop zone
  (`/home/chuck/data/media/public/briefs/` →
  `/home/chuck/data/logs/skill_runner/`). It was being rewritten every 5 min
  at <https://choukalos.com/files/briefs/litellm-health-alert.md> — public
  surface churn + personal-infra detail on a public path.
- Two-stage probe: fast `/health/liveliness` (10s, no key) first, then the
  full `/health` (90s timeout). `/health` can take ~60s when a deployment's
  health probe hangs (e.g. an unloaded ollama model on matrix:11434), so the
  old 30s timeout reported "proxy unreachable: timed out" even though the
  proxy was serving traffic. The alert now says the right thing.
- Rewrite throttle: while continuously unhealthy the file is rewritten only
  on a state change (reason changed) or at most once per hour — no more
  5-minute churn.

## What it does

Every 5 minutes (schedule `litellm-health-check` in `scheduler/schedules.json`):

1. `GET {proxy}/health/liveliness` (fast, no key) — is the proxy process up?
2. If alive: `GET {proxy}/health` with the LiteLLM key (runner's
   `LITELLM_API_KEY`), 90s timeout.
3. **Healthy** (200 + empty `unhealthy_endpoints`) → silent: removes any
   existing alert file.
4. **Unhealthy** (liveliness failed, `unhealthy_endpoints` non-empty,
   `/health` timed out while liveliness passed, non-200, unparseable payload
   — fail-closed) → writes/refreshes
   `/home/chuck/data/logs/skill_runner/litellm-health-alert.md` (non-public).
   The file keeps the FIRST detection timestamp, refreshes `last_confirmed`
   on every unhealthy run, and is rewritten only on a state change or at
   most once per hour.

No LLM, no MCP — stdlib `urllib` only.

## Run manually

```bash
# via the runner (LAN)
curl -s -X POST http://192.168.4.54:8091/api/schedule/litellm-health-check/run-now

# standalone (host) — note the host sees the proxy at 192.168.4.54:4000
python3 skills/litellm_health_check/skill.py --proxy-url http://192.168.4.54:4000
# exit code: 0 = healthy, 1 = unhealthy (alert written)
```

## Rollback

Remove the schedule entry from `scheduler/schedules.json` (hot-reloaded) and
delete `skills/litellm_health_check/` + the alert file.

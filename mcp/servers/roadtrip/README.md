# mcp_roadtrip — family road-trip planner (Phase 0 scaffold)

Plan: `mcp_roadtrip_todo.md` · requirements: `mcp_roadtrip_requirements.md`.

Phase 0: `ping` is real; the nine planner tools are registered as
fail-closed `UNAVAILABLE` stubs so the LiteLLM wiring (`family-mcp-full`)
can be verified before the Google Maps key exists. EV tools are parked and
NOT registered.

## Migrations

Checked-in SQL under `migrations/` (no framework — locked decision
2026-12-06). Apply with the `ai` user against the `homelab` DB (values from
the repo `.env`; connect via the MYSQL_DB_HOST IP — `thor.local` is
IPv6-only from containers):

```bash
cd /home/chuck/homelab && set -a && . ./.env && set +a
mysql -h "$MYSQL_DB_HOST" -u "$AI_DB_USER" -p"$AI_DB_PASS" "$AI_DB_NAME" \
  < mcp/servers/roadtrip/migrations/001_roadtrip_tables.sql
```

Backups: the `homelab` schema is already dumped by
`scripts/backup-hosts/thor.json` — new tables are covered automatically.

## Env (homelab `.env`, never committed)

| key | phase | notes |
|---|---|---|
| `GOOGLE_MAPS_API_KEY` | 1–3 | one project/key per person; 4 APIs; billing + budget alert |
| `AI_DB_USER` / `AI_DB_PASS` / `AI_DB_NAME` | 0+ | reuse existing harness DB creds (homelab DB) |
| `ROADTRIP_MONTHLY_CAP_USD` | 1+ | default 200 (Google free credit); 80% warn / 100% hard stop |

Missing config → server still starts (phase-0 wiring); planner tools return
a structured `UNAVAILABLE` — never a fallback, never a crash.

## Access

`family-mcp-full` (chuck + dylan + internal-service) — per-user behavior
comes from the `user` param + per-key usage ledger attribution, not the
access gate (locked decision 2026-12-06). Son: own machine/project/key
later.

## Transport

Streamable HTTP at `/mcp` (stateless), DNS-rebinding protection on —
filebridge idiom. LiteLLM-only over `ai-net`; no published ports.
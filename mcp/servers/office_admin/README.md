# mcp_office_admin — read-only Google Calendar + Yahoo Mail (Phase 0 scaffold)

Plan: `mcp_admin_todo.md` · requirements: `mcp_office_admin_requirements.md`.

Phase 0: `ping` is real; the six read tools (`calendar.list_events`,
`calendar.search`, `mail.list_recent`, `mail.search`, `mail.read_message`,
`summarize_day`) are registered as fail-closed `UNAVAILABLE` stubs so the
LiteLLM wiring + `chuck-personal` access group can be verified before
credentials exist. Audit (JSONL) + rate limits are live from day one.

## Env (homelab `.env`, never committed)

| key | phase | notes |
|---|---|---|
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | 1 | desktop OAuth client, `calendar.readonly` scope |
| `YAHOO_APP_PASSWORD` | 2 | IMAP app password (2FA required) |
| `AUDIT_DIR` | 0 | default `/data/ai-admin` (host: `/home/chuck/data/ai-admin`) |
| `CALENDAR_*`, `MAIL_*`, `SUMMARIZE_*`, `RATE_*` | 0–4 | caps/limits — defaults per requirements |

Missing config → server still starts (phase-0 wiring); each backend tool
returns a structured `UNAVAILABLE` — never a fallback, never a crash.

## Access

No in-server caller gate. The **LiteLLM `chuck-personal` access group**
(chuck's key only) is the who-may-call boundary; dylan + agent keys are
not granted this server. `family-mcp-full` never receives it.

## Transport

Streamable HTTP at `/mcp` (stateless), DNS-rebinding protection on —
filebridge idiom. Reached by LiteLLM over `ai-net` only; no published ports.
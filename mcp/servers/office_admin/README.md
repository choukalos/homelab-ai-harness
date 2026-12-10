# mcp_office_admin — read-only Google Calendar assistant (mail closed)

Plan: `mcp_admin_todo.md` (active) · original requirements: ARCHIVED at
`docs/office-admin-requirements.md` (2026-12-10, RETIRED banner).

**Status (2026-12-10):**
- **Calendar:** code done + deployed (paste-the-code OAuth, `calendar.readonly`,
  200-event cap); one-time browser consent still parked on Google Error 400
  (resume path in `mcp_admin_todo.md` §8A — no token exists yet, so the
  tools still return `UNAVAILABLE` until consent lands).
- **Mail: CLOSED — not happening (chuck, 2026-12-10).** All Yahoo
  third-party access paths are dead for chuck's account: app passwords not
  offered server-side (2SV on, section absent — SLN15241), basic-auth IMAP
  discontinued (SLN36636), no individual mail-API OAuth registration, and
  the Gmail auto-forward workaround requires a paid Yahoo Mail plan
  (rejected). `mail.list_recent` / `mail.search` / `mail.read_message` stay
  registered as **permanent fail-closed `UNAVAILABLE` stubs**; if a mailbox
  source ever returns it will not be Yahoo (then this README's guards —
  caps, audit, rate limits, read-only — still apply).

Phase 0 base: `ping` is real; all read tools registered as fail-closed
`UNAVAILABLE` stubs so the LiteLLM wiring + `chuck-personal` access group
can be verified before credentials exist. Audit (JSONL) + rate limits are
live from day one.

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
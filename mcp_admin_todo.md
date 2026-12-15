# MCP Office Admin — Build Plan (mcp_admin_todo.md)

> Source requirements: archived at `docs/office-admin-requirements.md`
> (2026-12-10; RETIRED banner there).
> Status (**2026-12-15 triage**): **Phase 0 + Phase 1 code DONE
> 2026-12-06** (deployed, 10/10 tests); **LiteLLM config APPLIED** (live
> `config.yml` carries the `mcp_office_admin` entry, line 421; apply
> receipt commit c9138d8 2026-12-13); container `mcp_office_admin` Up on
> `ai-net` (`docker ps` 2026-12-15). Still blocked: Google OAuth consent
> returns Error 400 (parked — no `google-token.json` in the state dir as
> of 2026-12-15; resume with the address-bar URL + error text; see §8A).
> Runtime key-gate verification (chuck sees tools, dylan/agents see zero)
> not yet confirmed — needs the proxy API keys. **Mail phase CLOSED 2026-12-10 (chuck): not
> happening** — all Yahoo third-party access paths dead for his account
> (no app passwords, basic-auth IMAP discontinued, no individual mail
> OAuth; Gmail forwarding needs a paid Yahoo plan — rejected). Mail tools
> stay fail-closed stubs permanently; calendar is the only backend.
> Phases 3–4 proceed on the calendar-only surface once consent unblocks.
>
> One combined read-only email + calendar MCP server (`mcp_office_admin`)
> hosted on Thor, chuck-only via the LiteLLM per-tool permission layer,
> consumed remotely (pi.dev laptop → LiteLLM → CF tunnel → Thor).

## 0. Current-state findings (surveyed 2026-12-06; re-surveyed 2026-12-15)

**Re-survey 2026-12-15 (triage):** container `mcp_office_admin` Up on
`ai-net`; `litellm/config.yml` now carries the `mcp_office_admin` entry
(lines 417–423, streamable HTTP `/mcp`) — the staged apply has happened;
live and `config.proposed.yml` are in sync (18 `mcp_servers` entries).
`chuck-personal` gate comment present (line 417); runtime key-gate
verification still pending. Everything below stands as surveyed.

What the build plugs into — verified against the live system:

- **All 17 MCP servers are Python 3.12** (`mcp/servers/<name>/` with
  `pyproject.toml` + `Dockerfile` + `server.py`, built by
  `compose/compose.mcp.yml` onto `ai-net`). ⚠️ The requirements doc
  specifies **TypeScript** — house-style conflict, see Q1 (§8). Phases below
  are written language-neutrally; the integration steps assume the container
  pattern either way.
- **Transport:** older servers are SSE (`:8000/sse`); the two newest
  (`mcp_kanban`, `mcp_filebridge`) use **streamable HTTP at `/mcp`** — the
  current idiom. New server should follow it.
- **LiteLLM registration:** `litellm/config.yml` `mcp_servers:` block
  (15 servers today). Apply = `scripts/litellm-config-apply.sh` (backup +
  validate + atomic swap + **force-recreate** + verify). The recreate severs
  active proxy sessions → needs explicit chuck approval + a quiet window.
- **Permission gate:** LiteLLM access groups (LiteLLM DB
  `LiteLLM_AccessGroupTable`, managed via `PUT /v1/unified_access_group` —
  see `litellm/config.yml` header + `scripts/audit-litellm-keys.sh`).
  Today **chuck + dylan share one group `family-mcp-full`** with all servers
  (Phase 2 decision, 2026-11-15). A chuck-only tool therefore needs a
  **new access group** that dylan is NOT in — `family-mcp-full` must not
  receive the `mcp_office_admin` permission (see Q2).
- **Secrets:** repo `.env` (gitignored) is the source; containers get values
  via `env_file: ../.env` (mcp_search pattern) or explicit `environment:`
  interpolation. No secrets in code/compose.
- **Writable state:** containers run as chuck (uid 1000) and write to mounted
  host dirs under `/home/chuck/data/` (filebridge/knowledge pattern). The
  Google token cache + audit log therefore mount a host dir
  (e.g. `/home/chuck/data/ai-admin/`), not in-container `~/.config`.
- **Backups:** `scripts/backup-hosts/thor.json` — add the new data dir when
  it exists (token cache is regenerable; audit log is worth keeping).
- **Remote consumption path is already proven:** pi.dev (laptop) →
  `llm.choukalos.com` (LiteLLM, chuck key) → docker `ai-net` → MCP server.
  The MCP server itself is **not** internet-exposed; no new Caddy/CF surface.
  This is also why the security Phase 11 registry needs **no** new entry.

## 1. Scope (Phase 1 = read-only, from the requirements doc)

Six tools, one server:

| Tool | Notes |
|---|---|
| `calendar.list_events` | default next 7 days, hard cap 200 events |
| `calendar.search` | free-text, same caps |
| `mail.list_recent` | IMAP INBOX default, cap 100 |
| `mail.search` | from/subject/since/until |
| `mail.read_message` | full body, 50 KB truncation, attachments off by default (5 MB cap when on), HTML stripped |
| `summarize_day` | composes the above; no NLP in-server; email block omitted entirely when `include_email=false` |

Hard protections (all required, all in the requirements doc): least-privilege
creds (Google `calendar.readonly` scope only; Yahoo app password, no SMTP
wired), per-call caps, rate limits (60/min global, 20/min on
`mail.read_message`, structured `RATE_LIMITED` + `retry_after_ms`), JSONL
audit log (10 MB rotate, 7-day retention, args as-is, no LLM read tool),
egress allowlist (`oauth2.googleapis.com`, `www.googleapis.com`,
`calendar.google.com`, `imap.mail.yahoo.com` — refuse everything else),
fail-closed `UNAVAILABLE` errors, `config.mode` field from day one (value
`"read"` only), zero write primitives in the tree (grep gate: `smtp`,
`insert`, `patch`, `delete`, `expunge`, `store`).

## 2. Deployment shape (target)

```
mcp/servers/office_admin/          # new server dir (house pattern)
  server.py (or src/ for TS)       # entry + tool registration
  config.py                        # env-driven mode/limits, fail-fast
  google/{auth,calendar}.py        # paste-the-code OAuth + token cache; list/search
  yahoo/imap.py                    # IMAP list/search/read (imapflow / imaplib)
  guards/{audit,limits,egress}.py
  pyproject.toml, Dockerfile, tests/
compose/compose.mcp.yml            # + mcp_office_admin service (ai-net, uid 1000,
                                   #   volume /home/chuck/data/ai-admin -> state)
.env                               # + GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET,
                                   #   YAHOO_APP_PASSWORD (+ MODE, limits)
litellm/config.yml                 # + mcp_office_admin entry (streamable http,
                                   #   extra_headers: Authorization, timeout 7200)
```

State dir on host: `/home/chuck/data/ai-admin/` —
`google-token.json` (0600), `audit.jsonl`. Mode 700 on the dir.

## 3. Phases

### Phase 0 — Scaffold (≈1–2 h) — **DONE 2026-12-06**
- [x] Init project at `mcp/servers/office_admin/` — **Python 3.12, house
      pattern** (chuck decision 2026-12-06; overrides the requirements
      doc's TS sketch 1:1 — `google-auth-library` → `google-auth`,
      `imapflow` → `imaplib`/`imapclient`).
- [x] `config.py`: env-driven; `mode` fixed to `"read"`; missing config
      → server starts, per-tool fail-closed `UNAVAILABLE` (phase-0 wiring
      variant of fail-fast — true fail-fast lands with each backend).
- [x] Audit writer (JSONL append + 10 MB rotation + 7-day retention) —
      unit-tested; rotation shift bug found + fixed in testing.
- [x] Limits module (token bucket 60/min global, 20/min read_message) —
      unit-tested; structured `RATE_LIMITED` + `retry_after_ms`.
- [x] `.env` placeholders appended (`GOOGLE_CLIENT_ID`,
      `GOOGLE_CLIENT_SECRET`, `YAHOO_APP_PASSWORD` — empty; `.env`
      gitignored as always).
- [x] Server registers `ping` + the six phase-1 tools as fail-closed
      `UNAVAILABLE` stubs (requirements-contract signatures); every call
      audited + rate-limited. Live smoke: initialize → tools/list (7)
      → tools/call ping + summarize_day; audit lines land in
      `/home/chuck/data/ai-admin/audit.jsonl`.
- [x] Dockerfile + compose service (`compose.mcp.yml`, uid 1000, state
      volume `/home/chuck/data/ai-admin:/data/ai-admin` — host dir 0700);
      container Up on `ai-net`, bound 0.0.0.0:8000 inside the container
      (FastMCP defaults to 127.0.0.1 — fixed via `mcp.settings.host`).
- [x] Tests: 6/6 green in the built image (`tests/test_phase0.py`).

**Exit:** ✅ container starts, 7 tools register, audit line on host volume,
`ping` E2E over streamable HTTP. Zero external egress (no creds, stubs only).

> Phase-5 items pulled forward 2026-12-06: `chuck-personal` access group
> CREATED (`fc65ddd0-00d3-4b8d-b4cb-f5aed7142f83`, `mcp_office_admin` only,
> chuck's key only — dylan/agents excluded, `family-mcp-full` untouched);
> `litellm/config.proposed.yml` staged (17 servers) — apply pending
> (recreate severs sessions; needs a quiet window or a delayed run);
> backup: `/home/chuck/data/ai-admin` added to the thor.json weekly `misc`
> tar. Verification of the key gate (chuck sees tools, dylan/agents see
> zero) happens at/after the apply.

### Phase 1 — Google Calendar read (≈1 h)
- [x] Paste-the-code OAuth: `auth_google.py url|code|status` (docker exec
      on Thor; PKCE verifier persisted between steps; token cached 0600 at
      `/data/ai-admin/google-token.json`; auto-refresh persisted back).
- [x] `calendar_list_events` + `calendar_search` implemented against
      `events.list` (Calendar API has no search endpoint — search =
      windowed fetch + client-side filter; scope `calendar.readonly` makes
      writes impossible at the credential level).
- [x] 200-event cap + audit lines.
- [ ] **BLOCKED on Google consent: Error 400** (persists after branding +
      test-user fixes — see §8A parked note). Manual fetch/search test
      deferred to the resume session. *(re-confirmed 2026-12-15: no
      `google-token.json` in `/home/chuck/data/ai-admin/` — consent still
      outstanding.)*

**Exit:** code complete + deployed + 10/10 tests; blocked only on the
one-time browser consent.

### Phase 2 — Mail read — **CLOSED 2026-12-10: NOT BUILDING (chuck)**

Every Yahoo third-party access path is dead for chuck's account: app
passwords not offered server-side (2SV on, section absent —
SLN15241, hail-Mary re-verified 2026-12-06), basic-auth IMAP discontinued
(SLN36636), no individual mail-API OAuth registration, and the one
workaround (Yahoo → Gmail auto-forward) requires a **paid Yahoo Mail
plan** — not accepted. Full rationale: `docs/office-admin-requirements.md`
(RETIRED banner).

**Consequence:** `mail.list_recent` / `mail.search` / `mail.read_message`
remain registered as fail-closed `UNAVAILABLE` stubs permanently (the
contract + guards were designed — caps, audit, rate limits, folder
scoping — and stay valid if a non-Yahoo mailbox source ever appears).
No mail work items remain open. `summarize_day` (Phase 3) proceeds
calendar-only (`include_email=false` path).

### Phase 3 — `summarize_day` + polish (≈1 h)
- [ ] Compose digest per the requirements output shape; 50 events /
      25 highlights caps; email block omitted when `include_email=false`
      (**OPEN 2026-12-15** — `server.py` `summarize_day` handler still
      returns the stub: "Phase 3 composes the digest" comment).
- [x] `RATE_LIMITED`/`UNAVAILABLE` structured errors everywhere —
      **DONE 2026-12-15** — implemented in the Phase-0 stub layer
      (`server.py` `_guard`/`_unavailable`; every call audited +
      rate-limited; `test_rate_limiter_*` green in the 10/10 run).
- [x] README (setup, `.env`, first-run OAuth via docker exec, client
      pointer) — **DONE 2026-12-15** — `mcp/servers/office_admin/README.md`
      exists (status block dated 2026-12-10; mail-CLOSED documented).
- [ ] E2E: one `summarize_day` call → digest the LLM can present
      (**OPEN 2026-12-15** — blocked behind the digest implementation +
      Google consent).

### Phase 4 — Hardening (≈1 h)
- [ ] Egress allowlist enforced in the HTTP/IMAP wrapper (**OPEN
      2026-12-15** — allowlist defined in `config.py` but the comment
      "phase 4 wires this into the clients" still stands; no enforcement
      module).
- [x] Rate limiter wired into every tool (60/min, 20/min read_message) —
      **DONE 2026-12-15** — live from Phase 0 (every call audited +
      rate-limited; `test_rate_limiter_global_exhaustion` +
      `test_rate_limiter_per_tool` in the 10/10 green run).
- [x] Audit rotation + 7-day retention verified (test with fake
      timestamps) — **DONE 2026-12-15** — `test_audit_rotates` +
      `test_audit_appends_jsonl` in the 10/10 green run (rotation shift
      bug fixed during Phase-0 testing).
- [ ] Fail-closed tests: missing env, expired/unrefreshable token, IMAP
      disconnect mid-call (**OPEN 2026-12-15** — `tests/test_phase0.py`
      covers config defaults + stub shapes, not these failure modes;
      IMAP cases moot with mail closed — env/token cases remain).
- [x] Unit tests: caps, limiter, audit writer — **DONE 2026-12-15** —
      10 tests incl. window-parsing caps, both limiter tests, both audit
      tests (10/10 green in the built image, 2026-12-06).
- [x] Write-path grep gate clean (`smtp|insert|patch|delete|expunge|store`)
      — **DONE 2026-12-15** — triage grep over all `*.py` finds no write
      primitives (only a "PKCE verifier" comment false-positive).

### Phase 5 — Integration + gate (≈1 h, needs approval windows)
- [x] `litellm/config.yml`: add `mcp_office_admin` (streamable HTTP `/mcp`,
      `extra_headers: [Authorization]`, timeout 7200) + header comment —
      **DONE 2026-12-15** — live `config.yml` carries the entry (lines
      417–423) incl. the chuck-personal comment; live + proposed in sync.
- [x] **Do NOT add the server to `family-mcp-full`.** `chuck-personal`
      group created 2026-12-06 (`fc65ddd0-00d3-4b8d-b4cb-f5aed7142f83`):
      `mcp_office_admin` only + chuck's key only (dylan/agents excluded).

- [x] Backup config: `/home/chuck/data/ai-admin` added to the thor.json
      weekly `misc` tar (2026-12-06).
- [x] Apply LiteLLM config (`scripts/litellm-config-apply.sh`) —
      **DONE 2026-12-15** — applied (apply-script swap receipt in commit
      c9138d8 2026-12-13); live config carries the entry; container Up.
- [ ] Verify: chuck key sees the 6 tools via proxy; **dylan key sees
      zero**; an agent key sees zero; `tools/call` E2E with chuck key
      (**OPEN 2026-12-15 — not verifiable from this host**: needs the
      proxy API keys; the group itself is created, see below).
- [ ] Security hygiene pass (house `security-review` checklist): secrets in
      diff, compose interpolation, container perms; state dir 0700/0600
      (**OPEN 2026-12-15** — state dir 0700 + 0600-class files re-confirmed
      on triage, but `audit.jsonl` is 0664; full hygiene pass not done).
- [x] Docs: README + requirements-doc status + proposal lifecycle per
      docs-housekeeping — **DONE 2026-12-15** — server README exists;
      requirements archived to `docs/office-admin-requirements.md` with
      mail-CLOSED banner (commit 4df4722 2026-12-10).

**Total: ≈6–8 h** (requirements estimate 5–7 h + integration/hardening
buffer for the access-group gate).

## 4. Integration checklist (single page)

- [x] `mcp/servers/office_admin/` built + tests green — **2026-12-15**
      (10 tests in `tests/test_phase0.py`; container Up)
- [x] `compose/compose.mcp.yml` service up on `ai-net`, uid 1000, state vol
      — **2026-12-15** (`docker ps`: `mcp_office_admin Up`; compose entry
      at line 471)
- [x] `.env`: GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET / YAHOO_APP_PASSWORD
      — **2026-12-15** (all four names incl. YAHOO_USERNAME present;
      values not inspected)
- [ ] Google OAuth first-run done (paste-the-code) — **BLOCKED 2026-12-15**
      (Google consent Error 400; no token file in the state dir; §8A)
- [x] `litellm/config.yml` mcp_servers entry + apply script run (approved
      window) — **2026-12-15** (entry live at line 421; apply receipt
      commit c9138d8 2026-12-13)
- [ ] New chuck-only access group; dylan + agent keys denied (verified) —
      group **created** 2026-12-06 (`chuck-personal`, `fc65ddd0-…`);
      runtime denial **unverified** (needs proxy keys — 2026-12-15)
- [x] Backup config updated — **2026-12-15** (`ai-admin` path present in
      `scripts/backup-hosts/thor.json`)
- [ ] Security review + grep write-path gate clean — grep gate **clean
      2026-12-15**; full security review still open

## 5. Test plan (summary)

- Unit: caps, token bucket, audit writer/rotation, config fail-fast.
- Integration (real creds): cal list/search, mail list/search/read,
  summarize_day E2E, audit trail coherent.
- Negative: missing env → UNAVAILABLE; expired token → UNAVAILABLE;
  IMAP kill mid-call → UNAVAILABLE; rate limit → RATE_LIMITED + retry_after;
  dylan/agent key → tool not listed.
- Security: egress allowlist (attempt a forbidden host → refused); grep
  write-primitive gate.

## 6. Out of scope (from requirements — do not build)

Send/reply/forward, calendar writes, label management, multi-account, UI,
`mode` values beyond `"read"`, any LLM-facing audit-read tool. Future
draft/send escalation stays a plan only (§"Future" of the requirements doc).

## 7. Rollback

- Remove compose service + `docker compose down` the server; remove
  litellm `mcp_servers` entry and re-apply config (rollback script prints
  on failure; `litellm-config-rollback.sh` exists).
- Remove the new access group; keys unaffected.
- Revoke Google OAuth grant + Yahoo app password at the providers.
- No public surface touched at any point → no Caddy/CF/registry changes.

## 9. Build order (agreed 2026-12-06)

**Office admin first, then roadtrip** — serial, office admin leads:

1. **Office admin (this doc) first** — smaller (~6–8 h), and it exercises
   the full integration spine (new streamable-HTTP server + a *new* access
   group + a LiteLLM apply window) at low stakes. Everything roadtrip needs
   except the new-group pattern (roadtrip rides `family-mcp-full`) is proven
   by the time office admin ships.
2. **Roadtrip second** — bigger (~8–10 h) with more moving parts (MySQL
   migration, budget guard, metrics, render_map spike). Better to start it
   with the integration mechanics already debugged.
3. **Chuck's manual steps (§8A of each doc) can be done anytime in
   parallel** — neither blocks the other's build; office admin needs its
   creds before Phase 1's live test, roadtrip before its Phase 1.
4. Future tickets (not in this sequence): roadtrip orchestration skill,
   son onboarding, general MCP-usage Grafana dashboard, office-admin
   draft/send phases.

## 8. Decisions (locked 2026-12-06, chuck)

- **Language: Python 3.12**, house pattern (overrides the requirements
  doc's TypeScript sketch — same architecture, house idioms).
- **Access: new chuck-only group `chuck-personal`** holding only
  `mcp_office_admin`; `family-mcp-full` never receives this server.
- **Folders: any folder, read-only**, default INBOX; inbox is the focus,
  arbitrary-folder read pre-positions the future write phase (move-to-folder).
- **Credentials: chuck manual steps** — instructions in §8A.
- Audit retention stays local (host file + rotations, 7 days, no NAS
  shipping) — no objection raised; flag if you want it shipped.

## 8A. Manual prerequisite steps (chuck) — needed before Phase 1 live test

**Google (OAuth client for Calendar read):**
1. https://console.cloud.google.com → create (or pick) a project, e.g.
   `homelab-ai-admin`.
2. APIs & Services → Library → enable **Google Calendar API**.
3. APIs & Services → OAuth consent screen → External → fill app name +
   your email; add your Google account as a **Test user**; keep it in
   *Testing* mode at first — then flip to **In production** once it works
   (single-user personal app: Google treats it as internal, no review, and
   the refresh token stops the 7-day Testing-mode expiry).
4. Credentials → Create Credentials → **OAuth client ID** → type
   **Desktop app** → create. Copy the **client ID + client secret**.
5. Supply both for the homelab `.env` as `GOOGLE_CLIENT_ID` /
   `GOOGLE_CLIENT_SECRET` (I'll wire the entries; never commit values).

First-run auth then works as designed: I run `auth google` on Thor, it
prints the URL, you open it in your laptop browser, Allow, and paste the
short code back at the prompt (paste-the-code — no callback port).

**Yahoo (app password for IMAP):**
1. Sign in at https://account.yahoo.com (the Yahoo **account** page — not
   the mail-app settings).
2. Left panel → **Account security** (a.k.a. "Sign-in & security").
   Confirm **2-step verification is ON** — required; Yahoo only issues app
   passwords with 2FA. (If off: turn it on first — phone-based.)
3. Still under Account security → **App passwords** (may sit under
   "Third-party apps with account access" / "Manage app passwords").
   **Not** "Passkeys" — passkeys are device login credentials, a different
   feature; ignore that section.
4. Generate app password → label `homelab-ai-admin` → copy the generated
   code (shown once).
5. Supply **both** values: your Yahoo email address → `YAHOO_USERNAME`
   (the IMAP login user) and the code → `YAHOO_APP_PASSWORD` (paste to me
   or drop in `.env` yourself — your preference). The account password is
   NEVER used or stored.

That's all the dashboard work. The passcode-style flows you mentioned map
exactly: Yahoo = app password (a passcode), Google = paste-the-code OAuth
(also a one-time code paste).

**Yahoo — RESEARCHED 2026-12-06, app password NOT AVAILABLE on chuck's
account (decision pending: B vs C):**
- Yahoo help SLN15241 (current): the option is "Create app password" under
  **"External connections"** on the Account Security page — and "app
  passwords aren't available for all accounts; if you don't see it, it is
  not available for your account" (server-side gating; 2SV-on doesn't
  guarantee it). Chuck: 2SV confirmed ON, section absent → not offered.
- Basic-auth IMAP discontinued (SLN36636); developer.yahoo.com no longer
  offers individual mail-API/OAuth registration (mail docs 404 / redirect
  to the bulk-sender portal) → XOAUTH2-via-own-app is not a viable route.
- **B (recommended): Yahoo → Gmail auto-forward + Gmail API** (`gmail.readonly`
  on the SAME OAuth client as calendar — one more scope + one re-approve).
  Limitation: forwarding covers mail arriving after setup, not history.
  All phase-2 guards (caps/audit/limits/read-only) unchanged; only the
  backend module changes (yahoo/imap.py → google/gmail.py).
- **C: defer mail (phase 2), ship calendar (phase 1)** — phases independent.
- 30-second hail-Mary (Yahoo-documented): the button can render only in a
  browser signed into Yahoo for several days, never incognito — tried
  2026-12-06 in the everyday browser, section still absent (chuck).

**Yahoo mail — CLOSED 2026-12-10 (chuck): not doing it.** Was parked
2026-12-06 pending a revisit; now formally closed — auto-forward (option
B) requires a paid Yahoo Mail plan (rejected), and options A/C are dead
(above). Mail tools stay fail-closed stubs; if mail ever returns the
source will NOT be Yahoo. See `docs/office-admin-requirements.md`
(RETIRED banner) for the full rationale.

**Google OAuth consent — PARKED 2026-12-06 (chuck: bailing for now).
Error 400 persists after branding + test-user fixes (choukalos@gmail.com
added as test user).** Resume path: regenerate with
`docker exec mcp_office_admin python auth_google.py url > tmp/google-auth-url.txt`
inside the container, chuck opens it, sends the code back. Debug next time
with the EXACT address-bar URL + error text at the 400 (that pinpoints it:
redirect_uri_mismatch vs invalid_scope vs consent-screen issue). Server
code is done, deployed, tested (10/10); only the one-time browser consent
is outstanding. *(re-confirmed 2026-12-15: still parked — no token file on
the host.)*

## Remaining work (2026-12-15 triage)

Genuine open items after triaging every checkbox against shipped reality —
phrased as kanban-idea candidates:

1. **Debug + complete Google OAuth consent (Error 400)** — resume via the
   §8A path (`docker exec mcp_office_admin python auth_google.py url`),
   capture the exact address-bar URL + error text at the 400; unblocks all
   calendar work.
2. **Calendar manual fetch/search test** with real creds once consent
   lands (Phase 1 exit test: windowed fetch + client-side filter, 200-cap).
3. **Implement `summarize_day` digest composition** (Phase 3: requirements
   output shape, 50-event/25-highlight caps, email block omitted when
   `include_email=false` — calendar-only since mail is closed).
4. **E2E `summarize_day`** → digest the LLM can present (after #3 + #1).
5. **Wire the egress allowlist into the HTTP client** (Phase 4:
   `config.egress_allowlist` is defined but not enforced anywhere).
6. **Fail-closed tests**: missing env, expired/unrefreshable token (IMAP
   disconnect cases moot — mail closed).
7. **Runtime key-gate verification**: chuck key sees the 6 tools via the
   proxy, dylan + agent keys see zero, `tools/call` E2E with chuck key
   (needs the proxy API keys — not doable from this host).
8. **Security hygiene pass** (house `security-review` checklist): secrets
   in diff, compose interpolation, container perms; note `audit.jsonl` is
   0664 on the 0700 state dir — tighten if desired.
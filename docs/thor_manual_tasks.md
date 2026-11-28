# Thor Manual Tasks

> Tasks that require Chuck's manual intervention.
> Updated: 2026-11-28 (Phase 16a pre-work added — generate + install SSH
> keypairs on laptop + Mac Studio on both servers BEFORE Phase 16; Phase 16
> rewritten for headless safety — cloud-init drop-in trap, ufw v4+v6 rules
> incl. the router ULA prefix, 10-min auto-rollback watchdog; D4 resolved:
> single /22 segment)
> Prior: 2026-11-15 (cleanup pass — items 2/3/4/5/8/9/10 verified done or
> superseded against the live system; only #12 SSH hardening remains open)
> Prior: 2026-11-06 (Phase 16 added — SSH hardening on thor, LAN session
> only; Tailscale plan dropped in favor of router OpenVPN)

---

## Phase 0 - Backup

```text
MANUAL TASK FOR CHUCK:
Reason:
A real backup requires preserving production config and data before structural changes.
Command:
DONE (2026-08-26/28): scripts/backup-memory.sh — copies .env + snapshots the
mem0_memories Qdrant collection to /home/chuck/data/backups/; restore tested
into a throwaway Qdrant (2026-08-28). Git covers config/code; .env is copied
into the archive.
Expected impact:
None if done as copy/archive only.
Rollback:
Restore from backup archive.
Validation:
Confirmed: .env + mem0_memories snapshot present; restore round-trip verified
(points_count matches, payloads readable). Other collections (family_kb,
mem0migrations) are not in scope for this script — family_kb has no
production data (18 curated docs, re-ingestable).
```

---

## Phase 3 - Public Access Changes

> **DONE (verified 2026-11-15)** — public access changes were implemented and
> reviewed across the Sept–Nov 2026 security work; the living doc is
> `docs/thor_public_access_model.md` (Caddy key gate live + verified 2026-11-15,
> key table current, 6 tunnel domains inventoried). Original task text below.

```text
MANUAL TASK FOR CHUCK:
Reason:
Changing public access can expose private services or interrupt existing public apps.
Command:
TBD after Qwen drafts Caddy/Cloudflare changes.
Expected impact:
Could affect the blog portal, Invest Hub, Siri, or LiteLLM access.
Rollback:
Restore previous Caddyfile and Cloudflare Tunnel config.
Validation:
Confirm the blog portal, Invest Hub, Siri, and LiteLLM still work and no admin endpoints are exposed.
```

---

## Phase 10 - LiteLLM MCP Config

> **DONE (verified 2026-11-15)** — 12 MCP servers live in `litellm/config.yml`
> (all connected via docker DNS; per-key access groups per security Phase 2).
> Original task text below.

```text
MANUAL TASK FOR CHUCK:
Reason:
Registering MCP tools in LiteLLM may require LiteLLM config reload or proxy restart.
Command:
Review litellm/draft/*.yaml files. Copy approved sections into live litellm/config.yml. Restart/reload LiteLLM.
Expected impact:
LiteLLM may briefly interrupt active clients during restart.
Rollback:
Restore previous LiteLLM config and restart/reload LiteLLM.
Validation:
LiteLLM health works, existing model aliases work, Open WebUI can chat, and MCP discovery works for a test key only.
```

---

## Phase 10 - Model Aliases & Per-Key Restrictions

> **RESOLVED DIFFERENTLY (verified 2026-11-15)** — the `local/*` alias draft
> was **never implemented** and was superseded by the live LiteLLM config
> (see `docs/thor_model_alias_registry.md`: live aliases = `matrix-coder`,
> `matrix-gemma4-moe`, `studio-gemma4-*`, `embeddings`, `homelab-embedding-v1`,
> `hf-sd3`). Per-key restrictions landed via security Phase 2 (default-deny +
> `family-mcp-full` access group) + the model-scoped `memory-service` key.
> Original task text below.

```text
MANUAL TASK FOR CHUCK:
Reason:
Adding model aliases (local/*) and per-key model allowlists changes how clients access models. Existing clients using matrix-coder etc. should continue to work during transition.
Command:
Review litellm/draft/model-aliases.example.yaml. Add local/* aliases alongside existing model names. Configure per-key allowlists in LiteLLM.
Expected impact:
New aliases available. Old names still work. Clients can migrate at their own pace.
Rollback:
Remove new aliases from LiteLLM config and reload.
Validation:
curl with each key to verify allowed/denied model access is correct.
```

---

## Phase 11 - Presenton Auth Hardening

> **SUPERSEDED 2026-09-04** — Presenton is now passwordless + LAN-only
> (`DISABLE_AUTH=true`, no public route, port bound to `${THOR_IP}:5000`).
> `PRESENTON_AUTH_PASSWORD` removed from `.env`; this task no longer applies.
> Family access: `http://thor.local:5000`.

```text
MANUAL TASK FOR CHUCK:
Reason:
Presenton uses HTTP Basic auth. Set `PRESENTON_AUTH_PASSWORD` in `.env` before enabling remote skill access.
Command:
Edit Presenton environment variables in compose/compose.ai-core.yml (PRESENTON_AUTH_USERNAME, PRESENTON_AUTH_PASSWORD). Restart Presenton container only.
Expected impact:
Brief Presenton downtime during restart. Skill runner will reconnect on next request.
Rollback:
Restore previous credentials in compose file and restart Presenton.
Validation:
Presenton UI loads with new credentials. Skill runner generates presentations successfully.
```

---

## Phase 12 - Enable Skill Runner Prometheus Metrics

```text
MANUAL TASK FOR CHUCK:
Reason:
Skill runner needs to expose /metrics for Victoria Metrics scraping.
Command:
Add prometheus_client FastAPI middleware to skills/runner/main.py (implementation to be provided). Restart skill runner.
Expected impact:
New /metrics endpoint on port 8091. No impact on existing endpoints.
Rollback:
Remove middleware from main.py. Restart skill runner.
Validation:
curl http://localhost:8091/metrics returns prometheus-formatted metrics.
```

---

## Phase 12 - Extend Victoria Metrics Scraping

```text
MANUAL TASK FOR CHUCK:
Reason:
Victoria Metrics needs to scrape new endpoints: skill runner, Qdrant, and optionally Caddy.
Command:
Add scrape targets to Victoria Metrics config (draft in thor_observability_plan.md). Restart Victoria Metrics.
Expected impact:
New metrics collected. No impact on existing scrapes.
Rollback:
Remove new scrape targets from Victoria Metrics config. Restart Victoria Metrics.
Validation:
Victoria Metrics API returns data for new job names.
```

---

## Phase 12 - Create Grafana Dashboards

> **DONE (verified 2026-11-15)** — 8 dashboards provisioned in
> `grafana/dashboards/` (homelab-overview, ai-work-spend, harness-learning,
> mysql, dcgm, node-exporter-full, cadvisor, prometheus); in active use
> (Grafana confirmed working from Mac Studio 2026-11-15). Original task text
> below.

```text
MANUAL TASK FOR CHUCK:
Reason:
New dashboards needed for Skill Runner, MCP Tools, Public Endpoints, and Platform Health.
Command:
Create Grafana dashboard JSON files in the provisioned dashboards directory. Reload Grafana provisioning.
Expected impact:
New dashboards visible in Grafana on port 3001.
Rollback:
Delete dashboard JSON files and reload Grafana provisioning.
Validation:
Dashboards render with data from Victoria Metrics.
```

---

## Phase 14 - Skill Runner Caddy Routing

> **DONE (verified 2026-11-15)** — skill-runner is routed via
> `siri.choukalos.com` (`/siri/*` → `skill-runner:8091` in `caddy/Caddyfile`;
> route live + key-gated, verified 2026-11-15). LAN access via
> `192.168.4.54:8091`. Original task text below.

```text
MANUAL TASK FOR CHUCK:
Reason:
Skill runner needs a Caddy route for LAN access and eventual remote access (Siri channel).
Command:
Add Caddy route for skill runner (e.g., skill.thor.lan or internal path on existing host). Draft Caddyfile snippet to be provided.
Expected impact:
Skill runner accessible via Caddy on LAN. No public exposure initially.
Rollback:
Remove Caddy route. Restart Caddy.
Validation:
Skill runner health endpoint reachable through Caddy. Existing services unaffected.
```

---

## Phase 14 - Cloudflare Tunnel (If Needed)

> **RESOLVED — no extra routes needed (verified 2026-11-15)** — all public
> access rides the existing 6 tunnel domains (llm, siri, invest, api,
> choukalos.com, plausible); no additional remote endpoints have been needed
> since (Open WebUI removed 2026-11-15). Revisit only if a new service needs
> public reach. Original task text below.

```text
MANUAL TASK FOR CHUCK:
Reason:
If remote skill access is needed beyond Siri (which goes through existing tunnel), new Cloudflare routes may be needed.
Command:
TBD. Depends on which endpoints need remote access. Current plan: only Siri path through existing siri.choukalos.com route.
Expected impact:
New public endpoint. Must verify no unintended exposure.
Rollback:
Remove Cloudflare Tunnel route.
Validation:
New endpoint works from outside. No admin endpoints exposed.
```

---

## Phase 15 - Media Pipeline Public Route + Portal /files/*: Cloudflare Cache Rules (Done — 2026-09-07)

```text
COMPLETED 2026-09-07 (Cloudflare dashboard — no API/DNS change needed).
Verified same day:
  - /files/*: edge revalidates every ~60s (cf-cache-status EXPIRED/
    REVALIDATED at 60–71s after cache, HIT within); new origin
    Last-Modified propagates; stale entry purged. T1 overwrite test
    passed: new content-length live at the bare public URL within 15s.
  - /media/pipeline/dl/*: cf-cache-status DYNAMIC (edge does not cache —
    bypass); downloads served from origin. Fine as-is; switch the rule to
    "Cache eligible, 1h" if edge caching is ever wanted.
  - Note: browser-facing header shows max-age=14400 (pre-existing CF
    zone-level browser-TTL override), but the edge itself revalidates on
    the 60s origin TTL — re-published files appear at the edge within ~60s.
Original task (kept for rollback reference):
Reason:
Two public paths need correct edge-cache behavior after the 2026-09-07
origin changes:
  1. GET /media/pipeline/dl/<token> on siri.choukalos.com (new public
     signed-URL route, Caddy @siri_pipeline → matrix :8189).
  2. /files/* on choukalos.com (portal T1: origin now sends
     max-age=60, must-revalidate + Last-Modified and answers
     If-Modified-Since with 304 — re-published files were previously
     invisible behind the CF edge for up to 4h).
Dashboard steps:
1. Cloudflare dashboard → choukalos.com → Rules → Cache Rules → Create rule.
2. Rule name: "Media pipeline signed URLs".
3. Expression (host + path prefix):
     host equals siri.choukalos.com AND
     starts_with(http.request.uri.path, "/media/pipeline/dl/")
4. Behavior: "Cache eligible", Edge TTL = 1 hour (or "Default TTL").
   Signed URLs are safe to edge-cache: the token is in the URL and a cached
   copy serves the same bytes. If you prefer zero edge caching, use
   "Bypass cache" instead — downloads still work (slower repeat fetches).
   Do NOT create a rule caching POST /media/pipeline/upload (POSTs are
   never cached by CF; informational).
5. Second rule: name "Portal files drop zone", expression:
     host equals choukalos.com AND
     starts_with(http.request.uri.path, "/files/")
   Behavior: "Cache eligible", Edge TTL = 60 seconds (matches the origin's
   new max-age=60, must-revalidate; the origin answers revalidation with
   304, so it costs bytes, not the full file).
6. Purge the stale edge entry for the video (otherwise the old copy with
   the 4h TTL keeps being served until it expires): Caching → Manage Cache
   → Purge → Custom URL(s):
     https://choukalos.com/files/video/peanut_doc_final.mp4
   (or "Purge everything by hostname" for choukalos.com if you prefer).
7. Save. No tunnel/DNS change required — both routes already exist
   (Caddy @siri_pipeline + portal /files/, verified 2026-09-07).
Expected impact:
  - /media/pipeline/dl/*: repeat fetches served from edge (faster, less
    LAN load). No new exposure: /dl_token and the rest of the pipeline API
    are not proxied publicly (Caddy 404s them).
  - /files/*: re-published files visible at the edge within ~1 min
    (origin revalidates every 60s, 304 when unchanged).
Rollback:
Delete the cache rule(s) in the dashboard. Signed URLs and /files/* keep
working via origin (Caddy → matrix / portal).
Validation:
  # media pipeline (token from mcp_media.media_pull):
  curl -sI "https://siri.choukalos.com/media/pipeline/dl/<token>" | grep -i cf-cache-status
  #   first fetch: MISS/DYNAMIC; second fetch: HIT if the rule is active
  # portal:
  curl -sI "https://choukalos.com/files/video/peanut_doc_final.mp4" | grep -iE "cf-cache-status|content-length"
  #   after the purge: revalidation flow (HIT within 60s, MISS after)
  # T1 acceptance (needs sudo — root-owned file):
  #   sudo cp peanut_doc_final.mp4 /tmp/ ; write a different-sized test
  #   copy; within ~2 min the bare public URL shows the new content-length;
  #   restore the original (sha256-verify).
```

---

## Phase 16a - SSH keypairs: laptop + Mac Studio → thor + matrix (PRE-WORK — do before Phase 16)

> **WHY:** Phase 16 turns off password SSH on thor. Both servers are
> headless — a working key is the lifeline. Thor's
> `~/.ssh/authorized_keys` is **empty (0 bytes, verified 2026-11-28)** and
> chuck logs in by password today, so this must land and be **verified**
> before any sshd/ufw change. Zero-risk: nothing is removed or changed,
> only a key line is added. Do it from each machine over the LAN
> (Wi-Fi/Ethernet at home).

**Key registry (fill in as each lands):**

| Machine | Key file | Comment | Installed on | Verified key-only |
|---|---|---|---|---|
| laptop | `~/.ssh/id_ed25519` | `chuck-laptop` | thor + matrix | ☐ |
| Mac Studio | `~/.ssh/id_ed25519` | `chuck-studio` | thor + matrix | ☐ |

```text
MANUAL TASK FOR CHUCK (on the LAPTOP first, then repeat on the MAC STUDIO):
Reason:
Generate a dedicated SSH keypair on each client machine and install it on
both servers (thor 192.168.4.54 + matrix 192.168.4.55), so key auth is the
verified lifeline before Phase 16 disables password auth.
Command:
1. Generate a key if none exists (on the laptop, then the studio):
   `ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -C "chuck-laptop"`
   (studio: `-C "chuck-studio"`).
   - If a keypair already exists and you're happy with it, reuse it —
     just make the comment identify the machine:
     `ssh-keygen -c -C "chuck-laptop" -f ~/.ssh/id_ed25519`
   - Passphrase: none — matches the existing thor `id_ed25519_matrix`
     convention (LAN-only key, low value if the laptop is stolen; an
     attacker would need LAN access anyway). Use a passphrase if you
     prefer — just make sure you can type it at 2am.
2. Install on BOTH servers (password prompt expected — that's today's auth):
   `ssh-copy-id -i ~/.ssh/id_ed25519.pub chuck@192.168.4.54`
   `ssh-copy-id -i ~/.ssh/id_ed25519.pub chuck@192.168.4.55`
   (no ssh-copy-id? `cat ~/.ssh/id_ed25519.pub | ssh chuck@192.168.4.54
   'mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys'`)
3. VERIFY key-only login in a NEW terminal (old session stays open):
   `ssh -o PasswordAuthentication=no -i ~/.ssh/id_ed25519 chuck@192.168.4.54`
   `ssh -o PasswordAuthentication=no -i ~/.ssh/id_ed25519 chuck@192.168.4.55`
   Optional convenience: `~/.ssh/config` entries
   (`Host thor` / `HostName 192.168.4.54` / `User chuck` /
   `IdentityFile ~/.ssh/id_ed25519` / `IdentitiesOnly yes`, same for matrix).
4. Confirm the key landed with the machine-identifying comment:
   `ssh chuck@192.168.4.54 'tail -n 3 ~/.ssh/authorized_keys'`
   (expect the `chuck-laptop` / `chuck-studio` comment) — tick the
   registry table above.
Expected impact:
Adds one line to authorized_keys on each server per machine. Password auth
still works — nothing is removed. Zero-risk.
Rollback:
Remove the added line from ~/.ssh/authorized_keys on the server(s).
Validation:
- key-only session succeeds on BOTH servers from BOTH machines
- password auth still works (unchanged until Phase 16)
```

---

## Phase 16 - SSH Hardening + ufw on Thor (LAN session only — do when at home)

> **WHEN:** Next time at home, from a **LAN session** (Wi-Fi/Ethernet on the
> home network) — **not via the router OpenVPN** (`10.8.0.2` is NOT in the
> ufw allow-list). Remote access currently rides the router's OpenVPN, so a
> lockout mid-change would kill the only remote path. Full context:
> `security_todo.md` Phase 5 (SSH baseline F9 + ufw allow-list).
>
> **⚠️ HEADLESS (2026-11-28):** thor has no monitor/KVM/IPMI/BMC (`ipmitool`
> absent) — a lockout means physical re-cabling. Safety nets baked into the
> steps below: (a) laptop key installed + verified in a fresh key-only
> session FIRST (step 0), (b) keep a live session open the whole time
> (established connections survive ufw enable), (c) a 10-minute
> auto-rollback watchdog on ufw (step 4). Do step 0 on **both** servers
> (thor + matrix) before touching sshd/ufw on either.

```text
MANUAL TASK FOR CHUCK:
Reason:
Harden sshd on thor (key-only, no root login) + enable the ufw host
firewall (single /22 LAN allow, v4 + v6). Tailscale was dropped 2026-11-06;
host sshd is the main remote entry point. Do it from a LAN session so a
misstep can't lock out the only remote access path.
Command:
0. KEY FIRST — PRE-WORK (Phase 16a, both client machines × both servers,
   zero-risk): laptop + Mac Studio keypairs generated and installed on
   thor + matrix, key-only login verified from each machine. If not done
   yet, do Phase 16a NOW before continuing. Keep the old (password)
   session open as the lifeline until the key-only session is verified.
1. Baseline: `sshd -T | grep -iE '^(passwordauthentication|permitrootlogin|kbdinteractiveauthentication|pubkeyauthentication)'`
2. sshd drop-in — ⚠️ CLOUD-INIT TRAP: `/etc/ssh/sshd_config.d/` contains
   `50-cloud-init.conf` (27 bytes, almost certainly `PasswordAuthentication
   yes`). sshd is first-match-wins in lexical order — a `99-*.conf` file
   will NOT override it. Either edit `50-cloud-init.conf` in place
   (yes -> no) or name the new drop-in `10-hardening.conf` (sorts first).
   Ensure: `passwordauthentication no`, `permitrootlogin no`,
   `pubkeyauthentication yes`. Check `sshd -t` BEFORE reload.
3. `systemctl reload ssh` (reload, not restart — keeps this session).
   Open a SECOND terminal, verify key auth works there BEFORE closing the
   first session.
4. ufw (security_todo.md Phase 5) — with auto-rollback watchdog:
   sudo ufw default deny incoming
   sudo ufw default allow outgoing
   sudo ufw allow from 192.168.4.0/22              # home LAN v4 (DHCP .4–.7)
   sudo ufw allow from fdc0:ae56:ce7f:49b5::/64    # home LAN v6 (router ULA)
   nohup sudo bash -c 'sleep 600 && ufw disable' >/dev/null 2>&1 &
   echo $! | sudo tee /tmp/ufw-watchdog.pid        # WATCHDOG: self-disables in 10 min
   sudo ufw enable
   (The v6 rule is REQUIRED: the current SSH session to thor rides IPv6 ULA
   — ufw default-deny covers v6 too, so v4-only rules would break v6
   reconnects.)
5. Verify per security_todo.md Phase 5 (LAN v4 + v6, a .5.x device,
   cellular negative test, `ss -tlnp` unchanged). Then kill the watchdog:
   `sudo kill $(cat /tmp/ufw-watchdog.pid)`.
Expected impact:
Password ssh to thor stops working; key auth unchanged. ufw: only the home
LAN (v4 /22 + v6 ULA) can reach thor; everything else denied. Nothing
changes for LAN sessions while working.
Rollback:
- ufw: `sudo ufw disable` (or do nothing — the watchdog self-disables
  within 10 minutes)
- sshd: revert the drop-in / `50-cloud-init.conf` change +
  `systemctl reload ssh`
Validation:
- `sshd -T | grep -iE '^(passwordauthentication|permitrootlogin|pubkeyauthentication)'`
  shows the hardened values (passwordauthentication no, permitrootlogin no)
- fresh LAN session logs in with key; password login refused
- `sudo ufw status verbose` shows the 2 allow rules; LAN client (v4 AND v6)
  still reaches thor; cellular direct-connect to 192.168.4.54:3001 fails
```

---

## Phase 17 - Matrix 8189 → LAN-only (post-P12-A file-bridge cutover)

> **✅ DONE 2026-11-26 (validated from thor).** Mechanism: pipeline service
> rebound `0.0.0.0:8189` → `192.168.4.55:8189` (LAN IP only; the ufw
> deny-from-any + allow-LAN layer is deferred as an optional extra — the
> rebind alone achieves LAN-only). Validation: LAN `192.168.4.55:8189/health`
> → 200; external vantage points (check-host.net US + IL) TCP
> `104.5.56.59:8189` → connection timeout (filtered); public download via the
> bridge → 200 + sha256 identical (full path CF → tunnel → Caddy → bridge →
> Matrix on the LAN); bridge `/health` `pipeline_reachable: true`.

> **WHEN:** After the P12-A cutover is live on thor (`mcp_filebridge` up +
> Caddy reloaded — task 16, 2026-11-26). Once the public file routes go
> through the bridge, matrix 8189 is no longer an internet origin and its
> public bind can be closed. Do it from a LAN session (or the router
> OpenVPN — matrix is a separate host, so a lockout can't affect thor's
> remote path).

```text
MANUAL TASK FOR CHUCK (owner: chuck; host: matrix, 192.168.4.55):
Reason:
Post-P12-A, the only public consumers of matrix 8189 (siri.choukalos.com
/media/pipeline/dl|upload) now relay through mcp_filebridge on ai-net —
matrix 8189 no longer needs to be reachable from the internet. Close the
public bind so the GPU host's pipeline API is LAN-only (defense-in-depth;
also removes the canary target from the public surface).
Command:
1. Confirm the cutover is live first (thor): `docker exec caddy cat
   /etc/caddy/Caddyfile | grep mcp_filebridge` (4 upstreams) and a public
   download via https://siri.choukalos.com/media/pipeline/dl/<fresh-token>
   returns 200.
2. On matrix: find the pipeline API bind (compose file / uvicorn args / ufw
   rule for 8189) and rebind 0.0.0.0:8189 -> 192.168.4.55:8189 (or add
   `sudo ufw deny 8189 from any to any` + `sudo ufw allow 8189 from
   192.168.4.0/24` if the bind must stay 0.0.0.0).
3. Restart only the pipeline service on matrix (targeted, not the whole
   stack). Expected impact: nothing changes for thor/ai-net consumers
   (mcp_media + mcp_filebridge reach it on the LAN).
Rollback:
Revert the bind/ufw change + restart the pipeline service (public route
works again via the old bind; the bridge relay is unaffected either way).
Validation:
- From thor (ai-net): `curl -s http://192.168.4.55:8189/health` -> 200
- From OUTSIDE the LAN (e.g. this task container's vantage or a phone on
  cellular): `curl -s -m 5 http://192.168.4.55:8189/health` -> times out / refused
- Public download via the bridge still 200 (full path CF -> tunnel -> Caddy
  -> bridge -> matrix on the LAN)
```

---

## Phase 6 - Install key-watch timers (one-time, sudo)

> **✅ DONE 2026-11-27 23:23 UTC.** `sudo scripts/key-watch-install-timers.sh`
> run by chuck. Verified: `key-watch.timer` active (5-min cadence, first
> service run clean — `key-auth-watch: ok (0 401(s) in window)` +
> `key-spend-watch: ok (7 key(s) tracked)`, exit 0) + `key-audit-monthly.timer`
> active (next run 2026-12-01 06:00 UTC).

```text
MANUAL TASK FOR CHUCK (owner: chuck; host: thor):
Reason:
SEC Phase 6 — install + enable the 5-min key/auth watch timer (401 spike
+ LiteLLM spend) and the monthly key audit timer. Units are in
scripts/systemd/ (key-watch.service/.timer, key-audit-monthly.service/.timer);
the installer copies them to /etc/systemd/system, reloads, enables + starts.
Command:
  sudo scripts/key-watch-install-timers.sh
Validation:
- systemctl list-timers 'key-*' --all shows key-watch.timer (next run ~5 min)
  + key-audit-monthly.timer (next run 1st of month 06:00 UTC)
- sudo systemctl start key-watch.service && journalctl -u key-watch.service -n 10
  shows "key-auth-watch: ok" + "key-spend-watch: ok"
- Grafana "Security Monitoring" → "Key & Auth — Phase 6" row: Watch healthy = 1
Rollback:
  sudo systemctl disable --now key-watch.timer key-audit-monthly.timer
  (removing the units is optional: sudo rm /etc/systemd/system/key-*.{service,timer} && sudo systemctl daemon-reload)
```

---

## Phase 6 - Post-absence log review (log-review habit)

> **WHEN:** After any trip/absence (or whenever you haven't looked at the
> box for a while). ~2 minutes. The 5-min `key-watch` timer + Grafana cover
> continuous detection; this is the human skim for the period you were away.

```text
MANUAL TASK FOR CHUCK (owner: chuck; host: thor):
Reason:
SEC Phase 6 item 5 — a standing habit: skim the public-route auth logs and
LiteLLM spend for the absence window, so a slow-burn anomaly (a leaked key
being used at low volume, a misconfigured client 401-ing all week) gets a
human look even though the automated thresholds didn't trip.
Command:
1. 401s on the gated public routes for the last 7 days (access logs are
   JSON on caddy stdout; the `log @llm` / `log @siri` directives landed
   2026-11-27):
     docker logs caddy --since 7d 2>&1 | grep 'http.log.access' \
       | python3 -c "import sys,json,collections; c=collections.Counter(); [c[(json.loads(l).get('request') or {}).get('host','?')] += 1 for l in sys.stdin if l.strip().startswith('{') and json.loads(l).get('status')==401]; print(dict(c)) or 'no 401s in window'"
   Expected: {} (no 401s) or a handful (stale client / scanner). Sustained
   volume = the key-auth-401 alert would have fired — check
   /home/chuck/data/security/alerts.log if it did.
2. LiteLLM spend for the keys (totals since creation; compare against the
   Grafana "Key & Auth — Phase 6" spend trend for the period):
     ./homelab.sh key audit
   (also runs the full inventory audit — drift vs snapshot, rotation-due
   flags >90d, blocked keys). Or just the spend line:
     source .env && curl -s -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
       http://192.168.4.54:4000/spend/keys | python3 -m json.tool | grep -E 'key_alias|"spend"'
3. Unread security alerts (Phase 10 feed — includes key-auth-401 / key-spend
   / key-audit lines):
     ./homelab.sh security status
Rollback:
n/a (read-only checks).
Validation:
- Step 1 prints a host->count map (or "no 401s in window")
- Step 2 report: /home/chuck/data/security/reports/key-audit-<date>.md
- Step 3 prints "alerts: N total, M unread since last status"
```

---

## Summary of Pending Manual Tasks

| # | Phase | Task | Priority |
|---|---|---|---|
| 1 | 0 | Execute backup | ✅ DONE 2026-08-26/28 — `scripts/backup-memory.sh`, restore tested |
| 2 | 3 | Review public access changes | ✅ DONE — implemented + reviewed Sept–Nov 2026 security work; living doc `docs/thor_public_access_model.md` (Caddy key gate verified 2026-11-15) |
| 3 | 10 | Apply LiteLLM MCP config | ✅ DONE — 12 MCP servers live in `litellm/config.yml` (verified 2026-11-15) |
| 4 | 10 | Apply model aliases & key restrictions | ✅ RESOLVED DIFFERENTLY — `local/*` draft superseded by live LiteLLM aliases (`docs/thor_model_alias_registry.md`); per-key scoping via security Phase 2 access groups + model-scoped memory-service key |
| 5 | 11 | Harden Presenton auth | ✅ SUPERSEDED 2026-09-04 — passwordless + LAN-only (`DISABLE_AUTH=true` confirmed in compose); task no longer applies |
| 6 | 12 | Enable skill runner /metrics | ✅ DONE 2026-08-28 — `/metrics` + VictoriaMetrics job `skill-runner` |
| 7 | 12 | Extend Victoria Metrics scraping | ✅ skill-runner done 2026-08-28 (Qdrant/MCP/Caddy drafts open) |
| 8 | 12 | Create Grafana dashboards | ✅ DONE — 8 dashboards provisioned in `grafana/dashboards/` (verified 2026-11-15) |
| 9 | 14 | Skill runner Caddy routing | ✅ DONE — `siri.choukalos.com` `/siri/*` → skill-runner:8091 (verified 2026-11-15) |
| 10 | 14 | Cloudflare tunnel (if needed) | ✅ RESOLVED — no extra routes needed; all public access on the existing 6 tunnel domains (verified 2026-11-15) |
| 11 | 15 | Cloudflare cache rules: `/media/pipeline/dl/*` (siri) + `/files/*` (portal, 60s edge TTL) + purge stale video entry | Done — 2026-09-07 (verified: /files/* 60s revalidation; /dl/* DYNAMIC = bypass; T1 overwrite test passed) |
| 12a | 16a | SSH keypairs: laptop + Mac Studio → thor + matrix (Phase 16 pre-work) | **OPEN** — High — zero-risk, do FIRST (LAN, from each machine) |
| 12 | 16 | SSH hardening + ufw on thor (key-first, key-only ssh, /22 v4+v6 allow) | **OPEN** — High — **LAN session only (at home), not via OpenVPN; headless — follow the step-0 key + watchdog safety nets** |
| 13 | 12 (file bridge) | Matrix 8189 → LAN-only (rebind/ufw on matrix after P12-A cutover is live) | ✅ DONE 2026-11-26 — validated from thor: LAN 200, external vantage timeout, public chain via bridge 200 + sha256 identical |
| 14 | 6 | Install key-watch timers (one-time sudo: `sudo scripts/key-watch-install-timers.sh`) | ✅ DONE 2026-11-27 23:23 UTC — both timers active, first service run clean |
| 15 | 6 | Post-absence log review (401s + spend + alerts) | **OPEN — habit** — ~2 min after any trip/absence (commands in the Phase 6 section above) |

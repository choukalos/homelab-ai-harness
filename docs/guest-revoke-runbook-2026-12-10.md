# Guest key revoke runbook — template (first executed 2026-12-10 on `guest-holiday`)

**Explicit revoke procedure for a guest key — abuse scenario, mid-window,
early window close, or normal expiry.** This is rev 2 item 8 of the
guest-access plan
(plan of record: `docs/guest-access-plan-2026-12-10.md`), which requires it "documented in the handover
prep, not implied". Five steps, in order, each with its own verification.
Substitute the current key's alias / `user_id` / `.env` var name for the
`guest-holiday` / `coworker` / `LITELLM_KEY_GUEST_HOLIDAY` examples.

**Executed 2026-12-10** on `guest-holiday` (window closed pre-handover) —
all five steps verified; see "Revoke record" in
`docs/guest-handover-2026-12-10.md`. Note: the memory API port binds to
`${THOR_IP}:8091`, not localhost — the commands below use that.

Companion doc: `docs/guest-handover-2026-12-10.md` (handover package —
prepared, not executed).

**Key identifiers** (no secret material here): alias `guest-holiday`,
`user_id` `coworker`, key value in `.env` → `LITELLM_KEY_GUEST_HOLIDAY`.

**Recommended flow**: step 1 = `key block` first (instant containment,
reversible), then continue steps 2–5; `key delete` at the end of step 1's
alternative if termination is permanent. Steps 2–5 apply either way.

Run all commands from the repo root on thor. Secrets come from `.env`
(`MEMORY_ADMIN_API_KEY`) — never echo or commit them.

---

## Step 1 — Block or delete the key (containment)

```bash
./homelab.sh key block guest-holiday        # instant, reversible containment
# …or, for permanent termination (instead of / after the block):
./homelab.sh key delete guest-holiday
```

**Verify**:

```bash
./homelab.sh key info guest-holiday         # → blocked: true (or key not found after delete)
curl -s -o /dev/null -w '%{http_code}\n' https://llm.choukalos.com/v1/models \
  -H "Authorization: Bearer $(grep '^LITELLM_KEY_GUEST_HOLIDAY=' .env | cut -d= -f2- | tr -d '\"')"
# → 401 (blocked/deleted keys are rejected by LiteLLM)
```

## Step 2 — Remove the guest identity from skill-runner

Remove the `coworker=…` entry from the `MEMORY_USER_KEYS` line in `.env`
(the mapping that resolves the guest key to `user_id` `coworker`).

**Verify**:

```bash
grep '^MEMORY_USER_KEYS=' .env   # → no `coworker=` entry remains
```

## Step 3 — Restart skill-runner (so the env change takes effect)

```bash
docker compose --env-file .env -f compose/compose.skill-runner.yml up -d skill-runner
```

**Verify**:

```bash
docker ps --filter name=skill-runner --format '{{.Names}} {{.Status}}'   # → Up (recent)
curl -s http://${THOR_IP:-192.168.4.54}:8091/api/memory/health \
  -H "X-API-Key: $(grep '^MEMORY_ADMIN_API_KEY=' .env | cut -d= -f2- | tr -d '\"')" \
  | python3 -c 'import json,sys; print("healthy:", json.load(sys.stdin)["healthy"])'
# → healthy: True
# Identity gone: the guest key no longer resolves to a user:
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://${THOR_IP:-192.168.4.54}:8091/api/memory/search \
  -H "X-API-Key: $(grep '^LITELLM_KEY_GUEST_HOLIDAY=' .env | cut -d= -f2- | tr -d '\"')" \
  -H 'Content-Type: application/json' -d '{"query": "test"}'
# → 403 ("Key not mapped to a user" / invalid)
```

## Step 4 — Wipe the guest private-memory scope

Admin-key endpoint; **clean-unwinds ALL of the guest's private data** for
`user_id` `coworker` across three independent stores (M6 guest gate, landed
2026-12-12): mem0 memories, records-layer rows (tombstoned — includes
episodic session summaries), and profile files (`{uid}.json` + `.md` under
`MEMORY_PROFILE_DIR`). Shared spaces (public/household) are untouched.
**Irreversible** — if anything must be kept first, re-run with `?export=true`
and save the export.

```bash
curl -s -X DELETE http://${THOR_IP:-192.168.4.54}:8091/api/memory/users/coworker \
  -H "X-API-Key: $(grep '^MEMORY_ADMIN_API_KEY=' .env | cut -d= -f2- | tr -d '\"')"
# → {"user_id": "coworker", "deleted": <n>, "records_tombstoned": <n>,
#    "profile_files_removed": <n|0>, ...}
# `deleted` = mem0 memories; `records_tombstoned` = -1 when the records
# layer was unavailable at call time — investigate before trusting the
# unwind. Each store is unwound best-effort and independently (a failure
# in one never skips the others).

# Or via the CLI (same endpoint, prettified response — the new keys print
# automatically):
./cli/memory-admin.sh delete-user coworker
```

**Verify**:

```bash
curl -s http://${THOR_IP:-192.168.4.54}:8091/api/memory/users/coworker \
  -H "X-API-Key: $(grep '^MEMORY_ADMIN_API_KEY=' .env | cut -d= -f2- | tr -d '\"')"
# → {"user_id": "coworker", "count": 0, "memories": []}

# Records tombstone + profile removal, per the server log:
docker logs skill-runner 2>&1 | grep "admin unwind coworker"
# → "admin unwind coworker: mem0=<n> records_tombstoned=<n> profile_files=<n>"

# Profile files gone from the store (host path):
ls /home/chuck/data/user-model/ | grep -i coworker   # → no output
```

## Step 5 — Confirm via key inventory

**Verify** (this step is itself the confirmation):

```bash
./homelab.sh key inventory    # → guest-holiday absent (or shown blocked) — no leftover probe/guest keys
./homelab.sh key audit        # → 0 findings (baseline still matches live inventory)
```

If `key audit` reports drift caused by this revoke, update the baseline
snapshot per the key-sync convention (`scripts/key-sync-check.sh` must stay
ALL IN SYNC).

---

## Notes

- **Retention semantics** (rev 2 item 5, seeded public fact 9): guest private
  memory is kept while the key lives, wiped when the key is deleted, and
  preserved across extensions (re-mint under the same `user_id` keeps it).
  Step 4 is the "wiped when the key is deleted" half — run it whenever the key
  is deleted or the window closes early.
- **Ordering**: step 4 uses the admin API, which is independent of
  `MEMORY_USER_KEYS`; if skill-runner is mid-restart when you get to step 4,
  wait for step 3's health check to pass, then wipe.
- **Expiry day**: the key expires 2026-12-24 on its own (LiteLLM enforces
  expiry); steps 2–5 are still the cleanup of record so no stale identity or
  memory scope lingers.
- No commits are required by this runbook; `.env` is gitignored.
# harness_reflection kanban capture — env runbook (COMPOSE GAP: apply before next recreate)

**Status (verified 2026-12-01 against the live system):**
- `KANBAN_DB_USER` / `KANBAN_DB_PASS` / `KANBAN_DB_NAME` **are** in
  `/home/chuck/homelab/.env` (gitignored) and **are** in the running
  `skill-runner` container env (baked in at container creation
  2026-11-30) — so the fifth input **works right now** (verified:
  `_collect_kanban` live, 14 tasks / 100 events / $156.98 spend in a 7d
  window, no heartbeat rows).
- **GAP:** `compose/compose.skill-runner.yml` has **no** `KANBAN_DB_*`
  `environment:` entries. The container's env is baked in, so the **next
  `docker compose up -d` recreate will silently drop the vars** and the
  input degrades to `kanban: SKIPPED` (designed failure mode — no error,
  just a digest note). Apply the compose block below before the next
  recreate to make the env durable.

## What this is for

`skills/harness_reflection` (weekly closed-loop harness reflection) gained
a fifth capture input on 2026-11-30: **kanban board activity** from the
`ai_kanban` MySQL (same server as the proposals index). It is
SELECT-only, best-effort, and never fails the run.

| Env var          | Value source        | Notes                                   |
|------------------|---------------------|-----------------------------------------|
| `KANBAN_DB_HOST` | module default `192.168.4.54` | MySQL server (same as `MYSQL_DB_HOST`) |
| `KANBAN_DB_PORT` | module default `3306`        |                                           |
| `KANBAN_DB_USER` | `.env` (`ai-kanban`)         | read-only kanban user                     |
| `KANBAN_DB_PASS` | `.env` (env-only — **not committed**, the `proposals.py` pattern; live credentials are never in the repo) | set at import time |
| `KANBAN_DB_NAME` | `.env` (`ai_kanban`)         |                                           |

Host/port/user/name defaults live in `skills/harness_reflection/skill.py`
(module constants, read from the environment at import time). The password
deliberately has an **empty default** — if the var is absent the connect
fails and the input degrades to `kanban: SKIPPED` (never a failed run).

## Where the compose file is (discover, don't guess)

```bash
docker inspect skill-runner \
  --format '{{index .Config.Labels "com.docker.compose.project.config_files"}}'
# → /home/chuck/homelab/compose/compose.skill-runner.yml
```

The container's resolved env (to confirm after applying):

```bash
docker inspect skill-runner --format '{{.Config.Env}}' | tr ',' '\n' | grep KANBAN_DB
```

## Apply steps (the compose gap)

1. **Add the `environment:` entries to
   `compose/compose.skill-runner.yml`**, following the existing `AI_DB_*`
   block pattern (around line 59). The three credentials are already in
   `.env`; host/port are literals (they match the module defaults and are
   not secrets):

   ```yaml
   # ── harness_reflection kanban input (2026-11-30) ──────────
   # ai_kanban MySQL (SELECT only). harness_reflection degrades to
   # "kanban: SKIPPED" in the digest when these are absent/down.
   # NOTE: the running container has these baked in (created 2026-11-30);
   # this block makes them durable across recreates.
   - KANBAN_DB_HOST=192.168.4.54
   - KANBAN_DB_PORT=3306
   - KANBAN_DB_USER=${KANBAN_DB_USER}
   - KANBAN_DB_PASS=${KANBAN_DB_PASS}
   - KANBAN_DB_NAME=${KANBAN_DB_NAME}
   ```

2. **Recreate the container** (env changes require a recreate, not just a
   restart):

   ```bash
   cd /home/chuck/homelab
   docker compose --env-file .env -f compose/compose.skill-runner.yml up -d skill-runner
   ```

3. **Run the key-sync check** — `scripts/key-sync-check.sh` flags any
   `.env` var matching `(_API_KEY|_TOKEN|_SECRET|_PASS|_PASSWORD)$` that
   drifted between `.env` and the running container. `KANBAN_DB_PASS`
   matches that pattern, so run it after the recreate (and keep running
   it after every future key rotation / compose up):

   ```bash
   scripts/key-sync-check.sh
   ```

4. **Verify** (read-only):

   ```bash
   docker inspect skill-runner --format '{{.Config.Env}}' | tr ',' '\n' | grep KANBAN_DB
   ```

   The next scheduled `harness_reflection` run (or a manual trigger) shows
   `- kanban: N task(s) in window, M event(s) ...` in the digest.

## Failure modes (by design)

- DB unreachable / query error / missing `KANBAN_DB_PASS` →
  `_collect_kanban` returns `None`; the run completes, the digest notes
  `kanban: SKIPPED (ai_kanban DB unreachable this run)`, and `kanban:` in
  the analysis payload is `null` (the LLM is instructed that
  `kanban:<card_id>` evidence refs are invalid when KANBAN is null).
- A recreate without the compose block → same degrade (the vars are no
  longer baked in). This is the gap this runbook exists to close.

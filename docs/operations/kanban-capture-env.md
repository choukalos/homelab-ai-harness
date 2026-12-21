# Kanban MySQL env runbook (APPLIED 2026-12-01; metrics fix 2026-12-21)

**Status (verified 2026-12-01): APPLIED.**
- `KANBAN_DB_USER` / `KANBAN_DB_PASS` / `KANBAN_DB_NAME` are in
  `/home/chuck/homelab/.env` (gitignored), and the `KANBAN_DB_*` block is
  in `compose/compose.skill-runner.yml` (added 2026-12-01 after the
  `AI_DB_*` credentials) — the env is now durable across recreates.
- Applied + verified: targeted `docker compose up -d skill-runner`
  recreate; post-recreate live check — `_collect_kanban` returns 13 tasks
  / 100 events / $156.88 spend (7d window), zero heartbeat rows; the
  fifth input no longer depends on baked-in container env.
- `scripts/key-sync-check.sh`: `KANBAN_DB_PASS` in sync. (The 2 flagged
  `SEARCH_API_KEY` drifts are pre-existing false positives — the var is
  intentionally empty in `.env` = search disabled.)
- 2026-12-21: `skills/runner/execution_metrics.py` now uses the same
  `KANBAN_DB_*` read-only configuration and the live MySQL snake_case schema;
  the targeted production rebuild returned real `/metrics` aggregates with no
  MySQL/metrics errors.

## What this is for

`skills/harness_reflection` (weekly closed-loop harness reflection) gained
a fifth capture input on 2026-11-30: **kanban board activity** from the
`ai_kanban` MySQL (same server as the proposals index). It is
SELECT-only, best-effort, and never fails the run. The same `KANBAN_DB_*`
block is also used by `skills/runner/execution_metrics.py` for `/metrics`;
`AI_DB_*` credentials belong to the separate `homelab` database and must not
be substituted for the Kanban metrics connection.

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
`execution_metrics.py` reads the same variables when opening its connection
and aliases the MySQL columns (`qa_rounds`, `created_at`,
`state_changed_at`, `tokens_in`, `tokens_out`) to its existing result shape.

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

## Apply steps (the compose gap) — APPLIED 2026-12-01

1. **Add the `environment:` entries to
   `compose/compose.skill-runner.yml`** (done — the block below is what
   landed, after the existing `AI_DB_*` block around line 59). The three
   credentials are in `.env`; host/port are literals (they match the
   module defaults and are not secrets):

   ```yaml
   # ── harness_reflection kanban input (2026-11-30) ──────────
   # ai_kanban MySQL (SELECT only). harness_reflection degrades to
   # "kanban: SKIPPED" in the digest when these are absent/down.
   # Added 2026-12-01 (runbook apply) — durable across recreates.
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
   it after every future key rotation / compose up). The checker also compares
   repo `.env` bind-mount hashes; after an atomic `.env` replacement, recreate
   containers that mount it so they do not retain the old inode:

   ```bash
   scripts/key-sync-check.sh
   ```

4. **Verify** (read-only):

   ```bash
   docker inspect skill-runner --format '{{.Config.Env}}' | tr ',' '\n' | grep KANBAN_DB
   ```

   The next scheduled `harness_reflection` run (or a manual trigger) shows
   `- kanban: N task(s) in window, M event(s) ...` in the digest.

## Execution metrics verification (2026-12-21)

- `python3 skills/runner/tests/test_execution_metrics.py` → **12 passed**.
- Throwaway-container real DB check → connection OK, `tasks=48`,
  `usage_rows=8731`; `_compute_metrics()` returned populated outcome and
  token-role aggregates.
- Targeted `skill-runner:local` rebuild/recreate → `/health` 200 and `/metrics`
  returned `accepted=40`, `corrected=8`, with no post-deploy MySQL/metrics
  errors. Kanban health still reported `model=matrix-main`.

## Failure modes (by design)

- DB unreachable / query error / missing `KANBAN_DB_PASS` →
  `_collect_kanban` returns `None`; the run completes, the digest notes
  `kanban: SKIPPED (ai_kanban DB unreachable this run)`, and `kanban:` in
  the analysis payload is `null` (the LLM is instructed that
  `kanban:<card_id>` evidence refs are invalid when KANBAN is null).
- A recreate without the compose block → same degrade (the vars are no
  longer baked in). Closed 2026-12-01 — the compose block is in place.

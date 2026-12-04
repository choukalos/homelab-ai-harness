# harness_reflection: capture kanban board state (task events, QA rounds, spend) as a fifth input

- slug: tier2-reflection-kanban-capture
- date: 2026-11-30
- status: applied
- tier: 2
- target user: chuck
- source: chuck's question (2026-11-30 session): "does the reflection
  harness capture possible improvements from the kanban board?" — gap
  confirmed against the skill source; filed per his direction

## What
- **Add a fifth, best-effort capture input to `harness_reflection`**:
  `_collect_kanban(user, days)` reading the `ai_kanban` MySQL DB (same
  server as the proposals index — `192.168.4.54:3306`, verified reachable
  from the skill-runner container 2026-11-30):
  - `tasks` (window by `created_at`/`state_changed_at`): state transitions,
    long-running / stuck detection (`state` + `state_changed_at`),
    `qa_rounds`, `paused`, `owner`
  - `task_events` (window by `ts`): `state` / `qa` / `deploy` / `merge`
    events + `log` events matching friction patterns (error / fail / retry
    / oom / timeout / 4xx / 5xx in payload). **Exclude `heartbeat`** —
    5,713 of 15,358 rows are heartbeats; ingesting them would drown the
    signal.
  - `usage` (window): spend per task / per owner
- **Add a `kanban:<card_id>` evidence-ref form** to the prompt grammar
  (`skill.py`, the "Evidence ref grammar" line) so proposals can cite board
  cards — today a proposal cannot cite the board at all.
- **Guardrails** in `skill.yml`: `max_kanban_tasks` (e.g. 20) +
  `max_kanban_events` (e.g. 100) to bound input size, matching the existing
  per-source caps.
- **DB access:** the skill-runner container needs the `ai_kanban`
  credentials (user `ai-kanban`) in its env — or grant the existing `ai`
  user SELECT on `ai_kanban`. Read-only (SELECT) either way.
- **Privacy:** the board is a single-org surface (all cards on chuck's
  board); the run already writes memory for user chuck — no new privacy
  scoping. The propose-only invariant is untouched (this is a capture
  input, like the other four).

## Why (evidence)
- The skill has exactly four capture inputs (`skill.py` docstring, lines
  8–11: memories, ingested sessions, `skill_jobs`, git log) — **no kanban**;
  the evidence-ref grammar (`skill.py` line 162: `memory:<id>`,
  `job:<job_id>`, `session:<session_id>`, `git:<sha>`, `user:<date>`) has no
  `kanban:<card_id>` form.
- The board holds the org's friction machine-readable:
  `ai_kanban.task_events` = 15,358 rows (`log` 9,465 / `heartbeat` 5,713 /
  `state` 109 / `qa` 40 / `deploy` 27 / `merge` 4). Task #27 (M3 video,
  2026-11-29/30, now `done`) is the example: a 12+ h run with an OOM-retry
  window, 3 reseed rounds, a chain-frame `ValueError` workaround, and $26+
  spend — all on the board, but the Sunday reflection can only see it
  indirectly (a synced session transcript or git commits), and only if the
  session was synced.
- `skill_jobs` (input 3) is the skill-runner's *own* job ledger — kanban
  tasks live in `ai_kanban` and are not in it.

## Risk + rollback
Low — additive best-effort input (the run already works with any subset of
inputs present); existing inputs, the propose-only invariant, and the
evidence-dedupe logic are untouched (dedupe extends naturally to the new
ref form). DB access is SELECT-only. Rollback = revert `skill.py` /
`skill.yml`; a missing/unreachable kanban DB degrades to today's behavior.
Test: run the skill with `days=7` — kanban tasks/events appear in the input
digest; a proposal citing `kanban:27` passes evidence validation; heartbeat
rows are excluded.

## Files touched
- `skills/harness_reflection/skill.py` (new `_collect_kanban` + prompt
  grammar `kanban:<card_id>` + input section)
- `skills/harness_reflection/skill.yml` (guardrails `max_kanban_tasks` /
  `max_kanban_events`)
- `skills/harness_reflection/test_skill.py` (collector + ref-form tests)
- `skills/harness_reflection/README.md` (capture table + loop)
- skill-runner container env (kanban DB credentials — ops step,
  `scripts/key-sync-check.sh` after the change)

## Applied (2026-12-04)
- **Implementation landed earlier than this closeout — committed
  2026-12-01:** `fc0d964` (skills: harness_reflection kanban capture —
  fifth input `_collect_kanban` reading `ai_kanban` SELECT-only,
  heartbeat-excluded, best-effort with DB-down degradation to
  'kanban: SKIPPED'; `kanban:<card_id>` evidence-ref form in the prompt
  grammar) + `4addd93` (compose: skill-runner `KANBAN_DB_*` env
  durable). Guardrail caps `max_kanban_tasks: 20` / `max_kanban_events:
  100` in `skill.yml` (the proposal's values) and enforced in code.
- **Verified 2026-12-04:** `python3 skills/harness_reflection/test_skill.py`
  → PASS: 106 / FAIL: 0 (incl. `test_kanban_collect`,
  `test_kanban_friction_patterns`, `test_kanban_db_down`,
  `test_kanban_evidence_ref`).
- DB row transitioned open -> accepted -> applied via `cli/proposals.sh`
  (2026-12-04).

---
_Drafted 2026-11-30 (pi, thor) from chuck's question + schema verification
against the live `ai_kanban` DB. Applied 2026-12-04 (implementation was
already committed 2026-12-01 in `fc0d964` + `4addd93`; closeout verified
against the live test suite)._

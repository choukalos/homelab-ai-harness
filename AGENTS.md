# AGENTS.md — root context table of contents

> This file is deliberately a ~100-line TABLE OF CONTENTS, not a rulebook
> (harness_todo P1-3: "when everything is important, nothing is"). Each
> pointer names the authoritative document; load the document when the
> task touches that surface. Do not restate rules here — stale copies are
> the "graveyard of stale rules" the OpenAI harness lesson warns about.

## Governing principles

- `HARNESS_PRINCIPLES.md` — the 6 governing principles (first-pass
  satisfaction first; capability preservation; articles are hypotheses;
  improvement definition; gates outside the loop; negative results
  first-class). Read before proposing ANY harness change.
- `proposals/README.md` — proposal lifecycle (open → accepted → applied),
  the autonomy ladder (A/B/C per operation), direct-edit ban on
  production surfaces (skill bodies, prompts) from automated loops.

## Planning + state (authoritative)

- `docs/harness/IMPROVEMENT_STATE.md` — the authoritative state log: the
  improvement plan (P0–P3, all phases complete) and its dated per-phase
  reports (built / staged-inert vs live / deferred with reason / Left for
  Chuck). Append; do not rewrite history.
- `docs/harness/DECLINED_PROPOSALS.md` — the declined/deferred registry
  (moved from the retired `harness_todo.md` §3 on 2026-12-13).
- `docs/harness/README.md` — index of the harness docs below.

## Harness measurement docs (docs/harness/)

- `EVAL_PROTOCOL.md` — golden-suite comparison protocol (before/after,
  one change at a time, model fixed).
- `ABLATION.md` — the ablation pass procedure (licences any capability
  removal: trigger data → baseline/ablated runs → compare → record).
- `PRESERVATION.md` — what is version-protected and how (P0-2).
- `EXTRACTION_PRIVACY.md` — chat-client extraction privacy posture
  (what the gateway capture path may store; consent citations).
- `CONTEXT_BUDGET.md` — first-turn context budget report (P1-3a C1);
  regenerate: `python3 skills/runner/context_diet.py report`.

## Evaluation arbiter (evals/)

- `evals/golden.py` — `validate` / `run` / `compare` (frozen fixtures
  `evals/fixtures/f01–f24.json`; deterministic scorers; stochastic evals
  need every sample to pass).
- `evals/baselines.py` — artifact baselines (Chuck's best past outputs;
  `verify` checks drift, `capture` refreshes deliberately).
- `evals/pairs.py` — successful artifact + workflow-config pairs.
- `evals/preservation.py` — preserved-path registry verification.

## Harness surfaces (code)

- `skills/runner/main.py` — the skill-runner FastAPI service (jobs,
  /skills catalog, /api/memory/*, /api/traces*, /api/chat, /metrics).
- `skills/runner/execution_traces.py` — durable execution-trace store
  (traces.jsonl + telemetry.jsonl; P2-1).
- `skills/runner/execution_metrics.py`, `jobs_metrics.py` — Prometheus
  KPI surfaces (first-pass success; job status/rerun/duration).
- `skills/runner/context_diet.py` — context-diet measurement (P1-3/
  P1-3a C1): firing stats, description inventory, budget report.
- `skills/runner/memory/` — the memory system (interface, profile,
  steering, lessons, tierlog, consent, dreamer plumbing).
- `skills/harness_reflection/` — the weekly reflection skill (Tier 0
  auto memory writes; Tier 1 propose-only; P1-2 lesson split).
- `litellm/` — gateway callbacks: `homelab_guardrails.py` (image guard),
  `homelab_memory_inject.py` (M5 profile injection, LIVE),
  `homelab_memory_capture.py` (M6 capture), `homelab_telemetry.py`
  (P2-1 telemetry, STAGED INERT). `config.proposed.yml` is the proposed
  proxy config — applied only via `scripts/litellm-config-apply.sh`
  (snapshot + pre-validate + atomic swap + recreate; Chuck's explicit
  ask only).
- `mcp/servers/` — MCP servers (memory, knowledge, sessions, skills
  gateway, kanban, media, …). `mcp/servers/skills/server.py` is the
  tool-gateway catalog (list_skills/run_skill/get_skill_job).
- `compose/compose.ai-core.yml` — the core stack (litellm, skill-runner,
  DBs, mounts + env NAME passthrough). New gateway callbacks stage inert
  here (mount + env names) until the batched recreate.
- `pi-extensions/context-budget.ts` — pi first-turn composition
  measurement (P1-3a C1; install per its README).

## Operational scripts (scripts/, cli/)

- `scripts/litellm-config-apply.sh` — the ONLY sanctioned path to apply
  `config.proposed.yml` (never hand-edit the live config).
- `docs/basalt_daily_swap_runbook.md` — the Basalt daily swap (NemoChonk
  95B → `matrix-main`): staged state, the 9-step window, rollback order,
  post-soak. (2026-12-21)
- `scripts/memory-regression.sh` — memory regression runner (throwaway
  container pattern).
- `cli/memory-profile.sh` / `cli/memory-lessons.sh` / `cli/memory-admin.sh`
  — profile bullets, skill lessons, memory admin.
- `cli/proposals.sh` — proposal lifecycle (list/show/accept/dismiss/
  mark-applied; admin key).
- `cli/run-skill.sh` — run a skill from the CLI.

## Skills catalogs

- `agents-skills/` — pi agent skills (SKILL.md; name+description load at
  startup, body on demand).
- `skills/` — runner-side skills (skill.yml manifests; the mcp_skills
  catalog source).

## Testing conventions (hard rules for this repo)

- Host tests are STANDALONE: `python3 <file>.py` (no pytest on host).
- Runner endpoint tests run in THROWAWAY containers mounting the working
  tree read-only:
  `docker run --rm -v "$PWD/skills/runner:/app:ro" skill-runner:local python3 tests/<file>.py`.
- NO secret values anywhere — environment variable NAMES only.
- Do NOT commit unless explicitly asked; stage explicit paths only.
- NO litellm restarts/recreates and NO production skill-runner rebuilds
  without Chuck's explicit ask (batched; avoid the 04:00 CT dreamer
  window). Stage new gateway config/mounts inert instead.
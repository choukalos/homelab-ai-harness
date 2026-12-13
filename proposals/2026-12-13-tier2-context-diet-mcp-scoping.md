# Context diet Stage 1: per-context MCP scoping + description-family review (propose-only)

- slug: tier2-context-diet-mcp-scoping
- date: 2026-12-13
- tier: 2
- status: open

## What

Stage 1 static scoping (harness_todo P1-3 bullet 2 / P1-3a C2 Stage 1):
scope the MCP/tool surface PER CONTEXT so a session only carries the
servers it actually uses — `~/homelab` work shouldn't ride office-admin/
roadtrip/media surfaces. Nothing is removed from the system (Principle
2); only what's in-context is scoped. Three parts, ALL propose-only
until the C1 gate numbers exist and Chuck approves:

1. **Gateway side (chat clients):** LiteLLM per-key/per-model MCP tool
   allowlists — e.g. keys for chat/voice clients that never run media
   jobs drop the `media`/`office_admin`/`roadtrip` mcp_servers surfaces;
   pi/coding keys keep the full set. Shape: per-key `mcp_servers`
   (or tool allowlist) entries in `litellm/config.proposed.yml`, applied
   only via `scripts/litellm-config-apply.sh` at a batched recreate
   (Chuck's explicit-ask rule). Exact key→surface mapping decided at
   apply time from the measured firing data (below), not guessed now.
2. **pi side:** project-local config — a `~/homelab` (and other
   non-media) project carries no media/roadtrip/office skill surfaces;
   media projects keep them. Misclassification is recoverable by design
   (anything omitted can be fetched/loaded mid-task — C2's
   "nothing is ever removed" rule).
3. **Description-family merge review (P1-3 bullet 3):** the measured
   audit (below) found NO high-redundancy description families. The
   digest-* family is a pipeline of distinct consumers, and the review
   triad (security-review / security-code-review / code-reviewer /
   content-qa / qa-verify) has distinct scopes — merging them would
   LOSE routing precision, so the merge is NOT proposed. The one
   candidate pair (one-page-arcade-2d ↔ one-page-arcade-3d, Jaccard
   0.288) is left to Chuck's discretion; merging skill families is a
   Tier C skill-body edit and needs its own eval-backed proposal.

C2 Stage 2 (catalog + fetch-on-demand) is ALREADY SHIPPED by the
mcp_skills tool-gateway pattern (`list_skills` / `run_skill` /
`get_skill_job` — three tiny always-on tools instead of one MCP tool per
skill; per-skill detail fetched on demand). The only Stage 2 delta is
the OPTIONAL cheap-model pre-classifier (advisory initial-subset
suggestion) — deliberately not built: it adds a model call + failure
mode for a suggestion the fetch path already makes recoverable. Recorded
here so it is not re-litigated (Principle 6).

## Why (evidence)

Measured 2026-12-13 by `python3 skills/runner/context_diet.py report`
(`docs/harness/CONTEXT_BUDGET.md`):

- pi catalog (agents-skills SKILL.md frontmatter): 72 skills, ~8,302
  est. tokens of always-visible name+description.
- runner catalog (mcp_skills `list_skills` source): 25 skills, ~2,147
  est. tokens; 15 cross-catalog duplicates (same skill, dash vs
  underscore) — informational, no action.
- Overlap audit: strongest pair one-page-arcade-2d ↔ -3d at Jaccard
  0.288 — below any reasonable merge threshold; no family redundancy
  (recorded as a null result per Principle 6).
- Firing history: the P2-1 trace store went live 2026-12-13 — the 30-day
  firing window accumulates from now; gateway tool-call telemetry is
  staged INERT (`TELEMETRY_ENABLED` default false) until the batched
  recreate. The per-key surface mapping above therefore waits for real
  firing counts rather than guessing (measure → scope, never guess).

## Risk

- **Over-scoping loses a capability the user needed.** Mitigations:
  nothing is deleted (context scoping only); omitted surfaces stay
  fetchable mid-task; the mapping is derived from ≥30 days of measured
  firing counts before apply; a scoped-out surface that fires is added
  back (cheap config edit at the next apply).
- **Gateway config risk at the recreate.** Mitigation: changes land in
  `config.proposed.yml` only, applied via the snapshot + pre-validate +
  rollback runbook; batched with the M6/P2-1 recreates, outside the
  04:00 CT dreamer window.
- **False "never fired" from an empty window.** Mitigation: the apply
  gate requires ≥30 days of trace/telemetry data (or an explicit Chuck
  decision to scope on inventory alone, recorded here).

## Eval

- Target case: first-turn token weight per client (pi + one chat client)
  with scoped vs unscoped surfaces.
- Before/after measurement (the C1 instruments, now in place):
  - gateway: LiteLLM prometheus first-request `prompt_tokens` per
    key/model (no new code);
  - pi: `~/.pi/metrics.jsonl` `context_budget` lines
    (`pi-extensions/context-budget.ts`);
  - chat: skill-runner `context-budget: est_pre_user_tokens=...` log
    line (`_chat_direct`);
  - golden suite: `python3 evals/golden.py compare` per
    `docs/harness/EVAL_PROTOCOL.md` — one change at a time, model fixed.
- Verdict rule (C2 evidence gate): a scoping change that cuts first-turn
  tokens WITHOUT raising correction rates is a win; the reverse reverts.
- Not yet runnable: runtime numbers land with the extension's first
  sessions + the next recreate — this proposal is the placeholder that
  makes the gate auditable.

## Files touched

- None at proposal time (propose-only).
- At apply time (Chuck's decision): `litellm/config.proposed.yml`
  (per-key MCP allowlists), pi project config(s), and a refreshed
  `docs/harness/CONTEXT_BUDGET.md` (before/after section).
## Review (2026-12-13) — DEFERRED (data gate)

Chuck reviewed and agreed to defer. The 30-day clock starts from telemetry
activation (2026-12-13 — first `model_usage` events stored); revisit with
measured data around **2027-01-12**. All measurement tooling above is live
(context_diet.py report; pi context-budget extension installed 2026-12-13;
chat token counts in gateway logs). No action needed before then; the
proposal stays open as the placeholder that makes the gate auditable.

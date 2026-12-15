# Harness docs index

Index of the harness docs in this directory (referenced from the repo-root
`AGENTS.md`). Load the named doc when a task touches that surface.

## Measurement + protocol docs

- `EVAL_PROTOCOL.md` — golden-suite comparison protocol (before/after, one
  change at a time, model fixed).
- `ABLATION.md` — the ablation pass procedure (licences capability removal).
- `PRESERVATION.md` — what is version-protected and how (P0-2).
- `EXTRACTION_PRIVACY.md` — chat-client extraction privacy posture.
- `CONTEXT_BUDGET.md` — first-turn context budget report (P1-3a C1).
- `EVAL_PROTOCOL.md` / `baselines` — see also `evals/` at the repo root.

## State + lifecycle docs

- `IMPROVEMENT_STATE.md` — the authoritative state log: dated per-phase
  reports. Append; do not rewrite history.
- `DECLINED_PROPOSALS.md` — declined/deferred registry.
- `PROVENANCE.md`, `RULE_GUARDS.md`, `SELF_HEALING_ERRORS.md` — supporting
  harness docs.

## Session workflow docs

- `SESSION_RESUME.md` — the mandatory crash-resume procedure
  (`scripts/session-resume-check.sh` first step).
- `HANDOVER_TEMPLATE.md` — the handover/verification doc template with the
  mandatory `## Accepted deviations` table (proposal
  `handover-accepted-deviations-section`): a handover doc is incomplete
  until every signed-off/accepted-for-the-window finding has a row.

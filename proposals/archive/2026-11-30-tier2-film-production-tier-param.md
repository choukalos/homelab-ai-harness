# media-film: production-tier parameter (draft / 480p / 720p) for I2V production

- slug: tier2-film-production-tier-param
- date: 2026-11-30
- status: applied
- tier: 2
- target user: chuck
- source: M3 smoke-run timing (task #27, 2026-11-29/30) + chuck's question
  (2026-11-30 session): "if I wanted faster video generation is it possible
  to specify that as using the draft model not the production model and say
  720p or 512 resolution … really slow for not that much video"

## What
- **Add a workflow-level "production tier" to the media-film production
  phase (F3)** with three values:
  - `draft` — `ltxv2b` (LTXV 2B): 768×512 ≈ 8 s/shot or 1280×720 ≈ 18 s/shot
    (out 1280×704)
  - `480p` — `wan14b` (Wan 2.2 14B) at 832×480 ≈ 10–12 min/shot (81f)
  - `720p` — `wan14b` at 1280×720 ≈ 55 min/shot (81f) — **the current
    implicit default**
- The `/shots` endpoint already accepts per-shot `model` + `width`/`height`
  + `frames` (4k+1) — **no pipeline change is required**. The tier is a
  skill/orchestrator-level parameter that drives: the hero-pass
  model/dims/frames, the draft→hero decision (which shots get the expensive
  pass), assembly expectations (704p draft output normalizes fine), and the
  QC/re-seed budget (draft tier = tighter budget, ACCEPTED-WITH-NOTE sooner).
- Document the trade-offs in the skill: `ltxv2b` has **no FLF2V**
  (end-frame pose control is wan14b-only — e.g. the M3 sh04 jump arc),
  weaker cross-shot identity consistency, softer motion. `480p` production +
  SeedVR2 upscale to 1080p post-assembly is the middle path.
- Smoke runs / short pieces (30–60 s) can then run the **entire production
  at draft tier (minutes, not ~12 h)** or at 480p (~2.5–3 h for 13 shots),
  with 720p reserved for publish-quality work.

## Why (evidence)
- M3 run (task #27, 2026-11-29/30): 13 wan14b 81f 1280×720 heroes at
  ~55 min/clip ≈ **12 h serial GPU time**, plus OOM retries (writer
  co-tenant window 18:00–18:45Z) and 3 reseed rounds; the queue (1 running +
  5 queued) serializes every unit. The ltxv2b draft phase (Phase 3) would
  have been ~8–18 s/shot per the pipeline spec — a **~300× per-shot
  speedup** — and was skipped only because of the OOM window.
- For a 30–60 s deliverable ("not that much video"), 720p production for
  every shot is the wrong default; the two model tiers exist in the pipeline
  but the skill hard-codes the production tier end-to-end.

## Risk + rollback
Low — skill/workflow + docs only (no pipeline change; model/dims are already
per-shot params). Risk is process drift (a draft-tier cut accidentally
published as final) — mitigate with a `tier` field in the project
`state.json` + a publish-preflight note in the skill. Rollback = revert the
skill docs.

## Files touched
- `agents-skills/media-film/SKILL.md` (production phase: tier parameter,
  per-tier model/dims/frames table, trade-offs, publish-preflight)
- `agents-skills/media-film/references/pipeline-contract.md` (per-shot
  model/dims/frames surface — already true, document as the tier substrate)
- Optionally `agents-skills/media-storyboard/SKILL.md` (draft-tier gate note:
  a draft-tier run still needs the storyboard approve gate before I2V spend)

## Applied (2026-12-04)
- **Implemented in homelab commit `12b248d`** (agents-skills: media-film
  production-tier param): new F9 in `agents-skills/media-film/SKILL.md`
  (tier table draft/480p/720p with per-tier model/dims/frames +
  trade-offs, tier-driven P3 I2V, tighter draft QC budgets, P0 `tier`
  state field, P7 publish-preflight guard against draft-as-final drift),
  'Production tier substrate' section in
  `agents-skills/media-film/references/pipeline-contract.md`, and the
  draft-tier gate note in `agents-skills/media-storyboard/SKILL.md`.
  Skill/docs only — no pipeline change (per the proposal: `/shots`
  already takes per-shot model/dims/frames).
- **Verified:** grep-verified F9 table + all cross-references in
  SKILL.md; contract section present; storyboard gate note (line 40) +
  S6 tier mention (line 229). Diff: 3 files, +112/-18.
- DB row transitioned open -> accepted -> applied via `cli/proposals.sh`
  (2026-12-04).

---
_Drafted 2026-11-30 (pi, thor) from the M3 smoke run + chuck's
improvement-suggestion request. Applied 2026-12-04 (commit `12b248d`;
chuck approved the closeout)._

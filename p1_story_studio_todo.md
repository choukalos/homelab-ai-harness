# Todo — P1 narrative engine: story-studio + story-doctor skills (thor)

- date: 2026-11-29
- status: **DONE (2026-11-29)** — all deliverables built + registered;
  unit tests 13/13 passing; `test_skills_yaml.py` clean. M2 smoke run
  (the definition-of-done test) is tracked in the plan and runs after P0
  lands (needs the NAS store + a user-approved outline).
- work host: **THOR** — skills in `agents-skills/`, no new infra, no new MCP
  servers
- source: `todo_creative_studio_plan.md` Phase 1 (Creative Studio plan,
  2026-11-29 — all 9 questions answered)

## Scope

The narrative engine as **skills + project store + deterministic validator
scripts** (the plan's Q4 decision — not the insight docs' 6-MCP-server
vision). Two skills:

1. **`story-studio`** — the 11-stage premise→manuscript pipeline
   (concept portfolio → selection → blueprint → bibles → outline → scene
   architecture → **GATE** → draft → independent critique → revision →
   continuity QA → production handoff).
2. **`story-doctor`** — critique mode: analytical + creative + reader
   simulation reviews, the narrative quality scorecard, prioritized
   revision plans, alternative beats.

## Locked design decisions (from the plan)

- **Model routing:** writer = `matrix-copywriter` (gemma4:31b), critic =
  `matrix-coder` (qwen3 27b — different family; the writer never judges its
  own work), fast/extraction = `matrix-coder-fast`. All via the LiteLLM
  proxy (`http://192.168.4.54:4000`, `LITELLM_KEY_INTERNAL` from `.env`)
  through `story-studio/tools/llm_call.py`.
- **XOR constraint:** `matrix-copywriter` is XOR-tenant with the media
  pipeline on matrix GPU 1 — schedule heavy writing when the GPU queue is
  idle; concurrent writing degrades to ~2.5 tok/s CPU-offload (documented
  in the skill, not papered over).
- **Project store:** story projects live on the NAS
  (`/mnt/lego-media-store/creative-studio/projects/<slug>/`) and are
  managed **directly by thor** (no GPU jobs → no matrix dependency; thor
  has RW on the share). `kind: "story"`; schema aligned with P0 M3 so the
  matrix pipeline can read the same project later (film/comic/music
  handoffs create their own kind-specific projects referencing the story
  slug).
- **The gate (Q7):** outline + scene specs approved by the user before any
  chapter drafting — the storyboard-gate pattern from film.
- **Deterministic core:** `validate_story.py` checks scene specs, bible
  structure, referential integrity, the per-character knowledge ledger
  (a character must not act on a canon fact they haven't been revealed),
  and open-thread tracking. LLM does creative work; the script does the
  machine-checkable checks (the ttrpg/digest pattern).

## Deliverables

| Path | What |
|---|---|
| `agents-skills/story-studio/SKILL.md` | the 11-stage pipeline, gates, model routing, store usage |
| `agents-skills/story-studio/references/story-bible.md` | bible format (canon/characters/locations/relationships/timeline/threads) + validation rules |
| `agents-skills/story-studio/references/scene-spec.md` | scene spec format + the "every scene changes something" rule |
| `agents-skills/story-studio/references/model-routing.md` | llm_call.py usage, proxy/key facts, gemma reasoning-model gotchas, XOR scheduling |
| `agents-skills/story-studio/references/handoffs.md` | cross-medium handoff templates (content → presentations → games → film → comic → music, per Q5 order) |
| `agents-skills/story-studio/references/craft/*.md` | the craft library (premise, structure, scene, conflict, character, dialogue, twist, foreshadowing, pacing, endings) |
| `agents-skills/story-studio/tools/llm_call.py` | LiteLLM proxy helper (model alias, retries, generous max_tokens, cold-load tolerance) |
| `agents-skills/story-studio/tools/validate_story.py` | deterministic validator (scene specs, bible, continuity, threads) |
| `agents-skills/story-studio/tests/test_validate_story.py` | standalone tests (repo pattern: plain python3, no pytest) |
| `agents-skills/story-doctor/SKILL.md` | critique workflow (3 review types, personas, scorecard, revision plan) |
| `agents-skills/story-doctor/references/scorecard.md` | narrative quality scorecard + per-stage application + reader personas |

## Acceptance criteria

- **Unit (now):** `tests/test_validate_story.py` passes — validator catches
  a missing field, a bad pov, a knowledge-leak (character acting on an
  unrevealed fact), an unclosed thread, a timeline regression.
- **Registration (now):** both skills registered + enabled in the Skill Hub
  (`scripts/skill-hub-register.sh`); `tests/test_skills_yaml.py` clean.
- **Smoke (M2, after P0 lands):** one-paragraph premise → short story
  through all 11 stages with a real story bible on the NAS, independent
  `matrix-coder` critique, clean continuity report. This is the
  definition-of-done smoke test (skill-authoring) — tracked as milestone
  M2 in the plan, not done here.

## Risk

Low. No infra changes; skills are additive. The main risk is scope creep in
the craft library — it stays at ~10 tight process-oriented docs, not 35
advice collections (the plan's deliberate trim).

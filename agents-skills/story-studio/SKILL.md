---
name: story-studio
description: "Run the staged story-development pipeline — premise portfolio, concept selection, blueprint, world/character bibles, plot outline, scene architecture, draft, independent critique, revision, continuity QA, production handoff — on the NAS creative project store, with a deterministic validator (scene specs, canon, per-character knowledge ledger, open threads) and model-routed writing (matrix-copywriter writes, matrix-coder critiques; the writer never judges its own work). Use when asked to create, write, or develop a story, novel, short story, screenplay, or any narrative that will be adapted into film, comics, music, blog content, presentations, or games. Not for: analyzing an existing book (digest-book), TTRPG sessions (ttrpg), or a one-paragraph creative request (just write it)."
---

# story-studio — staged narrative production

Produce stories the way a writers' room would: every stage has an
**artifact**, a **responsible model**, and a **quality gate**. No stage
skips ahead, no draft advances without validation, and the model that
wrote a piece never critiques it. The insight docs' "Narrative
Intelligence Engine" implemented as skills + the NAS project store +
deterministic validators — no new infra.

**The three rules that make or break this:**

1. **Stages, not prompts.** Never "write me a compelling story about X" —
   that produces generic AI fiction. Every stage consumes the previous
   stage's artifact.
2. **Writer ≠ critic.** Drafts go to `matrix-copywriter` (gemma4:31b).
   Critique goes to `matrix-coder` (qwen3 27b) with a different prompt.
   A model attached to its own draft can't see the flaws.
3. **The machine checks what the machine can check.** `validate_story.py`
   enforces scene-spec structure, canon referential integrity, the
   per-character knowledge ledger, and open-thread tracking. The LLM does
   creative work; the script does the checks. A draft that fails
   validation does not advance.

## When to use

- Creating a new story from a premise/idea (any length: short story →
  novel outline → serialized arc).
- Developing an existing story bible further (new chapters, subplots).
- Preparing a story for production handoff (film treatment, comic script,
  soundtrack brief, deck narrative, blog series, game narrative).

Not for: analyzing an existing book (`digest-book`), running TTRPG
sessions (`ttrpg`), single-paragraph creative requests (write directly —
the pipeline is for work with continuity across scenes), pure prose
polish of a finished manuscript (`story-doctor` for the critique pass).

## The pipeline (11 stages)

| # | Stage | Artifact | Gate | Model |
|---|---|---|---|---|
| S1 | Concept portfolio | `concepts/portfolio.md` — 10–20 premises (logline, genre, theme, hook, why-now) | — | copywriter |
| S2 | Concept selection | `concepts/selected.md` — scored candidates + 1 winner + creative brief | **G1** user approves the concept | critic scores, user decides |
| S3 | Story blueprint | `blueprint.md` — dramatic question, theme, protagonist/antagonist, stakes, intended audience experience, tone | — | copywriter + critic pass |
| S4 | World + character bibles | `story-bible/` (format: `references/story-bible.md`) | **G2** user approves the bibles | copywriter |
| S5 | Master plot outline | `outline.md` — beginning/middle/end, major reversals, subplots, foreshadowing→payoff map | — | copywriter |
| S6 | Scene architecture | `scenes/index.json` + `scenes/<id>.json` (format: `references/scene-spec.md`) | **G3 THE GATE** — user approves outline + scene specs | copywriter + `validate_story.py scenes` |
| S7 | Draft | `drafts/ch<N>.md` — per scene/chapter, canon-aware | — | copywriter |
| S8 | Independent critique | `critiques/ch<N>.md` — editorial report (the `story-doctor` workflow) | — | **critic only** (matrix-coder) |
| S9 | Revision | `drafts/ch<N>.md` (v2) — prioritized fixes, preserve strong material | — | copywriter (given the report) |
| S10 | Continuity QA | `critiques/continuity-report.md` | **G4** validator clean + critic continuity pass clean | `validate_story.py all` + critic |
| S11 | Production handoff | `handoffs/<medium>.md` — per target medium (templates: `references/handoffs.md`) | **G5** user picks the medium(s) | agent |

**G3 is the storyboard gate** (the film pattern — no I2V before the
storyboard is approved): no chapter drafting before the outline + scene
specs are user-approved. This is where bad structure gets caught for the
cost of text, not for a full draft.

Gate protocol: present the artifact to the user, record the decision in
`project.json` → `gates.<name> = {approved: true, at: <iso>, note}`. A
gate that isn't recorded didn't happen.

## Project store (NAS)

Story projects live on the NAS and are managed **directly by thor** (no
GPU jobs → no matrix dependency; thor has RW on the share):

```
/mnt/lego-media-store/creative-studio/projects/<slug>/
├── project.json          # {slug, title, kind: "story", status, created, updated, gates: {}}
├── concepts/  blueprint.md  outline.md
├── story-bible/          # canon.json, characters/<c>.json, locations.json,
│                         # relationships.json, timeline.json, threads.json
├── scenes/               # index.json + <id>.json per scene
├── drafts/  critiques/  handoffs/
```

- Slug: `^[a-z0-9_]{1,64}$` (the pipeline convention).
- `project.json` is written by you (deterministic — no LLM). Update
  `status` + `updated` at every stage transition.
- Production handoffs (S11) create **separate** projects per medium
  (`kind: film|comic|album|...`) that carry `story_slug` back to this
  project — one story, many productions (milestone M5).

## Model routing

All LLM calls go through `tools/llm_call.py` (LiteLLM proxy — exact
usage, the gemma reasoning-model gotchas, and the GPU XOR scheduling rule
in `references/model-routing.md`):

```bash
python3 agents-skills/story-studio/tools/llm_call.py \
  --model matrix-copywriter --system "..." --prompt <file> \
  --max-tokens 8000 --out <artifact>
```

- **Writer** (S1, S3, S4, S5, S6, S7, S9): `matrix-copywriter`.
- **Critic** (S2 scoring, S8, S10): `matrix-coder` — never the model that
  wrote the piece.
- **Extraction/tagging** (bible maintenance, metadata): `matrix-coder-fast`.
- **Scheduling (XOR):** `matrix-copywriter` shares matrix GPU 1 with the
  media pipeline — check the queue (`media_queue_status`) before heavy
  writing; if it's busy, run the stage **degraded in time-boxed chunks**
  (the degraded-writer protocol — slow, not blocked, same model). Details:
  `references/model-routing.md`.

## Validation

```bash
python3 agents-skills/story-studio/tools/validate_story.py all <project-dir>
python3 agents-skills/story-studio/tools/validate_story.py scenes <project-dir>
python3 agents-skills/story-studio/tools/validate_story.py bible <project-dir>
python3 agents-skills/story-studio/tools/validate_story.py continuity <project-dir>
```

JSON report on stdout (`{ok, errors, warnings, checks}`); non-zero exit on
errors. Run after S4 (bible), after S6 (scenes), and at S10 (all).
Warnings don't block; errors do.

## References (read when)

- `references/story-bible.md` — creating or extending the bible (S4, S10):
  file formats, the knowledge ledger, validation rules.
- `references/scene-spec.md` — writing scene specs (S6): the format, the
  "every scene changes something" rule, examples.
- `references/model-routing.md` — making LLM calls, a call fails/returns
  empty, or the GPU queue is busy.
- `references/handoffs.md` — S11 production handoff (any medium).
- `references/craft/*.md` — the craft library; read the doc for the stage
  you're working: `premise-ideation` (S1), `dramatic-structure` (S3/S5),
  `scene-construction` (S6/S7), `conflict-design` (S3/S5),
  `character-arc` (S4), `dialogue-subtext` (S7), `plot-twist-design`
  (S5), `foreshadowing-payoff` (S5/S10), `pacing-tension` (S5/S8),
  `endings` (S5/S9).

## Crash-proofing

A story project is a long, multi-session job. After every stage: the
artifact is on disk (NAS) and `project.json` is updated. On resume: read
`project.json` + the last artifact, validate, continue from the next
stage. Never regenerate an approved stage (gates are immutable — a new
version is a new artifact, e.g. `outline.md` → `outline-v2.md`, with the
gate re-run).

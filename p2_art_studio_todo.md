# Todo — P2 art studio: art-director skill (thor)

- date: 2026-11-29
- status: **DONE (2026-11-29)** — skill built + registered (SKILL.md,
  art-direction-spec.md, reference-board.md, qc-checklist.md, 10 named
  workflows with tested style blocks). M3 smoke run (the
  definition-of-done test) is tracked in the plan and runs after P0
  lands (needs the NAS store + a user-approved spec); style-block
  calibration happens on the M3/M1 runs and gets recorded back into the
  workflow docs.
- work host: **THOR** — skill in `agents-skills/`, no new infra; GPU work
  goes through the existing `mcp_media` pipeline
- source: `todo_creative_studio_plan.md` Phase 2 (Creative Studio plan,
  2026-11-29 — all 9 questions answered)

## Scope

The shared **AI Art Department** as a skill (the plan's Q4 decision — not
the insight doc's 5-MCP-service vision): the 8-stage Visual Development
Pipeline (brief → reference board → art direction spec → **GATE** →
composition → first-pass generation → refinement → finishing → QA +
archival), a named workflow library, the critique-and-revision loop, and
asset provenance.

## Locked design decisions (from the plan)

- **One shared service:** film (`media-storyboard` env plates), comic
  (`comic-book` visual bible), music (`song-create` cover art), and
  presentation visuals all consume the same art direction spec + workflow
  library. Each keeps its own creative direction; the spec is the
  interface.
- **The gate (Q7):** the art direction spec + composition alternatives are
  user-approved before any GPU generation spend — the cheap-pass-before-
  expensive-spend pattern from film.
- **Project store:** art projects on the NAS
  (`/mnt/lego-media-store/creative-studio/projects/<slug>/`),
  `kind: "art"`, sections `reference-boards/`, `art-direction/`,
  `candidates/`, `approved/` (P0 M3 schema). Managed directly by thor;
  GPU artifacts live on matrix `media_jobs` (14-day) and are promoted to
  the project's `approved/` at the QA gate.
- **Three-way QC:** vision QC compares what the user asked vs what the art
  direction spec says vs what the image actually contains. Feedback is
  specific ("subject too close to the right edge — preserve the scene, fix
  those three"), never "make it better."
- **Provenance:** every approved asset gets `provenance.json` (original +
  final prompt, model + version, seed, workflow, references, spec,
  approval status) — immutable versions, never overwrite.
- **Bounded revision:** ≤3 targeted `media_edit_image` rounds per candidate
  family, then flag to the user (the media-film F6 pattern).

## Deliverables

| Path | What |
|---|---|
| `agents-skills/art-director/SKILL.md` | the 8-stage pipeline, gates, reuse wiring, provenance rules |
| `agents-skills/art-director/references/art-direction-spec.md` | the spec JSON format + 2 worked examples |
| `agents-skills/art-director/references/reference-board.md` | board construction, purpose tags, sourcing + licensing rules |
| `agents-skills/art-director/references/qc-checklist.md` | three-way QC, quality dimensions, specific-feedback template, pass/fail rules |
| `agents-skills/art-director/references/workflows/*.md` | 10 named workflows (photorealistic_portrait, cinematic_photography, landscape_photography, product_photography, editorial_illustration, concept_art, graphic_design, book_cover, character_sheet, environmental_plate) — each: style block, prompt template, model/size, reference slots, QC notes, revision patterns |

## Acceptance criteria

- **Unit (now):** spec + workflow files parse (JSON examples validate);
  SKILL.md frontmatter strict-YAML clean (`tests/test_skills_yaml.py`).
- **Registration (now):** registered + enabled in the Skill Hub
  (`scripts/skill-hub-register.sh`).
- **Smoke (M3, after P0 lands):** one-sentence brief → cinematic image
  through all 8 stages — reference board with purpose tags, approved spec,
  critique loop with a specific revision, provenance archived to the NAS.
  Tracked as milestone M3 in the plan, not done here.

## Risk

Low. No infra changes. The workflow library is the main content risk —
style blocks must be tested against the real Qwen-Image-2.1 behavior
during the M3 smoke run (the M1 comic run also exercises
`character_sheet` + `environmental_plate`), not assumed from the insight
doc.

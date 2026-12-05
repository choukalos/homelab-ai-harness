---
name: creative-studio
description: "Orchestrate creative production across media — the front door for creative requests. Takes intake (story, medium, audience, length), routes to the right studio skill (story-studio, song-create, album-production, comic-book, media-storyboard + media-film, art-director, presentation-build), runs one-story-to-many-media adaptations through versioned handoffs, tracks project/gate state across the NAS creative store, and reports per-project spend. Use when a request spans more than one medium, when it's unclear which studio skill owns the work, or when starting, resuming, or reviewing a creative-studio project."
---

# creative-studio — the production-company front door

One request in, the right pipeline(s) out. This skill does **no creative
work itself** — it decides *what gets built by whom, in what order, against
which canon*, then hands off. The studio skills own their domains; this
skill owns routing, cross-medium canon, dashboards, and spend.

**Grounded in the 2026-11 smoke run** (STATIC SAINTS: story → comic →
action film → album, kanban tasks #25–28; closeout in
`docs/creative-studio/smoke-run-closeout.md`, plan in
`docs/creative-studio/smoke-run-plan.md` — both retired from the repo root
2026-12-05).
The run proved the plumbing and exposed the creative-layer rules in
"Quality gates" below — those are the hard-won part.

## When to use

- A creative request spans multiple media ("turn this story into a comic
  and a soundtrack"), or the medium isn't decided yet.
- Starting a new creative project (intake → route → create the store entry).
- Resuming/reviewing: which projects exist, what state is each in, what did
  it cost.

Not for: single-medium work where the skill is already obvious — a comic
goes to `comic-book` directly, one song to `song-create`, a throwaway image
to `media_generate_image`. Loading this skill for those is overhead, not
help.

## Intake (always, before routing)

Capture, in this order: **story/premise** (is there a narrative source?),
**medium(s)**, **audience**, **length/scope**, plus any style constraints.
Two questions decide the routing:

1. **Is there a story?** No → the request is a single-medium job (or an
   idea worth a `story-studio` run first — ask the user). Yes → the story
   project is the canonical narrative source for everything else.
2. **One medium or many?** One → route straight there. Many → story first
   (if no story project exists), then handoffs (below).

## Routing table

| The work is… | Skill |
|---|---|
| A story / novel / short / screenplay to develop | `story-studio` (11-stage pipeline, own gates) |
| Critique or improve an existing story/draft | `story-doctor` (critic ≠ writer — never self-critique) |
| One song | `song-create` |
| Album / EP / multi-track with a consistent identity | `album-production` |
| Comic / graphic novel / manga | `comic-book` |
| Film — pre-production | `media-storyboard` (approve gate is hard — no I2V spend before it) |
| Film — production from an approved storyboard | `media-film` |
| Cinematic stills, posters, covers, concept art | `art-director` |
| One-off throwaway image / meme | `media_generate_image` / `meme` directly |
| Deck with a narrative arc | `presentation-build` |
| Arcade game / TTRPG session from narrative hooks | `one-page-arcade-2d/3d`, `ttrpg` |
| Article / content from a story | `content-writer` (+ `content-qa` before publish) |
| Measure a model/skill change | `creative-regression` |

Media ordering for multi-medium runs (chuck's decision, 2026-11-29):
**content → presentations → games → film → comic → music** — cheapest and
fastest feedback first; the film gate is the most expensive place to
discover a story problem.

## Cross-medium adaptation (one story → many media)

The mechanics live in `story-studio` (`references/handoffs.md`) — this
skill enforces the contract around them:

1. The **story project is the source of creative intent**; every medium
   project references it (`story_slug` in `project.json`) and lives at
   `/mnt/lego-media-store/creative-studio/projects/<story-slug>-<medium>/`.
2. A handoff is a **medium-specific package** (`handoffs/<medium>.md` in
   the story project) + bible slices copied into the medium project — never
   a re-invention of canon.
3. **Canon changes re-issue only the affected handoffs**, versioned
   (`handoffs/film-v2.md`). The story project stays canonical.
4. Every medium keeps its own gate discipline (`story-studio` outline
   gate, `comic-book` thumbnail gate, `media-storyboard` approve gate,
   `album-production` concept gate). Cross-medium adaptation does not
   waive gates — it inherits them.

## Quality gates (the smoke-run lessons — enforce at routing time)

When routing into a medium, carry these forward; each exists because the
smoke run produced the failure it names:

- **Story first, always** — a film plan without a narrative spine
  (who/what/stakes/turn/button + cause-and-effect between beats) produces a
  montage of moods. M3's rejection was a story problem wearing a render
  problem's clothes. `media-storyboard` S1 owns the spine + continuity
  ledger; insist on them.
- **Motion source matches intent** — keyframe I2V is ambient drift; action
  needs coverage of one continuous action, FLF2V end-frames, or frame
  chaining (the `media-storyboard` S3 rule). No hero spend on a shot that
  can't deliver its motion.
- **Composition variety** — adjacent panels/pages must not be near-
  duplicates (M1 P3/P4); the `comic-book` panel-variety gate and
  `media-storyboard` S5 self-check own this.
- **Ending + composition QC** — black head/tail and squeezed final
  compositions pass human-instant QC and fail the deterministic gate;
  `media-film` `scripts/final_qc_check.py` is the backstop, never skip it.
- **The critic is a different model than the writer** — matrix-coder
  critiques, matrix-copywriter writes (or the owner watches). The M3
  final QC "passing" a cut the owner rejected is the standing argument.

## Dashboard (projects, state, gates)

- `media_project_list()` — every project (story/comic/album/film/art/…)
  with `kind`, `status`, and gate state from `project.json`. The status
  vocabulary is per-kind: story `complete_published`, comic `approved`,
  film `storyboard_approved` → production states, album states per
  `album-production`.
- NAS-canonical store: `/mnt/lego-media-store/creative-studio/` —
  `projects/<slug>/` (working + durable record) and `library/<kind>/`
  (final published artifacts: comics, films, images, music). Stories stay
  in the project store + publish drop, not the library.
- Resume protocol: `media_project_get(slug)` is the durable state — assets,
  shotplan, approval, `nas_sync`. Recover where the state says, never
  re-run a completed stage.

## Spend (`creative-spend` report)

`scripts/creative_spend.py` (repo root) — per-project rollup of the GPU job
ledger (`client=<slug>/<unit>` tags), kanban `usage` (LLM per task/project),
and LiteLLM key context:

```
python3 scripts/creative_spend.py --slug <slug> [--task N] [--project N] [--since DATE] [--out report.md]
```

Run it at handoff between media (was the last one worth it?) and at project
close. Tag every GPU job with the store slug as the client prefix — the
M1 run's hyphen/underscore mismatch made its GPU cost unrecoverable until
the script was fixed. GPU ledger lives on the media host (matrix); if it's
unreachable, say so in the report — don't guess the cost.

**Publish-time snapshot (required):** at every publish/catalog step, run
`--slug <slug> --snapshot` — it registers the project's GPU-cost rollup in
the project store (`spend/gpu-snapshot-<date>.md`), so the cost record
survives the ledger's 200-job window rolling over. The medium skills
(media-film P7, comic-book P5, album-production A8) carry the step; this
skill enforces it at review. The script degrades gracefully off thor —
GPU-only mode runs anywhere the ledger is reachable (NAS copy:
`/media-store/creative-studio/tools/creative_spend.py` on matrix).

## Verification

- A routed project shows up in `media_project_list()` with the right `kind`
  and a `story_slug` link when it's an adaptation.
- No medium stage runs ahead of its gate (check gate state in
  `media_project_get` before any spend-bearing stage).
- The spend report attributes the project (LLM rows present; GPU rows if
  the ledger is reachable).
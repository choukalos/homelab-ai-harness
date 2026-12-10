---
name: art-director
description: "Direct any image production through the 8-stage Visual Development Pipeline — creative brief, purpose-tagged reference board, art direction spec (user-approved before GPU spend), composition alternatives, first-pass generation, targeted refinement, finishing, and QA + archival with full provenance. Named workflow library (photorealistic portrait, cinematic photography, concept art, book cover, character sheet, environmental plate, poster, product, editorial illustration, landscape) with tested style blocks for the Qwen-Image-2.1 pipeline. Use when asked to create a cinematic still, concept art, poster, book cover, product shot, character sheet, or any image where composition/lighting/color direction matters — and as the shared visual service for comic-book (visual bible), media-storyboard (env plates), and song-create (cover art). Not for: one-off throwaway images (call media_generate_image directly), memes (meme skill), or comic page lettering (comic-book)."
---

# art-director — the shared visual development pipeline

An image generator takes instructions and makes pictures. An art
department understands visual communication: composition, lighting,
color, perspective, materials, hierarchy, and the intended **use** of
the image. This skill is the art department — the LLM makes the
artistic decisions *before* writing the prompt, and the prompt is the
final translation of those decisions, never a substitute for them.

**The rules that make or break it:**

1. **The spec is the contract.** Every image job gets an art direction
   spec (structured JSON — `references/art-direction-spec.md`) that is
   **user-approved before any GPU generation spend** (the Q7
   storyboard-gate pattern). Refinement edits the spec's violations;
   they don't improvise.
2. **Every reference has a purpose.** A reference board is 4–12 images,
   each tagged `composition | color | lighting | medium | subject` with
   a stated contribution. Never throw 15 images at a model and hope.
3. **Three-way QC.** Vision QC compares what the **user asked**, what
   the **spec says**, and what the **image contains**. Feedback is
   specific ("subject too close to the right edge — preserve the scene,
   fix those three"), never "make it better."
4. **Provenance on everything.** Every approved asset ships with
   `provenance.json` (original + final prompt, model + version, seed,
   workflow, references, spec, approval). Immutable versions — a new
   version, never an overwrite.

## When to use

- Cinematic stills, concept art, posters, book covers, product shots,
  editorial illustration, character sheets, environmental plates —
  anything where direction matters and the image will be *used*.
- The shared visual service: `comic-book` (locked visual bible = an art
  direction spec per project), `media-storyboard` (environment plates +
  keyframe direction), `song-create` (cover art), presentation visuals.

Not for: one-off throwaway images (call `media_generate_image`
directly), memes (`meme`), comic page composition/lettering
(`comic-book`), or video (keyframes are images — this skill directs
them; `media-film` produces them).

## The pipeline (8 stages)

| # | Stage | Artifact | Gate |
|---|---|---|---|
| V1 | Creative brief | `brief.md` — purpose, audience, use, emotion, constraints (size/aspect/text) | — |
| V2 | Reference board | `reference-board/` + `reference-board.json` (format: `references/reference-board.md`) | — |
| V3 | Art direction spec | `art-direction.json` (format: `references/art-direction-spec.md`) + chosen workflow | **G1** user approves the spec |
| V4 | Composition | 2–4 composition alternatives (JSON: subject placement, fg/mg/bg, hierarchy, camera angle, negative space) | — |
| V5 | First pass | 3–4 candidates (low cost: standard res, no upscale) via `media_generate_image` | — |
| V6 | Refinement | Targeted `media_edit_image` on the strongest candidate — specific fixes only, ≤3 rounds, then flag | — |
| V7 | Finishing | `media_upscale_image` (final res), grade/format, local PIL if needed | — |
| V8 | QA + archival | Three-way QC report; `provenance.json`; approved asset → `approved/` + project store | **G2** user approves the final |

**G1 is the cheap gate** (the film storyboard pattern): the spec +
composition cost text and a reference board — the candidates cost GPU
time. A bad spec caught at V3 saves a full generation round.

## Project store (NAS)

Art projects on the NAS, managed directly by thor (GPU artifacts live on
matrix `media_jobs`, 14-day retention, and are promoted at V8):

```
/mnt/lego-media-store/creative-studio/projects/<slug>/
├── project.json          # {slug, title, kind: "art", status, gates: {}}
├── brief.md
├── reference-board/      # images + reference-board.json
├── art-direction.json
├── composition.json
├── candidates/           # V5/V6 (local copies of GPU results)
├── approved/             # V8 finals + provenance.json per asset
└── (story_slug: ...      # if this art serves a story project)
```

For **shared-service jobs** (comic visual bible, film env plates, album
cover): the spec lives in the *host* project (`comic-book` project's
`art-direction/`, film project's `storyboard/`), and the workflow + QC
rules here apply unchanged. One spec, one approval, reused by every
panel/plate/cover that follows.

## Tools (mcp_media)

GPU contract: `agents-skills/media-film/references/pipeline-contract.md`.
Conventions: `non_blocking` + `media_job_result` polling, `client` tag
`<project>/<unit>`, 503 → stop submitting + honor `retry_after_seconds`.

- `media_generate_image(prompt, width, height, seed, model="qwen21")` —
  V5 candidates. Hold the seed stable across a candidate family (same
  prompt, different seeds = a family; pick the best).
- `media_edit_image(image, prompt, references≤9)` — V6 refinement.
  References: the approved spec's reference images (subject/identity +
  style + composition). The prompt states the **specific fix** and
  "preserve everything else."
- `media_upscale_image(image, pipeline, resolution)` — V7. `a2`
  (4xUltrasharp, fast) for screen; `b` (SeedVR2) for print.
- `media_montage_image(images, ...)` — candidate contact sheet (one
  vision call reviews the family — the batch-QC pattern).
- `media_pull(path)` — signed URL for vision QC of GPU-host images.
- Local PIL (thor) — deterministic compositing, text overlays, palette
  extraction (the `comic-book`/`meme` pattern: never let the model
  render text).

## Workflow selection

Pick the named workflow from `references/workflows/` (10 workflows,
each with its tested style block, prompt template, reference slots, QC
notes, and revision patterns). The style block is **prepended verbatim**
to every prompt in the job; the prompt template fills the slots from
the spec. A job that doesn't fit a workflow: build the spec from the
closest workflow and note the deviation in `brief.md` (the M3/M1 smoke
runs are where untested style blocks get tested — record results in the
workflow doc).

## Bounded revision (the F6 pattern)

- V5: 3–4 candidates per family. Pick the strongest; if none is usable,
  one prompt revision (fix the spec translation, not the luck) → new
  family. Two failed families → stop, flag to the user with the QC
  evidence.
- V6: ≤3 targeted edit rounds per candidate. Each round fixes **named**
  violations from the QC report. Three rounds and still failing →
  re-seed (new V5 family) or flag.
- Never regenerate the whole image to fix a local defect — that's what
  `media_edit_image` + "preserve everything else" is for.

## References (read when)

- `references/art-direction-spec.md` — writing or extending a spec
  (V3); the JSON format + 2 worked examples.
- `references/reference-board.md` — building a board (V2): sourcing,
  purpose tags, licensing, board size.
- `references/qc-checklist.md` — V8 QA: the three-way comparison,
  quality dimensions, the specific-feedback template, pass/fail rules.
- `references/workflows/<name>.md` — the chosen workflow: style block,
  prompt template, reference slots, QC notes, revision patterns.

## Crash-proofing

Long jobs, multi-session: after every stage the artifacts are on the
NAS and `project.json` is updated. On resume: read `project.json` +
`candidates/` + the last QC report, continue from the next stage.
Approved assets (V8) are immutable — a new version is a new file
(`cover-v2.png` + `provenance-v2.json`), with G2 re-run.

## Related skills — screen-filmed product visuals

Deterministic capture techniques that make the software itself the visual,
complementing this skill's generative media pipeline:

- **device-frames** (`agents-skills/device-frames/`) — place a screenshot, recording,
  or live page inside a verified phone, tablet, watch, laptop, or browser frame;
  App Store-style visuals and launch-video assets.
- **photographing-software** (`agents-skills/photographing-software/`) — photoreal
  "shot through a lens" product photos of a screen, with real room light (HDRI),
  depth of field, and film finish.
- **filming-software** (`agents-skills/filming-software/`) — screen-filmed product
  films rendered frame by frame to MP4 (hard cuts, rack focus, scroll moves); the
  launch-video alternative to generated shots.

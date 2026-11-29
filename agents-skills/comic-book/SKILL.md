---
name: comic-book
description: "Create comics — traditional 4-color (CMYK halftone) strips, manga (B&W screentone), and full-color adult graphic novels — through the mcp_media GPU pipeline (Qwen-Image 2.1 panels, media_edit_image character-consistency references) plus a deterministic local core (PIL) for style passes, page composition, and lettering. Use when asked to make a comic, graphic novel, manga page, webcomic strip, or comic-style illustration with consistent characters across panels. Never lets the generative model render dialogue/SFX/caption text — all lettering is overlaid deterministically."
---

# comic-book — 4-color / manga / graphic-novel production

Produce comics the way a print shop would: the GPU pipeline draws the panels,
deterministic local tooling (PIL) does everything that must be exact — style
separation, page geometry, lettering. Grounded in the R10 gap analysis
(`docs/research/R10-media-skills-gap-comics-memes-songs.md`) and the
`media-film` orchestration patterns (state file, non-blocking submits, bounded
QC retries).

**The one rule that makes or breaks comics: character consistency.** Treat
every comic as a production project with a character bible, not a bag of
independent image prompts. The generative model is the illustrator; you are
the art director.

## When to use

- A comic / graphic novel / manga page / webcomic strip / multi-panel comic
  illustration with recurring characters.
- Restyling existing panels (4-color print pass, manga B&W pass, GN grade).
- Composing finished panels into print-ready pages (US comic / B5 manga /
  GN trim + bleed) with lettering.

Not for: single-panel illustrations (call `media_generate_image` directly),
films/animation (`media-film`), memes (`meme`), song work (`song-create`).

## The three styles

| Style | Look | Style pass | Page format |
|---|---|---|---|
| **4-color** | Classic offset print: limited palette, CMYK dot screens at 15/75/0/45° | `comic_style.py cmyk` | `us` (1650×2550 trim @300 DPI) |
| **manga** | B&W line art + halftone screentone | `comic_style.py manga` | `manga` (B5 2155×3043 trim) |
| **graphic novel** | Full color, cinematic, single grade | `comic_style.py gn --grade warm|cool` | `gn` (1988×3075 trim) |

## Tools

**GPU (mcp_media — contract in `agents-skills/media-film/references/pipeline-contract.md`):**

- `media_generate_image(prompt, width, height, seed, model="qwen21")` — panel art.
  Use the panel's aspect (from the page layout), 1280×720-class or larger.
- `media_edit_image(image, prompt, references≤9)` — **the consistency engine**
  (qwen21 only). References = character bible sheet(s) + up to the previous
  panel. The edited canvas follows `image`; references steer identity.
- `media_montage_image(images, cols, rows, ...)` — contact sheets for QC
  (2..36 stills → labeled grid).
- `media_upscale_image(image, pipeline, resolution)` — print pass: `a2`
  (4xUltrasharp, fast) or `b` (SeedVR2 quality); `resolution` = longest-side
  target (a US page @300 DPI trim 1650×2550 + bleed → `resolution=2700`).

**Local deterministic core (this skill's `scripts/`, Pillow only, JSON result
on stdout, non-zero exit on error):**

- `scripts/comic_style.py cmyk|manga|gn -i PANEL -o OUT` — style post-pass.
  `cmyk`: palette flatten (`--colors 5`), true CMYK halftone separation with
  exact color round-trip (relative components + pure inks; `--spot-inks` for
  the traditional lossy tints), `--ink-layers STEM` dumps C/M/Y/K masks.
  `manga`: B&W halftone screentone (`--lines-only --threshold 128` for pure
  line art). `gn`: full color + `--grade warm|cool`.
- `scripts/comic_page.py -o PAGE --format us|manga|gn --panels P1 P2 ...` —
  compose panels into a print-ready page (trim + 300 DPI bleed; `--cols`,
  `--rows`, `--margin`, `--gutter`, `--border`, `--layout-json PATH` writes
  the panel-rect report lettering uses; `--no-bleed` for trim only).
- `scripts/comic_text.py -i PAGE -o PAGE_LETTERED --spec SPEC.json` —
  overlay text deterministically. Spec: `[{kind: speech|thought|caption|sfx,
  text, x, y, w, h, align?, font_size?, tail?}]` — coordinates are page px
  (use the layout JSON for panel rects). Balloons/thoughts/caption boxes/SFX
  lettering are drawn, never generated.

## Workflow

### P0 — Concept + character bible

1. Fix the story beats: one line per panel (who, where, what, emotion).
2. **Character bible first — before any panel.** For each character:
   `media_generate_image` a **character sheet** (full body, front + side,
   neutral pose, plain background, 1024×1024-class). Keep the sheet path in
   the state file. These sheets are the reference set for every panel.
3. Locations: one env plate per recurring location (same tool, wide aspect).

### P1 — Page layouts

`comic_page.py --layout-json` per page (or plan by hand): panel count, grid,
which panel carries which beat. Panel aspect ratios come from the layout —
generate each panel at its aspect (never crop square art into wide panels).

### P2 — Panels (the consistency loop)

Per panel, in order:

1. Prompt = `[panel composition: who, where, action, camera, emotion] +
   [style block for the target style] + [NO TEXT, no lettering, no speech
   balloons, no SFX words — clean art only]`.
2. **First appearance of a character:** `media_generate_image` with the
   style block + character description. **Every later panel with that
   character:** `media_edit_image(image=<a clean base panel or the previous
   panel with the character>, references=[<character sheet>, <previous panel
   with the character>], prompt=<composition + identity re-anchor>)`.
   Re-state the character's identity in the prompt itself (the reference
   steers, the prompt anchors) — mirror media-film C3.
3. Vision-QC every panel **before** the style pass (cheap regen vs re-doing
   the page): identity drift, extra limbs, wrong props, text that leaked in
   (it happens — regenerate with a stronger "no text" clause). Bounded
   fix-forward: 3 attempts per panel, then accept-with-note or flag to the
   user (media-film C6 budget).
4. `media_montage_image` the page's panels → one contact sheet → one vision
   call for the cross-panel consistency verdict (faces/clothing matching
   across the page).

### P3 — Style pass (local)

Run `comic_style.py` per panel (or per page after composition — per panel
keeps the dot screens independent):

- 4-color: `cmyk --colors 5` (flat art) or `--colors 16` (painterly).
  `--ink-layers` if the user wants the print separations.
- manga: `manga` (screentone) or `manga --lines-only` (pure line).
- gn: `gn --grade warm` (default for most GNs).

### P4 — Page composition + lettering (local)

1. `comic_page.py --format <style format> --panels ... --layout-json page.json`.
2. Lettering spec from the layout JSON: dialogue in `speech` balloons (tail
   toward the speaker), `thought` for internal monologue, `caption` boxes
   for narration (top-left convention), `sfx` for impact words. One
   `comic_text.py` call per page (all text at once — deterministic, cheap,
   repeatable).
3. **Never** bake text into panel generation and never ask the model to
   "add speech bubbles" — generation warps lettering; the overlay is exact.

### P5 — Print / export

1. `media_upscale_image(page, pipeline="b", resolution=<longest side at
   300 DPI + bleed>)` for the final print master (`a2` for web drafts).
2. `media_fetch` the result → local. For web: downscale to 1080–1440 px wide
   PNG/JPG per page; for print: keep the 300 DPI master.
3. Optional: `media_montage_image` all pages → a single proof sheet for the
   user's review before delivery.

## Crash-proofing (media-film rules, condensed)

- **State file on disk** (`~/Code/comic-book/<project>/state.json`) written
  after every submit: `{title, style, pages: {P1: {panels: [{id, job_id,
  path, qc, style_path, lettered_path}]}}}, character_sheets: {name: path},
  client}`. A job ID not on disk is a job ID that will be lost.
- **Non-blocking submits + poll** (`non_blocking: true` → `media_job_result`
  `wait_seconds=20`): panel generation is 30–120 s each; the 60 s MCP
  gateway timeout is transient and expected — retry the call, the job is
  unaffected.
- **Queue:** 1 running + 5 queued globally; on 503 stop submitting, keep
  polling, honor `retry_after_seconds`.
- **Client tags** `<project>/P<page>-<panel>` (e.g. `my-comic/P1-3`) for
  ledger recovery (`media_list_jobs(client=...)` — exact match).
- **Resume:** re-poll known job IDs, ledger-sweep by client tag, adopt
  don't resubmit (media-film R4).

## Gotchas

- **Panel aspect ≠ page aspect.** Generate at the panel's aspect from the
  layout; `comic_page.py` scales into the grid. Upscaling a cropped square
  into a wide panel is the #1 quality killer.
- **Qwen-Image renders text when you're not careful.** Every panel prompt
  carries the explicit no-text clause (P2 step 1) — and the vision QC checks
  for leaked lettering.
- **`media_edit_image` references are qwen21-only** and the canvas follows
  the edited image — pass a base panel sized at the target aspect.
- **Halftone timing:** `comic_style.py cmyk` at 2x supersampling is ~5 s per
  channel on an 800×600 panel, ~20 s per channel on a full US page —
  sequential, no GPU; budget for it, don't parallelize against the queue.
- **CMYK round-trip:** the default `cmyk` pass is an exact color round-trip
  (within 1 gray level) — the source colors are preserved and the dot screen
  is the print texture. `--spot-inks` is the authentic-but-lossy traditional
  look (up to ~22% per channel off); it is a style choice, not a quality
  regression.
- **Bleed:** `comic_page.py` adds 38 px bleed (0.125 in @300 DPI) by default
  (`--no-bleed` for trim-only). Art that must reach the page edge should be
  generated 10% larger than the panel rect.
- **Manga is right-to-left** — panel order in `--panels` is row-major
  reading order; for manga, pass panels in reading order (top-right first)
  and note it in the layout JSON.

## Verification (definition of done)

- Every panel vision-QC'd (P2 step 3) with verdicts in the state file.
- Per-page contact sheet (P2 step 4) shows consistent characters.
- `comic_page.py` output is trim+bleed size; `--layout-json` panel rects all
  in bounds.
- Lettered page: all balloon tails point at speakers; no text clipped by
  panel borders (check the lettered page visually / vision).
- Final master: `media_info`-class check (dimensions at 300 DPI, file size
  sane); the `scripts/` core's own test suite
  (`tests/test_comic_tools.py`) passes on the machine running the style
  passes (8/8 as of 2026-11-29).

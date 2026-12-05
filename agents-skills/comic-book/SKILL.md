---
name: comic-book
description: "Create comics — 4-color (CMYK halftone) strips, 4-color superhero (60s–70s), gritty-90s graphic novels (1990s Image era), manga (B&W screentone), and full-color adult graphic novels — through the mcp_media GPU pipeline (Qwen-Image 2.1 panels, media_edit_image character-consistency references) plus a deterministic local core (PIL) for style passes, thumbnail storyboard pages, page composition, lettering, and PDF/CBZ publishing. Projects live on the NAS creative store with a locked visual bible (art-direction spec) and a thumbnail gate: layout + panel boxes + beats approved before any panel art spend, page-at-a-time thereafter. Use when asked to make a comic, graphic novel, manga page, webcomic strip, or comic-style illustration with consistent characters across panels. Never lets the generative model render dialogue/SFX/caption text — all lettering is overlaid deterministically."
---

# comic-book — 4-color / superhero / gritty-90s / manga / GN production

Produce comics the way a print shop would: the GPU pipeline draws the
panels, deterministic local tooling (PIL) does everything that must be
exact — style separation, **thumbnail storyboards**, page geometry,
lettering, publishing. Grounded in the R10 gap analysis
(`docs/research/R10-media-skills-gap-comics-memes-songs.md`) and the
`media-film` orchestration patterns (state file, non-blocking submits,
bounded QC retries).

**The one rule that makes or breaks comics: character consistency.**
Treat every comic as a production project with a character bible, not a
bag of independent image prompts. The generative model is the
illustrator; you are the art director.

**The gate (Q7, the film storyboard pattern):** after character sheets
and page layouts, render **thumbnail pages** (layout + panel boxes +
beat text, no art — deterministic PIL, instant, free) and get them
**approved before any panel generation spend**. Page-at-a-time
thereafter: no page N+1 before page N is approved.

## When to use

- A comic / graphic novel / manga page / webcomic strip / multi-panel comic
  illustration with recurring characters.
- Restyling existing panels (4-color print pass, superhero primaries pass,
  gritty-90s grade, manga B&W pass, GN grade).
- Composing finished panels into print-ready pages (US comic / B5 manga /
  GN trim + bleed) with lettering, and exporting PDF / CBZ.

Not for: single-panel illustrations (call `media_generate_image` directly),
films/animation (`media-film`), memes (`meme`), song work (`song-create`).

## The five styles

| Style | Look | Style pass | Page format |
|---|---|---|---|
| **4-color** | Classic offset print: limited palette, CMYK dot screens at 15/75/0/45° | `comic_style.py cmyk` | `us` (1650×2550 trim @300 DPI) |
| **4-color superhero** | 60s–70s superhero: bold primaries, heroic poses, halftone action shading | `comic_style.py cmyk --palette primaries` | `us` |
| **gritty-90s GN** | 1990s Image era: dark noir, heavy inks, desaturated, chiaroscuro | `comic_style.py gritty90s` (desat LUT + S-curve, no halftone) | `gn` (1988×3075 trim) |
| **manga** | B&W line art + halftone screentone | `comic_style.py manga` | `manga` (B5 2155×3043 trim) |
| **graphic novel** | Full color, cinematic, single grade | `comic_style.py gn --grade warm\|cool` | `gn` (1988×3075 trim) |

Prompt style blocks + calibration notes: `references/styles.md` (read it
before writing any panel prompt). One style per project — the style is
locked in the visual bible.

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

- `scripts/comic_style.py cmyk|manga|gn|gritty90s -i PANEL -o OUT` — style
  post-pass.
  `cmyk`: palette flatten (`--colors 5`), true CMYK halftone separation with
  exact color round-trip (relative components + pure inks; `--spot-inks` for
  the traditional lossy tints), `--ink-layers STEM` dumps C/M/Y/K masks,
  `--palette primaries` snaps the palette to the bold 60s–70s superhero set
  (the 4-color superhero variant).
  `manga`: B&W halftone screentone (`--lines-only --threshold 128` for pure
  line art). `gn`: full color + `--grade warm|cool`.
  `gritty90s`: 1990s Image-era grade — desaturated LUT (`--sat 0.55`) +
  punchy S-curve (`--contrast 0.4`), **no halftone**.
- `scripts/comic_thumbnails.py --spec SPEC.json --out-dir DIR` —
  deterministic **thumbnail pages** (the storyboard gate artifact): page
  grid + panel boxes + reading-order numbers + beat text + notes, at exact
  page aspect, no art. Spec: `{format, title, pages: [{id, title, cols?,
  rows?, panels: [{beat, note?}]}]}`. The user approves these before any
  panel generation (Q7).
- `scripts/comic_page.py -o PAGE --format us|manga|gn --panels P1 P2 ...` —
  compose panels into a print-ready page (trim + 300 DPI bleed; `--cols`,
  `--rows`, `--margin`, `--gutter`, `--border`, `--layout-json PATH` writes
  the panel-rect report lettering uses; `--no-bleed` for trim only).
  **Export mode:** `comic_page.py --export BOOK.pdf --pages P1 P2 ...`
  (300 DPI multi-page PDF) or `--export BOOK.cbz` (CBZ archive: mimetype +
  page-NNN.png in order) — the publishing pipeline.
- `scripts/comic_text.py -i PAGE -o PAGE_LETTERED --spec SPEC.json` —
  overlay text deterministically. Spec: `[{kind: speech|thought|caption|sfx,
  text, x, y, w, h, align?, font_size?, tail?}]` — coordinates are page px
  (use the layout JSON for panel rects). Balloons/thoughts/caption boxes/SFX
  lettering are drawn, never generated.
- `scripts/panel_variety_check.py --pages P1.png ... [--panels-dir DIR]`
  `[--cosine-threshold T] [--hamming-threshold H]` — deterministic
  page/panel **variety gate** (the M1 P3/P4 rejection: near-identical
  consecutive pages — face close-up + chip, running, edge-hang). Grayscale
  128×128 cosine + dHash(9×8) Hamming per adjacent pair (pages in reading
  order; panels within a page + between adjacent page groups — non-adjacent
  pages like P1/P5 are never compared). Calibrated gates: pages cosine >
  0.52 AND hamming < 30; panels cosine > 0.60 AND hamming < 26 (spec
  baseline 0.93/10 for literal pixel near-duplicates, via the threshold
  flags). JSON verdict on stdout (`flagged_pairs` + `PASS`/`FAIL`); **exit
  1 on any flagged pair**.

## Workflow

### P0 — Concept + character bible + visual bible

1. Fix the story beats: one line per panel (who, where, what, emotion).
2. **Character bible first — before any panel.** For each character:
   `media_generate_image` a **character sheet** (full body, front + side,
   neutral pose, plain background, 1024×1024-class). Keep the sheet paths in
   the state file. These sheets are the reference set for every panel. (The
   `art-director` character-sheet workflow is the same job with the full
   8-stage pipeline — use it when the characters carry a bigger project.)
3. Locations: one env plate per recurring location (same tool, wide aspect).
4. **Visual bible (locked art direction):** the project's
   `art-direction.json` (the `art-director` spec format —
   `agents-skills/art-director/references/art-direction-spec.md`) — medium,
   style (the chosen style from the style library), palette, lighting,
   composition conventions. G1-approved, versioned, in the project store;
   every panel prompt inherits it.

### P1 — Page layouts + thumbnails → **GATE: thumbnails approved**

1. `comic_page.py --layout-json` per page (or plan by hand): panel count,
   grid, which panel carries which beat. Panel aspect ratios come from the
   layout — generate each panel at its aspect (never crop square art into
   wide panels). **Scene spec: adjacent panels must differ in at least one
   of angle/scale/environment/interaction** — two adjacent panels sharing all
   four is a repeat, not a beat (the M1 P3/P4 rejection class).
2. **Thumbnails** (`comic_thumbnails.py`): the layouts + beat lines rendered
   as thumbnail pages — panel boxes, gutters, reading-order numbers, beat +
   note text, page aspect, no art. Instant, local, free.
3. **GATE (Q7):** the user reviews the thumbnail pages — layout, panel
   count, beat placement, reading flow. **No panel generation spend before
   the thumbnails are approved.** A layout problem caught here costs
   seconds; caught after 30 panels it costs 30 re-generations. Record the
   approval in `project.json` gates.

### P2 — Panels (the consistency loop, page-at-a-time)

**Page-at-a-time: no page N+1 before page N is approved** (the thumbnails
gate the whole book; the user's review of each finished page gates the
next). Per page, per panel, in order:

1. Prompt = `[style block for the target style (verbatim, references/styles.md)]
   + [panel composition: who, where, action, camera, emotion] + [character
   identity re-statement] + [NO TEXT, no lettering, no speech balloons, no
   SFX words — clean art only]`.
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
5. **Variety gate (deterministic, local):**
   `python3 <skill>/scripts/panel_variety_check.py --panels-dir <project
   store>/panels` (or `--pages <composed page PNGs>` in reading order) — a
   flagged near-identical pair (exit 1) → **regenerate the weaker panel with
   a changed angle/scale/environment** (bounded fix-forward, 3 attempts),
   re-run the check.
6. **Page review:** the finished page (style pass + composition +
   lettering) goes to the user; approval records in `project.json` gates
   and unlocks page N+1.

### P3 — Style pass (local)

Run `comic_style.py` per panel (or per page after composition — per panel
keeps the dot screens independent):

- 4-color: `cmyk --colors 5` (flat art) or `--colors 16` (painterly).
  `--ink-layers` if the user wants the print separations.
- 4-color superhero: `cmyk --colors 5 --palette primaries`.
- gritty-90s GN: `gritty90s` (defaults `--sat 0.55 --contrast 0.4`; if the
  GPU output is too saturated, raise `--sat` toward 0.7 — the deterministic
  half of the look is guaranteed by the pass).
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

0. **Variety gate before publish:** `python3 <skill>/scripts/panel_variety_check.py --pages <final page PNGs>` (reading order) and/or `--panels-dir <store>/panels` — **any flagged pair (exit 1) blocks publish**: regenerate the weaker panel with a changed angle/scale/environment, re-compose the page, re-run the gate.
1. `media_upscale_image(page, pipeline="b", resolution=<longest side at
   300 DPI + bleed>)` for the final print master (`a2` for web drafts).
2. `media_fetch` the result → local. For web: downscale to 1080–1440 px wide
   PNG/JPG per page; for print: keep the 300 DPI master.
3. **Publishing** (`comic_page.py` export mode, deterministic):
   - `--export BOOK.pdf --pages page1.png page2.png ...` — 300 DPI
     multi-page PDF (the M1 deliverable).
   - `--export BOOK.cbz --pages ...` — CBZ archive (mimetype + page-NNN.png
     in order) for comic readers.
   - Print package: the 300 DPI masters + bleed notes + (for 4-color work)
     the `--ink-layers` separations.
4. Optional: `media_montage_image` all pages → a single proof sheet for the
   user's review before delivery.
5. **GPU cost snapshot (publish-time rollup):** `python3
   scripts/creative_spend.py --slug <slug> --snapshot` — registers the
   project's GPU-cost rollup in the project store (`spend/gpu-snapshot-
   <date>.md`), the durable record if the ledger window ever rolls the
   jobs out. Ledger-unreachable → note it, don't block the publish.

## Project store (NAS)

Comic projects on the NAS creative store, managed by thor (GPU artifacts
live on matrix `media_jobs`, 14-day retention, fetched into the project at
each gate):

```
/mnt/lego-media-store/creative-studio/projects/<slug>/
├── project.json          # {slug, title, kind: "comic", status, gates: {}}
├── art-direction.json    # the locked visual bible (art-director spec format, G1-approved)
├── characters/           # character sheets + versions (immutable — a new
│   └── <name>/v1.png     # version is a new file; the state file points here)
├── thumbnails/           # the approved thumbnail pages (the gate artifact)
├── panels/               # per-panel art + style-passed versions
├── pages/                # composed + lettered pages
├── exports/              # PDF / CBZ / print package
├── state.json            # the crash-proofing state (below)
└── takes.json            # durable job-ID record (below — media-film F5)
```

`gates` in `project.json` tracks the gate state:
`{thumbnails: <date|null>, pages: {"1": <date|null>, ...}}` — the
page-at-a-time rule is machine-checkable from the store.

## Crash-proofing (media-film rules, condensed)

- **State file on disk** (the project store's `state.json`) written after
  every submit: `{title, style, pages: {P1: {panels: [{id, job_id, path,
  qc, style_path, lettered_path}], approved: <date|null>}},
  character_sheets: {name: path}, client}`. A job ID not on disk is a job
  ID that will be lost.
- **`takes.json` (the durable job-ID record, media-film F5):** the project
  store's `takes.json` format — `{unit: [{take, job_id, seed, model, path,
  active, created}]}` where `unit` = `P<page>-<panel>` (e.g. `P1-3`) or
  `sheet/<name>` for character sheets. Takes are **never overwritten**:
  a re-roll = a new take entry (new job, new seed); swap = flip the
  `active` pointer. Keep the durable mirror in the project store in sync
  (write the full `takes.json` via `media_project_asset` after each
  registration) — the store auto-creates an empty `takes.json`; an empty
  one at closeout means the job IDs were never recorded (the M1 smoke run
  gap, 2026-11-30). `state.json` is the working state; `takes.json` is the
  record that survives the executor.
- **Non-blocking submits + poll** (`non_blocking: true` → `media_job_result`
  `wait_seconds=20`): panel generation is 30–120 s each; the 60 s MCP
  gateway timeout is transient and expected — retry the call, the job is
  unaffected.
- **Queue:** 1 running + 5 queued globally; on 503 stop submitting, keep
  polling, honor `retry_after_seconds`.
- **Client tags** `<project>/P<page>-<panel>` (e.g. `my-comic/P1-3`) for
  ledger recovery (`media_list_jobs(client=...)` — exact match). Use the
  store slug verbatim as the `<project>` prefix (underscores or hyphens —
  `scripts/creative_spend.py` matches both variants) so the per-project
  spend report can attribute the GPU jobs.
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
- **gritty-90s is two halves.** The GPU half (heavy blacks, chiaroscuro) is
  the style block — uncalibrated on Qwen-Image-2.1 as of 2026-11-29 (the M1
  run is the calibration; record results in `references/styles.md`). The
  deterministic half (desaturated muted palette + punchy contrast) is the
  `gritty90s` pass — guaranteed either way.
- **Bleed:** `comic_page.py` adds 38 px bleed (0.125 in @300 DPI) by default
  (`--no-bleed` for trim-only). Art that must reach the page edge should be
  generated 10% larger than the panel rect.
- **Manga is right-to-left** — panel order in `--panels` is row-major
  reading order; for manga, pass panels in reading order (top-right first)
  and note it in the layout JSON.

## Verification (definition of done)

- **Thumbnails approved before the first panel generation** (the gate date
  in `project.json` precedes the first panel client tag in the ledger).
- Every panel vision-QC'd (P2 step 3) with verdicts in the state file.
- Per-page contact sheet (P2 step 4) shows consistent characters.
- `comic_page.py` output is trim+bleed size; `--layout-json` panel rects all
  in bounds.
- Lettered page: all balloon tails point at speakers; no text clipped by
  panel borders (check the lettered page visually / vision).
- PDF/CBZ export: page count matches, dimensions at 300 DPI, file size sane.
- `panel_variety_check.py` exits 0 on the final pages/panels before publish
  (any flagged near-identical pair → regenerate the weaker panel with a
  changed angle/scale/environment, re-run).
- `state.json` + `takes.json` registered in the project store (`media_
  project_asset`) — every GPU job's ID durable on the NAS (not just in
  the executor's working copy); `creative_spend.py --slug <slug>`
  attributes the run's GPU cost from the ledger.
- The `scripts/` core's own test suite (`tests/test_comic_tools.py`) passes
  on the machine running the style passes (15/15 as of 2026-11-29, incl.
  gritty90s / primaries / thumbnails / PDF / CBZ).

# Todo — P4 comic studio upgrade: styles + thumbnail gate + publishing (thor)

- date: 2026-11-29
- status: **DONE — local work (2026-11-29)** — deterministic core done
  (gritty90s + primaries style passes, comic_thumbnails.py, PDF/CBZ export,
  15/15 tests passing), SKILL.md updated (5 styles, thumbnail gate, NAS
  store, publishing), references/styles.md written; OSS eval done —
  `docs/research/R15-comic-oss-evaluation.md`: **keep PIL + borrow 4 ideas**
  (panel-card fields, speaker-aware bubbles, lettering style budget,
  recipe-in-PNG provenance); remaining: M1 smoke run (5-page comic) —
  tracked as milestone M1 in the plan, needs P0 + GPU session
- work host: **THOR** — `comic-book` extended in place, no new infra, no
  new MCP servers; GPU work goes through the existing `mcp_media`
  pipeline (matrix)
- source: `todo_creative_studio_plan.md` Phase 4 (Creative Studio plan,
  2026-11-29 — all 9 questions answered)
- runs parallel to: P3 (`p3_music_studio_todo.md`) per Q1 sequencing

## Scope

Upgrade `comic-book` (DONE: 4-color / manga / GN styles, PIL core,
consistency loop) into the **full studio** the comicbook insight doc
describes — the plan's "comic-book → full studio", done as an **in-place
extension of the existing skill**, not a new one:

1. **Style additions (Q6):** (a) **4-color superhero** variant — the
   existing 4-color block tuned toward 60s–70s superhero (bold primaries,
   heroic poses, halftone action shading); (b) **new gritty-90s GN style
   block** — "1990s Image Comics era, dark gritty noir, heavy black inks,
   desaturated muted palette, dramatic chiaroscuro lighting, realistic
   anatomy, high contrast" + matching local post-pass (desaturated LUT +
   contrast, no halftone). Manga: already built, **deferred** (Q6).
2. **Storyboard gate (Q7):** after character sheets, produce
   **thumbnail pages** (layout + panel boxes + beat/caption text, tiny/no
   art — deterministic PIL, no GPU) → **GATE: thumbnails approved** → no
   full panel art spend. Page-at-a-time thereafter: no page N+1 before
   page N approved (per-page gate state in the project store).
3. **Full studio wiring:** NAS-canonical project store (P0,
   `kind: "comic"`), locked visual bible (the P2 art-direction spec —
   the comic's visual bible *is* an `art-direction.json`, per
   `art-director`'s shared-service model), character asset registry with
   immutable versions, publishing pipeline (PDF + CBZ + print package —
   the current PIL core is PNG-only; all added deterministically).
4. **OSS evaluation (Q9, bounded):** evaluate **TT_AutoManga** (28 MCP
   tools, 30 REST endpoints, storyboard generation, character/asset
   management, panel generation, PDF+ZIP exports — the insight doc's
   "closest match") and **Krita AI Diffusion** (artist-facing editing
   environment, ComfyUI-connected) before building lettering/layout
   beyond the PIL core. Run a 4-page sample through each: install,
   license, security, output quality vs our PIL core. Then decide:
   **adopt / borrow ideas / keep PIL**. Timeboxed to one evaluation pass;
   the PIL core is the fallback either way.

## Locked design decisions (from the plan)

- **In-place extension.** `comic-book`'s SKILL.md gains the two styles,
  the thumbnail gate, the NAS store, the visual-bible wiring, the
  page-at-a-time gate, and the publishing pipeline. The existing
  consistency loop (character sheets + `media_edit_image` references +
  identity re-anchoring) is the foundation — it stays, it gets a home in
  the project store.
- **Style (a) — 4-color superhero.** New prompt style block (60s–70s
  superhero: bold primaries, heroic poses, halftone action shading) +
  `comic_style.py` support: a bold-primaries palette preset for the
  existing `cmyk` pass (`--palette primaries` or a `superhero` alias).
  The halftone separation (15/75/0/45°) already exists — the variant is
  mostly the prompt block + palette.
- **Style (b) — gritty-90s GN.** New prompt style block (the 1990s Image
  Comics era line above) + a **new deterministic post-pass**
  `comic_style.py gritty90s`: desaturated LUT + contrast curve, **no
  halftone** (unlike `cmyk`/`manga`). The deterministic half of the look
  is guaranteed by the LUT either way; the GPU half (heavy blacks,
  chiaroscuro) is where the style block gets calibrated on the M1 run.
- **The thumbnail gate (Q7).** `comic_thumbnails.py` (new, PIL-only):
  takes the page layouts + beat lines and renders thumbnail pages —
  panel boxes, gutters, beat/caption text, reading order — at page
  aspect, no art. The user approves the thumbnails (cheap, local,
  instant) before any panel generation. State tracks per-page gate
  status; page N+1 generation is blocked until page N is approved.
- **NAS store + visual bible (P0/P2).** Comic projects live at
  `/mnt/lego-media-store/creative-studio/projects/<slug>/`
  (`kind: "comic"`). The locked visual bible is an `art-direction.json`
  (P2 format) in the project's `art-direction/` — G1-approved, versioned,
  referenced by every panel prompt. Character asset registry: sheets +
  versions in `characters/` (immutable — a new version is a new file,
  the art-director rule); the state file's `character_sheets` map points
  at the registry.
- **Publishing pipeline.** `comic_page.py` gains deterministic **PDF +
  CBZ** export (the core is PNG-only today) + a print package (300 DPI
  masters + bleed notes + the ink separations via the existing
  `--ink-layers` for 4-color work). EPUB is out of scope (the insight
  doc lists it; the plan's M1 needs PDF).
- **OSS evaluation boundary.** The evaluation asks "**what ideas to
  borrow**", not "should we run their stack" — Q4 already decided skills
  over new MCP servers, and TT_AutoManga's 28-tool surface is exactly
  the integration surface we're not adopting. The deliverable is one
  report with a recorded decision (adopt / borrow / keep PIL) and the
  plan updated. One pass, timeboxed; the PIL core is the fallback.

## Deliverables

| Path | What |
|---|---|
| `agents-skills/comic-book/SKILL.md` (updated) | the two new styles in the style table, the thumbnail gate (new stage between P1 and P2), the page-at-a-time gate, NAS project store + visual bible + character registry, publishing pipeline (PDF/CBZ/print), updated verification section |
| `agents-skills/comic-book/scripts/comic_style.py` (extended) | `gritty90s` subcommand (desaturated LUT + contrast, no halftone) + bold-primaries palette preset for the `cmyk` pass (superhero variant) |
| `agents-skills/comic-book/scripts/comic_thumbnails.py` (new) | deterministic thumbnail pages: layout + panel boxes + beat/caption text, page aspect, PIL-only — the cheap gate artifact |
| `agents-skills/comic-book/scripts/comic_page.py` (extended) | PDF + CBZ export (deterministic; the current core writes PNG only) + print-package notes |
| `agents-skills/comic-book/references/styles.md` (new) | the full style library: 4-color, 4-color superhero, gritty-90s, manga, GN — prompt style blocks, post-pass parameters, page formats, calibration notes |
| `agents-skills/comic-book/tests/test_comic_tools.py` (extended) | the new style passes (gritty90s LUT, primaries preset), thumbnail rendering, PDF/CBZ output (8/8 today → extended suite) |
| `docs/research/R15-comic-oss-evaluation.md` | TT_AutoManga + Krita AI Diffusion: 4-page sample through each, install/license/security/quality vs the PIL core, the adopt/borrow/keep-PIL decision + plan update |

## Acceptance criteria

- **Unit (now):** extended `test_comic_tools.py` passes — gritty90s
  pass (desaturation + contrast, no halftone artifacts), primaries
  preset, thumbnail pages (panel boxes in bounds, beat text present),
  PDF/CBZ export (page count, dimensions).
- **Registration (now):** `tests/test_skills_yaml.py` clean after the
  in-place SKILL.md update (re-verify the frontmatter — the description
  changes).
- **OSS evaluation (now, timeboxed):** the R15 report exists with a
  recorded decision; the plan's P4 section carries the outcome (adopt /
  borrow / keep PIL). One pass — no iterative re-evaluation.
- **Smoke (M1, after P0 lands):** one-paragraph premise → 5-page comic
  (4-color superhero OR gritty-90s), consistent characters (per-page
  contact sheets), **thumbnail gate exercised** (thumbnails approved
  before the first panel generation), proper lettering, PDF + CBZ. This
  is the definition-of-done smoke test — tracked as milestone M1 in the
  plan, not done here.

## Risk

- **Untested style blocks.** Both new styles are uncalibrated on
  Qwen-Image-2.1 — M1 is the calibration run. The gritty-90s risk is
  bounded by design: the deterministic post-pass (LUT + contrast)
  guarantees half the look regardless of the GPU output; the style block
  gets tuned on the M1 evidence and recorded back in `styles.md`.
- **OSS evaluation scope creep.** Timeboxed by the plan: one pass, one
  report, the PIL core is the fallback either way. TT_AutoManga's
  advertised 28 MCP tools do not make it production-grade (the insight
  doc's own caveat) — the evaluation inspects, it does not integrate.
- **Character consistency across 5 pages.** The existing consistency
  loop (sheets + references + re-anchoring) is proven on shorter runs;
  the thumbnail gate catches layout/beat problems cheaply before panel
  spend, and the page-at-a-time gate means drift is caught at page
  granularity, not at the end of a 20-page batch.
- **PDF/CBZ in the PIL core.** Simple, low-risk additions (image → PDF
  is a Pillow one-liner; CBZ is a zip of pages) — the risk is format
  edge cases (bleed, DPI metadata), covered by the extended tests.

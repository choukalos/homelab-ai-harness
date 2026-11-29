# Production handoffs (S11)

The story project is the **source of creative intent**; the production
studies are the specialized pipelines. A handoff is a medium-specific
package generated from the story bible + outline + (if drafted) scenes —
plus a **new project** for the medium that references this story.

Order per chuck's decision (2026-11-29): **content → presentations →
games → film → comic → music**.

## Handoff mechanics

1. Create the medium project on the NAS:
   `/mnt/lego-media-store/creative-studio/projects/<story-slug>-<medium>/`
   (e.g. `the-last-signal-film`). Its `project.json` carries:
   `kind: film|comic|album|...`, `story_slug: <this project>`,
   `status: "intake"`.
2. Write `handoffs/<medium>.md` in THIS project (the package), and copy
   the relevant bible slices into the medium project's store sections.
3. The medium skill takes it from there (`media-storyboard`, `comic-book`,
   `song-create`, `presentation-build`, `content-writer`,
   `one-page-arcade` / `ttrpg`).

The medium project keeps its own creative direction and production
history; the story project stays the canonical narrative source. Canon
changes after a handoff: update the story project, then re-issue the
affected handoff (versioned: `handoffs/film-v2.md`).

## Per-medium packages

### Blog / content (→ `content-writer`)

- **What:** long-form article or series arc. The narrative engine owns
  the arc + hooks; `content-writer` owns format/voice/SEO.
- **Package:** the story's spine as content structure — central question
  (the hook), 3–5 beats (sections), the turn (mid-article reversal), the
  payoff (the insight/ending), per-section emotional targets. For a
  series: the per-episode logline + the cross-episode promise/payoff map
  (threads.json feeds the episode arc).
- **Slice:** blueprint.md, outline.md, selected.md (the creative brief).

### Presentations (→ `presentation-build`)

- **What:** a deck with a narrative arc, not a bullet dump.
- **Package:** the presentation's dramatic question (what the audience
  should decide/feel by the end), the beat-by-beat slide plan (each slide
  = one scene spec, compressed: purpose, emotional shift, the one idea),
  the reveal structure (what's withheld until when — foreshadowing-payoff
  applied to a 15-minute talk), the closing image.
- **Gate:** the slide plan is the G3-equivalent — approved before
  `presentation-build` renders (the Q7 pattern).
- **Slice:** blueprint.md, scenes/ (reused as the slide plan), endings.md
  craft for the close.

### Games (→ `one-page-arcade-2d/3d`, `ttrpg`)

- **What:** narrative hooks for a game — premise, character, stakes as
  design input; or a TTRPG campaign setting.
- **Package (arcade):** logline, protagonist (want/need/fear → the
  player's motivation), antagonist/threat (the core loop's opposition),
  3–5 story beats mapped to game phases (opening, escalation, twist,
  climax, ending), the emotional target per phase, title + tagline.
- **Package (ttrpg campaign):** world bible (world.md + locations +
  factions), NPCs (characters/ with wants/secrets — the session runs from
  them), the campaign arc (outline + threads as the mystery ledger),
  session-1 hook (the first scene spec).
- **Slice:** story-bible/ (full), outline.md, threads.json.

### Film (→ `media-storyboard`)

- **What:** treatment + screenplay for the film pipeline.
- **Package:** treatment (2–4 pages: premise, characters, act structure,
  visual tone), scene-by-scene breakdown (the scene specs ARE the shot
  plan's narrative layer — each spec maps to one or more scenes in the
  two-tier shotplan), character look notes (for the look-dev pass),
  voice/VO notes (for `media_add_voice`).
- **Gate:** the treatment + scene breakdown go through
  `media-storyboard`'s storyboard gate before any I2V spend — the film
  pipeline's own hard rule applies unchanged.
- **Slice:** blueprint.md, outline.md, scenes/, characters/ (look notes),
  world.md (setting).

### Comic (→ `comic-book`)

- **What:** comic script (page/panel level) for the comic pipeline.
- **Package:** the comic script — each scene spec expanded into page
  breakdowns (panels: shot, action, expression, dialogue, SFX — the
  comic-book panel spec format), character sheets brief (appearance
  identity prompts for the character bible), the visual bible (art
  direction spec — via `art-director`), page-count + style (4-color /
  90s-gritty / manga per the project).
- **Gate:** the comic-book **thumbnail gate** applies — no panel art
  before approved thumbnails.
- **Slice:** scenes/ (expanded), characters/, outline.md, threads.json.

### Music (→ `song-create` / `album-production`)

- **What:** soundtrack brief — character themes, emotional beats,
  per-scene music direction.
- **Package:** per-character musical identity (from character arcs: the
  theme's emotional trajectory), the story's emotional map (scene →
  emotional_start/end → musical target: genre, tempo, instrumentation,
  dynamics), the key moments that need a musical payoff (the
  turning_points), the closing theme (the ending's emotional target).
- **Slice:** scenes/ (emotional fields), characters/ (arcs), blueprint.md
  (tone/theme).

## The M5 test (cross-medium milestone)

One story → all six handoffs from one story bible. Acceptance: every
package is generated from the SAME bible (no re-invented canon), every
medium project references `story_slug`, and a canon change in the story
project re-issues only the affected handoffs.

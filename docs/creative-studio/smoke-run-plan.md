# Creative Studio: narrative engine, art studio, and cross-medium production

> **RETIRED 2026-12-05** — was `todo_creative_studio_plan.md` (repo root).
> The smoke run is COMPLETE and the P5 build landed; this file is kept as the
> durable plan + decisions record. Current status lives in its status block
> below (v12) and the closeout evidence in `smoke-run-closeout.md`.

- date: 2026-11-29 (v12 — 2026-12-05: SMOKE RUN COMPLETE — M3 video task
  #27 DONE + published (chuck verdict: NOT ACCEPTED as a creative result —
  the creative-layer gaps are now codified: media-film final-QC gate,
  comic-book panel-variety gate, media-storyboard spine + continuity ledger
  + motion-source rule); M4 album task #28 DONE + closeout verified
  (published + NAS library + $12.80 attributable — $12.73 LLM + $0.0683
  GPU, matrix-side report run 2026-12-05); `creative-studio` meta-skill BUILT
  (agents-skills/creative-studio — P5 orchestration layer: intake, routing,
  handoff contract, quality gates, dashboard, spend wrap). All evidence in
  smoke-run-closeout.md — the checklist is CLOSED.
  v11 history: 2026-11-30 — M1 comic task #26 DONE + closeout
  verified; M3 video task #27 was mid-production; M4 album #28 in backlog;
  P5 creative-regression harness BUILT + baseline recorded; story-studio
  degraded-writer protocol codified; critic model confirmed (matrix-coder);
  P5 spend tracking BUILT (scripts/creative_spend.py);
  todo_agentic_framework.md retired))
- status: **P0 DONE (2026-11-29 — matrix M1–M6 + thor harness
  pass-through; M2/M3/M6 acceptance verified from thor against the live
  pipeline + NAS mount); P1–P4 skills built + registered (2026-11-29);
  SMOKE RUN COMPLETE (2026-11-29..2026-12-05 — concept gate approved:
  STATIC SAINTS; gates pre-approved by chuck for the smoke run; M2 story task #25 DONE +
  closeout verified (2026-11-29 — acceptance met: outline gate exercised
  with the pre-approval note, independent matrix-coder critique, continuity
  report clean (validator 141 checks), 2,161-word final story + story bible
  on the NAS, published at choukalos.com/files/smoke-test/story/ + blog post
  deployed, $5.91 attributable; ran degraded per the GPU-1 XOR constraint
  via time-boxed chunks; closeout evidence in
  smoke-run-closeout.md); M1 comic task #26 DONE + closeout
  verified (2026-11-30 — acceptance met: thumbnail gate exercised 18:01:44Z
  + per-page gates 1–5 with vision-QC CLEAN notes (pre-approval note), 4
  character sheets, 24 lettered panels, 5 lettered pages, PDF + CBZ
  published at choukalos.com/files/smoke-test/comic/ (sizes exact-match) +
  blog post deployed (homelab-blog 14bb73c), archived in
  creative-studio/library/comics/static-saints/, $19.09 attributable
  (LLM $18.97 + GPU $0.1188 — GPU recovered via the fixed
  creative_spend.py client-tag variant matching); gritty90s
  style-block results recorded in the project store (GATE_REVIEW.md +
  visual-bible.md); closeout evidence in smoke-run-closeout.md);
  M3 video task #27 DONE + published (2026-11-30 — smoke-test/action/ +
  blog; chuck verdict NOT ACCEPTED as a creative result: plumbing proven,
  creative layer was the weak point — rework codified into the skills:
  media-film deterministic final-QC gate (black head/tail + duration,
  b3e5e71), comic-book panel-variety gate (7b49073), media-storyboard
  narrative spine + continuity ledger + motion-source rule (2026-12-05));
  M4 album task #28 DONE + closeout verified (2026-12-05 — concept gate
  exercised, album + cover published at choukalos.com/files/smoke-test/
  album/ + blog post, NAS store + music library, $12.7984 attributable
  ($12.7301 LLM + $0.0683 GPU — GPU recovered from matrix with the
  portable creative_spend.py, 2026-12-05);
  superseded Phase-1 ideas #40/#42 stay in the icebox; **closeout
  checklist: `smoke-run-closeout.md`** (all four milestones
  verified — the checklist is CLOSED));
  P5 spend tracking BUILT (scripts/creative_spend.py);
  P5 creative regression testing BUILT + baseline recorded (2026-11-29 —
  agents-skills/creative-regression: 16-challenge set + runner, reasoning-
  model token floors, catalog-rate costs; LLM baseline 20261129-185124,
  GPU subset re-run when the queue is idle); P5 meta-skill BUILT
  (2026-12-05 — `agents-skills/creative-studio/SKILL.md`: intake, routing
  table, cross-medium handoff contract, smoke-run quality gates, project
  dashboard, creative-spend wrap)**
- source: the four insight docs (moved to `docs/research/` 2026-11-29:
  R11 narrative-intelligence-engine, R12 graphic-novel-studio, R13
  ai-music-production-pipeline, R14 ai-art-department) +
  `docs/research/R10-media-skills-gap-comics-memes-songs.md` +
  `todo_more_media_skills.md` (DONE — retired 2026-11-29) /
  `missing_media_tooling_todo.md` (DONE — retired 2026-11-29; matrix T1–T4
  deployed + live-verified, workstation repo `982427a` + closeout `7dcaa01`;
  thor-side `mcp_media` surface + pipeline contract updated)
- serves: `org/homelab/O1-KR1` (content output) — the creative studio is the
  production engine behind the content pillars (songs/clips, RPG content,
  arcade games, build learnings)

## Decisions log (chuck, 2026-11-29)

| # | Decision |
|---|---|
| Q1 | Phases in order: P0 → (P1 ∥ P2) → P3 ∥ P4 → P5; M2/M3 as acceptance tests |
| Q2 | **Project store lives on the NAS (canonical). Matrix holds only working files** — GPU-host storage is finite and will fill fast |
| Q3 | **Workspace share** — `//lego.local/workspace/creative-studio/` (chuck's read/write share). Matrix gets a one-time CIFS mount (P0). Existing `media_projects/` film mirror migrates in (~60 MB); `potato-wars-v2/` stays in place |
| Q4 | Skills + store + validator scripts (no new MCP servers). **Writer = `matrix-copywriter` (gemma4:31b)**; critic = `matrix-coder` (qwen3 27b — different family, per the "writer never judges its own work" rule) |
| Q5 | Storytelling beyond media: **blog/content first, then presentations, then games** — all three wanted |
| Q6 | Comic styles now: **4-color superhero + gritty 90s graphic novel**; manga later (already built, lower priority). All styles useful for content |
| Q7 | **Storyboard-style approval gates everywhere** (the film pattern): cheap layout/outline pass approved before expensive generation spend — no backtracking |
| Q8 | Spend **tracked per project**, but the hard cap is the **requesting user's LiteLLM key budget** (chuck has none). No new cap mechanism — per-project accounting + visibility only |
| Q9 | **Yes** — evaluate TT_AutoManga / Krita AI Diffusion before building comic lettering/layout beyond the PIL core |

---

## 1. What the four insight docs ask for (one line each)

1. **story_narrative** — a Narrative Intelligence Engine: 8 specialist roles,
   6 MCP servers, 25–35 craft skills, a staged premise→manuscript pipeline
   with quality gates, and a narrative memory system (canon, character
   knowledge, timelines, unresolved threads).
2. **comicbook** — a Graphic Novel Studio: project-oriented production with a
   persistent project database, character asset system, locked art direction,
   page-at-a-time human approval gates, deterministic lettering, publishing
   pipeline (PDF/CBZ/print), and a page-level quality rubric.
3. **song** — an AI record label: LLM as songwriter/producer/PM, multiple
   generation engines, structured song briefs, measurable QC (not just LLM
   opinion), audio engineering (stems/mastering), and a traceable music
   library. Album production as the endgame.
4. **art** — a shared AI Art Department: an 8-stage Visual Development
   Pipeline (brief → references → art direction → composition → generation →
   refinement → finishing → QA/archive), purpose-tagged reference boards,
   named production workflows, a critique-and-revision loop, and a shared
   asset library with full provenance — used by film/music/comic studios.

## 2. Gap analysis — what we already have (verified 2026-11-29)

The "short process" that improved films — **durable project store + human
approval gates + crash-proofing + bounded QC + identity re-anchoring +
deterministic text** — is exactly the pattern all four docs independently
converge on. We have that pattern proven for film; the studio plan
generalizes it.

| Doc ask | Already covered | Actually missing |
|---|---|---|
| **Film** (reference) | `media-storyboard` (pre-prod, approve gate, project store), `media-film` (production, R1–R5 crash-proofing, F6 QC budgets, C3 identity, C8 no-baked-text) | Store is matrix-canonical today — Q2 flips it to NAS-canonical |
| **Comic** (~70%) | `comic-book` skill: character bible + vision-QC'd sheets, edit-not-generate with 9 refs, deterministic PIL lettering (never model text), print page composition, style post-passes (CMYK halftone/manga screentone/GN LUT), bounded QC, crash-proofing; pipeline T1 montage + T2 still upscaler landed | Studio layer: NAS-canonical project store + gates, locked visual bible, **storyboard/thumbnail gate before panel spend**, 90s-gritty style, publishing (CBZ/print package), asset registry with provenance, OSS evaluation |
| **Song** (~70%) | `song-create` skill: brief→lyrics→tags→takes→QC (transcribe round-trip)→loudnorm master→ID3/cover art; `media_generate_music` (ACE-Step, 240 s cap verified), `media_separate_stems`, `media_transcribe_song`; `song-transcribe` | Album production, genre knowledge base, music library on NAS with provenance, multi-engine comparison (deferred) |
| **Art** (~20%) | Raw tools: `media_generate_image`/`media_edit_image` (9 refs), `media_upscale_image`, vision QC via `media_pull` | The whole discipline: visual development pipeline, reference boards, art direction specs, named workflow library, critique-and-revision loop vs brief, shared asset library + provenance |
| **Narrative** (~10%) | `digest-book` (analyzes existing stories), `ttrpg` (characters from game digests), `content-writer` (topic→content, no story arc) | The whole creation engine: staged writing pipeline, story bible/canon store, scene specs, independent critique (different model), reader simulation, continuity tracking, cross-medium handoff (content → presentations → games) |

**Cross-cutting gaps (all four docs):** (a) no NAS-canonical creative project
store beyond film; (b) no asset provenance/approval anywhere; (c) no
critique-and-revision loop that compares *request vs spec vs actual output*;
(d) no cross-medium handoff (story → content + film + music + comic + deck);
(e) no creative regression testing; (f) no per-project spend tracking.

## 3. Architecture decisions

### 3.1 NAS-canonical project store (Q2)

**The store flips from matrix-canonical to NAS-canonical.**

- **NAS** = source of truth for every creative project: bibles, outlines,
  scene/panel/page plans, character registries, art direction specs,
  approved assets, exports, approval history.
- **Matrix** = working files only: `media_jobs/` (in-flight GPU job
  inputs/outputs, 14-day retention — status quo) + a **rebuildable working
  cache** of the active project (`/home/chuck/data/comfyui/run/media_projects`
  stays, but becomes a cache: hydrated from the NAS at project start/resume,
  pushed to the NAS after every mutation — the existing `nas_sync` mechanism,
  semantics flipped so the NAS copy is the one that must never be lost).
- A matrix disk wipe loses nothing: every project re-hydrates from the NAS.
- Large generated assets (panels, clips, masters) stay on matrix as working
  files while in production; **approved/final assets are promoted to the NAS**
  at each approval gate (the gates double as the promotion points).

### 3.2 Skills, not new agents (Q4)

The docs propose 6 new MCP servers per discipline. **We don't build those.**
The homelab's proven pattern: **skills (process + craft) + deterministic
scripts (machine-checkable state) + existing MCP tools (capability) +
project store (durable state + gates)**. The narrative "MCP servers" are
mostly CRUD over the story bible — that's project-store assets + validator
scripts, not six new services.

**Model routing (LiteLLM aliases, verified 2026-11-29):**

| Role | Model | Why |
|---|---|---|
| Narrative writer / copywriter | `matrix-copywriter` (gemma4:31b, matrix GPU 1) | chuck's choice — our copywriter |
| Critic / story doctor / reader simulation | `matrix-coder` (qwen3 27b, vLLM) | different family from the writer (the "never self-judge" rule); strong reasoning; always loaded |
| Continuity extraction, metadata, tagging | `matrix-coder-fast` (thinking off) | cheap path (spend-awareness pattern) |
| Visual QC (image critique) | pipeline VLLM vision (`media_qc_montage` path) | existing, free |

**Operational constraint (verified in the model registry):** `matrix-copywriter`
is **XOR-tenant with the media pipeline on GPU 1** — it cannot load while
ComfyUI is hot, is evicted when a media job starts, and serves CPU-offloaded
at ~2.5 tok/s while a render holds GPU 1 (10–46 s cold loads). The
phase-based workflow (write → approve → generate) means writing and GPU
renders rarely overlap; when they do, the plan is to **schedule heavy writing
when the queue is idle** and treat concurrent writing as degraded, not
broken. This is documented in the skills, not papered over.

### 3.3 Storyboard-style approval gates everywhere (Q7)

The film pattern (no I2V spend before the storyboard is approved — the
potato-wars incident gate) generalizes to every medium:

| Medium | Cheap pass (before the gate) | Expensive spend (after the gate) |
|---|---|---|
| Film | keyframes + storyboard pages (existing) | I2V clips, upscaling |
| Story | concept portfolio → blueprint → bibles → **outline + scene specs** | chapter drafting, revision passes |
| Comic | character sheets + **thumbnail/storyboard pages** (layout + panel boxes + captions, tiny or no art) | full panel art, page composition |
| Music (album) | album concept + tracklist + per-track briefs | song generation takes |
| Presentation | narrative outline + slide plan | deck generation |
| Art | reference board + art direction spec + composition thumbnails | final-res generation, upscaling |

Rule (all media): **the next unit of expensive spend does not start until the
previous unit's gate has passed** — errors don't multiply across a chapter.

## 4. Phased plan

### Phase 0 — NAS-canonical creative project store (foundation)

**Division of labor (2026-11-29):** thor-side work (create the NAS tree,
migrate the existing film mirror, write the matrix handoff) is done by pi
on thor — see `p0_creative_store_matrix_todo.md` (retired 2026-11-29). Matrix-side work (the
sudo mount + the pipeline code changes) needs a session on matrix (or
chuck at the machine) — Thor→Matrix SSH is denied.
**Status (2026-11-29): DONE** — matrix **M1 (CIFS mount) + M4 (reconcile)
+ M2 (flip) + M3 (schema) + M6 (retire old mirror) all complete** in the
matrix session; thor-side NAS tree + film mirror migration done. M2/M3/M6
acceptance verified from thor against the live pipeline + NAS mount
(evidence in `p0_creative_store_matrix_todo.md`, retired 2026-11-29): `nas_root` = the new
workspace-share root, all 8 projects in the new tree, `kind` + per-kind
gates live (story/outline, comic/thumbnails+page_N, album/concept,
art/spec, presentation/outline; film legacy unchanged), old
backup-share mirror untouched by new mutations. **Harness pass-through
(thor) DONE 2026-11-29** — `mcp_media` now passes through `kind`
(`media_project_create`) + the per-kind approve gates, with
NAS-canonical descriptions (container rebuilt + verified via live MCP
`tools/list`). Next: the P1–P4 milestone smoke runs (M1–M4 in §5).

- **Matrix CIFS mount for the workspace share** (one-time, sudo): mount
  `//lego.local/workspace` on matrix (pattern: the existing backup-share
  mount — `vers=2.1,soft,noauto` + per-host `~/.smbcredentials` + fstab;
  CIFS quirks per `docs/backup-audit-2026-09-26.md`: SMB 2.1 only, rsync
  `-rt`, no real Unix modes).
- Flip the film project store to NAS-canonical (§3.1): the workspace-share
  copy (`/creative-studio/projects/<slug>/` on the mount) is the source of
  truth; matrix working cache + hydrate-on-start + push-after-mutation
  (existing `nas_sync` semantics flipped). Pipeline-side change on matrix
  (tier-2 convention: keep the running image until verified).
- Migrate the existing film mirror (`//lego.local/backup/media_projects/`,
  6 projects, ~60 MB) into the new canonical tree (rsync `-rt`); the backup
  share keeps its role as the backup chain only.
- Extend the store schema: `kind` field (`film | comic | song | album | art |
  story | presentation`) + per-kind sections (story bible, character
  registry, art direction spec, panel/page plan, track list, reference
  board) as registered assets; per-kind approval gates (Q7 table).
- Promotion path: approved/final assets → NAS (working `media_jobs` files
  copied in at each gate; 14-day matrix retention unchanged).
- Deliverable: `media_project_list` shows a `story`, a `comic`, and a `film`
  project side by side on the workspace share; kill the matrix cache of a
  project → it re-hydrates from the NAS with no data loss.

### Phase 1 — Narrative engine (skills first, no new infra)

> **IMPLEMENTED 2026-11-29** (thor side; no matrix dependency):
> `agents-skills/story-studio/` — SKILL.md (11-stage pipeline + gates),
> `references/` (story-bible.md, scene-spec.md, model-routing.md,
> handoffs.md + 10 craft docs), `tools/llm_call.py` (LiteLLM client,
> `matrix-copywriter` writer / `matrix-coder` critic routing),
> `tools/validate_story.py` (deterministic validator: project/bible/
> scenes/continuity — referential integrity, the knowledge ledger
> (assumed_knowledge vs canon revealed_to), superseded-fact checks,
> thread payoff ordering, "every scene changes something"),
> `tests/test_validate_story.py` (13 tests, all passing). Registered on
> the skill hub. `agents-skills/story-doctor/` — SKILL.md (3 review
> types, never-self-critique rule) + `references/scorecard.md` (weighted
> rubric + per-stage application + 5 reader personas). Registered.
> Remaining: M2 smoke run (needs P0 store + a user-approved outline).

- **`story-studio` skill** — the staged pipeline (each stage = artifact +
  gate; gates per Q7: outline + scene specs approved before drafting):
  1. Concept portfolio (10–20 premises) → 2. Concept selection (scored) →
  3. Story blueprint (dramatic question, theme, stakes, audience experience)
  → 4. World + character bibles → 5. Master plot outline (reversals,
  subplots, foreshadowing/payoff map) → 6. Scene architecture (every scene a
  machine-checkable **scene spec**: purpose plot/character/theme,
  emotional start→end, objective, conflict, turning point, outcome,
  continuity) → **GATE: outline + scene specs approved** → 7. Draft
  (per-scene, canon-aware, writer = `matrix-copywriter`) → 8. **Independent
  critique** (`matrix-coder`, different prompt — never the writer) →
  9. Revision (prioritized, preserve strong material) → 10. Continuity QA
  (validator script: character states, event timeline, unresolved threads,
  promises/foreshadowing ledger) → 11. **Production handoff** (package per
  target medium).
- **Story bible format**: markdown + JSON in the project store
  (`story-bible/`): canon facts, character state (**knowledge tracked per
  character** — the "antagonist must not know the chapter-3 secret in
  chapter 5" rule), event timeline, relationship map, open threads.
  `validate.py` (deterministic) checks a draft against the bible before it
  advances.
- **`story-doctor` skill** — critique mode: editorial reports, pacing/
  tension analysis, plot-hole detection, alternative beats; the narrative
  quality scorecard (originality 15 / emotional impact 20 / character 15 /
  coherence 15 / pacing 10 / prose 10 / theme 10 / continuity 5) + **reader
  simulation** (3–5 reader personas, separate `matrix-coder` calls).
- **Craft library** (`story-studio/references/craft/`): process-oriented
  craft docs (scene construction, conflict design, plot-twist design,
  dialogue/subtext, foreshadowing/payoff, endings, structure
  (3-act/5-act/kishōtenketsu/episodic)). 10–15 docs, each with: principle,
  when to use, process, good/bad examples, failure modes, checklist.
- **Cross-medium handoff templates (Q5 order — content first, then
  presentations, then games):**
  1. **Blog/content** — story → long-form article / series arc via
     `content-writer` (narrative arc + hook structure fed in, not a bare
     topic); story → blog series (episodic storytelling for multi-post
     arcs).
  2. **Presentations** — story/outline → deck narrative via
     `presentation-build` (approved outline + slide plan = the gate; the
     narrative engine owns the message hierarchy and arc, Presenton owns
     the render).
  3. **Games** — story → `one-page-arcade` narrative hooks (premise,
     character, stakes as game design input) and `ttrpg` campaigns (story
     bible → campaign setting + NPCs + arcs).
  4. Film / comic / music — as before (→ `media-storyboard`, `comic-book`,
     `song-create`).
- Milestone **M2**: one-paragraph premise → short story through all 11
  stages with a real story bible, independent `matrix-coder` critique,
  clean continuity report, story bible on the NAS.

### Phase 2 — Art studio (shared visual service)

> **IMPLEMENTED 2026-11-29** (thor side; GPU calls at run time):
> `agents-skills/art-director/` — SKILL.md (8-stage Visual Development
> Pipeline, G1 spec gate before GPU spend, bounded revision ≤3 rounds,
> provenance + immutable versions), `references/` (art-direction-spec.md
> with 2 worked examples, reference-board.md, qc-checklist.md — the
> three-way QC + specific-feedback template), `references/workflows/`
> (10 named workflows with tested style blocks: photorealistic_portrait,
> cinematic_photography, concept_art, book_cover, character_sheet,
> environmental_plate, poster, product, editorial_illustration,
> landscape). Registered on the skill hub. Remaining: M3 smoke run
> (needs P0 store + a user-approved spec) and style-block calibration
> against real Qwen-Image-2.1 output (the M3/M1 runs are where untested
> blocks get tested — results recorded back into the workflow docs).

- **`art-director` skill** — the 8-stage Visual Development Pipeline:
  creative brief → reference board (purpose-tagged: composition / color /
  lighting / medium — every reference has a stated purpose) → **art
  direction spec** (structured JSON: medium, style, palette, lighting,
  composition, camera, output) → composition alternatives → **GATE: spec +
  composition approved** → first-pass generation (several candidates, low
  cost) → refinement (targeted `media_edit_image`, not regeneration) →
  finishing (upscale/grade/format) → QA + archival.
- **Named workflow library** (`art-studio/references/workflows/`): 10–15
  prompt templates + style blocks (photorealistic_portrait,
  cinematic_photography, landscape, product, editorial_illustration,
  concept_art, graphic_design, book_cover, poster, ...). A prompt is the
  final translation of the art direction spec, never a substitute.
- **Critique-and-revision loop**: vision QC compares **all three** — what
  the user asked, what the art direction spec says, what the image
  actually contains. Feedback must be specific ("subject too close to right
  edge, face lacks separation — preserve scene, fix those three"), never
  "make it better."
- **Asset library + provenance**: every approved image gets a provenance
  record (original + final prompt, model + version, seed, workflow,
  references, art direction, approval status, project) as a project-store
  asset; immutable versions (new version, never overwrite).
- Reuse wiring: `comic-book` (locked visual bible per project = an art
  direction spec), `media-storyboard` (env plates), `song-create` (cover
  art), `meme` (scene mode), presentation visuals.
- Milestone **M3**: one-sentence brief → cinematic image through all 8
  stages with reference board, art direction spec, critique loop, and
  archived provenance.

### Phase 3 — Music studio upgrade

> **TASK DOC: `p3_music_studio_todo.md` (DONE 2026-11-29 — task doc retired 2026-11-29)** — local work
> shipped: `album-production` skill (SKILL.md + 3 references +
> `validate_album.py`, 13/13 tests) registered on the skill hub; genre KB
> (12 docs in `song-create/references/genres/`, 5 convention sections each)
> + song-create P0/P2 pointer. M4 smoke run after P0. Orchestrator/engine
> split: `album-production` wraps `song-create` (the track engine,
> unchanged); album identity spec = the music analog of the art direction
> spec; gate before first generation.

- **`album-production` skill**: album concept → tracklist → consistent
  musical identity (recurring instrumentation, vocal character, production
  aesthetic) → **GATE: concept + tracklist + briefs approved** → per-track
  briefs (reusing `song-create` workflow) → track-to-track transitions →
  album artwork (art-director) → metadata + packaging.
- **Genre knowledge base** (`song-create/references/genres/`): per-genre
  conventions (instrumentation, rhythm, vocal characteristics, arrangement,
  production) for ~10–15 genres.
- **Music library on the NAS**: finished + cataloged (provenance: brief,
  takes, prompts, seeds, model versions, QC reports); every generation
  traceable to its brief. Location pending Q3.
- Deferred: second engine (HeartMuLa) for A/B comparison — only after
  ACE-Step is proven on real full-length songs.
- Milestone **M4**: 3-song mini-album, consistent identity, artwork,
  metadata, in the NAS library.

### Phase 4 — Comic studio upgrade

> **TASK DOC: `p4_comic_studio_todo.md` (DONE 2026-11-29 — task doc retired 2026-11-29)** — local work
> shipped: 2 new styles (4-color superhero, gritty-90s GN) + `gritty90s`
> post-pass + primaries palette preset, `comic_thumbnails.py` (deterministic
> thumbnail gate, PIL, no GPU), PDF/CBZ export, 15/15 tests, SKILL.md
> updated (5 styles, thumbnail gate, NAS store, publishing),
> `references/styles.md`. **OSS eval outcome (R15, 2026-11-29): keep PIL +
> borrow 4 ideas** — panel-card field vocabulary (scene/characters/dialogue
> (speaker-aware)/shot-type/location), speaker-aware bubbles (opposite
> tails, slim balloons on close-ups), lettering style budget (plain balloons
> default; shout/whisper/narration as deliberate accents), generation
> recipe embedded in panel PNG metadata. TT_AutoManga (MIT, agent-first,
> 28 MCP tools / 30 REST verified from source): not adopted — a separate
> FastAPI + SwarmUI service (the Q4 no-new-MCP-servers line), weaker
> consistency (prompt blocks vs our 9-ref conditioning), CJK-first
> lettering. Krita AI Diffusion (GPL-3.0, ~11k stars): artist-facing GUI,
> no agent surface — not applicable; its useful capabilities are ComfyUI
> nodes adoptable directly if needed. 4-page sample run not performed
> (needs a matrix/ComfyUI session + a GUI; declared in R15 §1) — the
> decision does not depend on it. M1 smoke run after P0.

- **Style additions (Q6):** (a) **4-color superhero** variant — tune the
  existing 4-color block toward 60s–70s superhero (bold primaries, heroic
  poses, halftone action shading); (b) **new gritty-90s GN style block** —
  "1990s Image Comics era, dark gritty noir, heavy black inks, desaturated
  muted palette, dramatic chiaroscuro lighting, realistic anatomy, high
  contrast" + matching local post-pass (desaturated LUT + contrast, no
  halftone). Manga: already built, **deferred** (lower priority per Q6).
- **Storyboard gate (Q7):** after character sheets, produce **thumbnail
  pages** (layout + panel boxes + captions, tiny/no art — cheap, local or
  minimal GPU) → **GATE: thumbnails approved** → no full panel art spend.
  Page-at-a-time thereafter: no page N+1 before page N approved.
- `comic-book` → full studio: NAS-canonical project store (P0), locked
  visual bible (P2 art direction spec), character asset registry with
  immutable versions, publishing pipeline (PDF ✓ exists; CBZ + print
  package added).
- **OSS evaluation (Q9, bounded):** evaluate TT_AutoManga and Krita AI
  Diffusion before building lettering/layout beyond the PIL core — run a
  4-page sample through each (install, license, security, output quality vs
  our PIL core), then decide: adopt / borrow ideas / keep PIL. Timeboxed to
  one evaluation pass; the PIL core is the fallback either way.
- Milestone **M1**: one-paragraph premise → 5-page comic (4-color superhero
  OR gritty-90s), consistent characters, **thumbnail gate exercised**,
  proper lettering, PDF.

### Phase 5 — Creative studio orchestration

- **`creative-studio` meta-skill**: intake (story, medium, audience,
  length), routing to the right studio skills, cross-medium adaptation
  (one story → content + film + soundtrack + poster + deck), project
  dashboard (`media_project_list` + status per kind + gate state).

  > **BUILT 2026-12-05 (thor): `agents-skills/creative-studio/SKILL.md`** —
  > the orchestration front door: intake questions, routing table (every
  > studio skill + the direct-to-tool cases), the cross-medium handoff
  > contract (delegates mechanics to `story-studio` `references/handoffs.md`;
  > `story_slug` links + versioned re-issue), the smoke-run quality gates
  > (spine/continuity/motion-source/variety/ending-QC/critic-XOR — enforced
  > at routing time), the dashboard (media_project_list + per-kind status
  > vocabulary + resume protocol), and the `creative-spend` wrap
  > (`scripts/creative_spend.py`). Register via
  > `scripts/skill-hub-register.sh` after merge.
- **Per-project spend tracking (Q8):** aggregate (a) GPU job ledger (jobs
  already carry `client=<project>/<unit>` tags) + (b) LLM spend
  (LiteLLM per-key totals, `spend-awareness` pattern) into a per-project
  spend report (jobs, tokens, cost, wall-time). **No new cap mechanism** —
  the requesting user's LiteLLM key budget is the hard cap (chuck's key has
  none; tracking is for visibility). Exposed in the project dashboard + a
  `creative-spend` report the meta-skill can run.

  > **BUILT 2026-11-29 (thor): `scripts/creative_spend.py`** — the
  > `creative-spend` report: (a) media pipeline job ledger (`GET /jobs`,
  > client-tag prefix on the project slug) + (b) kanban `usage` table
  > (per-task / per-project LLM attribution) + (c) LiteLLM /spend/keys
  > context (direct writer/critic calls from task containers ride the
  > calling key's totals — no per-project split; Q8 visibility, not a cap).
  > Usage: `python3 scripts/creative_spend.py --slug <slug> [--task N]
  > [--project N] [--since 2026-11-29] [--out report.md] [--json]`.
  > Verified 2026-11-29 against the live M2 smoke run (task 25: $2.63
  > matrix-coder, 3.29M tokens) + the thor-verify T1–T4 ledger (15 jobs,
  > by-status/wall-time/cost totals). The `creative-studio` meta-skill
  > (below) wraps it in the project dashboard.
- **Creative regression testing**: a fixed set of 20–50 challenges (writing
  + visual + music) run against model versions/skill revisions; results
  tracked so a model or skill change is measured, not vibes.
- Org alignment: creative-studio work tagged `org/homelab/O1-KR1`;
  published pieces feed the content inventory.

**Sequencing (Q1):** Phase 0 → (Phase 1 ∥ Phase 2) → Phase 3 ∥ Phase 4 →
Phase 5. Phases 1 and 2 are independent and run in parallel; both are
prerequisites for the cross-medium milestone.

## 5. Milestones (each is a real, verifiable production run)

| # | Milestone | Acceptance |
|---|---|---|
| M2 | Short story end-to-end (story-studio) | 11 stages, outline gate exercised, `matrix-coder` critique, clean continuity report, story bible on the NAS |
| M3 | Cinematic image end-to-end (art-director) | 8 stages, spec gate exercised, reference board + critique loop, provenance archived |
| M1 | 5-page comic (comic studio) | Consistent characters, **thumbnail gate exercised**, proper lettering, PDF |
| M4 | 3-song mini-album | Concept gate exercised, consistent identity, QC reports, NAS library entry |
| M5 | **Cross-medium project** | One story → blog article + film treatment + comic script + soundtrack brief + presentation deck, all from one story bible |

M5 is the "creative production company" moment the comicbook doc describes.

## 6. What we deliberately do NOT build (yet)

- New MCP servers (narrative/worldbuilding/character/critique/canon) —
  project store + skills + validator scripts cover the same surface.
- Vector DB / knowledge graph for narrative memory — structured JSON canon
  + the existing KB (`mcp_knowledge`) is enough until we have 3+ active
  long-form stories.
- ComfyUI as a separate engine — the pipeline's Qwen-Image-2.1 + 9-ref
  editing is the workhorse; ComfyUI/LoRA fine-tunes only if 50+ panel works
  prove reference conditioning insufficient.
- HeartMuLa, cloud premium renderers — deferred; ACE-Step + local first.
- A separate web UI for creative review — the existing review loop is
  `media_fetch`/`media_pull` + user review in-session; revisit if it hurts.
- A new spend-cap mechanism — LiteLLM key budgets are the cap (Q8).

## 7. NAS layout (Q3 — ANSWERED: workspace share, 2026-11-29)

**Decision:** the canonical creative project store lives on the **workspace
share** — chuck's read/write share. Final layout:

```
//lego.local/workspace/                      (= /mnt/lego-media-store on thor;
│                                             matrix gets a CIFS mount in P0)
├── creative-studio/
│   ├── projects/<slug>/          # CANONICAL project store (all kinds)
│   │   └── {project.json, story-bible, characters, art-direction,
│   │        reference-boards, plans, approved-assets, exports}
│   └── library/                  # finished + cataloged works
│       └── {music, comics, films, images}
├── published/                      # (existing) publish root — unchanged
└── potato-wars-v2/                 # (existing, board-tracked) — stays in place
```

Notes on the decision:

- **Matrix mount (P0 task):** matrix currently mounts only the backup
  share; the workspace-share mount is a one-time sudo setup (fstab +
  credentials, same pattern as the backup mount).
- **Inter-machine file sharing (chuck, 2026-11-29):** thor ALREADY mounts
  the workspace share (`/mnt/lego-media-store`). Once matrix mounts it in
  P0, the share is the **file-exchange channel between thor and matrix**
  (the two have no direct shared filesystem) — easy to move files between
  the machines, and it doubles as the store transport.
- **Offsite durability:** the workspace share is NOT in the athena/USB
  backup chain (only the backup share is). Creative projects are durable on
  lego (RAID NAS, 21T free) but not offsite-replicated. Optional later
  enhancement (not in scope now): periodic sync of `creative-studio/library/`
  (finished works only) to the backup share so they ride the athena chain.
  **chuck follow-up (2026-11-29): the backup LAN needs work — chuck's
  separate work item; the library sync becomes meaningful once it's done.**
- **Existing content:** `media_projects/` (film mirror, ~60 MB) migrates
  into `creative-studio/projects/` in P0; `potato-wars-v2/` and
  `published/` stay where they are.

### The storage picture (verified 2026-11-29 — reference)

### The machines

| Machine | Role | NAS mounts (verified) |
|---|---|---|
| **thor** (this host) | agent host — pi, MCP servers, skills | `//lego.local/workspace` → `/mnt/lego-media-store`; `//lego.local/backup` → `/mnt/lego` |
| **matrix** (192.168.4.55) | GPU pipeline host (ComfyUI, VLLM, TTS/music/SFX workers) | `//lego.local/backup` → `/mnt/lego` (verified — the film store mirror writes there). **Workspace share: not mounted (unverified/absent)** |
| **lego** (192.168.5.100) | QNAP NAS — one 39T volume (19T used, **21T free**), two shares on it: `workspace` + `backup` | — |
| **athena** (192.168.5.110) | second NAS — **offsite chain target**: backup share → athena → USB drives + fire-safe | — |

### Where things live today

| Path | What | Size |
|---|---|---|
| matrix: `/home/chuck/data/comfyui/run/media_projects/<slug>/` | **operational** film project store (source of truth today) | small (KB–MB per project) |
| matrix: `media_jobs/` | GPU working files (job inputs/outputs), **14-day retention** | the thing that fills disk |
| `//lego.local/backup/media_projects/` | NAS mirror of the film store (6 projects: `rooftop_run`, `todo5_story_030623`, qa_* …) | ~60 MB total |
| `//lego.local/workspace/potato-wars-v2/` | chuck's manually organized potato-wars film (b1–b3 + drafts, comparison) | 100 MB |
| `//lego.local/workspace/published/` | publish root (created 2026-11-26, currently empty) | 0 |
| `//lego.local/backup/{thor,matrix,models,routine}/` | per-host backup subdirs (2-week retention backup chain) | ~4.6 GB |

### Why the workspace share (context for the decision)

Both shares are on the same 39T volume (21T free), so capacity was never
the differentiator — the workspace share is chuck's read/write working
share (existing creative files: `potato-wars-v2/`, `published/`), and it
keeps the backup share's semantics clean (backup chain only). The two
accepted trade-offs: (a) matrix needs a one-time CIFS mount (P0 task);
(b) creative content is not offsite-replicated unless the optional
library sync is added later.

## 8. Cost / risk notes

- **GPU queue is shared** (1 running + 5 queued): a full comic = dozens of
  jobs; a film = hours. Per-project spend tracking (P5) + `spend-awareness`
  check before any long run; the hard cap is the user's key budget (Q8).
- **LLM spend**: writer-vs-critic on different models = 2× calls at
  critique stages. `matrix-coder-fast` for extraction/continuity;
  `matrix-copywriter` for writing; `matrix-coder` only at critique gates.
- **Writer XOR constraint** (§3.2): heavy writing scheduled when the GPU
  queue is idle; concurrent writing degrades to ~2.5 tok/s CPU-offload.
- **Risk**: scope — four docs, ~100 proposed tools and 40+ skills. The plan
  above is deliberately ~10 skills + 1 store extension + validator scripts.
  Each phase ships a milestone before the next starts.
- **Docs housekeeping**: DONE 2026-11-29 — the four `chatgpt_insights_*.md`
  files moved into `docs/research/` as R11–R14 (with the R10 gap analysis
  attached); mark this todo applied per phase as the milestones land.

## 9. Open questions

1. ~~Sequencing~~ — answered: as recommended (Q1).
2. ~~Project store~~ — answered: NAS-canonical, working files on matrix (Q2).
3. ~~NAS layout~~ — answered: **workspace share** (`//lego.local/workspace/creative-studio/`);
   existing `media_projects/` migrates in (P0); `potato-wars-v2/` stays in
   place; matrix gets a one-time CIFS mount (see §7).
4. ~~Narrative depth + models~~ — answered: skills + store + scripts;
   writer = `matrix-copywriter` (gemma4:31b), critic = `matrix-coder` (Q4).
   **Critic confirmed 2026-11-29 (chuck): `matrix-coder` (qwen3 27b) is the
   critic for the big critique passes — run each as a new turn/session
   (fresh context; the writer never judges its own work).**
5. ~~Storytelling beyond media~~ — answered: content → presentations → games
   (Q5).
6. ~~Comic style~~ — answered: 4-color superhero + gritty 90s now, manga
   later (Q6).
7. ~~Approval gates~~ — answered: storyboard-style gates everywhere (Q7).
8. ~~Budget~~ — answered: per-project tracking, key budget is the cap (Q8).
9. ~~OSS evaluation~~ — answered: yes, evaluate before building (Q9).

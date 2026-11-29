# Todo — P3 music studio upgrade: album-production skill + genre KB (thor)

- date: 2026-11-29
- status: **DONE — local work (2026-11-29)** — skill built + registered
  (SKILL.md + 3 references + `validate_album.py`, 13/13 tests passing);
  genre KB shipped (12 docs in `song-create/references/genres/`, 5 convention
  sections each) + song-create P0/P2 pointer; remaining: M4 smoke run
  (3-song mini-album) — tracked as milestone M4 in the plan, needs P0 + GPU
  session
- work host: **THOR** — skill in `agents-skills/`, no new infra, no new MCP
  servers; GPU work goes through the existing `mcp_media` pipeline (matrix)
- source: `todo_creative_studio_plan.md` Phase 3 (Creative Studio plan,
  2026-11-29 — all 9 questions answered)
- runs parallel to: P4 (`p4_comic_studio_todo.md`) per Q1 sequencing

## Scope

Turn the single-song capability (`song-create`, DONE) into an **album
capability**: a new `album-production` skill that orchestrates multiple
tracks under one consistent musical identity, plus a genre knowledge base
in `song-create`. The plan's Q4 decision holds — skills + store +
validator scripts, not the insight docs' "AI record label with multiple
engines" vision.

1. **`album-production` skill** — the album-level orchestrator, wrapping
   `song-create` as the per-track engine (the same pattern as
   `media-storyboard` wraps `media-film`). Pipeline: album concept →
   **album identity spec** (recurring instrumentation, vocal character,
   production aesthetic, key/tempo relationships, energy curve) →
   tracklist → per-track briefs → **GATE: concept + tracklist + briefs
   approved** → per-track production (reuses `song-create` P0–P5
   unchanged) → track-to-track transitions/sequencing → album artwork
   (`art-director`, P2) → metadata + packaging + NAS library catalog.
2. **Genre knowledge base** (`song-create/references/genres/`) — per-genre
   convention docs (instrumentation, rhythm, vocal characteristics,
   arrangement, production) for a starter set of ~12 genres. The KB is
   the prompt's backbone: song-create's P2 already says "genre tags
   first" — the KB makes those tags specific and consistent.
3. **Music library on the NAS** — Q3 answered:
   `//lego.local/workspace/creative-studio/library/music/<album-slug>/`.
   Finished + cataloged with provenance (brief, takes, prompts, seeds,
   model versions, QC reports); every generation traceable to its brief.

`song-create` itself is **not forked** — it stays the single-track engine
(one-off songs keep their current local-state flow); `album-production`
is the layer that adds the album identity, the gate, sequencing, and the
NAS project store.

## Locked design decisions (from the plan)

- **Orchestrator/engine split.** `album-production` owns the album
  project; each track runs the `song-create` workflow (same QC
  round-trip via `media_transcribe_song`, same bounded fix-forward —
  3 generations per take family). Per-track state lives in the album
  project, not `~/Code/song-create/`.
- **Album identity spec = the music analog of the art direction spec.**
  One structured JSON contract (format: `references/album-identity.md`)
  that every track brief inherits: recurring instrumentation, vocal
  character (the single biggest cross-track consistency risk with
  ACE-Step), production aesthetic, key/tempo relationships between
  tracks, the energy curve across the tracklist. The spec is
  **user-approved at the gate before any generation spend** (Q7).
- **The gate (Q7):** album concept + tracklist + per-track briefs
  approved by the user before the first `media_generate_music` call —
  the storyboard-gate pattern. Cheap text, expensive GPU.
- **Transitions/sequencing.** Track order, energy curve (the arc across
  the album), key/BPM relationships (adjacent tracks share key or a
  related key; tempo arc), sequencing notes (gaps, fades, the
  closer). Deterministic check in the validator: every track brief
  carries its position + the transition-in note.
- **Album artwork via `art-director` (P2).** The album cover is a
  book-cover-class job (title zone, thumbnail test) — the spec lives in
  the album project's `art-direction/`, G1 applies, provenance archived.
- **Packaging.** Per-track `ffmpeg` metadata (title/artist/album/track
  number), `loudnorm` masters, cover art, `tracklist.txt` + production
  notes (prompt/seed/take per track — reproducibility), cataloged in the
  NAS library with the provenance record.
- **Project store.** Album projects on the NAS
  (`/mnt/lego-media-store/creative-studio/projects/<slug>/`,
  `kind: "album"`), managed by thor; GPU artifacts on matrix (14-day
  retention) are fetched into the project at each gate (the P0
  promotion path).
- **Deferred (plan §6):** second engine (HeartMuLa) for A/B comparison —
  only after ACE-Step is proven on real full-length songs. Not in scope.

## Deliverables

| Path | What |
|---|---|
| `agents-skills/album-production/SKILL.md` | the album pipeline (concept → identity spec → tracklist → track briefs → **GATE** → track production via song-create → transitions → artwork via art-director → packaging + NAS library), crash-proofing, gotchas |
| `agents-skills/album-production/references/album-identity.md` | album identity spec format (JSON) + 2 worked examples (a vocal album, an instrumental EP) |
| `agents-skills/album-production/references/track-brief.md` | per-track brief format — extends song-create's P0 concept, inherits the identity spec, carries position + transition-in |
| `agents-skills/album-production/references/packaging.md` | metadata/loudness/packaging + NAS library catalog layout + provenance format |
| `agents-skills/album-production/tools/validate_album.py` | deterministic validator: project structure, identity spec fields, tracklist (order, energy curve, key/BPM relationships), per-track brief completeness, provenance completeness |
| `agents-skills/album-production/tests/test_validate_album.py` | standalone tests (repo pattern: plain python3, no pytest) |
| `agents-skills/song-create/references/genres/<genre>.md` | ~12 genre docs, each with the 5 convention sections: instrumentation, rhythm, vocal characteristics, arrangement, production. Starter set: rock, alternative/indie rock, metal, punk, hip-hop/rap, R&B/soul, electronic (house/techno), ambient, jazz, blues, country/folk, cinematic/film-score |
| `agents-skills/song-create/SKILL.md` (minor edit) | one pointer in P0/P2: "genre conventions: `references/genres/<genre>.md`" — the KB feeds the existing workflow, nothing else changes |

## Acceptance criteria

- **Unit (now):** `tests/test_validate_album.py` passes — validator
  catches a missing identity field, a track brief without a position,
  a key/BPM relationship that contradicts the identity spec, missing
  provenance.
- **Genre KB (now):** ~12 docs, each with all 5 sections; 3 spot-checked
  against known reference tracks (the conventions should match what an
  expert would say about the genre — no invented "conventions").
- **Registration (now):** `album-production` registered + enabled in the
  Skill Hub (`scripts/skill-hub-register.sh`); `tests/test_skills_yaml.py`
  clean.
- **Smoke (M4, after P0 lands):** 3-song mini-album end-to-end — concept
  gate exercised (approved before the first generation), consistent
  identity across tracks (transcribe QC: same vocal character, consistent
  instrumentation), QC reports per track, NAS library entry with complete
  provenance. This is the definition-of-done smoke test — tracked as
  milestone M4 in the plan, not done here.

## Risk

- **Cross-track vocal drift.** ACE-Step's vocal character can wander
  between tracks even with an identical brief — the identity spec +
  per-track vocal brief + the transcribe round-trip are the mitigation,
  and the bounded re-roll budget applies per track. M4 is where this gets
  measured; if drift is systemic, the note goes in the plan (a second
  engine is the deferred escalation, not a silent fix).
- **Queue time.** 3 tracks × (generate 1–3 min + transcribe QC + stems on
  the chosen take) — budget the session; stems only on chosen takes
  (existing song-create rule).
- **Genre KB accuracy.** Conventions must be real, not vibes — grounded
  in model knowledge + `mcp_search` spot-checks, and the KB is a
  prompt-feeding starting point, not gospel. A wrong "convention" is
  cheaper to fix in a reference doc than in a shipped prompt.

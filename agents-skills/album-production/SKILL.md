---
name: album-production
description: "Produce a full album through the mcp_media GPU pipeline — album concept, a consistent musical identity spec (recurring instrumentation, vocal character, production aesthetic, key/tempo relationships, energy curve), tracklist, per-track briefs, the concept gate (approved before any generation spend), per-track production reusing the song-create workflow (ACE-Step, transcribe QC, bounded fix-forward), track-to-track transitions, album artwork via art-director, and metadata + packaging into the NAS music library with full provenance. Use when asked to make an album, EP, or multi-track project with a consistent sound, or to plan a tracklist. Single tracks go to song-create; the album layer adds identity, the gate, sequencing, and the NAS catalog."
---

# album-production — multi-track production with one identity

A single song is a take; an album is a **statement** — the same musical
identity carried across multiple tracks, with an arc. This skill is the
album layer: it owns the identity, the tracklist, the gate, the
sequencing, and the catalog. The per-track engine is `song-create`
(ACE-Step via `mcp_media`, transcribe QC round-trip, bounded
fix-forward) — reused unchanged, the same way `media-storyboard` wraps
`media-film`.

**The rules that make or break it:**

1. **The identity spec is the contract.** One structured JSON
   (`references/album-identity.md`) — recurring instrumentation, vocal
   character, production aesthetic, key/tempo relationships, the energy
   curve. Every track brief inherits it. The spec is
   **user-approved at the gate before any generation spend** (the Q7
   storyboard-gate pattern).
2. **Vocal character is the #1 cross-track risk.** ACE-Step's voice can
   wander between tracks even with an identical brief. The identity's
   `vocal_character` line is re-stated in every track prompt (the
   media-film C3 identity re-anchoring pattern), and the transcribe
   round-trip checks it per track.
3. **The 240 s cap is per generation, not per song.** A 4-minute track
   is generated in sections and stitched (the song-create P2 rule) —
   the brief's `duration_s` is the song's real length; the validator
   only enforces the cap on single-generation briefs.
4. **Provenance on everything.** Every cataloged track carries take,
   seed, prompt, QC verdict, file — the album is reproducible.

## When to use

- "Make me an album / EP / 3-track project about X."
- A multi-track project that must sound like one artist at one time.
- Planning a tracklist (concept + identity + briefs, before any spend).

Not for: a single song (`song-create`), transcribing existing music
(`song-transcribe`), film score with picture lock (`media-film`), or
album artwork alone (`art-director`).

## Pipeline (8 stages)

| # | Stage | Artifact | Gate |
|---|---|---|---|
| A1 | Concept | `concept.md` — the album's thesis (what it's about, why it's an album and not 3 songs), audience, length target | — |
| A2 | Identity spec | `album-identity.json` (format: `references/album-identity.md`) | — |
| A3 | Tracklist | `tracklist.json` — order, per-track key/BPM/energy, transitions in/out, the energy curve | — |
| A4 | Track briefs | `tracks/NN-<slug>.json` per track (format: `references/track-brief.md`) + lyrics (original, always) | **G1** user approves concept + identity + tracklist + briefs |
| A5 | Track production | per track: the `song-create` P2–P4 workflow (ACE-Step prompt, generate, transcribe QC, bounded fix-forward, post-production on the chosen take) | — |
| A6 | Transitions/sequencing | the tracklist's transition notes realized: order, gaps, fades, key/BPM relationships checked against the identity | — |
| A7 | Artwork | `artwork/` — the album cover via `art-director` (book-cover-class job: title zone, thumbnail test; spec in `artwork/cover-spec.json`, G1 applies there too) | — |
| A8 | Packaging + catalog | `provenance.json`, metadata + loudness masters, `final/` wavs, cataloged to the NAS library (`references/packaging.md`) | **G2** user approves the final album |

**G1 is the cheap gate:** concept + identity + tracklist + briefs cost
text; the tracks cost GPU time (each: 1–3 min generation + transcribe
QC + re-rolls). A wrong identity caught at A4 saves a whole album of
re-rolls.

## Project store (NAS)

Album projects on the NAS, managed directly by thor (GPU artifacts live
on matrix `media_jobs`, 14-day retention, fetched into the project at
each gate — the P0 promotion path):

```
/mnt/lego-media-store/creative-studio/projects/<slug>/
├── project.json          # {slug, title, kind: "album", status, gates: {}}
├── concept.md
├── album-identity.json
├── tracklist.json
├── tracks/NN-<slug>.json # per-track briefs
├── lyrics/NN-<slug>.txt  # original lyrics (structure markers)
├── takes/                # per-track production state (the song-create
│   └── NN-<slug>.json    # state file: takes, seeds, QC verdicts)
├── final/                # chosen-take masters (metadata applied)
├── artwork/              # cover spec + approved cover + provenance
└── provenance.json       # the catalog record (A8)
```

One-off songs keep the `song-create` flow (local state, no project
store) — the album store is for multi-track work.

## Tools

- **GPU (mcp_media):** `media_generate_music` (ACE-Step, ≤240 s —
  `music_max_duration_s` in `/health`), `media_transcribe_song` (the QC
  round-trip), `media_separate_stems` (chosen takes only),
  `media_generate_image` (cover, via `art-director`). Contract:
  `agents-skills/media-film/references/pipeline-contract.md`.
  Conventions: `non_blocking` + `media_job_result` polling, `client`
  tag `<album>/NN-<slug>/take<N>`, 503 → stop submitting + honor
  `retry_after_seconds`.
- **LLM:** lyrics + briefs via `agents-skills/story-studio/tools/llm_call.py`
  (`--model matrix-copywriter` for lyrics — the writer model; schedule
  around the GPU queue, the XOR constraint) or the session model for
  short briefs.
- **Local:** `ffmpeg`/`ffprobe` (loudness, metadata, section stitching,
  waveform sanity), PIL (artwork compositing if needed).
- **Validator (deterministic core):**
  ```bash
  python3 agents-skills/album-production/tools/validate_album.py all <project>
  ```
  Run it at A4 (before G1 — the gate shows the validator's report),
  after A5 (per track), and at A8 (provenance completeness). Its errors
  are blockers: a brief outside the identity's BPM range, a duration
  over the cap, a genre drift, missing provenance.

## The per-track loop (A5, condensed from song-create)

Per track, in tracklist order:

1. Build the ACE-Step prompt: **identity line first** (genre +
   instrumentation + vocal character + production, verbatim from the
   identity spec), then the track's specifics (mood, BPM, key,
   structure, duration). The identity line is never paraphrased —
   paraphrase is how drift starts.
2. `media_generate_music` (non-blocking, poll). Lyrics in the `lyrics/`
   file with structure markers (original — never lifted).
3. **QC round-trip** (`media_transcribe_song`): sung lyrics match the
   written ones (structure + key phrases, not every syllable), sections
   present, key/BPM sane, `ffprobe` duration ≈ spec, `volumedetect` in
   −20…−10 dB. **Plus the identity check:** does the take's vocal
   character / instrumentation match the identity spec? (The transcribe
   report's instrumentation + the sung-lyric delivery are the evidence.)
4. **Bounded fix-forward:** 3 generations per take family; re-roll (new
   seed) for "close but not right", re-prompt (new family) for
   structural failures. A fourth attempt is a scope decision for the
   owner. Identity drift that survives 3 takes → flag to the user with
   the QC evidence (don't silently accept a different-sounding track).
5. Chosen take → post-production (stems if wanted, `loudnorm`,
   metadata: title/artist/album/**track number**) → `final/`.
6. Update `takes/NN-<slug>.json` + the state after every submit
   (crash-proofing: the song-create rules, client tags
   `<album>/NN-<slug>/take<N>`).

## Sequencing (A6)

The tracklist is the album's arc, not a playlist:

- **Energy curve:** the identity's `energy_curve` (1–10 per track) must
  tell a story — open with intent (not always the quietest track), peak
  before the closer, resolve. The validator checks the curve exists and
  matches the track count; the *shape* is the creative decision (G1).
- **Key/BPM relationships:** adjacent tracks share a key or a related
  key (relative major/minor, dominant); BPM moves within the identity's
  `bpm_range` with a deliberate arc. The validator enforces the range;
  the relationships are stated in the tracklist and checked at A6.
- **Transitions:** every track carries `transition_in`/`transition_out`
  (cold start, fade, hard stop, out to silence) — realized at A6 (gaps
  and fades are metadata/ffmpeg decisions, documented in
  `references/packaging.md`).

## Crash-proofing

Long jobs, multi-session: after every stage the artifacts are on the
NAS and `project.json` is updated. On resume: read `project.json` +
`takes/` + the ledger (`media_list_jobs(client=<album>/...)`), re-poll
known job IDs, adopt don't resubmit (media-film R4). Chosen takes in
`final/` are immutable — a re-take is a new take number, and the
provenance records which take shipped.

## References (read when)

- `references/album-identity.md` — the identity spec format + 2 worked
  examples. Read at A2; the spec is the contract every later stage
  checks against.
- `references/track-brief.md` — the per-track brief format (extends the
  song-create P0 concept, inherits the identity). Read at A4.
- `references/packaging.md` — metadata/loudness/packaging, the NAS
  library catalog layout, the provenance format. Read at A8.
- `agents-skills/song-create/SKILL.md` — the per-track engine (P2 prompt
  format, P3 QC loop, P4 post-production, gotchas). Read before A5.
- `agents-skills/song-create/references/genres/<genre>.md` — genre
  conventions (instrumentation, rhythm, vocals, arrangement,
  production) — the identity spec's backbone. Read at A2.

# Per-track brief format

A track brief is the song-create P0 concept **extended with the album
context**: it inherits the identity (never re-decides it) and carries
its position in the arc. One file per track at `<project>/
tracks/NN-<slug>.json`, referenced by the tracklist.

## Format

```json
{
  "id": "01-signal",
  "title": "The Signal",
  "position": 1,
  "genre": "dark cinematic alternative rock",
  "mood": "restless",
  "bpm": 78,
  "key": "Am",
  "instrumentation": ["clean electric guitar", "sub-bass", "gated drums"],
  "vocal": "female alto, restrained",
  "structure": "intro, verse, chorus, verse, chorus, outro",
  "duration_s": 165,
  "lyrics_ref": "lyrics/01-signal.txt",
  "transition_in": "album opener — cold start",
  "transition_out": "fade into 02"
}
```

## Field rules

- **`id`**: `NN-<slug>` — zero-padded position + slug
  (`^[0-9]{2}-[a-z0-9_]+$`). The id IS the position (the tracklist's
  `position` must match).
- **`genre`**: must equal the identity's genre exactly (validator).
  Subgenre variation lives in `mood`/`notes`, not in the genre field.
- **`mood`**: the track's emotional target, 1–3 words. The
  track-within-the-album decision (the identity is the record's sound;
  the mood is this track's feeling).
- **`bpm` / `key`**: the track's exact values — inside the identity's
  `bpm_range` and `key_scheme` (validator enforces the range; the
  scheme fit is the A6 check).
- **`instrumentation`**: a subset of the identity's set (sparse tracks
  are fine). Extras are a deliberate choice — the validator warns; if
  a track needs a new instrument, that's usually an identity change
  (A2, re-G1), not a brief field.
- **`vocal`**: the identity's `vocal_character` (or its track-specific
  delivery nuance: "female alto, restrained — half-whispered verses").
  Must be present when the identity has vocals (validator).
- **`structure`**: sections in order ("intro, verse, chorus, verse,
  chorus, bridge, final chorus") — the QC round-trip checks the
  transcribed timestamps against it.
- **`duration_s`**: the song's real length (intro→outro). Two cases:
  - **≤ 240 s** (the ACE-Step cap): one generation.
  - **> 240 s**: the brief must note the section plan (e.g.
    `"sections": "generate verse+chorus blocks ≤240 s, stitch at the
    chorus boundary"` — the song-create P2 rule). The validator errors
    on `duration_s > 240` for single-generation briefs; a sectioned
    brief sets `duration_s` to the total and carries the `sections`
    note (the validator's cap check applies to the per-generation
    blocks — state them explicitly).
- **`lyrics_ref`**: the original lyrics file (structure markers
  `[verse]` `[chorus]`...; singable lines — the song-create P1 rules).
  Instrumental: omit.
- **`transition_in` / `transition_out`**: how this track meets its
  neighbors (cold start, fade, hard stop, out to silence). Every track
  carries both (the validator enforces `transition_in`; the first
  track's `transition_in` is the album's opening, the last track's
  `transition_out` is the album's ending).

## What the brief does NOT carry

- **Identity fields** (genre, instrumentation set, vocal character,
  production, bpm range) — those live in the identity spec; the brief
  inherits them. Re-declaring them in the brief is how drift starts
  (two sources of truth).
- **Takes/seeds/QC** — production state, in `takes/NN-<slug>.json`
  (the song-create state file, per track).
- **The prompt** — the prompt is built at A5 from the identity line +
  the brief's specifics; it's recorded in the provenance after the
  chosen take.

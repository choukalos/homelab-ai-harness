# Album identity spec format

The identity spec is the **contract** every track prompt, QC check, and
sequencing decision runs against. It lives at `<project>/
album-identity.json`. The LLM writes it at A2; the user approves it at
G1; the per-track prompts re-state it verbatim (never paraphrased —
paraphrase is how drift starts).

## Format

```json
{
  "id": "ai-001",
  "version": 1,
  "title": "Midnight Drive",
  "artist": "The Kessler Station",
  "genre": "dark cinematic alternative rock",
  "instrumentation": ["clean electric guitar", "sub-bass", "gated drums", "ambient pads"],
  "vocal_character": "female alto, restrained verses, open choruses",
  "production": "wide stereo, punchy mix, analog warmth",
  "key_scheme": "relative minor family",
  "bpm_range": [72, 96],
  "energy_curve": [3, 5, 7],
  "notes": "opens quiet, peaks on 3, resolves"
}
```

## Field rules

- **`genre`**: the prompt's backbone — specific subgenre, not a family
  ("dark cinematic alternative rock", not "rock"). Every track brief's
  `genre` must match this exactly (the validator enforces it). For
  conventions, see `song-create/references/genres/<genre>.md`.
- **`instrumentation`**: the recurring set — what's in the mix across
  the album. Track briefs may use a subset (a sparse track) but extras
  are a deliberate choice (the validator warns — note them in `notes`).
- **`vocal_character`**: the single most load-bearing field. Gender,
  range, tone, delivery — specific enough to re-state in every prompt
  ("female alto, restrained verses, open choruses", not "female
  vocals"). Instrumental album: `""` (explicitly empty — the validator
  then errors on any vocal brief).
- **`production`**: the aesthetic — stereo width, mix character,
  warmth/edge. This is what makes track 3 sound like the same *record*
  as track 1.
- **`key_scheme`**: the family the tracklist's keys live in ("relative
  minor family", "modal, Dorian/Aeolian"). The tracklist's per-track
  keys must fit it.
- **`bpm_range`**: `[low, high]` — every track's BPM lives inside it
  (the validator enforces). The range is the album's tempo identity; a
  track outside it is a different album.
- **`energy_curve`**: one 1–10 value per track, in tracklist order —
  the album's arc. The validator checks values + length; the *shape*
  (open with intent, peak before the closer, resolve) is the creative
  decision approved at G1.
- **`version`**: bumped on every change after G1 (a v2 identity
  re-runs G1, and every already-produced track is re-checked against
  the new identity — that's the cost of late identity changes; the gate
  exists so it doesn't happen).

## The identity line (prompt translation)

Every track prompt starts with the identity line, built from the spec —
**verbatim across tracks**:

```
<genre>, <production>, <instrumentation list>, <vocal character + delivery>,
<key_scheme note if relevant>
```

Example from the spec above:

```
dark cinematic alternative rock, wide stereo, punchy mix, analog warmth,
clean electric guitar, sub-bass, gated drums, ambient pads,
female alto, restrained verses, open choruses
```

Track 1 and track 7 carry the identical line. The track-specific part
(mood, BPM, key, structure, duration) follows it.

## Worked example 2 — instrumental EP

```json
{
  "id": "ai-002",
  "version": 1,
  "title": "Kessler Station (instrumentals)",
  "artist": "The Kessler Station",
  "genre": "ambient space rock",
  "instrumentation": ["clean electric guitar with delay", "analog synth pads", "sub-bass", "brushed drums"],
  "vocal_character": "",
  "production": "wide stereo, spacious, tape saturation, slow build",
  "key_scheme": "Aeolian, one key per track",
  "bpm_range": [60, 80],
  "energy_curve": [2, 4, 6, 3],
  "notes": "instrumental — vocal_character is explicitly empty; the guitar delay is the recurring motif"
}
```

The empty `vocal_character` is deliberate: the validator then errors on
any track brief that carries vocals (an instrumental album with a
vocal track is a different album).

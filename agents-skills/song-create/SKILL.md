---
name: song-create
description: "Create original songs through the mcp_media GPU pipeline — the LLM acts as songwriter/producer (concept, original lyrics, genre-tagged ACE-Step prompts), media_generate_music (ACE-Step, ≤240s cap) is the recording studio, and QC round-trips through media_transcribe_song plus bounded regenerate loops. Use when asked to write/compose/generate a song, original music, a track with lyrics, a jingle, or an instrumental in a specific genre. Post-production: media_separate_stems for vocal/instrumental splits, ffmpeg for loudness/metadata, media_generate_image for cover art. Distinct from song-transcribe (which transcribes EXISTING songs into tabs)."
---

# song-create — original song production

A small autonomous record label: the LLM is the songwriter, creative
director, and producer; ACE-Step (via `mcp_media`) is the musician and
recording studio. Grounded in the R10 gap analysis
(`docs/research/R10-media-skills-gap-comics-memes-songs.md`) and the
`media-film` orchestration rules (state file, non-blocking submits, bounded
fix-forward).

**Distinct from `song-transcribe`:** that skill takes an *existing* song and
produces guitar tab + timestamped lyrics. This skill creates *original*
songs from a brief.

## When to use

- "Write me a song about X" / "compose a <genre> track" / "make a jingle".
- A track with original lyrics (vocal or instrumental).
- A vocal/instrumental split of a generated or provided song
  (`media_separate_stems` — can also be the whole job).

Not for: transcribing an existing song into tab (`song-transcribe`),
film-score orchestration with picture lock (`media-film`), TTS voice work
(`media_text_to_speech`).

## Tools (mcp_media — contract in `agents-skills/media-film/references/pipeline-contract.md`)

- `media_generate_music(prompt, lyrics="", duration=30, seed=42)` — ACE-Step.
  **Hard cap: `music_max_duration_s` (currently 240 s)** — advertised in
  `/health`; over-cap `duration` is rejected with a clean error (never
  silent truncation). `lyrics` optional (omit for instrumentals). Returns
  `{path, location="gpu_host"}` (48000 Hz stereo wav).
- `media_transcribe_song(source, ...)` — the QC round-trip: DSP + ASR + LLM
  polish → timestamped lyrics + chords/key/BPM. A strong draft; the
  timestamped lyric is the checkable artifact (does the model *sing* the
  lyrics you wrote?).
- `media_separate_stems(audio, model="htdemucs", six_stems=false)` — demucs:
  `{vocals, accompaniment}` (or drums/bass/other with `six_stems`). ~2–4×
  source duration on the queue.
- `media_generate_image(prompt, ...)` — cover art (square, 1024-class).
- `media_fetch(host_path, subdirectory)` — bring the finished wav/art local.
- Local: `ffmpeg`/`ffprobe` (loudness, metadata, section stitching,
  waveform sanity), `media_info` for durations.

## The production workflow

### P0 — Brief → concept

Turn the request into a production spec (write it into the state file):

- **Genre + subgenre** (the prompt's backbone — be specific: "dark cinematic
  alternative rock", not "rock"). Genre conventions (instrumentation, rhythm,
  vocal, arrangement, production tags): `references/genres/<genre>.md` —
  rock, alternative-indie-rock, metal, punk, hip-hop-rap, rnb-soul,
  electronic-house-techno, ambient, jazz, blues, country-folk,
  cinematic-film-score. A new genre = a new doc with the same 5 sections.
- **Mood/energy**, **tempo** (BPM target), **key** (optional — ACE-Step
  picks one; note it for the transcribe QC).
- **Instrumentation** (what's in the mix: e.g. "clean electric guitar,
  sub-bass, gated drums, ambient pads").
- **Vocal character** (if vocal: gender, tone, delivery — "male baritone,
  restrained verses, explosive chorus").
- **Structure** (verse/chorus/bridge, target length per section).
- **Reference feel** (optional: "sounds like the production of X" —
  production references only; **never** ask for a copy of an existing song
  or its lyrics).

### P1 — Lyrics (original, always)

- Write the lyrics yourself (the LLM is the songwriter). Original only —
  never lift lines from existing songs (copyright + it poisons the prompt).
- Structure markers in the lyrics help ACE-Step: `[verse]` `[chorus]`
  `[bridge]` `[outro]`. Keep lines singable (7–10 syllables for verses,
  shorter for choruses); rhyme scheme consistent.
- Instrumentals: skip lyrics; put the mood in the prompt only.

### P2 — The ACE-Step prompt

Format that works (genre tags first — pulled from
`references/genres/<genre>.md` when available — then the arrangement, then
the vocal brief):

```
<genre/subgenre>, <mood>, <tempo> BPM, <key if chosen>,
<instrumentation list>, <vocal character + delivery>,
<structure: "intro, verse, chorus, verse, chorus, bridge, final chorus">,
<production notes: "professional production, wide stereo, punchy mix">
```

- **Duration = the song's real length** (intro→outro), ≤ 240 s. A 3-minute
  song = `duration=180`. Do not pad with silence and do not ask for 300 s
  (clean 400).
- **Longer songs:** generate in sections (verse+chorus blocks ≤240 s) and
  stitch with ffmpeg `concat` — accept a seam at a structural boundary
  (end of chorus), or re-prompt the whole song at the max cap.
- `seed` fixed per take family (re-roll = new seed, same prompt; prompt
  change = new take family).

### P3 — Generate + QC loop (bounded)

1. `media_generate_music` (`non_blocking: true` → poll `media_job_result`
   `wait_seconds=20`; a 3-minute song takes ~1–3 min on the queue).
2. **QC round-trip** (`media_transcribe_song` on the wav, `stems=true`):
   - **Lyrics:** does the transcribed (sung) lyric match the written lyric —
     same words, right order, no gibberish lines? (ASR of dense mixes is
     imperfect — judge structure + key phrases, not every syllable.)
   - **Structure:** do the timestamps show the intended sections (verse →
     chorus energy shift)?
   - **Key/BPM:** transcribe reports key + BPM — sanity-check against the
     spec (a 90 BPM brief coming back 140 is a re-prompt, not a re-roll).
   - **Local sanity:** `ffprobe` duration ≈ requested; `ffmpeg volumedetect`
     mean_volume in −20…−10 dB (a −30 dB mean is a near-silent render —
     re-roll).
3. **Verdicts:** `PASS` / `FAIL: <what>` / `ACCEPTED-WITH-NOTE`.
4. **Bounded fix-forward (media-film C6):** 3 generations per take family,
   then the best take + a note to the user. Re-roll (new seed) for "close but
   not right"; re-prompt (new family) for structural failures (wrong tempo,
   missing sections, gibberish lyrics). A fourth attempt is a scope decision
   for the owner.

### P4 — Post-production (only on the chosen take)

- **Stems** (when the user wants them): `media_separate_stems` →
  `vocals.wav` + `accompaniment.wav` (the instrumental). Karaoke = the
  accompaniment; a vocal A/B = two takes' vocals over the same instrumental.
- **Loudness:** `ffmpeg -af loudnorm` (EBU R128) for distribution-ready
  masters; verify with `volumedetect` after.
- **Metadata:** `ffmpeg -metadata title=... -metadata artist=... -metadata
  album=... -metadata genre=...` on the final wav (or encode mp3).
- **Cover art:** `media_generate_image` (square 1024×1024, the song's mood,
  no text in the image — text on cover art is a separate deterministic pass
  if wanted).
- **Deliverables:** original wav, instrumental (if stems), cover art,
  lyrics file (`.lrc`-style with the transcribe timestamps), production
  notes (prompt + seed + take number — reproducibility).

### P5 — Save + publish

- `media_fetch` each artifact → `/home/chuck/data/media/generated/pipeline`.
- Music library: copy to the user's music store (ask if unknown) with the
  metadata applied; keep the production notes alongside.
- Optional publish: `publish_file` skill → `https://choukalos.com/files/`.

## Crash-proofing (media-film rules, condensed)

- **State file** `~/Code/song-create/<song>/state.json` after every submit:
  `{title, genre, spec, lyrics, takes: [{n, family, seed, job_id, path,
  duration_s, qc, verdict}], chosen_take, stems: {vocals, accompaniment},
  client}`.
- **Non-blocking + poll** (60 s gateway timeout is transient; retry the
  call — the job keeps running). **Queue:** 1 running + 5 queued; on 503
  stop submitting, poll, honor `retry_after_seconds`.
- **Client tags** `<song>/take<N>` (e.g. `midnight-drive/take2`) for ledger
  recovery (`media_list_jobs(client=...)`, exact match).
- **Resume:** re-poll known IDs, ledger sweep, adopt don't resubmit.

## Gotchas

- **The 240 s cap is real** — check `/health` `music_max_duration_s` (the
  MCP tool already enforces it at call time; the pipeline also 400s).
- **Lyrics quality is prompt quality.** Vague prompt ("sad song") + good
  lyrics ≠ good song; the genre tags and instrumentation list carry most of
  the musical identity.
- **ACE-Step sings what you give it, imperfectly.** Garbled lyrics in the
  input → garbled vocals out. The transcribe round-trip is the only honest
  QC an agent can do (no ears) — budget for it.
- **Stems cost queue time** (~2–4× duration) — run them only on the chosen
  take, never on every candidate.
- **Originals only.** No existing-song lyrics, no "make it sound exactly
  like <artist>'s <song>". Production-style references are fine; copying is
  not.
- **Music is 48000 Hz stereo** (TTS is 22050 mono — don't mix assumptions
  when combining TTS narration with generated music; probe with ffprobe).

## Verification (definition of done)

- Chosen take: transcribe round-trip PASS (lyrics + structure), ffprobe
  duration ≈ spec, volumedetect in range.
- Deliverables present: master wav (+ instrumental if requested), cover art,
  lyrics file, production notes (prompt/seed/take).
- State file complete; ledger shows the expected take jobs (no orphans from
  crashed submits).

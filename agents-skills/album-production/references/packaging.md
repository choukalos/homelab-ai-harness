# Packaging + NAS library catalog (A8)

The album is done when it's **cataloged**: every track traceable to its
brief, the cover provenance complete, and the finished album in the NAS
music library. This is the deterministic half of A8 — the creative
decisions (which take, which cover) are already made.

## Per-track masters (final/)

For each chosen take, before cataloging:

1. **Loudness** — `ffmpeg -af loudnorm` (EBU R128, the song-create P4
   default) for distribution-ready masters; verify with
   `ffmpeg volumedetect` after (mean in −20…−10 dB).
2. **Metadata** — `ffmpeg -metadata` on the final wav:
   `title`, `artist` (the identity's artist — identical across tracks),
   `album`, `genre` (the identity's genre), `track=N/M` (position from
   the tracklist). Consistent metadata across the album is part of the
   identity.
3. **Encode** — keep the wav master; encode mp3 (320k) for distribution
   if wanted. The wav is the archival master.
4. **File naming** — `NN-<slug>.wav` / `.mp3` (the track id — position
   sorts correctly).

## Transitions realized (A6 → A8)

The tracklist's transition notes become concrete:

- **Gaps:** default 2 s between tracks (the standard); state exceptions
  (0 s = bleed into the next, 10 s = deliberate breath) in the
  tracklist's transition fields.
- **Fades:** `transition_out: fade` → the track's last 3–5 s fade out
  (`ffmpeg afade`); `transition_in: fade from NN` → the next track's
  first 2–3 s fade in. Documented in the provenance's sequencing note.
- **Hard stop / cold start:** no fade — the silence is the transition.
- A single combined file (for streaming platforms that want one
  "album" file) is optional: `ffmpeg concat` in tracklist order with
  the gap durations; the per-track files remain the masters.

## Provenance (the catalog record)

`<project>/provenance.json` — one record per album:

```json
{
  "album": "midnight_drive",
  "title": "Midnight Drive",
  "artist": "The Kessler Station",
  "cataloged": "2026-11-30T14:00:00Z",
  "engine": "ACE-Step (media_generate_music)",
  "identity_version": 1,
  "tracks": [
    {"id": "01-signal", "take": 2, "seed": 42,
     "prompt": "dark cinematic alternative rock, wide stereo, ...",
     "qc": "PASS", "file": "final/01-signal.wav"},
    {"id": "02-static", "take": 1, "seed": 43,
     "prompt": "dark cinematic alternative rock, ...",
     "qc": "PASS", "file": "final/02-static.wav"},
    {"id": "03-dawn", "take": 3, "seed": 44,
     "prompt": "dark cinematic alternative rock, ...",
     "qc": "ACCEPTED-WITH-NOTE", "file": "final/03-dawn.wav"}
  ],
  "artwork": {"file": "artwork/cover.png",
              "spec": "artwork/cover-spec.json",
              "workflow": "book_cover", "seed": 123456789,
              "provenance": "artwork/cover.provenance.json"},
  "sequencing": "2 s default gaps; 03-dawn out to silence",
  "library_path": "/mnt/lego-media-store/creative-studio/library/music/midnight_drive/"
}
```

- **`take`/`seed`/`prompt` per track** — reproducibility: the album can
  be re-rolled track-by-track (a new take is a new take number; the
  provenance records which one shipped).
- **`qc`** — the final verdict per track (`PASS` /
  `ACCEPTED-WITH-NOTE` — a `FAIL` never ships; if a track's final
  verdict is FAIL, it's a re-take or a scope decision, not a catalog).
- **`artwork`** — the cover's file, spec, workflow, seed, and the
  art-director provenance record (the approved asset carries its own
  `provenance.json` — the A7 G2 approval is in that record).
- **`identity_version`** — which identity version the shipped tracks
  were checked against.

The validator's `provenance` section checks completeness (one entry per
tracklist track, take/seed/prompt/qc/file present, artwork record,
library path) — run it after writing the record.

## The NAS library catalog

Finished album → `//lego.local/workspace/creative-studio/library/music/<slug>/`:

```
creative-studio/library/music/midnight_drive/
├── 01-signal.wav / 01-signal.mp3     # masters + distribution
├── 02-static.wav / 02-static.mp3
├── 03-dawn.wav / 03-dawn.mp3
├── cover.png                          # the approved cover (3000x3000-class)
├── cover-1024.png                     # web/streaming size
├── tracklist.txt                      # order + titles + durations
├── lyrics/                            # the original lyrics (per track)
├── production-notes.md                # identity spec + per-track notes
└── provenance.json                    # the catalog record (copied from the project)
```

- **Copy, don't move** — the project store (`projects/<slug>/`) keeps
  the full working history (takes, QC reports, state files); the
  library is the finished, cataloged artifact.
- **`tracklist.txt`** — human-readable: `N. Title (mm:ss)`, in order.
- **`production-notes.md`** — the identity spec (vN) + per-track: mood,
  chosen take, QC verdict, any notes (the ACCEPTED-WITH-NOTE reasons).
- **Library is the promotion point** — after cataloging, the project's
  `project.json` status is `cataloged` (G2 done). Optional publish:
  `publish-file` skill → `https://choukalos.com/files/` (the user's
  call, per track or per album).
- **GPU cost snapshot at publish/catalog time:** `python3
  scripts/creative_spend.py --slug <slug> --snapshot` — registers the
  project's GPU-cost rollup in the project store (`spend/gpu-snapshot-
  <date>.md`), the durable record if the ledger window ever rolls the
  jobs out. Ledger-unreachable → note it, don't block the catalog.

## Verification (A8 done)

- `validate_album.py all <project>` clean (the provenance section
  included).
- `ffprobe` on every `final/` file: duration ≈ brief, 48000 Hz stereo,
  metadata present (title/artist/album/track).
- `volumedetect` on every master: mean in −20…−10 dB.
- Library entry complete (the tree above); `provenance.json` in both
  places (project + library) and identical.

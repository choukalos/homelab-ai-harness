# R10 — Media skills gap analysis: comics, memes, song creation

Date: 2026-11-29
Status: research note (pre-proposal)
Trigger: chuck asked for (1) comics skill — traditional 4-color, manga, and
adult graphic novel styles; (2) meme skill; (3) check for a song-*creation*
skill (only `song-transcribe` exists); (4) scan for missing media tooling.

## 1. Verified tool inventory (hard facts, from MCP tool signatures, 2026-07-14)

GPU-host media pipeline (`mcp_media`, matrix 192.168.4.55, 1 running + 5 queued):

| Tool | Capability | Notes |
|---|---|---|
| `media_generate_image` | text → image (Qwen-Image-2.1 `qwen21`, or `legacy`) | width/height/seed/steps; default 1280×720, ~30–120 s |
| `media_edit_image` | image edit / compose (Qwen-Image-2.1 unified edit) | **`references`: up to 9 identity/consistency images (qwen21 only)** — the character-consistency workhorse |
| `media_generate_music` | **ACE-Step music/song generation** | `prompt` + optional `lyrics` + `duration` (default 30) + `seed` |
| `media_text_to_speech` | TTS (voice library + custom voices via reference wav) | 22050 Hz mono |
| `media_sfx` | MMAudio SFX | |
| `media_lipsync` | MuseTalk v1.5 lower-face re-animation | |
| `media_assemble` | video assembly (vo/music/sfx/overlays/lut/grain/upscale) | `loudnorm` EBU R128 |
| `media_upscale_video` | SeedVR2 / 4xUltrasharp | **video only — no still-image upscaler exposed** |
| `media_montage` / `media_qc_montage` | video → grid / hstack PNG | **video only — no image-grid tool** |
| `media_transcribe_song` | DSP + ASR transcription (guitar) | demucs stems used internally |
| `media_project_*` | film project store (create/get/asset/shotplan/approve/sync) | NAS-durable |
| `media_download/fetch/pull/put/upload`, `media_list_jobs`, `media_job_result` | transport + durable job ledger | |

Skills present: `media-storyboard`, `media-film`, `digest-media`,
`video-analyze`, `infographic`, `song-transcribe`.
Skills **absent**: comics, meme, song-creation.

## 2. Research-infra finding — FIXED 2026-11-29 (key pending)

Web research via `mcp_search` was **unreliable**: SearXNG default engines
all degraded — `brave` "Suspended: too many requests", `duckduckgo`
CAPTCHA, `google cse` suspended, `wikidata` access denied; the `bing`
engine (the only one responding) returned query-ignoring generic results;
direct Bing/DDG HTML scraping from this host is blocked.
Consequence: section 3–5 rest on domain knowledge (flagged where it
matters), not fresh sources.

**Root cause (verified 2026-11-29):** the homelab public IP is flagged by
nearly all scraping-based providers (brave 429, DDG CAPTCHA, google 403,
qwant 403, ecosia 403, yahoo 500, public SearXNG instances 429). Bing
scraping works but serves **deterministic degraded first-word results for
a subset of queries** from this IP ("AI comic generation" → results for
"AI"; "ACE-Step music model" → Ace Hardware; "banana bread recipe" →
correct). Not fixable via parameters/UA/protocol — Bing-side behavior.

**Fix landed 2026-11-29 (thor):**
1. `compose/compose.mcp.yml` — `SEARXNG_ENGINES` pinned to `bing` (was
   `google,bing,mojeek` — two dead engines diluting every query) +
   `env_file: ../.env` for the new vars.
2. `mcp/servers/search/server.py` — key-based API backend added:
   `SEARCH_API=brave|firecrawl|tavily` + `SEARCH_API_KEY` +
   `SEARCH_API_MODE=primary|fallback` (primary = API first, SearXNG
   fallback on error/empty; verified with a fake key: 422 → warning →
   SearXNG fallback served correct results). Same result shape.
3. `search_recent` fix: bing doesn't support `time_range` (SearXNG returns
   empty instead of ignoring it) — now retries unfiltered with a logged
   warning ("freshness unverified").

**Remaining (chuck, ~2 min):** mint a **Brave Search API key** (free tier
2000 q/month — https://brave.com/search/api/), set `SEARCH_API=brave` +
`SEARCH_API_KEY=<key>` in `.env`, then
`docker compose -f compose/compose.mcp.yml up -d mcp_search`. Until then,
bing-only search works for most queries but the degraded-query subset
remains. (The old `FIRECRAWL_API_KEY` in `.env` is invalid — 401 —
re-mintable as an alternative backend.)

## 3. Comics skill design (`comic-book`)

### 3.1 The three style targets

| Style | What it technically is | Generation strategy | Deterministic post-pass (local, PIL/ImageMagick) |
|---|---|---|---|
| **Traditional 4-color** | Golden-Age US comics: limited CMYK palette (cyan/magenta/yellow/key black), halftone-dot shading, Ben Day dots (1914 pre-printed dot sheets — yellow dots on skin, red on lips), bold ink outlines, flat fills | Qwen-Image-2.1 with style block: "classic American comic book, 1950s Golden Age, limited 4-color CMYK palette, halftone dot shading, Ben Day dots, bold ink outlines, flat color fills, no gradients" | Quantize to limited palette → per-channel halftone screen (~85–110 LPI equivalent for digital; 150–175 LPI for offset print); optional Ben Day dot overlay on flat regions |
| **Manga** | B&W ink line art, screentone (45–90 LPI dot patterns) for midtones, high contrast, speed lines, right-to-left reading | "Japanese manga style, black and white ink, clean confident linework, screentone shading, high contrast, dynamic speed lines" — or generate color and desaturate + line-threshold | Desaturate → threshold to keep lines solid black → screentone dot overlay on midtones; keep blacks 100% |
| **Graphic novel (adult)** | Full color, cinematic film-still composition, painterly or detailed ink, realistic anatomy, fewer panels/page (1–5), splash pages | "cinematic graphic novel art, painterly full color, dramatic lighting, realistic proportions, detailed environments, film-still composition" | No halftone; one global LUT for a unified look (same single-grade-pass lesson as media-film F7) |

"Adult" = mature themes by default. Explicit NSFW is a policy decision —
default **off**, explicit opt-in flag, documented in the skill.

### 3.2 Character consistency (the hard part)

Technique hierarchy (knowledge-based):

1. Prompt-only identity — weak, drifts over panels. Never sufficient alone.
2. **Reference-image conditioning — the workhorse.** `media_edit_image`
   accepts up to **9 reference images**; this is the same mechanism
   media-film uses for keyframe consistency (C3 identity re-anchor).
3. LoRA fine-tune per character — strongest for 50+ panel works, but needs
   training infra not exposed by the pipeline. Deferred (see §6).

Design (mirrors media-storyboard's look-dev + media-film's identity pattern):

- **C1 — Character bible.** Per character: generate a turnaround sheet
  (front/side/back, neutral pose) + expression sheet via
  `media_generate_image`; write a **canonical identity prompt** (reused
  verbatim in every panel prompt — media-film's `identity` field pattern).
  Vision-QC the sheet *before* any panel spend (a bad sheet poisons every
  panel; sheet regen ~1 min vs panel + rework).
- **C2 — Every panel is an edit, not a fresh gen.** `media_edit_image` with
  `references` = [character sheets, previous panel], prompt = style block +
  identity re-anchor + composition + action. Seed held stable per character
  where it helps.
- **C3 — Bounded QC budget** (media-film F6 pattern): panel identity
  fail → re-seed ≤3×, then flag to user. Batch QC: N-panel montage → one
  vision call (the `media_qc_montage` pattern, done locally with PIL since
  it's stills — see §6 tool gap #1).

### 3.3 The text rule (non-negotiable)

**Never let the generative model render dialogue, SFX words, or captions** —
diffusion text is warped (same lesson as media-film C8: "never bake text
into I2V"). Generate clean art (empty balloon shapes or no balloons);
overlay all text deterministically with PIL:

- Speech balloons: white ellipse/rounded-rect + tail, ~2 pt black outline;
  thought balloons cloud-shaped.
- Fonts: 4-color → Bangers/Comic Neue; manga → Noto Serif JP (Mincho); GN →
  clean sans. SFX: Impact-style italic with heavy outline.
- This is what makes the output *usable* rather than a demo.

### 3.4 Page composition (deterministic, local — no GPU)

| | US comic | Manga | Graphic novel |
|---|---|---|---|
| Trim | 5.5×8.5 in | B5 (182×257 mm) | 6.625×10.25 in (or custom) |
| @300 DPI | 1650×2550 px | ≈2155×3043 px | ≈1988×3075 px |
| Bleed | +0.125 in | +3 mm | +0.125 in |
| Panels/page | 6–9 | 5–7 | 1–5 + splash pages |
| Gutter | ~1/8 in (~30 px) | ~10 px | ~20 px |

Panel plan is machine-checkable JSON (page, panel, grid cell, size, art
prompt, dialogue, SFX) — generated by the LLM script pass, validated by a
deterministic script (the `validate_state.py` pattern from media-film).

### 3.5 Workflow

P0 preflight (pipeline up, queue depth, style + page spec chosen) →
P1 script + panel plan (LLM, validated) → P2 character bible + QC →
P3 panel generation (phase-batched, non_blocking, state file after every
submit — media-film R1–R5 apply verbatim: this is dozens of GPU jobs, the
same failure mode as a film) → P4 page composition + text overlay (local
PIL) → P5 style post-pass (§3.1 table) → P6 assembly (per-page PNGs + PDF
via img2pdf/PIL; contact sheet for review) → P7 QC gates (sheet, per-panel
montage, page-level, final PDF) → P8 deliver (fetch/pull/publish via
`publish-file`, drop zone `comics`).

### 3.6 Open questions (pipeline)

- Qwen-Image-2.1 max resolution on the pipeline (default 1280×720 — can it
  do portrait 720×1280 or larger for print panels?).
- Is there a still-image upscaler on matrix not exposed via MCP? (Print
  panels at 300 DPI want ≥1500 px on the long side.)

## 4. Song-creation skill design (`song-create`)

**Gap confirmed:** `song-transcribe` transcribes existing songs; nothing
creates new ones. The tooling *exists* — `media_generate_music` (ACE-Step)
accepts `prompt` + `lyrics` + `duration` + `seed`. ACE-Step (StepFun, open
model — knowledge-based): 48 kHz stereo, **generates singing vocals from
lyrics** (not TTS), tag-driven prompting (genre/mood/instruments/BPM/key/
vocal style), ~240 s max per generation.

### Workflow

- S0 brief: genre, mood, tempo, vocal style, theme, length, structure
  (verse/chorus/bridge). Genre tags, not artist names, in the prompt.
- S1 lyrics: LLM-written with structure markers (`[Verse 1]`, `[Chorus]`),
  rhyme + meter checked. **Ground rule: original lyrics only** — never
  reproduce existing copyrighted lyrics.
- S2 prompt build: tag list (genre, subgenre, mood, BPM, key, instruments,
  vocal description); lyrics passed separately.
- S3 generate: non_blocking submit + poll (same queue/503/retry discipline
  as every other media skill). Takes via re-seed; keep all takes, pick best.
- S4 QC: `media_info` (duration/codec), ffmpeg loudness + silence detection;
  **clever reuse: round-trip through `media_transcribe_song`** to verify
  key/BPM/lyrics actually landed (the transcribe pipeline is already there —
  free verification).
- S5 master: ffmpeg `loudnorm` (EBU R128, −14 LUFS streaming target),
  fades, ID3 tags, cover art via `media_generate_image`.
- S6 deliver: `media_fetch` / `media_pull` signed URL / publish to blog
  (drop zone `music`).

### Tool gap

Stem separation (vocal/instrumental splits for karaoke, remixes, A/B
vocal takes) — demucs is *already in the pipeline* (used internally by the
transcribe flow); exposing a `media_separate_stems` flow is a small pipeline
addition.

## 5. Meme skill design (`meme`)

Deliberately light — no crash-proofing machinery (single-job scale):

- **Mode A — template meme (no GPU):** template library in the skill dir +
  PIL rendering (classic top/bottom Impact text, white + black outline;
  two-panel/drake layouts). Instant, free, reliable.
- **Mode B — AI scene meme (GPU):** `media_generate_image` for the scene
  (meme concept in the prompt) + PIL caption overlay; or `media_edit_image`
  to modify a user-supplied image.
- Formats: 1080×1080 (IG), 1200×675 (X), 1080×1350 (4:5).
- QC: one vision call — caption legible + scene matches concept.
- Deliver: local path + optional `publish-file`.

## 6. Missing media tooling (ranked)

| # | Gap | Impact | Effort |
|---|---|---|---|
| 1 | **Image grid/montage** (`media_montage` is video-only) | comic contact sheets, panel QC, review loops | low (PIL/ffmpeg tile) |
| 2 | **Still-image upscaler** (`media_upscale_video` is video-only) | print-quality panels (300 DPI) | medium (SeedVR2/Real-ESRGAN stills flow) |
| 3 | **Stem separation** (demucs already in-pipeline for transcribe) | song instrumentals/vocal splits | low |
| 4 | **ACE-Step duration verification / section stitching** | full songs > pipeline cap (default 30 s) | verify first, then low/med |
| 5 | CMYK/halftone pipeline tool | 4-color authenticity | optional — local PIL suffices v1 |
| 6 | Character LoRA training | 50+ panel consistency | high — defer; 9-reference approach should carry v1 |

## 7. Recommendations

1. Build `comic-book` skill first (biggest ask, most design depth above);
   v1 scope: 4-color + manga styles, 8–24 panel short, local PIL
   composition/post-pass, media-film crash-proofing patterns reused.
2. Build `song-create` skill (small; mostly orchestration + prompt
   discipline + the transcribe round-trip QC trick).
3. Build `meme` skill (smallest; could ship as a side-quest).
4. File pipeline tasks for gaps #1–#4 (image montage, still upscaler, stems,
   ACE-Step duration check).
5. ~~Fix SearXNG engine health~~ — **done 2026-11-29** (engine pinning +
   API backend + time_range fallback; Brave key pending — see §2).

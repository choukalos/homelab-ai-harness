# Media fast video path plan — retired archive

> **RETIRED 2026-12-23.** Phase 1's Matrix delta, MCP tooling, and documentation
> were delivered in `909cbe8`; the durable record is `mcp/servers/media/README.md`
> (History) plus homelab `docs/matrix_media_pipeline_api.md` and
> `media-pipeline/CHANGELOG.md`. The Phase 2 proof-point specification below is
> historical and was superseded by the later continuity work. This archive does
> not authorize another render, deployment, or public publish. The original
> checklist is preserved below for provenance.

- date: 2026-12-13
- status: **ARCHIVED 2026-12-23** (Phase 1 completed; Phase 2 historical)

## Context

Chuck asked for a proof-point clip (two space cruisers battling near a
battle-damaged station, salvos + destruction, BSG-ish realistic cinematic)
built on "our new fast video path". Investigation (2026-12-13) found the
matrix pipeline HAS the fast path but thor's mcp_media tooling + all docs
predate it:

- Matrix repo `choukalos/homelab-ai-workstation`, commit `8e02ec8`
  (2026-12-13, deployed via model-manager rebuild): **"media-pipeline: add
  wan14b_fast distilled shot model and /polish RTX finishing flow"**
  - `model=wan14b_fast` on `/shots` — same Wan 2.2 A14B GGUF dual experts +
    lightx2v 4-step self-forcing distillation LoRAs (high/low noise), 4 steps
    / cfg 1.0 / euler-simple / shift 8.0 (env `WAN_FAST_STEPS`/`WAN_FAST_SHIFT`/
    `WAN_FAST_LORA_{HIGH,LOW}`). Same 480p/720p + 4k+1 gates as wan14b;
    **FLF2V fast variant included** (`end_keyframe` now wan14b/wan14b_fast).
    Measured: 832×480×81f base 1034.8 s vs fast 170.4 s cold / 123.1 s warm
    (~7×); final-frame sharpness 8.9 fast vs 3.7 base. Metering label
    `wan2.2-14b-i2v-fast-4step`.
  - `POST /polish` — RTX finishing (Comfy-Org NVIDIA VFX nodes, nvidia-vfx
    0.2.0.0): `RTXVideoFrameGeneration` (frame interpolation, `fps_in`
    × `multiplier` 2–16) + `RTXVideoSuperResolution` (`scale` 1–4,
    `quality` LOW|MEDIUM|HIGH|ULTRA, `fg_mode` LOW|MEDIUM|HIGH). Measured:
    81f 832×480@16 → 161f 1664×960@32 in **14 s** (vs SeedVR2 ~12.5 min/shot).
    Clean 400s at submit for bad ranges.
  - Evidence run (client `qa-script`, ledger 2026-12-13): `/shots` E2E
    176 s → `/polish` → ffprobe 1664×960@32/161f PASS.
- `0ab76bf` (docs-only): SageAttention experiment on wan14b_fast — installed,
  **NOT wired in** (+10–17% only, trajectory drift; verdict recorded).
- Post-`7f32be5` (last pickup thor knows) the ONLY media-pipeline commits are
  `8e02ec8` + `0ab76bf` — the delta is exactly wan14b_fast + /polish.
- Thor's deployed `media_generate_shot` description (gateway, harness repo
  `mcp/servers/media/`, media-film skill) still documents only
  `wan14b | ltxv2b` — hence the confusion about whether the fast path exists.

## Phase 1 — matrix delta sync: update mcp_media tooling + docs

Scope (all additive; no behavior change to existing flows):

- [ ] `mcp/servers/media/media_pipeline_client.py` — add `polish()`
      (POST /polish multipart: video, fps_in, multiplier, scale, quality,
      fg_mode, client); update `generate_shot()` docstring for `wan14b_fast`.
- [ ] `mcp/servers/media/server.py` — add `media_polish` MCP tool; update
      `media_generate_shot` description (wan14b_fast: ~2 min/clip 480p, ~7×
      faster, equal-or-better sharpness, FLF2V supported) + the header
      tool-list comment.
- [ ] `mcp/servers/media/README.md` — `/shots` row (wan14b_fast), new
      `/polish` row, model table, dated changelog entry.
- [ ] media-film skill (BOTH copies — `agents-skills/media-film/` source +
      `~/Code/skills/media-film/` registered): `references/pipeline-contract.md`
      (shot-model table, /shots + /polish rows, changelog) + `SKILL.md`
      (environment map: fast path row; P5 assembly: /polish as the fast
      1080p-class finishing option vs SeedVR2).
- [ ] Deploy thor mcp_media container + gateway tool-list refresh (separate
      step after merge — verify via gateway `/v1/mcp/tools` that
      `media_polish` appears and `media_generate_shot` mentions wan14b_fast).
- [ ] Closeout: retire this todo's Phase 1 checklist with evidence.

## Phase 2 — spaceship-battle proof point (fast path)

Spec (chuck-approved 2026-12-13):

- ~5 shots × ~5 s ≈ 25–30 s, BSG-ish realistic cinematic.
- Two contrasting military cruisers (angular/aggressive fleet cutter vs
  heavy blocky siege cruiser — canonical identity prompts, strong
  ship-to-ship visual contrast).
- Setting: near a battle-damaged space station (venting atmosphere, fires).
- Beats: establish → salvo exchange → visible destruction on both ships →
  aftermath (wreckage drifting, one ship limping).
- Video model: **wan14b_fast** (the fast path — validates the delta end to
  end; ~2 min/clip vs ~11 min base). Keyframes: qwen21 1280×720, vision-QC
  every keyframe pre-I2V (cheap gate). FLF2V available for pose-controlled
  impact shots.
- Output: as-produced 832×480 (chuck OK'd); `/polish` available as an
  optional fast finishing demo (14 s → 1664×960@32) if it adds proof value.
- Audio: ACE-Step music + MMAudio SFX (laser salvos, impacts, explosions),
  J-cut pre-laps. No VO.
- Assemble → deterministic + vision QC → publish to blog for chuck's review.
- No media-storyboard approve gate (proof point, non-store project).
- State/ survival rules: `~/Code/media-film/spaceship-battle/state.json`,
  client tag `spaceship-battle/S<n>`, R1–R5 + C1–C14 as per media-film skill.

## Evidence log

- 2026-12-13 — matrix repo scanned: shallow clone of
  `choukalos/homelab-ai-workstation` @ `0ab76bf`; delta commit `8e02ec8`
  (stat + CHANGELOG + `docs/matrix_media_pipeline_api.md` §§ /shots, /polish,
  model table). Ledger cross-check: jobs `8882b4f476fc` (shots, 175.96 s) +
  `39c72899e305` (polish, 6.03 s), client `qa-script`, 2026-12-13 — matches
  the commit's E2E evidence.
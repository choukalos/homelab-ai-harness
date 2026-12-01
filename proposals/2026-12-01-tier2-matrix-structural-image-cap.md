# Matrix: fix the ≥6-image hang + structural image cap (not memory-based)

- slug: tier2-matrix-structural-image-cap
- date: 2026-12-01
- status: open
- tier: 2
- target user: chuck
- source: 2026-12-01 high_noon_duel media-film session (4 consecutive 524 crashes) + live verification from the Mac 2026-12-01 (streaming probes to `https://llm.choukalos.com/v1/chat/completions`, model `matrix-coder`) — companion to `tier1-media-qc-image-cap` (same evidence)

## What
Make the image limit structural on matrix so it no longer depends on a client-side memory note (which the 2026-12-01 session kept violating):

1. **Fix the root cause on matrix.** The `matrix-coder` model server **hard-hangs on requests with ≥6 image content parts** — it never emits a first byte, so Cloudflare 524s at 120 s. Investigate on the GPU host:
   - model-server logs + dmesg/OOM around the 2026-12-01 16:44–16:46 CST window (and the 3× reproduction at ~16:55–17:05 CST),
   - vision-encoder / `max_pixels` / per-request image-count config,
   - whether the hang is a silent OOM, a deadlocked batch, or a known engine bug at 6-image prefill.
2. **Structural fast-fail guard at the proxy.** Reject (or split) `matrix-coder` requests with >5 image content parts with an **immediate, clear error** (e.g. 400 with "≤5 images per request — origin hangs at 6") instead of a 120 s hang + 524. Mechanism TBD at apply time — v1.104.0 has no native per-endpoint policy (see `tier3-housekeeping` H3 feature check: only `litellm_settings.custom_auth`, which replaces the whole auth flow and needs careful testing); a small middleware in front of the deployment is the fallback.
3. **Keep + extend the existing precedent.** `VISION_MAX_IMAGES=5` in `mcp/servers/vision/server.py:56` already caps the vision MCP path; the gap is every other entry point that sends images to `matrix-coder` directly (pi `read` tool → `/v1/chat/completions`, subagents, skills). The guard in (2) closes that gap for all clients at once.
4. **Optional (same session): server-side downscale** oversized images in the vision path (2 MB PNG → 1024 px JPEG is ~17× smaller; verified 2026-12-01 that 5 full-size PNGs still complete in 3.7 s, so this is load-reduction, not a fix).

## Why (evidence)
- 2026-12-01, `media-film/high_noon_duel` pi session: **4 consecutive turns died on `524 origin_response_timeout`** (Cloudflare 120 s, `llm.choukalos.com`), each after ~125 s, despite the "max 5 images a turn" memory note being in place — advisory limits get violated.
- **Live verification 2026-12-01 (streaming requests, model `matrix-coder`):**
  - text only → first byte 0.2 s ✅
  - 1–5 small JPEGs (1024 px) → first byte <2 s ✅
  - 5 full-size 2 MB PNGs (12 MB) → first byte 3.7 s ✅
  - **6 small JPEGs (1.2 MB) → hang, no first byte, 524 at ~125 s ❌ (reproduced 3×)**
- The failure is **origin-side and count-based** (payload size is irrelevant — 6 tiny images hang, 5 huge ones don't). No client-side rule can be trusted to hold across every session, skill, subagent, and future client; the cap belongs on the server.
- Cost today: each hang burns ~120 s of client + GPU time, kills the pi turn (session "crash"), and the retry re-prefills the same payload. The 2026-11-17 shot-director wave (11/36 children on 524s) shows the same failure mode at scale.
- CF-side fixes are off the table: `tier1-cloudflare-524-read-timeout` (2026-11-19) dismissed — free plan, 120 s read timeout not configurable.

## Risk + rollback
- (1) is diagnostic until a fix lands — low risk; any engine config change needs a before/after probe battery (the 2026-12-01 test matrix is the baseline: text / 1 / 3 / 5 / 6 images).
- (2) fast-fail could reject a legitimate >5-image request — set the cap at the verified limit (5) and make the error message say how to split. Rollback = remove the guard.
- (4) downscaling loses detail for text-dense frames — keep it opt-in / per-focus (the vision tool's `focus` param already distinguishes QA from general analysis).

## Files touched
- matrix host: model-server config/logs (investigation + fix)
- LiteLLM proxy on matrix: guard for `matrix-coder` deployments (mechanism TBD — see What #2)
- `mcp/servers/vision/server.py` + README (extend `VISION_MAX_IMAGES` documentation; optional downscale)
- `docs/` — note the verified limit + guard in the public-access / ops docs

---
_Drafted 2026-12-01 (pi, macbook) from the high_noon_duel crash investigation. Review with `cli/proposals.sh`; applying is a human decision._

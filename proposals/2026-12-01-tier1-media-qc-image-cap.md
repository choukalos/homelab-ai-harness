# Media QC image cap: ≤4 images per LLM turn (one shot at a time)

- slug: tier1-media-qc-image-cap
- date: 2026-12-01
- status: open
- tier: 1
- target user: chuck
- source: 2026-12-01 high_noon_duel media-film session (4 consecutive 524 crashes) + live verification from the Mac 2026-12-01 (streaming probes to `https://llm.choukalos.com/v1/chat/completions`, model `matrix-coder`) — companion to `tier2-matrix-structural-image-cap` (same evidence)

## What
Make the image-per-turn limit a hard, written rule in the skills that do image-heavy QC, instead of an advisory memory note that keeps getting violated:

1. **`agents-skills/media-film/SKILL.md`** — add a hard QC rule (next free C-number, e.g. **C15 — image cap per turn**):
   - QC reads **≤4 images per LLM turn** (one shot at a time: its keyframe or its action frames). 5 is the absolute ceiling — never plan a turn that reaches it.
   - **Never combine a storyboard page + keyframes in the same turn** (page + 5 keyframes = 6 images = guaranteed hang, see below).
   - P2/P3/P6 QC loops iterate one shot per turn; batch *writing* results, not *reading* images.
2. **`mcp/servers/vision/README.md`** (+ tool description if maintained there) — document the origin-side hard limit: `matrix-coder` hangs on **≥6 images per request**; one shot per `vision_analyze_image` call for QC. (The tool already batches video frames at ≤5 via `VISION_MAX_IMAGES` — extend the same discipline to the documented usage.)
3. **Memory note wording** (via the memory tool on thor, per memory-conventions): replace the soft "max 5 images a turn" note with: *"matrix-coder hard-hangs on ≥6 images per request (verified 2026-12-01) — max 5, prefer ≤4; QC one shot at a time."*

## Why (evidence)
- 2026-12-01, `media-film/high_noon_duel` pi session: **4 consecutive turns died on `524 origin_response_timeout`** (Cloudflare 120 s read timeout, `llm.choukalos.com`), each after ~125 s. The in-session memory note ("max 5 images a turn") was in place but the turns still exceeded it (storyboard page + keyframes in one turn).
- **Live verification 2026-12-01 (from the Mac, streaming requests to the proxy, model `matrix-coder`):**
  - text only → first byte 0.2 s ✅
  - 1–5 small JPEGs (1024 px, ~150 KB each) → first byte <2 s ✅
  - **5 full-size 2 MB PNG keyframes (12 MB payload) → first byte 3.7 s ✅**
  - **6 small JPEGs (1.2 MB payload) → hang, no first byte, 524 at ~125 s ❌ (reproduced 3×)**
- Conclusion: the limit is **image count per request, not payload size**. The `matrix-coder` model server on matrix **hard-hangs on ≥6 images per request** (never emits a first byte); Cloudflare's fixed 120 s read timeout is only the visible symptom. The 524 is retryable but burns GPU (the origin keeps the request alive) and session context.
- Precedent for a written rule: the vision MCP server already enforces `VISION_MAX_IMAGES=5` (`mcp/servers/vision/server.py:56`) — but the media-film session was reading images with pi's `read` tool, bypassing that guard entirely.
- Related history: `tier1-cloudflare-524-read-timeout` (2026-11-19, dismissed — CF timeout not configurable on the free plan) and the shot-director fan-out 524 wave (2026-11-17). This proposal is the client-side half of that thread; the origin-side half is `tier2-matrix-structural-image-cap`.

## Risk + rollback
Low. Doc/skill-text change only; no code, no config. Worst case: QC gets slightly slower (one shot per turn instead of batches). Rollback = revert the text.

## Files touched
- `agents-skills/media-film/SKILL.md` (new C-rule in the QC conventions; P2/P3/P6 references)
- `mcp/servers/vision/README.md` (documented usage note)
- memory note (via memory tool on thor — not a repo file)

---
_Drafted 2026-12-01 (pi, macbook) from the high_noon_duel crash investigation. Review with `cli/proposals.sh`; applying is a human decision._

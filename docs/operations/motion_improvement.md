# Motion continuity — evidence and operational guidance

**Status:** current operational review, 2026-12-24. This records QA evidence,
not approval of any rendered artifact. Paper-airplane v1/v2 and the blocked
monk action run are included; a completed monk sequence and final visual
approval remain pending.

## Three motion-QC levels

1. **Existing clip or assembled MP4:** use `media_motion_qc` for a bounded
   motion diagnostic. Without `track_region`, frame difference is only a
   scene-motion proxy; template tracking requires a normalized region.
2. **Continuity windows/shots:** use one shared `manifest.motion` profile for
   the ordered windows. Matrix applies it to every window prompt. The final
   `qc.motion` report describes the assembled cut, not each window; analyze an
   existing window MP4 separately when a per-window diagnostic is needed.
3. **Non-continuity assembled cuts:** use `media_motion_qc` directly, or attach
   continuity QC through `media_continuity(..., run_qc=true)` when appropriate.

`overlap_frames` is frame duplication, not a motion setting. Native motion-test
manifests use `overlap_frames: 0`; the generic value `1` is not a motion
default. Matrix native motion defaults are Wan/Wan-fast 81 frames at 16 fps and
832×480, and LTXV 97 frames at 25 fps and 768×512.

## Observed evidence

- Paper-airplane v1 used six 81-frame windows. Rendering and assembly completed,
  but follow-up motion-QC children failed because ComfyUI's ffmpeg user could
  not write the nested frame directory. The Matrix permissions fix was deployed
  and verified by standalone QC job `ab27ba5a42c4`; that job completed but the
  v1 motion diagnostic still failed (`direction_score=0.0068`,
  `reverse_fraction=0.4787`).
- V1 visual review found abrupt framing/background changes, airplane size and
  silhouette changes, possible object pop, and cuts rather than one continuous
  camera move.
- Paper-airplane v2 used four 121-frame windows, a new seed, the same approved
  keyframe, and stronger fixed-camera/background/identity constraints. It
  completed all windows and assembly; technical QC and full decode passed.
- V2 improved the fixed background and motion metrics, but still failed:
  `direction_score=0.1749` versus v1 `0.0068`, and `reverse_fraction=0.3846`
  versus v1 `0.4787`. Visual review still found replacement-like position,
  scale, and silhouette jumps.
- The monk look-dev assets and revised dodge endpoint passed their individual
  checks, and the corrected end-pose animatic showed punch, dodge, and kick in
  order. The punch action clip then failed visual motion QC three times:
  open hands/unclear action, no completed strike, and heavy motion
  blur/ghosting with an ambiguous hand shape. Shots 2 and 3 were not submitted;
  no final monk video was produced.

A valid MP4, successful decode, technical QC pass, or `motion_status=passed`
is not visual approval. Identity, direction, body proportions, object pop,
seams, and action readability still require visual review.

## Operational recommendations

1. **Do not rely on longer windows alone.** V2 reduced seams and improved some
   measurements, but did not solve subject continuity. Window length and seed
   changes are not substitutes for explicit motion control.
2. **Use explicit action anchors, but test the rendered action.** FLF2V can
   constrain start/end poses; a static keyframe or readable animatic does not
   prove a credible punch, dodge, or kick. Inspect start/middle/end frames and
   action clarity before chaining or hero production.
3. **Use short action micro-shots and frame chaining only after each clip
   passes.** For combat, cover one continuous action with coverage rather than
   asking a model to imply it. Do not chain a failed clip into later shots.
4. **Lock identity and geography.** Reuse approved character sheets and
   environment plates, maintain a continuity ledger, and keep screen direction
   and camera constraints consistent across assets.
5. **Follow the pipeline prompt contract.** Use the documented visual-style +
   gentle-motion contract and approved anchors; do not respond to action QC
   failure by repeatedly adding fast-motion prompt words. The monk punch run
   produced blur/ghosting and ambiguous hands under that approach.
6. **Evaluate drafts before expensive heroes.** Vision-check keyframes before
   I2V and inspect action frames after each draft. Technical probes and motion
   metrics are diagnostic only.
7. **Bound revisions and flow through with notes.** Re-seed at most three
   times for a named motion defect. If the issues remain, record them and let
   the result flow through for owner review with an explicit accepted-with-note
   record; do not silently mark it passed or automatically publish it. A
   further attempt, new strategy, or publication is an owner decision.
8. **Use the vision path correctly.** Use `mcp_vision` for video or more than
   five images; direct chat attachments are limited to batches of five with no
   accumulation across turns. Preserve owner-approval gates for renders and
   publication.

## Overall assessment

The motion-consistency work did **not** produce the desired final visual
outcome. It did improve the starting point: live motion-QC tooling, the
Matrix permissions fix, reusable continuity manifests, explicit motion
profiles, and better diagnostics are now available, and v2 improved background
consistency and some measurements. Treat this as tooling and process progress,
not as a successful creative render or visual approval.

## Tooling and documentation

- `mcp/servers/media/README.md` documents the live `media_motion_qc` wrapper,
  continuity `qc.motion` allowlisting, source confinement, and recovery.
- The `fast-video-continuity` and `media-film` skill/reference text was applied
  under Chuck's explicit deterministic-test exception for the closed Thor
  motion-QC handoff proposal; see the archived proposal for the review record.
- Further paper-airplane renders, monk action renders, and publication require
  fresh owner approval and a suitable motion strategy.

# Motion improvement — working draft

**Status:** draft, 2026-12-24. Paper-airplane v1/v2 findings and the blocked
monk punch-shot run are included; a completed monk sequence and final
recommendations remain pending.

## Observed evidence

- Paper-airplane v1 used six 81-frame windows. Rendering and assembly completed,
  but the follow-up motion-QC children failed because their nested frame
  directory was not writable by ComfyUI's ffmpeg user. The Matrix permission
  fix was subsequently deployed and verified by a completed standalone QC job.
- V1 visual review found abrupt framing/background changes, airplane size and
  silhouette changes, possible object pop, and no confirmed continuous camera
  move.
- Paper-airplane v2 used four 121-frame windows, a new seed, the same approved
  keyframe, and stronger fixed-camera/background/identity constraints. It
  completed all windows and assembly; technical QC and full decode passed.
- V2 improved the fixed background and motion metrics, but still failed:
  direction score `0.1749` versus v1 `0.0068`; reverse fraction `0.3846`
  versus v1 `0.4787`. Visual review still found replacement-like position,
  scale, and silhouette jumps. Technical or motion QC never equals visual
  approval.

## Recommendations

1. **Do not rely on longer windows alone.** V2 reduced seams and improved some
   measurements, but did not solve subject continuity. Changing window length
   or seed is not a substitute for explicit motion control.
2. **Use explicit start/end pose anchors for action.** FLF2V can constrain the
   beginning and ending poses; a static keyframe alone is expected to produce
   ambient motion rather than a credible dodge, punch, or kick.
3. **Use short action micro-shots and coverage.** For combat, use 49-frame
   action-impact shots covering one continuous action, with frame chaining
   between shots. The cuts should cover motion rather than be asked to imply
   it.
4. **Lock identity and geography.** Reuse approved character sheets and
   environment plates, maintain a continuity ledger, and inject the same
   screen-direction lock and fixed-camera constraints into every asset.
5. **Evaluate drafts before expensive heroes.** Vision-check keyframes before
   I2V and inspect start/middle/end frames plus seams after each draft. Check
   identity, body proportions, direction, object pop, cuts, and action
   readability. Technical probes and motion metrics are diagnostic only.
6. **Bound revisions.** Re-seed at most three times for a named defect, then
   flag the shot to the owner. A further attempt or a new motion strategy is a
   scope decision, not an automatic retry loop.

## Monk action run — blocked at the punch shot

The approved plan is three 49-frame wide action shots: punch commitment,
dodge/pivot, and counter-kick, with FLF2V endpoints and frame chaining. The
revised dodge keyframe passed after keeping the monk's eyes on the opponent,
and the corrected end-pose animatic showed all three beats in order.

Three punch-clip revisions failed visual motion QC: open hands and unclear
action, no completed strike, then heavy motion blur/ghosting with an ambiguous
hand shape. Shots 2 and 3 were not submitted, and no final monk video was
produced. The owner is considering a simpler action or a different motion
strategy; no further automatic retry is implied.

Preliminary lesson: approved FLF2V endpoints and a readable animatic are not
sufficient evidence of action motion. Strike clarity, hand shape, blur, and
body drift must be evaluated in the rendered clip before chaining or hero
production. Final monk recommendations will be added after the run is
completed.

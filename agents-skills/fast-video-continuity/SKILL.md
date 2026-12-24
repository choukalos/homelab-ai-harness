---
name: fast-video-continuity
description: Run resumable multi-window video continuity through Matrix fast-video jobs with Wan-fast, frame handoff, assembly, QC, and human seam review. Use for continuity, identity, motion, object-pop, or seam QA across generated clips.
---

# Fast-video continuity

Use this workflow for a multi-window Wan/Wan-fast film that needs a durable
continuity manifest, resume after interruption, and an explicit visual seam
review. Rendering stays on Matrix; do not start a second local renderer.

## Submit or resume through mcp_media

Call `mcp_media.media_continuity` with exactly one of these arguments:

- `manifest`: a schema-1 object for a **new** submission. Include the reference
  keyframe and ordered windows; Matrix validates dimensions, frame counts,
  overlap, fingerprints, and artifact paths.
- `resume_job_id`: the 12-character Matrix job ID after an interrupted or lost
  response. Omit `manifest`; the saved Matrix manifest is authoritative.

Optional arguments are `retries` (0–4), `run_qc`, `client`, and `non_blocking`.
Use `non_blocking: true` to submit without waiting; save the returned `job_id`
and poll with `mcp_media.media_job_result`. Do not submit a replacement
manifest merely because a client timed out. If the response was lost, use
`media_list_jobs` with the continuity flow/client tag to reconcile the job,
then resume by ID.

A minimal manifest shape is:

```json
{
  "schema_version": 1,
  "scene_id": "synthetic-scene",
  "subject": "a synthetic subject",
  "model": "wan14b_fast",
  "width": 832,
  "height": 480,
  "frames": 81,
  "fps": 16,
  "seed": 42,
  "overlap_frames": 1,
  "reference_keyframe": "media_jobs/upload/input/start.png",
  "windows": [
    {"index": 1, "id": "w1", "action": "establish", "steady_hold": "hold"},
    {"index": 2, "id": "w2", "action": "continue", "steady_hold": "continue", "previous_end": "the subject turns"}
  ]
}
```

Use real, authorized input assets and the exact keys required by Matrix's
`/continuity` API. Blocking and polling responses expose only the final
artifact and allowlisted QC/probe fields; saved manifests, source videos,
private paths, and raw upstream errors are suppressed. Never put prompts or
manifests in chat or command logs.

## Motion profiles and report scope

For raw schema-1 motion manifests, specify `motion` and each window's
contiguous 1-based `index` explicitly. `manifest.motion` carries one shared
`direction` (`right`, `left`, `up`, or `down`), optional normalized
`track_region=[x,y,width,height]` (0–1 coordinates), and optional `constraints`.
Matrix applies that profile to every window prompt; it is not a per-window
motion report.

`overlap_frames` is independent of motion. Use `overlap_frames: 0` for native
single-window motion tests. The generic value `1` duplicates a boundary frame;
it is not a motion default.

`qc.motion` describes the final assembled cut. To analyze an existing window
MP4 separately, use the live `media_motion_qc` wrapper. Do not infer per-window
motion approval from the final report.

## QC and approval boundary

Matrix technical probes can verify dimensions, fps, duration, frame counts,
and artifact existence. They do **not** approve identity, direction, motion,
object-pop, or seam quality. Inspect the returned seam montage and final video,
and keep `visual_review` at `pending_visual_review` until an explicit human or
vision review approves it. A finished job, technical QC pass, or
`motion_status=passed` is not visual approval.

The 2026-12-24 motion-consistency work did not achieve the desired visual
outcome, but it improved the live QC tooling, diagnostics, and reusable
continuity workflow over the prior state. For video with known motion issues,
use at most three bounded attempts. If the issues remain, record them and let
the result flow through for owner review with an explicit accepted-with-note
record; do not silently mark it passed or automatically publish it.

Matrix currently rejects `polish.enabled: true` for continuity. Use
`media_polish` separately on an approved result if a finishing pass is needed;
do not silently claim that continuity polish ran. Finished media belongs in
the NAS archive only through the approved media workflow; this skill never
publishes publicly.

## Identity and recovery

Use the existing authenticated `mcp_media` path and the caller's own job
ledger. Matrix owns the continuity manifest, FIFO execution, durable resume,
and technical QC. If recovery state is lost, reconcile through
`media_list_jobs` and resume by the Matrix job ID. Do not include book text,
reference prompts, or other private manifest content in tool results or logs.

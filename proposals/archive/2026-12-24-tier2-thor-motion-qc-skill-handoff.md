# Motion QC: complete the Thor contract and close the end-to-end QC failure

- slug: tier2-thor-motion-qc-skill-handoff
- date: 2026-12-24
- status: applied (2026-12-24 — Chuck approved deterministic-test exception)
- applied: 2026-12-24 — protected skill/reference text applied; deterministic tests accepted as the exception; documentation updated.
- type: infrastructure
- tier: 2
- target user: chuck
- source: chuck request through pi
- scope: consolidate the motion-QC handoff and protected documentation; Chuck approved the deterministic-test exception; no new render or publication authorization

## What

This proposal replaces the earlier staged-wrapper handoff with the current
state and separates completed work from the remaining approval gates.

| Surface | Current state | Next gate |
| --- | --- | --- |
| Thor `MediaPipelineClient.motion_qc`, `media_motion_qc`, source confinement, validation, safe errors, job-ID polling, and allowlisted `qc.motion` | Implemented, tested, committed as homelab `258666e`, deployed, and present in the live gateway alongside `media_continuity` | No further Thor wrapper deployment is pending |
| Matrix native motion profiles and deterministic `/motion_qc` | Implemented and deployed in the earlier Matrix mainline (`dc28c0e`, `0594096`) | The nested-frame-directory permissions fix is included on Matrix `main` (`c06e973`, with follow-up docs `e79dd34`), deployed, and live-verified by standalone QC job `ab27ba5a42c4`; no further Matrix deployment is pending |
| Protected Thor skill/reference text | Applied on `main` under Chuck's explicit deterministic-test exception | Closed and archived; visual review and publication remain separate owner gates |
| Paper-airplane QA artifact | V1 keyframe, six windows, and assembly completed. Assembly `6cf95eb9a605` produced `media_jobs/6cf95eb9a605/final.mp4` (30.062 s, 481 frames, 832×480, 16 fps); full decode passed. V2 (`87440f524edd`, assembly `7a9c1cbaff80`) also completed technically with 481 frames / 30.0625 s | Both v1 and v2 failed visual QC; publication remains blocked pending owner approval and a new motion strategy |
| Parent continuity `01aa331516ff` | Terminal `error` because follow-up motion-QC children failed after rendering and assembly succeeded | With the Matrix fix deployed, resume can reuse the completed windows/assembly and rerun QC; it must not be treated as a render failure |

The Matrix permission diagnosis is specific: motion QC creates a nested
`motion_frames` directory as the orchestrator user, while ffmpeg runs as the
ComfyUI user and could not create its PNG frames there. The fix routes that
directory through the existing confined writable-media helper, preserving
symlink/root confinement and the established ComfyUI write permissions. It
does not alter the rendered MP4 or relax source confinement.

The earlier paper-airplane visual review sampled 12 frames and found abrupt
framing/background changes, marked airplane size/silhouette changes, possible
object pop, and cuts rather than one continuous camera move. A valid MP4,
successful decode, or `motion_status=passed` is not visual approval. No new
paper-airplane render and no fight/action sequence is authorized by this
proposal.

## Why

The old handoff described `media_motion_qc` as staged and said no render had
been submitted. Both statements are stale: the Thor wrapper is live, and the
paper-airplane keyframe/render/assembly occurred. The remaining work is not a
reason to repeat the GPU render. The existing assembled cut is sufficient for
the first Matrix QC verification after deployment.

The three motion surfaces still need consistent agent instructions: analysis
of an existing/within-clip MP4, a shared motion profile across continuity
windows, and analysis of the final assembled cut. The protected references
must also preserve the distinction between technical/motion diagnostics and
owner visual review.

Overall assessment: the motion-consistency work did not achieve the desired
visual outcome. It did improve the starting point through live QC tooling, the
Matrix permissions fix, reusable continuity manifests, explicit motion
profiles, and better diagnostics; that is process progress, not a successful
creative render or visual approval.

## Applied protected changes

1. `agents-skills/fast-video-continuity/SKILL.md`
   - Document the shared `manifest.motion` profile, normalized `track_region`,
     constraints, and explicit contiguous 1-based window `index` values.
   - Distinguish motion settings from `overlap_frames`; use
     `overlap_frames: 0` for native single-window motion tests and explain
     that the generic value `1` is frame duplication, not a motion default.
   - State that raw schema-1 manifests require both fields explicitly.
   - Document `qc.motion` as the final assembled-cut report, not an automatic
     per-window report; an existing window MP4 can be analyzed separately via
     the now-live `media_motion_qc` wrapper.
2. `agents-skills/media-film/SKILL.md`
   - Add motion-QC checkpoints for individual clips, continuity windows/final
     assembly, and non-continuity assembled cuts.
   - Require technical and visual review rather than treating
     `motion_status=passed` or technical QC as approval.
   - Use `mcp_vision` for video or more than five images; direct chat
     attachments are limited to batches of five with no accumulation across
     turns. Preserve owner-approval gates for renders and publication.
3. `agents-skills/media-film/references/pipeline-contract.md`
   - Add the live `media_motion_qc` CPU-job contract, source/option validation,
     safe errors, and allowlisted `qc.motion` shape.
   - Record the three motion levels, Matrix native defaults (Wan/Wan-fast
     81 frames at 16 fps, 832×480; LTXV 97 frames at 25 fps, 768×512), native
     motion manifests with `overlap_frames=0`, explicit 1-based window
     indices, prompt contract v4 for motion-enabled prompts, and v3 fingerprint
     preservation for unchanged motion-disabled prompts.

These files were applied under Chuck's explicit approval. Existing
deterministic tests are accepted as the evaluation exception; visual review
of generated media remains a separate owner gate.

## Prediction (falsifiable — checked next cycle)

With the protected text applied and the Matrix deployment and
standalone QC verification already complete, submitting motion QC for the
existing assembled MP4 should complete and write a confined report without a
new render. Resuming
`01aa331516ff` should reuse its six completed windows and assembly, rerun the
failed QC, and preserve the assembled artifact. Invalid options should still
return safe validation errors without creating jobs. Visual review must remain
pending until a human reviews the video; a technical or motion pass alone does
not satisfy acceptance.

## Risk + rollback

Skill/reference text changes agent behavior; the changes were applied by
Chuck's explicit approval and can be rolled back by git revert.
The Matrix change is a targeted permissions/confinement fix; rollback is the
prior Matrix image or revert of `c06e973`, without interrupting ComfyUI or an
active audiobook job. The existing assembled MP4 must be retained during QC
recovery. No public route, NAS permission change, automatic memory merge,
new deployment, render, or publication is authorized by this record.

## Eval

- **Target cases:** existing/within-clip and assembled-cut `/motion_qc`;
  continuity motion-profile pass-through and final `qc.motion` allowlisting;
  source confinement and symlink rejection; invalid direction/frame/region/
  threshold values; saved-payload and raw-upstream-error suppression;
  continuity handoff and resume behavior; ComfyUI-writable nested frame
  directories.
- **Thor isolated evidence:** `test_continuity.py` **13/13**,
  `test_handoff.py` **26/26**, audiobook regressions **5/5**, **15/15**, and
  **10/10**. Golden fixture validation **24/24** and self-test **23/23**.
- **Matrix isolated evidence after `c06e973`:** full suite **197 tests plus 18
  subtests passed**; focused motion/continuity/audiobook run **56/56**;
  `py_compile` and `git diff --check` passed. The regression assertion checks
  that the nested frame directory is writable by the ComfyUI user.
- **End-to-end evidence:** paper-airplane v1/v2 rendering and assembly
  technically succeeded, but both failed visual QC; v1's follow-up motion-QC
  children also errored before the Matrix permissions fix. The monk punch
  action failed visual motion QC after three bounded revisions, and shots 2/3
  were not submitted. These are failed QC rounds, not passing E2E results.
- **Deterministic-test exception:** Chuck explicitly approved using the
  existing deterministic tests as the exception. No fixed-model before/after
  golden comparison is claimed. The Thor and Matrix deterministic evidence
  above is the accepted evaluation basis for this documentation/skill change.
- **Completion and remaining gates:** all three protected targets were
  applied and the proposal was closed under Chuck's deterministic-test
  exception. Technical plus `mcp_vision` visual review remains required for
  any artifact, and fresh owner approval is required before another render or
  publication. For known motion defects, use at most three bounded attempts;
  if they remain, record the issues and let the result flow through for owner
  review with an accepted-with-note record, not a silent pass or automatic
  publication. A fight/action sequence needs a separate explicit scope decision.

## Files touched

- `proposals/archive/2026-12-24-tier2-thor-motion-qc-skill-handoff.md` (applied record; removed from active proposals)
- Protected targets applied:
  `agents-skills/fast-video-continuity/SKILL.md`,
  `agents-skills/media-film/SKILL.md`, and
  `agents-skills/media-film/references/pipeline-contract.md`.
- Related implementation records: homelab `258666e`; Matrix `dc28c0e`,
  `0594096`, permission fix `c06e973` (now on `main`), and follow-up docs
  `e79dd34`.

---
_Applied and archived 2026-12-24 under Chuck's explicit deterministic-test
exception. This record grants no new render or publication approval._

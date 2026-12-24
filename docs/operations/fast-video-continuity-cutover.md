# Fast-video continuity MCP cutover

Scope: the harness repository's live `media_continuity` and
`media_motion_qc` MCP wrappers and the portable `fast-video-continuity`
workflow. Matrix owns `/continuity` and `/motion_qc`; this
runbook does **not** rebuild Matrix, start a corrective GPU render, change
public routes, or publish media.

## Completed deployment record (2026-12-23)

The targeted Thor deployment rebuilt and recreated **only** `mcp_media` with:

```bash
cd /home/chuck/homelab
docker compose -f compose/compose.mcp.yml up -d --no-deps --build mcp_media
```

LiteLLM, Caddy, Filebridge, skill-runner, ComfyUI, and Matrix were not
restarted. Host and container SHA-256 values matched for `server.py` and
`media_pipeline_client.py`. The container and live `/mcp-rest/tools/list`
exposed one `media_continuity` tool with `manifest`, `resume_job_id`,
`retries`, `run_qc`, `client`, and `non_blocking`.

A read-only empty submission using the unique client tag
`continuity-validation/read-only` returned the expected validation error;
Matrix reported zero jobs for that tag. No render or other job mutation was
performed by verification.

Skill Hub registration was then completed for `fast-video-continuity`:
version `1.0.0`, enabled, with source path `agents-skills/fast-video-continuity`
and one verified `/claude-code/marketplace.json` entry (87 total). The plugin
table is database-backed, so the marketplace update was immediately visible;
no LiteLLM restart or separate Skill Hub container redeploy was required.

## Motion-QC cutover (2026-12-24)

The thin `media_motion_qc` wrapper and final `qc.motion` allowlisting for
`media_continuity` are live. The targeted `mcp_media` rebuild and recreate
completed; host and container SHA-256 values match for `server.py` and
`media_pipeline_client.py`. The Matrix nested-frame permissions fix is also
deployed on Matrix `main` and was verified by standalone QC job
`ab27ba5a42c4`; no further Matrix deployment is pending. Live invalid-input
validation returned `motion_qc_validation_error` and created zero Matrix jobs. Matrix continues to
own rendering, continuity orchestration, FIFO/durable resume, and CPU motion
analysis; Thor remains only the authenticated client. No Matrix, LiteLLM,
Caddy, ComfyUI, or whole-stack restart is part of this change.

The wrapper supports confined `media_jobs` videos and staging-local inputs,
optional normalized template-tracking regions, `max_frames`/`threshold`
validation, stable client tags, and `non_blocking`/`media_job_result` polling.
Its report response is allowlisted: it does not return manifests, samples,
source paths, or raw upstream bodies, and always leaves visual review pending.
Continuity's final `qc.motion` is an assembled-cut diagnostic; motion profiles
in manifests apply to every window prompt, but do not automatically create a
separate motion report for each window.

## Current verification and remaining gates

The deployed integration has already passed host/container hash checks,
live tool discovery, invalid-input validation with zero Matrix jobs, and a
read-only audiobook regression check. No further Thor or Matrix deployment is
pending for this wrapper/permissions work.

The `fast-video-continuity` and `media-film` skill/reference edits were applied
under Chuck's explicit deterministic-test exception and the Thor handoff was
closed and archived. Another render and publication remain separate owner
gates; this runbook does not authorize them.

## Rollback

Check out the previous harness `main` commit and repeat only the targeted
`mcp_media` deployment to restore the prior image. Remove a Skill Hub
registration explicitly with the host's master key if one was separately added:

```bash
curl -X DELETE \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  "${LITELLM_BASE_URL:-http://localhost:4000}/claude-code/plugins/fast-video-continuity"
```

Do not roll back or restart Matrix as part of this change. No public Caddy
route is involved.

## Verification boundary

A successful tools/list, validation-only call, technical probe, or motion
metric verifies integration or diagnostics, not visual continuity quality.
Paper-airplane v1/v2 completed technically but failed visual review; the monk
punch action also failed visual motion QC after three bounded revisions. No
final motion/visual approval or publication is recorded.

Overall, the motion-consistency work did not achieve the desired visual
outcome, but it did improve the tooling, diagnostics, and reusable continuity
workflow over the prior state. For known motion defects, use at most three
bounded attempts; if they remain, record the issues and let the result flow
through for owner review with an accepted-with-note record, not a silent pass
or automatic publication. Further renders and publication require fresh owner
approval and a suitable motion strategy. Real-book work, cloud TTS, and public
publishing remain separate approval gates. See
`docs/operations/motion_improvement.md` for the current evidence and
recommendations.

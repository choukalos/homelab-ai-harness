# Fast-video continuity MCP cutover

Scope: the harness repository's thin `media_continuity` MCP wrapper and the
portable `fast-video-continuity` workflow. Matrix owns `/continuity`; this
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

## Future cutover steps (Thor host)

Run only after the reviewed harness commit is on `main` and Chuck has approved
the deploy:

1. Update the checkout and confirm the expected commit with `git pull
   --ff-only` and `git rev-parse HEAD`.
2. Rebuild and recreate only `mcp_media` using the targeted Compose command
   above. Do not restart the LiteLLM proxy, Caddy, ComfyUI, or the whole stack.
3. Do not run `scripts/skill-hub-register.sh` when only one skill is wanted; it
   processes every wrapper. The initial registration is complete. For a future
   re-registration, use the single-skill `DELETE
   /claude-code/plugins/fast-video-continuity` followed by
   `POST /claude-code/plugins`, then enable and verify that one plugin.
4. Verify from an authenticated client without submitting a render:
   - `mcp_media` tools/list contains the six continuity parameters above.
   - An empty submission is rejected before a Matrix job is created; query the
     exact client tag read-only to confirm zero matching jobs.
   - A read-only `media_audiobook` history call still succeeds.
   - Verify `/claude-code/marketplace.json` contains `fast-video-continuity`
     and points to `agents-skills/fast-video-continuity`.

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

A successful tools/list or validation-only call verifies integration, not
visual continuity quality. Matrix's synthetic continuity QA remains **PARTIAL**
until a separately approved render and human seam inspection are completed.
Technical QC does not approve identity, direction, motion, object pop, or seams.
Real-book work, cloud TTS, public publishing, and further production renders
remain separate approval gates.

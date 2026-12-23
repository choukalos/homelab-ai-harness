# Fast-video continuity MCP cutover

Scope: deploy the harness repository's thin `media_continuity` MCP wrapper and
portable `fast-video-continuity` workflow. Matrix already owns `/continuity`;
this runbook does **not** rebuild Matrix, start a corrective GPU render, change
public routes, or publish media.

## Manual cutover steps (Thor host)

The kanban executor cannot perform these host operations. Run them only after
the reviewed harness commit is on `main` and Chuck has approved the deploy.

1. Update the harness checkout and confirm the expected commit:

   ```bash
   cd /home/chuck/workspace/homelab-ai-harness
   git pull --ff-only
   git rev-parse HEAD
   ```

2. Rebuild and recreate **only** `mcp_media`; do not restart the LiteLLM proxy,
   Caddy, ComfyUI, or the whole Docker stack:

   ```bash
   cd /home/chuck/workspace/homelab-ai-harness
   docker compose -f compose/compose.mcp.yml build mcp_media
   docker compose -f compose/compose.mcp.yml up -d mcp_media
   docker ps --filter name=mcp_media
   ```

3. Register the portable workflow in the LiteLLM Skill Hub. The registration
   script is idempotent for existing wrappers and requires the host's master
   key; it does not create a runner-backed skill:

   ```bash
   cd /home/chuck/workspace/homelab-ai-harness
   ./scripts/skill-hub-register.sh
   ./scripts/skill-hub-register.sh --list
   ```

   `mcp_skills list_skills` is the runner catalog, not the Skill Hub catalog.
   The continuity workflow is intentionally prompt-level, like
   `media-audiobook`; its executable surface is `mcp_media.media_continuity`.

4. Verify from an authenticated client, without submitting a render:

   - `mcp_media` tools/list contains `media_continuity` with `manifest`,
     `resume_job_id`, `retries`, `run_qc`, `client`, and `non_blocking`.
   - A call supplying both `manifest` and `resume_job_id` is rejected before a
     Matrix job is created. Confirm with read-only `media_list_jobs` that no
     new continuity job appeared.
   - A read-only `media_audiobook` history call still succeeds, checking that
     the existing media surface was not displaced.
   - Skill Hub `/claude-code/marketplace.json` contains
     `fast-video-continuity` and points to
     `agents-skills/fast-video-continuity`.

## Rollback

Check out the previous harness `main` commit and repeat only step 2 to restore
the prior `mcp_media` image. Remove the Skill Hub registration explicitly with
the host's master key if it was added:

```bash
curl -X DELETE \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  "${LITELLM_BASE_URL:-http://localhost:4000}/claude-code/plugins/fast-video-continuity"
```

Do not roll back or restart Matrix as part of this change. No public Caddy
route is involved.

## Verification boundary

A successful tools/list or validation-only call verifies integration, not
visual continuity quality. Matrix's existing synthetic continuity QA remains
**PARTIAL** until a separately approved render and human seam inspection are
completed. Real-book work, cloud TTS, and public publishing remain separate
approval gates.

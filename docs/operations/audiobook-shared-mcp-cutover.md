# Shared audiobook MCP cutover runbook

_Status: deployed and live-verified on 2026-12-23 for the two-tool design. The
targeted `mcp_media` and `mcp_filebridge` containers are running with the
working-tree files, and Caddy host/container hashes match. The assistant did not
perform a LiteLLM apply/recreate, skill-runner rebuild, cleanup deletion,
commit/push, or real-book submission. Historical commits `415e378` and `27245b9`
preserved the earlier shared-server/runbook work; they are not authorization for
this redesign._

This runbook is for the two-tool `mcp_media` design. Chuck must authorize each
production checkpoint separately. Do not reboot the host, stop the whole stack,
or recreate unrelated services.

## Approved contract

- `media_audiobook_upload` stages one owner-scoped book and returns an opaque
  `staged_id`; `media_audiobook` handles `submit`, `resume`, `preview`, `fetch`,
  `status`, and `history` through the internal Filebridge edge.
- Matrix remains the only OCR/ingestion/TTS worker. It uses generic `POST
  /upload` for staging, canonical JSON `POST /audiobook` for submit/resume, and
  `POST /tts` for previews. The new Filebridge intake streams staged books to
  Matrix `/upload`; the legacy `/media/pipeline/upload` relay remains a
  compatibility route and is not the large-book path. Matrix ports and
  job/file routes remain LAN-only.
- The durable journal lives in Filebridge's separate recovery-state mount.
  Upload and submission retry keys are owner-scoped. Unknown outcomes are
  fail-closed; status reconciles both `audiobook` and `tts` flows against the
  exact owner and server-generated client tag before any retry POST. A lost
  upload stays `unknown`; reusing the same `upload_id` never rePOSTs it, and a
  genuinely new attempt requires a new `upload_id`.
- Public Caddy remains exactly Chuck/Dylan-only and exposes only upload and
  owner-checked artifact bytes. Actions, history, status, and recovery are
  MCP-only. Internal agent principals require an explicit
  `AUDIOBOOK_AGENT_USERS` allowlist and LiteLLM verification; public Caddy is
  never expanded for agents.
- Preview style is metadata only. Submission style is forwarded as metadata;
  never claim audible styling unless `style_application` confirms it.

## Phase 0 — completed read-only audit

The Matrix route audit matched the fetched workstation `origin/main` route set.
`/health` was idle and no job was submitted. LiteLLM live/proposed/running
configuration hashes matched during that audit. Matrix `/tts` rejects
`style_prompt`; there is no Matrix `/audiobook/preview` route. The approved
fail-closed lost-upload recovery contract was confirmed by Chuck before
implementation began.

## Phase 1 — implementation and isolated verification

The working tree contains the shared workflow, Filebridge edge, MCP tools,
owner checks, recovery journal, Caddy/compose prepare diffs, and Thor skill.
Run only isolated loopback/fake-service tests while implementing. Do not run
live acceptance scripts as a preflight; they can submit real Matrix/GPU work.

Useful standalone checks from `/home/chuck/homelab` (with the repository's test
`PYTHONPATH`) are:

```bash
python3 mcp/servers/media/test_audiobooks.py
python3 mcp/servers/media/test_workflow.py
python3 mcp/servers/media/test_audiobook_tools.py
python3 mcp/servers/media/test_shared_audiobook.py
python3 mcp/servers/filebridge/test_audiobook_edge.py
python3 skills/runner/tests/test_mcp_auth_headers.py
```

The Filebridge pytest suite runs in a throwaway container mounting the working
tree read-only; no production image rebuild is implied by that test command.

## Phase 2 — manual Caddy checkpoint; no LiteLLM apply for this change

The two tools use the existing `mcp_media` server, so there is no new MCP server
entry or tool-schema YAML diff to apply. The live, proposed, and running
LiteLLM configs were byte-identical in the fresh audit. **No LiteLLM apply or
recreate is required for this cutover.** Do not run the apply merely to deploy
these two tools. If a separate LiteLLM change is later approved, use only the
sanctioned script after MacStudio is restored or Chuck explicitly retires
`studio-inkling-mini`; MacStudio currently has a DNS resolution failure.
If agent access-group changes are needed, enumerate and verify the live
identities first and obtain a separate approval; do not infer audiobook
authorization from `family-mcp-full` membership.

The working-tree Caddyfile prepares only:

- `POST /media/audiobook/upload` — Chuck/Dylan key gate;
- `GET /media/audiobook/jobs/{job_id}/artifacts/{artifact}` — same gate;
- legacy `/audiobook/{job_id}/artifact/{artifact}` — same gate, retained
  temporarily for existing-job compatibility; legacy history/status are not public.
- legacy `/audiobook/upload` is removed; the generic `/media/pipeline/upload`
  relay is unchanged and remains available to non-audiobook media callers.

Chuck performs Caddy changes with the assistant in the loop; the assistant does
not independently apply/reload Caddy. The initial audit found different host and
container inodes/hashes, so a plain reload could load stale content. The
completed cutover recreated Caddy and verified matching host/container SHA-256
values (`51eccd6b3258742f6d16f60200b23505be6892ba48b777e7af1fccb4fe21773d`).
For any future Caddy file update, recreate Caddy to rebind the mount and compare
hashes; stop and roll back on any mismatch.

The sanctioned LiteLLM apply/rollback scripts remain the only LiteLLM apply
paths for a separate, explicitly approved change:

```bash
scripts/litellm-config-apply.sh <reviewed-proposed-copy>
scripts/litellm-config-rollback.sh <backup-from-apply-output>
```

They are documentation only and are not commands to run for this cutover.

## Phase 3 — coordinated targeted MCP/Caddy deployment (completed/verified 2026-12-23)

Chuck authorized the maintenance-window deployment. The targeted `mcp_media` and
`mcp_filebridge` containers are running with the working-tree files, and Caddy is
running with matching hashes. No LiteLLM apply/recreate or skill-runner rebuild
was performed. Do not repeat the recreation unless a new change requires it.

Record of the authorized cutover (do not rerun for this completed deployment):

```bash
cd /home/chuck/homelab
docker compose -f compose/compose.mcp.yml build mcp_media mcp_filebridge
# Pause new audiobook submissions, then recreate the targeted services:
docker compose -f compose/compose.mcp.yml up -d --no-build --force-recreate mcp_media mcp_filebridge
docker compose -f compose/compose.core.yml up -d --force-recreate caddy
# Verify that Caddy loaded the prepared file, not a stale bind mount:
sha256sum caddy/Caddyfile
docker exec caddy sha256sum /etc/caddy/Caddyfile
```

The Filebridge build context is `../mcp` so it can copy the shared workflow
modules. Its recovery-state mount is separate from read-only source books and
media collections. No ComfyUI, GPU device, Matrix job directory, or new media
library mount is granted. Check container health and logs without printing
credentials, book text, paths, Matrix payloads, or raw upstream errors.

## Phase 4 — verification, docs, cleanup, and Git gate

Live verification completed 2026-12-23 (read-only; no upload or job submission):

- Using `/mcp-rest/tools/list` with both `Authorization` and
  `x-mcp-mcp_media-authorization`, Chuck and Dylan each discovered exactly
  `media_audiobook` and `media_audiobook_upload`; no legacy `audiobook_*` tools
  were listed.
- Their `media_audiobook(action=history)` calls returned `count: 0` and
  path-free responses. No real owner records existed, so live cross-owner
  artifact isolation is not claimed; isolated owner tests remain the evidence.
- `internal-service` and kanban returned 403; guest returned 403; missing and
  invalid keys returned 401. None of those identities listed audiobook tools.
- Public route checks returned 404 for legacy `POST /audiobook/upload`, 401 for
  new upload intake without a key, 404 for public history, 401 for artifact
  access without a key, and 401 for the generic relay without a key.
- Targeted container files matched the working tree, Caddy hashes matched, and
  Matrix health was idle.

The remaining write/E2E and agent-allowlist checks stay gated:

- [x] Chuck and Dylan each discover exactly `media_audiobook` and
      `media_audiobook_upload`; live histories were empty (see above).
- [ ] Explicitly authorized agent principals, after live enumeration, see only
      their own jobs/artifacts. None are configured yet; missing,
      `internal-service`, kanban, guest, and unknown keys were verified denied.
- [ ] Skill-runner forwards only the caller key; no-key calls use the existing
      fail-closed media credential and never substitute a master key.
- [ ] Generic `media_*` tools expose no audiobook schemas, jobs, listings, or
      artifacts, including nested and durable-ledger references.
- [ ] Upload → submit → status/history → fetch → resume responses use safe
      allowlists and generic errors; cross-owner and mismatched IDs fail closed.
- [ ] Artifact paths reject decoded traversal, backslashes, controls, and
      arbitrary URLs. Public HTTP has no action/history/status route.
- [ ] Matrix remains the only worker; no new MCP mounts grant GPU or job data.

Chuck owns manual cleanup of stale apply/config/backup/log artifacts. The
assistant deletes none of them. Preserve `litellm/config.proposed.yml`, required
apply/rollback scripts, rollback backups, and audit material until Chuck's
manual review and any required workflow/documentation updates.

After docs and QA, use the repository's normal branch/commit/security review and
explicit deploy gate for any commit/push. Chuck's earlier push pre-approval does
not bypass that gate. Skill Hub registration remains a separate one-time gate
after the skill is finalized and isolated checks pass.

## Phase 5 — separately approved real-book E2E

No real book has been sent to Matrix. With separate approval of the book,
owner, and formats, test MOBI, single-file EPUB, per-book EPUB folder, text PDF,
and scanned PDF separately. Verify OCR dependencies and record only job IDs,
statuses, sizes, and artifact metadata—never book text, narration, prompts,
private paths, Matrix payloads, or raw upstream errors.

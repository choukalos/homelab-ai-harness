# Shared audiobook MCP cutover runbook

_Status: source committed and pushed as `415e378`; not deployed. The running
LiteLLM process still has the old isolated `mcp_audiobooks` configuration._

This runbook is for the shared `mcp_media` design. It does **not** authorize a
production apply. Chuck must confirm the LiteLLM apply window and the
owner-scoped end-to-end test before any command below is run. Do not reboot
the host, stop the whole stack, or recreate unrelated services.

## Why LiteLLM is involved

There is no tracked LiteLLM YAML diff in commit `415e378`; `litellm/config.yml`
and `litellm/config.proposed.yml` both contain 17 MCP servers and no
`mcp_audiobooks` block. The running proxy nevertheless has the older in-memory
configuration. This LiteLLM build has no config-file watcher, so the old
isolated server remains discoverable until the proxy is force-recreated.
Consequently this is a LiteLLM-affecting cutover even though the YAML files are
unchanged.

## Preflight (read-only)

Run from `/home/chuck/homelab`:

```bash
cd /home/chuck/homelab
git status --short --branch
docker compose -f compose/compose.mcp.yml config --quiet
docker compose -f compose/compose.skill-runner.yml config --quiet
docker compose -f compose/compose.core.yml config --quiet
python3 - <<'PY'
from pathlib import Path
import yaml
for name in ("litellm/config.yml", "litellm/config.proposed.yml"):
    cfg = yaml.safe_load(Path(name).read_text())
    servers = cfg.get("mcp_servers", {})
    assert len(servers) == 17, (name, len(servers))
    assert "mcp_media" in servers
    assert "mcp_audiobooks" not in servers
    print(name, "OK")
PY
docker ps --filter name=litellm-proxy --filter name=mcp_media \
  --filter name=mcp_filebridge --filter name=mcp_audiobooks \
  --filter name=skill-runner --filter name=caddy
```

Confirm that no OCR/audiobook/narration job, kanban worker, or long-lived proxy
session needs to remain active. Do not run the live acceptance scripts as a
preflight: they can submit real Matrix/GPU work. The unrelated untracked file
`proposals/2026-12-23-tier2-dreamer-dedupe-detection-chuck-20261223.md` is not
part of this cutover.

## 1. Deploy the non-LiteLLM services (targeted only)

These commands build and recreate only the three changed services. They do not
recreate LiteLLM or the other MCP containers:

```bash
cd /home/chuck/homelab
docker compose -f compose/compose.mcp.yml up -d --build mcp_media mcp_filebridge
docker compose -f compose/compose.skill-runner.yml up -d --build skill-runner
docker exec caddy caddy validate --config /etc/caddy/Caddyfile
docker exec caddy caddy reload --config /etc/caddy/Caddyfile
```

Check the targeted containers and Caddy logs. Do not proceed if any of them is
unhealthy.

## 2. Apply the already-mounted LiteLLM configuration (explicit window required)

The apply script refuses to use a proposed file whose path is the live path.
At this commit the two YAML files are byte-identical. To use the sanctioned
apply path without hand-editing the live file, pass it a temporary copy of the
proposed file. The script still snapshots the live config, validates it,
atomically swaps it, force-recreates **only** `litellm`, and performs its model,
completion, blocked-alias, and image-guardrail checks:

```bash
cd /home/chuck/homelab
PROPOSED_COPY="$(mktemp /tmp/audiobook-litellm-config.XXXXXX.yml)"
cp litellm/config.proposed.yml "$PROPOSED_COPY"
trap 'rm -f "$PROPOSED_COPY"' EXIT
scripts/litellm-config-apply.sh "$PROPOSED_COPY"
```

The script prints the exact backup path and rollback command. Save that
output. If it fails after the swap, run the printed rollback command; do not
try to repair the live YAML by hand. If context sync changes model metadata,
review `git diff -- litellm/config.yml` and reconcile the proposed file through
the normal review before a later commit.

**Rollback if needed** (use the backup path printed by the apply script):

```bash
cd /home/chuck/homelab
scripts/litellm-config-rollback.sh \
  litellm/backups/config.yml.<timestamp-from-apply-output>.bak
```

## 3. Remove the old isolated container (only after proxy verification)

After LiteLLM verification confirms that `mcp_audiobooks` is no longer loaded,
remove only the old client container. This is a separate destructive step and
requires the same explicit cutover authorization:

```bash
docker rm -f mcp_audiobooks
```

Do not remove or edit `family-mcp-full`; its existing `mcp_media` membership is
retained. Do not add shared `mcp_media` to `audiobooks-family`. Retiring the old
access group is a separate authorized operation, not part of these commands.

## 4. Verification checklist

Use read-only discovery/history checks first. Never print credentials, book
text, chapter text, narration, source paths, Matrix payloads, or raw upstream
errors.

- [ ] Chuck and Dylan each discover exactly the seven `audiobook_*` tools through
      LiteLLM and can call read-only `audiobook_voices` and
      `audiobook_history`; each history contains only that owner's records.
- [ ] Missing, `internal-service`, kanban, and other non-Chuck/Dylan keys see no
      audiobook schemas and receive 401/403 or an explicit tool error. No call
      falls back to Chuck.
- [ ] Skill-runner forwards only the caller's key. A no-key runner call uses the
      fail-closed media credential and cannot become Chuck; other MCP traffic
      retains its existing behavior.
- [ ] Generic `media_*` discovery exposes no audiobook schemas, jobs, listings,
      or artifacts. Generic media calls reject audiobook references, including
      nested references and durable-ledger jobs.
- [ ] Authenticated HTTP history is owner-scoped; missing credentials are 401.
      Upload/status/fetch/resume responses contain no prompts, book text,
      chapter text, private paths, arbitrary URLs, raw Matrix payloads, or raw
      upstream errors.
- [ ] A cross-owner job ID returns `404`/`job not found for this user`; a
      mismatched requested job ID and ledger-recovered response fail closed.
- [ ] Artifact paths are confined to the approved job root or simple filenames;
      traversal, backslash, control-character, and arbitrary-URL cases fail.
- [ ] Matrix remains the only OCR/ingestion/TTS worker. MCP containers have no
      ComfyUI/GPU devices or Matrix job-directory/media-library mounts.
- [ ] No narration job was submitted merely to verify deployment. If Chuck
      separately authorizes owner-scoped E2E, perform upload -> submit -> poll
      -> fetch -> resume with a Chuck or Dylan key and record only job IDs,
      status, sizes, and artifact metadata—never book text.
- [ ] Optional Skill Hub registration remains separately gated. The script is
      `scripts/skill-hub-register.sh`; it registers/enables the skill catalog
      and requires the LiteLLM master key. It was not run for this commit.

## Current deployment commands for Chuck

The exact targeted deploy sequence is sections 1 and 2 above, followed by
section 3 only after verification. **No production deployment command has been
run yet.** Commit/push/merge is complete; production apply, old-container
removal, access-group changes, Skill Hub registration, and owner-scoped live
E2E remain authorization-gated.

# Standardize file handling and movement on Filebridge

- slug: tier3-filebridge-standardization
- date: 2026-12-23
- status: open
- type: infrastructure
- tier: 3
- target user: chuck
- source: chuck request through pi
- scope: all homelab file handling and moving functionality

## What

Propose a long-term, phased standardization of file handling and movement on
`mcp_filebridge` as the common boundary for:

- local work-area reads, writes, copies, and moves;
- Matrix/media ingestion and artifact retrieval;
- blog/NAS publishing;
- owner-scoped audiobook staging and artifacts;
- off-LAN clients and the relevant Siri, media, filesystem, and publish tools.

This is a **large, cross-cutting item** touching many containers, MCP tools,
skills, scripts, access groups, mounts, and operational docs. It is not a
big-bang cutover and is not authorized for immediate implementation.

Chuck reports that an earlier attempt at Filebridge standardization broke
tooling. No specific incident is inferred here; the historical breakage is a
reason to require a complete inventory, compatibility contracts, per-slice
verification, and reversible rollout gates.

## Why now

The homelab currently has several file-movement paths with different path,
identity, buffering, recovery, and authorization semantics. Standardization
can reduce duplication and make the boundary explicit, but doing it without a
migration plan repeats the earlier failure mode. The audiobook-only cutover in
`tier2-filebridge-upload-cutover` is a small vertical slice, not approval for
this broader program.

## Required phased approach

1. **Inventory and contract map:** enumerate every file read/write/move,
   including `file_pull`/`file_push`/`file_publish`, `media_put`/`media_fetch`/
   `media_pull`/`media_download`/`media_upload`, filesystem tools, publish
   tooling, scripts, Siri/Mac/Thor callers, and audiobook routes. Record source
   path visibility, caller identity, size caps, retry behavior, response
   shapes, mounts, and current tests for each.
2. **Ownership and access model:** define owner-scoped principals and
   per-server credentials. Do not infer authorization from
   `family-mcp-full`; missing, internal-service, kanban, unknown, and
   cross-owner callers must fail closed.
3. **Vertical slices:** migrate one workflow family at a time, starting with
   the already-scoped audiobook slice, then generic media, songs/videos,
   infographics, publishing, and remaining filesystem callers. Keep each old
   path available until its replacement passes isolated and approved live
   checks.
4. **Compatibility and recovery:** preserve `subdirectory`, path forms,
   response contracts, upload caps, crash recovery, and artifact ownership.
   Unknown upload outcomes must never trigger blind duplicate POSTs.
5. **Retirement and documentation:** remove legacy routes/tools only after a
   measured green slice, update skills/README/API/ops docs, and record the
   exact rollback path. A separate explicit approval is required for each
   production cutover.

## Non-goals and constraints

- No immediate removal of generic `/media/pipeline/upload` or Matrix `/upload`.
- No new GPU devices, ComfyUI mounts, Matrix job directories, source-book
  writes, or broad media-library mounts.
- No weakening of owner checks, per-key forwarding, publish-zone policy, or
  default-deny work-area rules.
- No silent fallback to a legacy path when Filebridge is unavailable.
- No real media/book uploads as a preflight; use loopback fakes and ephemeral
  listeners for isolated tests.

## Eval

- **Target cases:** Filebridge pull/push/publish and work-area denial; media
  staging and artifact round trips; songs/transcription; video/film
  orchestration; infographic/local-file handoffs; audiobook owner isolation
  and recovery; Mac/Thor/Siri callers; missing/unknown/internal-service and
  cross-owner denial; size caps, path traversal/symlinks, and crash recovery.
- **Before:** fragmented file-movement paths remain. Chuck reports that an
  earlier standardization attempt broke tooling; this proposal does not claim
  a specific unverified incident or current live failure.
- **After:** **PENDING — no broad standardization has been implemented.** Each
  slice must record before/after contract tests, caller inventory, and
  rollback evidence before acceptance or deployment.
- **Harness golden suite:** run `python3 evals/golden.py` for any slice that
  changes harness/model behavior and record the comparison. Media-specific
  suites alone are not sufficient for harness changes.

## Risk and rollback

- **High blast radius:** a bad shared-path migration can break songs, videos,
  infographics, publishing, Siri, and local tooling simultaneously.
- Keep legacy paths and rollback artifacts until each replacement is verified;
  never perform a whole-stack shutdown or reboot as a migration shortcut.
- Preserve source media/books read-only and keep recovery state confined to
  approved owner roots.
- Roll back per slice by restoring the reviewed previous route/tool/client
  configuration and re-running that slice's contract tests. Do not delete
  backups, audit material, or protected proposed configs.

## Files touched

- `proposals/2026-12-23-tier3-filebridge-standardization.md` (this record)
- Inventory targets, not changes authorized by this record:
  - `mcp/servers/filebridge/`
  - `mcp/servers/media/`
  - `mcp/servers/filesystem/`
  - `skills/publish_file/`
  - relevant `agents-skills/` media, audiobook, filesystem, and publish skills
  - relevant `skills/` wrappers and scripts
  - `caddy/Caddyfile`
  - `compose/compose.mcp.yml`
  - `docs/thor_public_access_model.md`, `docs/thor_mcp_architecture.md`,
    `docs/operations/`, and related README/runbooks

## Approval gates

This is an open Tier 3 planning proposal only. Chuck must approve a scoped
inventory and each subsequent slice separately. No route removal, skill-body
edit, access-group change, container rebuild/recreate, Caddy reload,
commit/push, or live upload is authorized by this proposal.

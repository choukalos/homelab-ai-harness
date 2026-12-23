# Retire the legacy audiobook upload intake

- slug: tier2-filebridge-upload-cutover
- date: 2026-12-23
- status: open
- type: infrastructure
- tier: 2
- target user: chuck
- source: chuck request through pi
- scope: owner-scoped audiobook intake only

## What

Chuck selected **Option B** for the working-tree implementation:

1. Make the existing Filebridge `/media/audiobook/upload` route the only
   public intake for new owner-scoped audiobook submissions. It stages a book
   through Filebridge, then uses Matrix's generic `/upload` staging endpoint
   and canonical JSON `POST /audiobook` for submission.
2. Retire the legacy Filebridge `POST /audiobook/upload` route and the Caddy
   `POST /media/pipeline/audiobook/upload` handler. Remove the older media
   client/service path that submits directly to Matrix `/audiobook/upload`;
   it must fail closed with migration guidance rather than silently using the
   retired route.
3. **Retain the generic `POST /media/pipeline/upload` route and Filebridge
   `POST /upload` relay unchanged.** Songs, videos, infographics, and other
   generic media workflows are explicitly out of scope for this change.
4. Keep legacy audiobook artifact read routes temporarily for existing-job
   compatibility. Removing those routes, generic media uploads, or the
   Matrix worker API requires separate proposals and approval.

This record authorized only the working-tree implementation and isolated
tests described below. It did not itself authorize a Caddy reload, container
recreation, production deployment, or a real-book submission. A separate
maintenance-window authorization subsequently permitted deployment; this record
remains `open` and has not been transitioned.

## Starting evidence and working-tree delta

- Before this B pass, `caddy/Caddyfile` contained the legacy
  `/media/pipeline/audiobook/upload` handler alongside the prepared
  `/media/audiobook/upload` route, and Filebridge registered the raw legacy
  `/audiobook/upload` route.
- The older media client/service submission path targeted Matrix
  `/audiobook/upload`; the new `media_audiobook`/`media_audiobook_upload`
  tools used the Filebridge workflow instead.
- The working tree now removes the legacy Filebridge/Caddy intake and changes
  the old client/service submission methods to fail-closed 410 compatibility
  shims. The generic media relay remains separate: Caddy
  `/media/pipeline/upload` and Filebridge `/upload` are unchanged.

## Why B

A generic upload replacement would affect songs, videos, infographics, and
other media workflows with different filesystem and identity contracts. Filebridge
MCP `file_push` cannot see arbitrary off-LAN client paths and is not a drop-in
replacement for those workflows. Narrowing this change to the audiobook intake
preserves capability while removing the duplicate legacy audiobook path.

Chuck also reported that an earlier attempt to standardize file handling on
Filebridge broke tooling. The broader standardization effort is therefore a
separate Tier 3 proposal with phased migration and rollback requirements; it
is not implemented by this audiobook-only change.

## Implementation plan

1. Remove the legacy Filebridge raw upload route and its Caddy handler while
   leaving the generic `/upload` relay untouched.
2. Retire the old media client/service submission path so it cannot silently
   fall back to Matrix `/audiobook/upload`; use the new staged Filebridge
   workflow for audiobook submission.
3. Update the audiobook skill reference, README, public-access model, and
   cutover runbook. Document that legacy artifact reads may remain temporarily
   but legacy upload intake is removed.
4. Add isolated regressions proving:
   - new staged upload and submission still work through Filebridge;
   - legacy upload intake returns 404 and never reaches Matrix;
   - missing, unknown, cross-owner, and internal-service identities fail
     closed;
   - generic `/media/pipeline/upload` and Filebridge `/upload` behavior is
     unchanged;
   - no active audiobook tool or client uses the retired route.
5. At the manual deployment checkpoint, build the new images first, pause new
   audiobook submissions, and recreate the targeted MCP services plus Caddy in
   one coordinated maintenance window. Do not perform independent container
   and Caddy cutovers: the new Filebridge image removes the old route while the
   live Caddy configuration still points to it. Do not reload Caddy or recreate
   containers as part of this working-tree pass.

## Eval

- **Target cases:** staged audiobook upload; canonical submission; resume and
  preview recovery; legacy intake 404; generic upload relay regression;
  owner isolation; missing/unknown/internal-service denial; artifact path
  safety; active-reference inventory.
- **Before (at proposal creation):** the legacy Filebridge/Caddy audiobook
  upload routes and old media client path existed; the new staged workflow was
  implemented but not deployed.
- **After:** working-tree isolated checks pass: media audiobooks **15 OK**,
  recovery workflow **10 OK**, MCP tool/path guards **5 OK**, shared SSE/auth
  **PASS**, Filebridge edge **PASS**, full Filebridge pytest **107 passed**,
  and media handoff **26/26 PASS**. The separately authorized deployment and
  read-only live verification completed on 2026-12-23, including legacy-route
  404, discovery, and denial checks. Real-book E2E remains **PENDING** and is
  separately approval-gated; no live upload was performed. The proposal remains
  `open` pending Chuck's lifecycle decision.
- **Harness golden suite:** not applicable to this audiobook-boundary-only
  change; it does not change model or harness behavior. If implementation
  also changes runner behavior, run `python3 evals/golden.py` and record the
  comparison separately.

## Risk and rollback

- Removing the old intake before the new route is available would break new
  audiobook submissions. Because the new Filebridge image removes the old
  route while live Caddy still references it, deployment requires a coordinated
  maintenance window with new submissions paused; independent cutovers are not
  an acceptable rollback-free sequence.
- Do not remove or alter the generic `/media/pipeline/upload` relay in this
  change; that would reintroduce the cross-media risk Chuck rejected.
- Preserve owner checks, per-key forwarding, size caps, recovery journals,
  and the prohibition on new GPU/job/source-book mounts.
- Rollback is to restore the reviewed legacy audiobook intake and old media
  client path only if the new Filebridge workflow fails acceptance. Keep the
  generic relay and all rollback backups/audit material intact.

## Files touched

- `proposals/2026-12-23-tier2-filebridge-upload-cutover.md` (this record)
- `caddy/Caddyfile`
- `mcp/servers/filebridge/app.py`
- `mcp/servers/filebridge/audiobook_edge.py`
- `mcp/servers/filebridge/test_audiobook_edge.py`
- `mcp/servers/media/audiobook_pipeline_client.py`
- `mcp/servers/media/audiobook_service.py`
- `mcp/servers/media/test_audiobooks.py`
- `mcp/servers/media/README.md`
- `agents-skills/audiobooks/references/matrix-contract.md`
- `docs/thor_public_access_model.md`
- `docs/operations/audiobook-shared-mcp-cutover.md`

## Approval gates

Chuck selected Option B for working-tree implementation. The 2026-12-23
maintenance-window deployment was separately authorized and verified. Proposal
acceptance/lifecycle transition, future production changes, Caddy changes,
access-group changes, commits, and any real-book E2E remain separate explicit
gates. The broad Filebridge standardization proposal is independent and does
not authorize this or any other production change.

# Cloudflared update and tunnel/ingress verification in a quiet window

- slug: tier2-cloudflared-quiet-window-update
- date: 2026-12-22
- tier: 2
- status: open

## What

Store the Cloudflare follow-up from the 2026-12-22 security review as a
proposal instead of changing the tunnel while the system needs to remain
quiet. No Cloudflare configuration, image, token, ingress, or probe change
was made during that closeout.

The implementation, when separately approved, should:

1. Revalidate the running `cloudflared` version and the current upstream
   release; do not blindly use the version numbers in the December report.
2. Snapshot the current tunnel/ingress configuration and health, and inventory
   the existing monitoring token without printing its value.
3. In an explicit quiet window, update only the reviewed `cloudflared`
   image/container and verify tunnel health, registry/ingress consistency,
   and the non-Cloudflare probe set.
4. Record any intentional baseline or documentation changes and the rollback
   evidence.

## Why

The December review found cloudflared lag and remaining tunnel-layer follow-up
work. Those items should not be suppressed merely because they are deferred;
they need a deliberate maintenance window and a rollback plan.

Evidence:

- `/home/chuck/data/security-surface/reports/security-surface-report-2026-12-22.md`
- `/home/chuck/data/security-surface/reports/cve-refresh-2026-12.md`
- `security_todo.md`, Phase 11 open follow-ups and Remaining work
- Chuck's 2026-12-22 instruction to hold Cloudflare work while the system is quiet

## Scope and files

Implementation targets, not changes made by this proposal record:

- `compose/compose.edge.yml` and the cloudflared image/configuration
- `security/public-surface.yml` and the surface-scan configuration
- `docs/thor_public_access_model.md` and the tunnel operations runbook
- Cloudflare dashboard/tunnel configuration (external to this repository)

No secret values belong in this proposal or in Git. Existing protected token
files remain the only token source.

## Preconditions and approval gates

- Chuck must explicitly authorize both the quiet window and the targeted
  `cloudflared` recreate; no whole-stack shutdown or LiteLLM restart is
  included.
- Check active media/GPU jobs and backup windows before the recreate.
- Snapshot the current image and tunnel/ingress configuration first.
- Revalidate the target release and the current tunnel/ingress state at
  execution time; the December report is historical evidence, not a current
  version assertion.

## Eval

Operational target after implementation: registry lint remains clean, the
non-Cloudflare probe set passes, and tunnel flap/reconnect/origin-failure
metrics remain at their healthy baseline.

Before: the 2026-12-22 reports are historical findings; no new full surface
scan was run during the hold.

After: **PENDING — no Cloudflare change has been applied.** This is an
infrastructure-only proposal, so no harness golden-suite before/after score
is claimed. If implementation also changes harness behavior, record the
required golden-suite comparison here before acceptance; otherwise record the
operational before/after evidence in this section.

## Risk and rollback

A `cloudflared` recreate can interrupt the public tunnel. Roll back to the
snapshot image/configuration and restore the prior tunnel configuration if
needed. The proposal does not authorize a whole-stack restart or a Cloudflare
API mutation.

## Files touched

- `proposals/2026-12-22-tier2-cloudflared-quiet-window-update.md` (this record)
- `proposals/README.md` and `security_todo.md` (closeout references)

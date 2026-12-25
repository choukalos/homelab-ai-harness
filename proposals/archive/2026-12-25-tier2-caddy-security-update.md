# Update Caddy edge proxy to a newer security release (2.11.7 -> 2.11.9)

- slug: tier2-caddy-security-update
- date: 2026-12-25
- status: applied
- tier: 2
- target user: chuck
- source: mcp_harness

## What
Bump the pinned Caddy image in compose/compose.core.yml from 2.11.7 to 2.11.9 and recreate the caddy container. The recreate also loads the current Caddyfile, which already carries the staged 404 deny for /api/proposals* (tier2-remote-proposals-crud) — so this single step activates both the security bump and the pending deny reload.

## Why (evidence)
Security-driven version bump requested by Chuck on 2026-12-25. Current pin 2.11.7; latest stable line is 2.11.9 (Docker Hub, updated 2026-12-11). No specific advisory/CVE recorded — Chuck does not have one at hand; treated as a routine security-maintenance bump.

Evidence refs:
- compose/compose.core.yml pin comment: 2.11.6 regression #8103 fixed in 2.11.7 (#8107); bump deliberately
- Docker Hub library/caddy tag 2.11.9 exists (16 platform images, last_updated 2026-12-11); current pin 2.11.7
- caddy/Caddyfile staged handle /api/proposals* 404 deny (tier2-remote-proposals-crud), on disk but not yet reloaded

## Prediction (falsifiable — checked next cycle)
No behavior change beyond security patches and activation of the already-staged /api/proposals* deny. Public routes keep their current auth behavior; the generic public /api/* proxy stops forwarding proposal paths.

## Risk + rollback
Recreating the edge proxy causes brief downtime on public endpoints (siri.choukalos.com, llm.choukalos.com and other vhosts) for the duration of the container restart. Rollback: restore image tag 2.11.7 in compose.core.yml and recreate. The 2.11.6 streaming regression class (#8103, fixed in 2.11.7 via #8107) must not reappear — verify LLM SSE streaming after the bump.

## Eval
Pre: caddy validate on the staged Caddyfile. Post-recreate: container healthy; public vhosts respond as before (200/401 as appropriate); https://siri.choukalos.com/api/proposals returns the staged 404 deny; LLM SSE streaming stays open past 60s (regression class #8103); host/container Caddyfile md5 match.

## Files touched
- compose/compose.core.yml
- caddy/Caddyfile

## Applied + verified (2026-12-25)

Applied by Chuck (pin bump + recreate); verified same day:

- Container runs the `caddy:2.11.9` image (image ID matches local inspect),
  clean startup logs, no errors.
- Public routes intact: `/api/proposals*` and subpaths → **404** (staged deny
  live — this also closed the tier2-remote-proposals-crud ops follow-up);
  `/media/pipeline/upload` without key → 401; `/media/files/*` → 404 for
  missing files; llm vhost → 200 with live SSE through the new proxy.
- Held-stream >60s check (regression class #8103): **inconclusive by test** —
  two attempts both completed in <5s because the model finishes quickly; a
  >60s stream could not be forced without unbounded spend. Mitigation: 2.11.9
  is newer than 2.11.7, which contains the #8107 fix for #8103, and live SSE
  traffic flows through the new proxy without interruption.

---
_Created through mcp_harness. Review with `cli/proposals.sh`; applying is a human decision._

## Reviewed
- reviewed: 2026-12-25T03:02:21.411056+00:00

## Applied
- applied: 2026-12-25T03:02:21.650331+00:00
- reviewed: 2026-12-25T03:02:21.650331+00:00

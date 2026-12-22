# Remote proposals CRUD with per-key lifecycle roles

- slug: tier2-remote-proposals-crud
- date: 2026-12-22
- status: open
- tier: 2
- target user: chuck
- source: split from the `proposals/2026-12-01-image-cap` branch (commit `6c85f62`); original request dated 2026-12-01

## What

Make the complete proposals lifecycle available remotely to family LiteLLM
keys while preserving propose-only access for other family users.

1. Add a Caddy route on `siri.choukalos.com` for `/api/proposals/*`, proxying
   to the skill-runner without creating a new DNS record.
2. Resolve the caller with the existing `resolve_user_id(x_api_key)` identity
   mechanism and apply two roles:
   - **Chuck / lifecycle role:** read, create, accept, dismiss, and mark
     applied. Configure the lifecycle user set explicitly rather than
     hard-coding an undocumented key.
   - **Other family keys / propose-only role:** read and create proposals;
     lifecycle transitions return a clear `403`.
   - Unmapped or unauthorized keys remain rejected.
3. Add an idempotent `POST /api/proposals` create endpoint. It must validate
   slugs, force new records to `open`, and never allow a caller to choose a
   terminal or applied status.
4. Preserve existing admin-key behavior for the CLI and LAN callers. Add a
   remote CLI mode and document the route, role model, and rollback path.

This is a proposal record only. No route, endpoint, role, or deployment
change has been implemented by this split.

## Why

The original 2026-12-01 request came from authoring proposals remotely while
the proposal API was LAN-only and admin-key-only. The markdown file and
MySQL index must remain in agreement, and non-Chuck family keys should be able
to propose improvements without being able to transition them.

The image-cap proposals from the old branch are superseded by the live
`>5` image guardrail. This record preserves the distinct remote CRUD and
per-key role-model intent separately.

## Scope and files

Implementation targets, not changes made by this proposal:

- `caddy/Caddyfile`
- `skills/runner/main.py`
- `skills/runner/proposals.py` only if the create path needs a wrapper
- `cli/proposals.sh`
- `docs/thor_public_access_model.md`
- `proposals/README.md`
- `proposals/2026-12-22-tier2-remote-proposals-crud.md` (this record)

No secret values belong in the proposal or Git. Existing protected key files
remain the only key source.

## Preconditions and approval gates

- Chuck must approve the public route and the lifecycle-role assignment
  before implementation or deployment.
- Keep the admin-key path backward compatible and do not print or commit key
  material.
- Review the public auth surface and test both family roles before applying.

## Eval

- **Target cases:** admin lifecycle access; Chuck family-key full lifecycle;
  non-Chuck family-key read/create with `403` on accept/dismiss/mark-applied;
  unmapped-key rejection; invalid slug handling; idempotent create; and the
  intended public-route exposure.
- **Before:** current `main` has admin-only proposal GET/transition endpoints,
  no `POST /api/proposals`, and no per-key lifecycle role model.
- **After:** **PENDING — no implementation has been applied.** Record the
  before/after API results and run `python3 tests/test_proposals_endpoint.py`
  in the throwaway skill-runner container before acceptance. If harness
  behavior changes, also record the required golden-suite comparison.
- **Negative controls:** a non-lifecycle family key must not be able to
  transition a proposal, and an unmapped key must not gain access through the
  new public route.

## Risk and rollback

The new route and role checks change the public auth surface. Mitigate with
family-key identity resolution, explicit lifecycle-user configuration, slug
validation, idempotent creation, and tests for both roles. Roll back by
removing the Caddy route and restoring the prior runner endpoints; retain the
admin-key path throughout.

## Files touched

- `proposals/2026-12-22-tier2-remote-proposals-crud.md` (this record)
- Implementation files listed above are targets only; none were changed by
  this proposal split.

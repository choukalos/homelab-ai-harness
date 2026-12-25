# Remote proposals CRUD with per-key lifecycle roles

- slug: tier2-remote-proposals-crud
- date: 2026-12-22
- status: applied
- tier: 2
- target user: chuck
- source: split from the `proposals/2026-12-01-image-cap` branch (commit `6c85f62`); original request dated 2026-12-01

## What

Make the complete proposals lifecycle available remotely through a general
`mcp_harness` MCP server while preserving propose-only access for other family
users. Chuck approved the MCP-only design and role assignment on 2026-12-24;
no public Caddy route is in scope.

1. Add an internal `mcp_harness` SSE server with `harness_proposals_*` tools,
   leaving the namespace available for future harness tools. LiteLLM forwards
   the caller's Authorization header; the MCP server forwards it as X-API-Key
   and has no Chuck/service-key fallback.
2. Resolve the caller with the existing `resolve_user_id(x_api_key)` identity
   mechanism and apply explicit roles:
   - **Chuck / lifecycle role:** read, create, accept, dismiss, and mark
     applied. `PROPOSALS_LIFECYCLE_USER_IDS` defaults to `chuck`.
   - **Family / propose-only role:** read and create proposals;
     lifecycle transitions return a clear `403`.
     `PROPOSALS_FAMILY_USER_IDS` defaults to `chuck,dylan` and can be extended
     with resolved user IDs, never key values.
   - Unmapped, guest, service, and unauthorized keys remain rejected.
3. Add an idempotent `POST /api/proposals` create endpoint. It validates
   slugs and repo-relative target files, forces new records to `open`, rejects
   caller-supplied lifecycle statuses, and keeps Markdown/MySQL state in sync.
4. Preserve existing admin-key behavior for the CLI and LAN callers. Add an
   opt-in remote CLI mode (`PROPOSALS_REMOTE=1` + `PROPOSALS_API_KEY`) and
   document the MCP route, role model, and rollback path.
5. Stage a Caddy 404 deny for `/api/proposals*` ahead of the existing generic
   public `/api/*` proxy, preventing that proxy from exposing the new runner
   routes. This is a deny rule, not a public proposal route; applying or
   reloading Caddy remains separately gated.

Implementation is on `task/remote-proposals-mcp-20261224`; this record remains
open until the normal acceptance/application gates. Deployment and LiteLLM
access-group changes are not performed by the implementation branch.

## Why

The original 2026-12-01 request came from authoring proposals remotely while
the proposal API was LAN-only and admin-key-only. The markdown file and
MySQL index must remain in agreement, and non-Chuck family keys should be able
to propose improvements without being able to transition them.

The image-cap proposals from the old branch are superseded by the live
`>5` image guardrail. This record preserves the distinct remote CRUD and
per-key role-model intent separately.

## Scope and files

Implementation targets:

- `mcp/servers/harness/` (new MCP server, container metadata, tests, README)
- `skills/runner/main.py` (role-aware routes and create endpoint)
- `skills/runner/proposals.py` (confined Markdown + MySQL lifecycle helper)
- `skills/runner/tests/test_proposals_endpoint.py`
- `skills/runner/tests/test_proposal_lifecycle.py` (new)
- `cli/proposals.sh`
- `caddy/Caddyfile` (staged MCP-only deny; not applied/reloaded)
- `compose/compose.mcp.yml`, `compose/compose.skill-runner.yml`
- `litellm/config.proposed.yml` (staged registration only)
- `docs/harness/MCP_HARNESS_PROPOSALS.md`, `docs/thor_mcp_architecture.md`,
  `docs/harness/IMPROVEMENT_STATE.md`
- `README.md`, `mcp/servers/README.md`, `proposals/README.md`
- `proposals/2026-12-22-tier2-remote-proposals-crud.md` (this record)

The existing runner mount already confines proposal writes to
`/home/chuck/homelab/proposals`; no repo-wide write mount is needed. The Caddy
deny is required because the pre-existing generic public `/api/*` handler
would otherwise forward proposal paths to skill-runner after deployment.

No secret values belong in the proposal or Git. Existing protected key files
remain the only key source.

## Preconditions and approval gates

- Chuck approved the MCP-only surface and lifecycle-role assignment on
  2026-12-24. A direct public Caddy route would require a separate proposal.
- Keep the admin-key path backward compatible and do not print or commit key
  material.
- Review the internal auth surface and test Admin, Chuck, Dylan, unknown,
  guest, and service identities before deployment. Deployment, access-group
  changes, Caddy reload, and service recreation remain separately gated.

## Eval

- **Target cases:** admin lifecycle access; Chuck family-key full lifecycle;
  non-Chuck family-key read/create with `403` on accept/dismiss/mark-applied;
  unmapped-key rejection; invalid slug handling; idempotent create; and the
  intended MCP-route exposure (staged; live verification pending).
- **Before:** current `main` has admin-only proposal GET/transition endpoints,
  no `POST /api/proposals`, and no per-key lifecycle role model.
- **Branch verification:** throwaway endpoint suite `64/64` passed; standalone
  lifecycle suite `38/38` passed; original proposal unit suite `67/67`
  passed; MCP client suite `15/15` passed. Staged Caddyfile passes
  `caddy validate`.
- **Live verification (2026-12-25, after deploy):** `mcp_harness` container,
  skill-runner rebuild, LiteLLM config apply, and `family-mcp-full` grant all
  live. `tools/list` via LiteLLM: chuck 173 tools incl. all 4
  `harness_proposals_*`; dylan 166 incl. all 4; analyst/product/marketing keys
  see 0 tools (default-deny); bogus key 401. E2E `tools/call`: chuck list 200
  (50 proposals); dylan list 200 (read allowed); dylan transition → 403
  "lifecycle role required"; chuck transition passes the role guard (409 on
  unknown slug); invalid-slug create → 400 with no write.
- **Golden comparison (matrix-main, live, fixed model):** baseline
  `20261225T021311Z` 19/24 = post-change `20261225T025005Z` 19/24 (identical
  pass rate 79.2%). Mechanical verdict `REGRESSION` from a single f01
  pass→fail flip; root-caused as keyword variance, not behavior change: the
  post-change f01 output was a correct retry strategy missing only the literal
  needle "backoff", and a 3-sample probe (`20261225T025126Z`, no change
  between runs) passed f01 3/3 with "backoff" while f06 failed without
  "keyframe" — both fixtures are keyword-unstable and neither touches the
  proposals/MCP surface. Accepted by Chuck 2026-12-25 with this evidence
  recorded (`evals/results/cmp-tier2-remote-proposals-crud.json`).
- **Negative controls (live):** non-lifecycle family key receives 403 on
  transition; unmapped/other keys gain no MCP tools.
- **Ops follow-up — RESOLVED 2026-12-25:** the Caddy 404 deny for
  `/api/proposals*` was activated by the Caddy 2.11.9 update + recreate
  (see `tier2-caddy-security-update`); public `/api/proposals*` now returns
  404 and the generic proxy no longer forwards proposal paths.

## Risk and rollback

The new MCP/runner role checks change the internal auth surface. Mitigate with
caller-key-only forwarding, family-key identity resolution, explicit
lifecycle-user configuration, slug/content validation, idempotent creation,
and tests for all roles. Roll back by removing the staged MCP registration and
service, removing the staged Caddy deny, and restoring the prior runner
endpoints; retain the admin-key path throughout. No public proposal route was
added.

## Files touched

- `proposals/2026-12-22-tier2-remote-proposals-crud.md` (this record)
- Deployed and verified live 2026-12-25 (MCP container, skill-runner rebuild,
  LiteLLM config apply, access-group grant); accepted → applied by Chuck the
  same day. The Caddy deny reload followed via the 2.11.9 update + recreate
  later the same day (tier2-caddy-security-update).

## Reviewed
- reviewed: 2026-12-25T02:53:26.030793+00:00

## Applied
- applied: 2026-12-25T02:53:26.270773+00:00
- reviewed: 2026-12-25T02:53:26.270773+00:00

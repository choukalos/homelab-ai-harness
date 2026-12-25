# mcp_harness

Internal MCP namespace for harness tools. The first tools are proposal CRUD;
future harness tools can use the same `harness_*` namespace without changing
the container name or identity pattern.

## Tools

- `harness_proposals_list(status?, limit?)` — `GET /api/proposals`
- `harness_proposals_get(slug)` — `GET /api/proposals/{slug}`
- `harness_proposals_create(...)` — `POST /api/proposals`; always creates
  `open`, validates the proposal fields, and is idempotent by slug
- `harness_proposals_transition(slug, new_status)` — existing lifecycle route;
  Chuck/lifecycle and admin keys only

Create requires `slug`, `title`, `what`, `why`, `risk`, `eval`, and
`prediction`; `evidence`, `target_files`, and `tier` are optional. Target files
must be repo-relative and cannot reference `.env` files. The runner updates
both the Markdown record and MySQL row and archives dismissed/applied records.

## Identity and trust boundary

LiteLLM forwards the caller's `Authorization` header to this SSE server. The
server forwards it as `X-API-Key` to `SKILL_RUNNER_URL` (default
`http://skill-runner:8091`). **There is no service/Chuck fallback key.** A call
without a caller identity fails closed. The runner resolves the key to a user
ID and enforces:

- admin key: full lifecycle, preserving CLI/LAN behavior;
- `PROPOSALS_LIFECYCLE_USER_IDS` (default `chuck`): full lifecycle;
- `PROPOSALS_FAMILY_USER_IDS` (default `chuck,dylan`): read/create only;
- unknown, guest, service, and unconfigured identities: rejected.

The container has no host port and is reachable only on `ai-net`. No public
Caddy `/api/proposals/*` route is part of this design.

## Deployment and verification

Stage the service in `compose/compose.mcp.yml` and register it in
`litellm/config.proposed.yml` with `Authorization` forwarding. The staged
`caddy/Caddyfile` deny for `/api/proposals*` prevents the existing generic
public `/api/*` proxy from exposing these runner routes. Applying the LiteLLM
or Caddy config, granting the family MCP access group, or recreating services
requires Chuck's explicit deployment approval. After deployment, test Admin, Chuck,
Dylan, unknown, guest, and service identities through the real LiteLLM MCP
route and run `scripts/proposal-drift-check.sh`.

Runner endpoint tests use the repository's throwaway-container convention;
the MCP server tests are standalone Python tests with mocked HTTP transport.
An isolated container smoke test also verified SSE `200` and MCP `tools/list`
returning exactly the four `harness_proposals_*` tools.

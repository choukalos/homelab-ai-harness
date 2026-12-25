# MCP harness proposals — architecture

- Status: applied — deployed + verified live 2026-12-25; proposal accepted → applied and archived
- Date: 2026-12-24
- Spec: `proposals/2026-12-22-tier2-remote-proposals-crud.md`

## 1. Context & goals

The proposals API is currently admin-key-only and its Markdown/MySQL state is
not synchronized by the transition endpoint. The requested remote surface is
an MCP tool set, initially for proposals but under a general harness namespace
so later harness tools can share the same identity and deployment pattern.

Goals:
- Let Chuck's resolved family identity perform the complete proposal lifecycle.
- Let Dylan and other explicitly configured family identities read/create only.
- Preserve the existing admin-key CLI/LAN path and reject unknown, guest, and
  service identities.
- Make create and lifecycle transitions keep `proposals/*.md` and the MySQL
  index in agreement, including archive placement.

Non-goals:
- No new public Caddy route or DNS record; LiteLLM's MCP surface is the remote
  entry point. A staged Caddy 404 deny for `/api/proposals*` closes the
  pre-existing generic public `/api/*` proxy; applying/reloading that config
  is a separate deployment gate.
- No skill-gate adoption, automated proposal transitions, service-key fallback,
  or production deployment in this change.

## 2. Component diagram

```text
[public] LiteLLM /mcp-rest/tools/call (caller Authorization)
    │
    ▼
[internal ai-net] mcp_harness (SSE; no service-key fallback)
    │ X-API-Key = caller key
    ▼
[internal ai-net] skill-runner /api/proposals/*
    │ role guard: admin / lifecycle / family read-create
    ▼
[confined rw mount] /home/chuck/homelab/proposals + MySQL proposals table
```

The runner remains LAN/internal; there is no new public runner route. The MCP
container has no host port and receives no proposal-write credentials of its
own.

## 3. Data flow

Caller-controlled proposal fields and the caller key cross the LiteLLM/MCP
boundary. The MCP server forwards only the caller key as `X-API-Key`; the
runner resolves that key to a user ID and authorizes before any DB or file
operation. Proposal content is validated and rendered into the confined
`proposals/` directory. MySQL remains the lifecycle index; the Markdown file
remains the human-readable record. Errors and logs contain user IDs/statuses,
never raw key values.

## 4. Interfaces/contracts

| Interface | Shape | Auth | Errors |
|----------|-------|------|--------|
| MCP `harness_proposals_list/get` | slug/status filters | family read or lifecycle/admin | runner status propagated |
| MCP `harness_proposals_create` | slug, title, What/Why/Risk/Eval/Prediction, evidence, target files | family create or lifecycle/admin | 400 validation; 409 conflicting/drifted slug; 503 DB unavailable |
| MCP `harness_proposals_transition` | slug + lifecycle status | lifecycle/admin only | family/unknown 403; invalid transition 409 |
| `POST /api/proposals` | same structured create payload | same create roles | forces `open`; idempotent by slug |
| Existing GET/transition routes | existing shapes | role-aware instead of admin-only | existing validation/404/409/503 retained |

Create is idempotent by slug. A repeated identical create returns the existing
record with `created=false`; a conflicting payload or a half-written record is
a conflict rather than an overwrite. Callers cannot supply or select a
terminal/applied status.

## 5. Data model

No schema migration is required. The existing `proposals` table columns and
slug uniqueness remain unchanged. New remote writes use the existing row
shape. Markdown metadata remains canonical for the human record; transition
writes update its status, archive location, and review/applied evidence.

## 6. Tech choices with rationale

| Choice | Why | Alternatives rejected |
|--------|-----|-----------------------|
| `mcp_harness` thin SSE client | Matches existing MCP servers and leaves a namespace for future harness tools | Extending `mcp_skills` would mix unrelated execution tools and its service-key fallback |
| Runner-side role guard | Authorization must be enforced at the trusted API boundary, not by MCP tool visibility | Trusting LiteLLM tool filtering alone would leave direct runner calls unprotected |
| Confined file + DB lifecycle helper | Preserves the existing two-place proposal contract | A DB-only transition would recreate drift |

## 7. Constraints & trade-offs

- The runner's existing read-only repo mount plus nested read-write
  `proposals/` mount is the only file-write boundary.
- File and DB updates cannot be one distributed transaction. The helper uses
  ordered writes, compensation, and post-failure row reconciliation; unknown
  or concurrent states retain the Markdown and raise an error for drift
  review. The existing drift checker remains the final reconciliation detector.
- Deployment, LiteLLM access-group changes, Caddy reload, and service
  recreation require separate explicit approval. The staged deny rule prevents
  the generic public proxy from exposing proposal paths; no public route is
  added.

## 8. ADRs

### ADR-1 — general MCP harness namespace
- **Context:** proposals are the first remote harness tool set.
- **Decision:** name the server `mcp_harness`, with `harness_proposals_*` tools.
- **Alternatives:** `mcp_proposals`; extend `mcp_skills`.
- **Consequences:** future harness tools can be added without renaming the
  service; proposal-specific authorization remains in the runner.

### ADR-2 — caller identity only
- **Context:** family keys need different capabilities.
- **Decision:** forward the caller key and never fall back to Chuck/service
  credentials in `mcp_harness`.
- **Alternatives:** service-key fallback like older MCP servers.
- **Consequences:** direct calls without a caller identity fail closed; CLI
  admin access remains available through its existing LAN path.

## 9. Rollout plan

1. Implement and test the runner routes and confined lifecycle helper.
2. Add the MCP container and stage its LiteLLM proposed registration.
3. With explicit approval, apply the staged Caddy deny, rebuild/recreate only
   the intended services, and grant `mcp_harness` to the family MCP access
   group.
4. Exercise Admin/Chuck/Dylan/unknown/guest cases through the real MCP route;
   inspect proposal drift and service logs.
5. Roll back by removing the staged MCP registration/service and restoring the
   prior runner routes; retain the admin-key CLI path.

**Rollout status (2026-12-25):** steps 1–2, the service rebuild/recreate, and
the `family-mcp-full` grant are live and verified (live role checks + golden
comparison in the proposal's Eval section). The Caddy deny reload was
completed the same day via the Caddy 2.11.9 update + recreate
(`tier2-caddy-security-update`); public `/api/proposals*` returns 404.

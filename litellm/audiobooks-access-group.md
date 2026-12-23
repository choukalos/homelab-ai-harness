# Audiobook access model — shared `mcp_media` design

## Target architecture (deployed and live-verified 2026-12-23)

The shared `mcp_media` server exposes exactly `media_audiobook` and
`media_audiobook_upload`. The older seven `audiobook_*` tools and standalone
`mcp_audiobooks` service are not part of the new MCP surface. The two tools
use the existing per-server LiteLLM credential path; no new LiteLLM MCP server
entry is required.

Access is enforced in independent layers:

1. LiteLLM admission/access groups control which MCP servers a key can reach.
2. `mcp_media` and Filebridge resolve the forwarded credential through LiteLLM
   `/key/info`. Chuck/Dylan remain the public/family principals. Internal agent
   principals are allowed only when explicitly named in
   `AUDIOBOOK_AGENT_USERS`; the default is empty. There is no `MEDIA_USER` or
   default-user fallback, and callers cannot select an owner.
3. Filebridge independently enforces owner, audiobook/preview namespace, and
   requested job ID on every status, history, resume, recovery, and artifact
   response. Public Caddy remains exactly Chuck/Dylan-only and exposes only
   upload/artifact bytes; actions, history, status, and recovery are MCP-only.

The generic `media_*` tools reject audiobook job/path references, including
nested references and durable-ledger jobs, and recursively filter audiobook
records from generic job/queue responses even for authorized callers.

## Credential forwarding

Caller-wide `Authorization` and global `x-mcp-auth` were not sufficient for
multi-server discovery. Use LiteLLM's per-server credential header:

```text
x-mcp-mcp_media-authorization: Bearer <caller's configured LiteLLM key>
```

Skill-runner forwards only an explicit caller key. If no caller key exists, it
uses a media-only invalid credential so audiobook discovery is hidden and
audiobook calls fail closed; it does not substitute the master/Chuck key for
the audiobook identity. No static key belongs in MCP configuration or source.
Filebridge forwards the caller credential only to LiteLLM `/key/info`, never to
Matrix.

## Access-group constraints and live inventory gate

The historical inventory found `family-mcp-full` containing `mcp_media` and
four assigned key IDs, including principals beyond Chuck and Dylan. That is
not evidence of audiobook authorization. Keep the group unchanged until fresh
live identities have been enumerated and tested. Do not infer access from group
membership alone.

Do not add shared `mcp_media` to `audiobooks-family`, because that would also
expose generic media. The old group's membership and the retired standalone
service require separate authorized cleanup. Any new internal agent principal
must be verified through LiteLLM and explicitly allowlisted for its own jobs;
missing, `internal-service`, kanban, and unknown credentials remain denied.

## Deployment state and cutover gate

The targeted MCP/Caddy deployment was separately authorized and verified on
2026-12-23. No LiteLLM apply/recreate is required for this cutover, and no
access-group edit, old-service removal, commit/push, Skill Hub registration,
or real-book E2E has been performed. This document does not authorize future
LiteLLM apply/recreate, Caddy changes, access-group edits, old-service removal,
commits/pushes, Skill Hub registration, or real-book E2E; those remain separate
Chuck checkpoints. Use the sanctioned LiteLLM apply script with
snapshot/pre-validation/rollback only at Chuck's explicit checkpoint; a plain
restart is not a config reload for this build. Follow
`docs/operations/audiobook-shared-mcp-cutover.md` for the phase gates.

Rollback must restore the prior Compose/LiteLLM entries and the prior access
group membership without removing or broadening `family-mcp-full`.

# Audiobook access model — shared `mcp_media` design

## Target architecture (working tree)

The audiobook tools are registered on the existing `mcp_media` MCP server as
`audiobook_submit`, `audiobook_status`, `audiobook_history`,
`audiobook_resume`, `audiobook_preview`, `audiobook_fetch`, and
`audiobook_voices`. The retired standalone `mcp_audiobooks` service is not in
the working-tree Compose or LiteLLM configuration.

Access is enforced in two independent layers:

1. LiteLLM admission/access groups control which MCP servers a key can reach.
2. `AudiobookService` resolves the forwarded credential through LiteLLM
   `/key/info` and allows only `chuck` and `dylan`; there is no `MEDIA_USER`
   or default-user fallback. Every job, history, staged-book, and artifact
   operation is owner-scoped.

The generic `media_*` tools explicitly reject audiobook job/path references,
including nested references and durable-ledger jobs, and filter audiobook
records out of generic job/queue responses even for Chuck and Dylan.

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

## Access-group constraints

Fresh live inventory (2026-12-23): `family-mcp-full` already contains
`mcp_media` and four assigned key IDs, including principals beyond Chuck and
Dylan. Keep that group unchanged. The independent Chuck/Dylan identity check,
schema hiding, and per-job ownership guards deny those other principals;
no access-group broadening or narrowing is required for the shared target.
Do not add shared `mcp_media` to `audiobooks-family`, because that would also
expose generic media. The old `audiobooks-family` group currently contains
only `mcp_audiobooks` and the two Chuck/Dylan key IDs; it can be retired only
as part of the authorized isolated-service cutover.

## Deployment state and cutover gate

The live isolated `mcp_audiobooks` container/configuration and the existing
LiteLLM access groups were not changed by the working-tree redesign. Apply,
recreate, remove the old service, any access-group edit (not required for the
shared target), commit/push, and Skill Hub registration remain
authorization-gated. Use the sanctioned LiteLLM apply
script with snapshot/pre-validation/rollback; a plain restart is not a config
reload for this build.

Rollback for the old isolated deployment is to restore its prior Compose and
LiteLLM entries and the prior `audiobooks-family` membership only. Do not
remove or broaden `family-mcp-full` as part of audiobook rollback.

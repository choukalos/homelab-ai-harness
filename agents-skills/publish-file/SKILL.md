---
name: publish-file
description: "Publish a file from an approved source root to the blog's public drop zone (/home/chuck/data/media/public), served at https://choukalos.com/files/. Validated, atomic, size-capped. Idempotent: republishing identical content is a no-op success (report.duplicate=true); different content fails unless overwrite=true."
---

# Publish File

Publish a file from an approved source root to the blog's public drop zone (/home/chuck/data/media/public), served at https://choukalos.com/files/. Validated, atomic, size-capped.

> **Architecture note (P12-C, 2026-11-26):** the publish engine (validation,
> atomic copy, size cap, idempotent republish) now lives in the
> **mcp_filebridge** bridge — `mcp/servers/filebridge/publish_engine.py`,
> served at `POST /publish` (ai-net only, not public) and parameterized by
> the bridge registry (`filebridge.yaml` `publish_targets`). This skill is a
> **thin wrapper**: it POSTs to the bridge and passes the result through
> verbatim. There is **no local fallback** — if the bridge is down the skill
> fails with a clear error (single engine, no duplicate logic). The inputs
> and result shape below are unchanged.

## How to run

Call the `mcp_skills` MCP tool **`run_skill`** with:

- `name`: `publish_file`
- `prompt`: the user's request (auto-mapped to the `source_path` input)
- `params`: (optional) explicit input values — overrides `prompt` when provided

The call blocks until the skill completes (up to its `max_runtime`, ~60s). If it's still running when the call returns, you get a `job_id` — retrieve it with the `get_skill_job` MCP tool.

## Inputs

| Input | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| source_path | string | yes | — | Absolute path to the file to publish (must be under /home/chuck/data/media/ or /home/chuck/workspace/). |
| destination_name | string | no | — | Optional target filename (defaults to the source basename). |
| subdirectory | string | no | ai | Drop-zone subdirectory to publish into. One of: `ai`, `images`, `audio`, `video`, `tabs` (guitar tabs + lyrics from `media_transcribe_song` — slug-prefix the names, e.g. `riptide-tab.md`). **Never `files`** — the drop zone is already served at `/files/`, so it would produce a `/files/files/...` URL. |
| overwrite | boolean | no | False | Replace an existing file with the same name (default: fail on collision). |

## URL formula

The final URL is always `https://choukalos.com/files/{subdirectory}/{name}` — the subdirectory is appended to the `/files/` base, it is not the base itself.

| subdirectory | Resulting URL |
|---|---|
| `ai` (default) | `https://choukalos.com/files/ai/<name>` |
| `images` | `https://choukalos.com/files/images/<name>` |
| `audio` | `https://choukalos.com/files/audio/<name>` |
| `video` | `https://choukalos.com/files/video/<name>` |
| `tabs` | `https://choukalos.com/files/tabs/<name>` |

## Example

```
/skill:publish-file your topic or request here
```

## Related skills — screen-filmed product visuals

Deterministic capture techniques that make the software itself the visual,
complementing this skill's generative media pipeline:

- **device-frames** (`agents-skills/device-frames/`) — place a screenshot, recording,
  or live page inside a verified phone, tablet, watch, laptop, or browser frame;
  App Store-style visuals and launch-video assets.
- **photographing-software** (`agents-skills/photographing-software/`) — photoreal
  "shot through a lens" product photos of a screen, with real room light (HDRI),
  depth of field, and film finish.
- **filming-software** (`agents-skills/filming-software/`) — screen-filmed product
  films rendered frame by frame to MP4 (hard cuts, rack focus, scroll moves); the
  launch-video alternative to generated shots.

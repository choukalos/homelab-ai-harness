---
name: audiobooks
description: "Create and resume audiobooks from EPUB, MOBI, PDF, TXT, or Markdown sources through the audiobook tools on mcp_media and the authenticated Matrix bridge. Use for owner-scoped M4B artifacts fetched into the client workspace, chapter manifests, voice auditions, and Chuck/Dylan book jobs with crash recovery."
---

# audiobooks — owner-scoped books with Matrix narration

Use this skill when the user asks to turn a book into an audiobook, audition a
narrator, resume an interrupted narration, or retrieve a finished M4B/manifest.
It uses the audiobook tools on the shared `mcp_media` server, not the general
`media_*` film-pipeline tools. Only Chuck's and Dylan's LiteLLM key profiles
may call it; generic media calls cannot access audiobook jobs or artifacts.

## 1. Choose the input and voice

- Ask for the book and narration intent before submitting. Accept a local file
  under `/home/chuck/workspace` or an HTTP(S) URL. Supported sources are EPUB,
  MOBI, PDF, TXT, and Markdown; DRM/encrypted inputs are rejected. Do not read
  or log book text into chat, state, or command output.
- Call `audiobook_voices` and choose a catalog `name`. Use
  `audiobook_preview(text=..., voice=...)` for a short audition before a full
  book when narration quality matters.
- `audiobook_preview` uses Matrix `/tts`; it has no style-prompt parameter.
  A requested style is reported as unsupported, not silently applied.

## 2. Stage and submit without blocking

For a local/URL source, call:

```text
audiobook_submit(book=<path-or-URL>, voice=<catalog-name>,
  style_prompt=<optional>, max_chars=6000, retries=2, ocr=true,
  provider=xtts-v2)
```

For a remote raw-body upload, call `POST /media/pipeline/audiobook/upload`
through the authenticated Caddy/Filebridge edge with the caller's `X-Api-Key`,
`X-Book-Filename`, and optional `X-Voice`, `X-Style-Prompt`, `X-Max-Chars`,
`X-Retries`, `X-OCR`, and `X-Provider` headers. The response returns a
`job_id` immediately; poll it with `audiobook_status` or the HTTP status route.
Do not expect a staged `book_id` workflow for this remote edge.

Every submit returns a `job_id` immediately. Save it in the project/handoff
state. Do not wait for the whole book in one MCP call.

## 3. Poll, inspect, and fetch

Call `audiobook_status(job_id=..., wait_seconds=0..25)` until `done`. Inspect
the safe metadata/artifact fields, especially `audiobook`/`m4b`, `manifest`,
numeric `chapter_count` (or numeric `chapters`), `duration_s`, `cover`, and
`style_application`. Matrix payloads, chapter text, and book/preview text are
deliberately not returned. Then call:

```text
audiobook_fetch(job_id=..., artifact=m4b)
audiobook_fetch(job_id=..., artifact=manifest)
```

The returned `local_path` is under
`/home/chuck/workspace/audio-book/outputs/<user>/<job_id>/` on the client
workspace mount. Matrix host paths are not client-local paths. Use
`audiobook_history` to recover a lost job ID; never guess another user's job.

## 4. Style and resume rules

The default XTTS-v2 provider forwards `style_prompt` as metadata but returns
`style_application.supported=false` and `applied=false`. Always inspect that
object. Do not claim a style was narrated unless Matrix explicitly reports
`applied=true`; select and test a style-capable provider if that is required.
For recovery, call `audiobook_resume(job_id=..., voice=..., style_prompt=...)`
and retain the new job ID plus `resumed_from_job_id`.

## 5. Kanban and remote clients

Kanban tasks owned by Chuck or Dylan use those users' key profiles. Do not use
the kanban service key for audiobook calls; the bridge rejects it. Remote HTTP
clients must authenticate every upload/status/artifact request. The edge has
no unauthenticated file route; Caddy and Filebridge both enforce identity, and
Filebridge independently enforces ownership.

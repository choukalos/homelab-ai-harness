---
name: media-audiobook
description: "Turn an owner-supplied EPUB, MOBI, PDF, TXT, or Markdown book into an asynchronous Matrix audiobook; stage uploads, audition narration, resume jobs, recover lost IDs, and fetch owner-scoped M4B/manifest artifacts through mcp_media and Filebridge."
---

# media-audiobook

Use this skill for owner-scoped book narration through the shared `mcp_media`
server. Matrix is the only OCR/ingestion/TTS worker. Do not use generic
`media_*` job, path, history, or artifact tools as an audiobook side door.

## 1. Stage the source

Ask for the source and narration intent before submitting. A local source must
be under `/home/chuck/workspace`; HTTP(S) sources use the existing guarded
egress path. Supported formats are EPUB, MOBI, PDF, TXT, and Markdown. Never
read or log book text, chapter text, narration, prompts, private paths, or raw
upstream errors into chat or command output.

Call `media_list_voices` for the catalog, then stage one book:

```text
media_audiobook_upload(source=<local-path-or-URL>, upload_id=<bounded-retry-id>)
```

Save the returned opaque `staged_id` and `upload_id`. The response contains safe
metadata only, never a Matrix source path. For a retry, reuse `upload_id` to
retrieve the existing attempt. If status is `unknown`, query
`media_audiobook_upload(status_only=true, upload_id=...)`; an explicit new
staged attempt requires a new `upload_id`.

## 2. Submit or audition asynchronously

Submit the staged book with a bounded `submission_id`:

```text
media_audiobook(action="submit", staged_id=<staged-id>,
  submission_id=<retry-id>, voice=<catalog-name>, style_prompt=<optional>,
  max_chars=6000, retries=2, ocr=true, provider="xtts-v2")
```

For a short narration audition, use `action="preview"` with `text`, `voice`,
and `submission_id`. Preview style text is Thor metadata only: Matrix `/tts`
does not accept `style_prompt`, and it is not forwarded. Submission style is
metadata too; never claim audible styling unless `style_application` explicitly
reports `applied=true`.

Resume an existing owner-scoped audiobook with `action="resume"`,
`resume_job_id`, and a `submission_id`. Every submission returns immediately;
save the returned `job_id` and poll instead of waiting for the whole book.

## 3. Poll, recover, and fetch

Use `media_audiobook(action="status", ...)` with exactly one of `job_id`,
`upload_id`, or `submission_id` (`wait_seconds` is capped at 25). Use
`action="history"` for the caller's own path-free history. If a response was
lost, reconcile by the original `submission_id`; do not POST again with an
uncertain retry key. An explicit new submission ID may be used only after the
old tag has been reconciled.

When the job is `done`, fetch through the owner-checked edge:

```text
media_audiobook(action="fetch", job_id=<job-id>, artifact="m4b")
media_audiobook(action="fetch", job_id=<job-id>, artifact="manifest")
```

The returned `local_path` is beneath the caller's local audiobook output
directory. Matrix host paths and signed public book URLs are not client-local
artifact locations.

## Identity and safety

Only verified Chuck/Dylan keys and explicitly configured, authorized internal
agent principals may use the audiobook tools, always for their own jobs. Missing,
internal-service, kanban, and unknown credentials fail closed; there is no
default-user fallback and callers cannot select an owner. Public Caddy remains
Chuck/Dylan-only and exposes only upload/artifact bytes. Actions, status,
history, and recovery are MCP-only.

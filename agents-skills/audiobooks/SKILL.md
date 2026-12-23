---
name: audiobooks
description: "Deprecated wrapper for the owner-scoped audiobook workflow. Use the media-audiobook skill and the media_audiobook/media_audiobook_upload tools on mcp_media."
---

# audiobooks (deprecated wrapper)

This wrapper is retained only as a migration pointer. Use
`agents-skills/media-audiobook/SKILL.md` and the two tools
`media_audiobook` and `media_audiobook_upload` on the shared `mcp_media`
server. The former seven `audiobook_*` tools and direct raw-body submission
workflow are retired from the MCP surface.

Matrix remains the OCR/ingestion/TTS worker. Owner scoping, crash recovery,
style-metadata rules, and artifact handling are defined by the media-audiobook
skill; do not follow the old tool names or public status routes.

# Matrix audiobook contract — measured 2026-12-22

Read this when debugging a narration result or resume. These are observations
from the LAN-only Matrix pipeline, not a claim that a style-capable TTS provider
has been selected.

- Historical Matrix worker observation (not an approved shared-tool route):
  `POST /audiobook/upload` accepted multipart field `file` plus `voice`,
  `style_prompt`, `max_chars`, `retries`, `ocr`, `provider`, `user`, and
  `client`; it returns `job_id` asynchronously. Source-confirmed limits are
  `max_chars=20..100000`, `retries=0..2`, and `style_prompt` at most 2000
  characters without NUL; supported suffixes are EPUB, MOBI, PDF, TXT, and MD.
  Shared Filebridge/media tooling retires this route; use Filebridge staged
  intake followed by canonical `POST /audiobook` instead.
- `POST /audiobook` accepts `resume_job_id` instead of a new source for resume.
- `GET /jobs/{job_id}` returns `flow`, `user`, `client`, `payload`, `status`,
  and `output`. `GET /jobs?user=...&flow=audiobook` is the durable ledger.
  Single-job responses may include both `id` and an explicit `job_id: null`;
  clients must normalize the null to `id` rather than using `setdefault`.
- A done audiobook output contains `audiobook` and `m4b` paths,
  `manifest`, `provider`, `style_application`, `chapters`,
  `chapter_markers`, `duration_s`, `resumed_chapters`, `cover`,
  `cover_embedded`, and `local_output`.
- `GET /files/<job_id>/<filename>` downloads an artifact. The bridge accepts
  only paths under `/home/chuck/data/comfyui/run/media_jobs/` (or the equivalent
  relative `media_jobs/...` form), converts them to Matrix's job-relative URL,
  and streams them to the client workspace.
- `POST /tts` accepts `text`, `voice`, `user`, and `client`, but not
  `style_prompt`; use it only for short previews.
- The authoritative Matrix source/docs are in workstation `origin/main` at
  `d79382d` (audiobook commits `bb3dc94` and `9b4b490`); the remote-tracking
  ref was stale. This verifies source provenance, not the deployed image identity.
- The synthetic probe jobs inspected on 2026-12-23 are owned by
  `todo2-probe`, not `chuck`/`dylan`; they are contract fixtures, not valid
  owner-scoped bridge E2E fixtures.
- Synthetic job `1068045917ed` (default voice) and `466de4cccb26`
  (`voice=narrator_f`, `style_prompt="calm, slow narration"`) both completed.
  The second returned a 6.503-second M4B and this style result:
  `supported=false`, `applied=false`, `status=unsupported`; XTTS-v2 preserved
  the requested text as metadata but did not narrate with it.

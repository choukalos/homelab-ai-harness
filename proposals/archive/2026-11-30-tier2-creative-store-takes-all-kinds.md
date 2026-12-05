# Creative project store: allow root `takes.json` + `state.json` asset paths for all kinds

- slug: tier2-creative-store-takes-all-kinds
- date: 2026-11-30
- status: applied
- tier: 2
- target user: chuck
- source: M1 smoke-run closeout (2026-11-30) — `docs/creative-studio/smoke-run-closeout.md` (retired from repo root 2026-12-05)
  (takes.json note) + the 400 observed when registering the M1 takes backfill

## ⚠️ Work host: MATRIX (192.168.4.55), not thor
The pipeline server (API `:8189`) source lives on matrix (under
`/home/chuck/data/comfyui/` — **exact path TBD, verify first**); it is not in
this repo. `mcp_media` on thor is a thin proxy to matrix:8189. Companion
thor-side work already landed: the comic-book skill's takes.json convention
(commit `dba886f`) and `creative_spend.py` client-tag variant matching
(commit `575ac67`).

## What
- **Allow the project-root `takes.json` (and `state.json`) as registrable
  asset paths for every project kind.** Today the per-kind asset-path
  validation for kind `comic` rejects them:
  `400: path for kind 'comic' must be under one of: characters,
  art-direction, panels, pages, exports` — even though the store
  **auto-creates** a root `takes.json` for the project (it exists as `{}` in
  the M1 project store on the NAS). Kind `film` allows the root `takes.json`
  (documented in the pipeline contract: `media_project_asset(slug,
  "takes.json", <local file>)`); the fix is to make the durable-record paths
  kind-agnostic (or at least add them for `comic`, `story`, `album`, `art`,
  `presentation`).
- **Scope note:** only the two durable-record files at the project root —
  not a general loosening of the per-kind content-prefix rules (those exist
  so content lands in the right tree).

## Why (evidence)
- M1 smoke run (task #26, 2026-11-29): the store auto-created
  `takes.json` = `{}`; the run's 104 GPU job IDs (39 units) were never
  recorded in the store (the skill had no takes convention at the time —
  since fixed), and the reconstructed backfill
  (`docs/creative-studio/m1-smoke-run-takes-backfill.json`, cost totals
  $0.1188) could only be saved repo-durable because the store refused the
  write (the 400 above, observed 2026-11-30).
- The new comic-book skill convention (media-film F5 pattern: mirror the
  full `takes.json` via `media_project_asset` after each registration, and
  keep `state.json` in the store) is **unenforceable for comic projects**
  until the store accepts these paths — the next comic run would repeat the
  M1 gap.
- `state.json` (the crash-proofing state file) has the same gap: the M1 run
  never synced it to the NAS, so job IDs lived only on the executor.

## Risk + rollback
Low-medium — a per-kind asset-path validation change in the pipeline project
store (matrix). Add the two root paths to the allowed set for all kinds;
existing projects are unaffected (the files either exist as `{}` or don't).
Test with a `qa_*` comic project: register `takes.json` + `state.json`
(expect success + `nas_sync` ok). Rollback = revert the pipeline server on
matrix (keep the running image/config until the new one is verified).
**Timing: restart the pipeline only when the GPU queue is idle** — the M3
video run (task #27) was in production at drafting; a mid-run restart kills
in-flight I2V jobs.

## Files touched
- Pipeline server source on matrix (project-store asset validation — TBD,
  verify location under `/home/chuck/data/comfyui/`)
- `agents-skills/media-film/references/pipeline-contract.md` (thor-side,
  after the change lands — document the kind-agnostic durable-record paths)

## Applied (2026-12-04)
- **Matrix change landed + verified live from thor (2026-12-04 ~02:07Z):**
  the M1 failure case now passes — `media_project_asset(
  static_saints_comic, takes.json, <backfill>)` → 200 `{path: ...
  /media_projects/static_saints_comic/takes.json, size: 28166}` (kind
  `comic` accepts the root `takes.json`). Regression: `bogus/x.json` for
  kind `comic` → 400 with the same per-kind prefix error (characters,
  art-direction, panels, pages, exports) — content-prefix rules
  unchanged.
- **Thor-side follow-ups closed (commit `0f285e3`):**
  - M1 backfill registered into the store — the 104 job IDs (39 units,
    cost totals $0.1188) are now NAS-durable: `media_project_sync` ok
    (pending: false, 49 files); NAS copy at `/mnt/lego-media-store/
    creative-studio/projects/static_saints_comic/takes.json` md5-matches
    the repo backfill (`ecd4a4b4...`).
  - `agents-skills/media-film/references/pipeline-contract.md` +
    `mcp/servers/media/README.md` document the kind-agnostic
    durable-record paths.
  - Handoff doc removed after matrix completion (`docs/
    matrix_creative_store_takes_all_kinds_handoff.md`).
- The comic-book skill's Verification item (`state.json` + `takes.json`
  registered in the project store) is now enforceable for comic projects.
- DB row transitioned open -> accepted -> applied via `cli/proposals.sh`
  (2026-12-04).

---
_Drafted 2026-11-30 (pi, thor) from the M1 smoke-run closeout. Applied
2026-12-04 (matrix change verified live; thor-side follow-ups closed in
commit `0f285e3`)._

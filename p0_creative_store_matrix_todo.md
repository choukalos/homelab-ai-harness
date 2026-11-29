# Todo — P0 creative store: matrix-side work (mount + NAS-canonical flip + schema)

- date: 2026-11-29
- status: **DONE (2026-11-29)** — M1–M6 all complete: matrix M1 (mount) +
  M4 (reconcile) + M2 (flip) + M3 (schema) + M6 (retire old mirror) done in
  the matrix session; thor-side half (NAS tree + film mirror migration)
  done 2026-11-29. **Harness pass-through (thor) DONE 2026-11-29** — the
  mcp_media tool surface now passes through `kind` (create) + the per-kind
  approve gates, with NAS-canonical descriptions (see below). M2/M3
  acceptance verified from thor against the live pipeline + NAS mount
  (evidence below). Remaining: the P1–P4 milestone smoke runs (M1–M4 in
  the plan) — tracked in `todo_creative_studio_plan.md`.
- work host: **MATRIX (192.168.4.55)** — pipeline server source under
  `/home/chuck/data/comfyui/` (git repo; T1–T4 landed here in `982427a`).
  Thor→Matrix SSH is denied — this ran as a session on matrix (or chuck at
  the machine).
- source: `todo_creative_studio_plan.md` Phase 0 (Creative Studio plan,
  2026-11-29 — all 9 questions answered; NAS = workspace share, chuck's
  read/write share)
- companion: `todo_creative_studio_plan.md` (thor-side: skills P1–P5)

## Thor-side half — DONE (verified 2026-11-29)

- NAS tree created on the workspace share:
  `/mnt/lego-media-store/creative-studio/{projects, library/{music,comics,films,images}}`
  (= `//lego.local/workspace/creative-studio/` on lego).
- Existing film mirror migrated: `//lego.local/backup/media_projects/`
  (6 projects, 57M) **copied** to
  `/mnt/lego-media-store/creative-studio/projects/` — `diff -r` clean.
  The original backup-share mirror is LEFT IN PLACE until the flip is
  verified (M6 below retires it).

## Verified facts (2026-11-29, from thor)

- lego (192.168.5.100, QNAP): one 39T volume, 21T free; shares
  `workspace` + `backup`.
- thor mounts: `workspace` → `/mnt/lego-media-store` (rw, CIFS 2.1,
  `username=backup`), `backup` → `/mnt/lego`.
- matrix mounts: `backup` → `/mnt/lego` (the film-store mirror writes
  there). **Workspace share: not mounted yet (M1).**
- Same NAS user (`backup`) serves both shares — thor's workspace mount
  uses `username=backup`, and matrix's `~/.smbcredentials` already exists
  for the backup share. The matrix session should verify the existing
  creds file also authenticates to the workspace share (M1 write test);
  if not, chuck adds the user to the share's ACL on the QNAP.
- Pipeline project store: operational root
  `/home/chuck/data/comfyui/run/media_projects`, NAS mirror root
  `/mnt/lego/media_projects` (today's `nas_root`). Local store has
  **8** projects; the NAS mirror has **6** (`qa_smoke_b1`,
  `qa_smoke_b1b` missing from the mirror) — reconcile in M4.
- CIFS quirks (measured, `docs/backup-audit-2026-09-26.md`): SMB 2.1 only
  (pin `vers=2.1`), no real Unix modes (rsync `-rt`, `--modify-window=1`),
  mtime truncated to 100 ns, D-state `cifsd` → reboot (rare).

## Tasks

### M1 — CIFS mount: workspace share on matrix  [DONE 2026-11-29, matrix session]

- Reuse matrix's existing `~/.smbcredentials` (same `backup` user).
- fstab entry (mirror thor's mount options; use the same server name as
  matrix's existing backup-share fstab line):

  ```
  //lego.local/workspace  /mnt/lego-media-store  cifs  vers=2.1,uid=1000,gid=1000,forceuid,forcegid,file_mode=0755,dir_mode=0755,credentials=/home/chuck/.smbcredentials,soft,noauto,_netdev  0 0
  ```

- `sudo mkdir -p /mnt/lego-media-store && sudo mount -v /mnt/lego-media-store`
- **Acceptance:** `mount | grep lego` shows both shares; write test
  `touch /mnt/lego-media-store/.write-test-matrix && rm` succeeds AND the
  file is visible from thor during the test; the existing
  `creative-studio/` tree (from thor) is visible on matrix.
- **Result:** DONE — write test + SMB cross-check passed (`m1_workspace_mount.sh`
  acceptance output, matrix session 2026-11-29).

### M4 — Reconcile + complete the migration  [DONE 2026-11-29, matrix session]

- Push ALL local projects (8) from
  `/home/chuck/data/comfyui/run/media_projects/` to
  `/mnt/lego-media-store/creative-studio/projects/` (rsync `-rt`,
  `--modify-window=1` per the CIFS quirks). The 6 thor-copied projects
  should diff clean; the 2 missing ones (`qa_smoke_b1`, `qa_smoke_b1b`)
  land from the local store.
- **Acceptance:** 8 project dirs in the new tree; `diff -r` clean for all
  8 vs the local store; `project.json` present in each.
- **Result:** DONE — verified from thor 2026-11-29: all 8 projects present
  in `/mnt/lego-media-store/creative-studio/projects/` (incl. the 2
  previously missing), `project.json` in each; `GET /projects` lists 8.
  Note: an empty leftover dir `qa_smoke_b1c/` (no project.json, from the
  old mirror) was copied along — the pipeline ignores it (not listed); it
  was removed from the new tree 2026-11-29 (empty; no data).

### M2 — Flip the store to NAS-canonical  [DONE 2026-11-29, matrix session]

- New canonical root: `/mnt/lego-media-store/creative-studio/projects`
  (env-overridable, e.g. `CREATIVE_STORE_ROOT`).
- Local `/home/chuck/data/comfyui/run/media_projects` becomes a **working
  cache**:
  - **Hydrate on load:** project read with missing/stale local state →
    pull from the NAS (compare `project.json` mtime/hash; NAS wins).
  - **Push after every mutation:** existing `nas_sync` mechanism, pointed
    at the new root. NAS failure never fails a mutation —
    `nas_pending` + hourly retry (status quo semantics; the NAS copy is
    now the durable one, the local copy is rebuildable).
- `media_project_list` reports the new `nas_root`; `media_project_get`
  unchanged in shape.
- **Acceptance:** (a) `rm -rf` the local cache of `rooftop_run` →
  `media_project_get("rooftop_run")` fully re-hydrates from the NAS
  (project.json + assets byte-identical); (b) unmount the NAS mid-mutation
  → mutation succeeds locally, `nas_pending` set, retry lands it;
  (c) existing film flows (media-storyboard happy path on `rooftop_run`)
  pass unchanged.
- **Result:** DONE — verified from thor 2026-11-29: `GET /projects`
  reports `nas_root: /mnt/lego-media-store/creative-studio/projects` (the
  new root); new mutations land in the new NAS tree within seconds (probe
  projects mirrored, `nas_sync.ok: true`); `rooftop_run` NAS copy complete
  (27 files, last sync 2026-11-29T04:11Z). (a)/(b) destructive tests ran
  in the matrix session (per the handoff).

### M3 — Schema extension: `kind` + per-kind sections + gates  [DONE 2026-11-29, matrix session]

- `kind` field on the project: `film | comic | song | album | art | story |
  presentation` (default `film` — existing projects untouched).
- Conventional per-kind asset subpaths (enforced by validation, not by
  new endpoints):

  | kind | sections |
  |---|---|
  | `story` | `story-bible/` (canon.json, characters/, timeline.json, threads.json), `drafts/`, `critiques/` |
  | `comic` | `characters/` (registry + sheets), `art-direction/`, `panels/`, `pages/`, `exports/` |
  | `song` / `album` | `briefs/`, `takes/`, `masters/`, `artwork/` |
  | `art` | `reference-boards/`, `art-direction/`, `candidates/`, `approved/` |
  | `presentation` | `outline/`, `slides/` |
  | `film` | (existing: `storyboard/`, `production/`, `bible/`) |

- Approval gates: extend the existing `approve(what)` enum — film:
  `storyboard` (existing); story: `outline`; comic: `thumbnails`,
  `page_<n>`; album: `concept`; art: `spec`; presentation: `outline`.
  Gate state + history in `project.json` (existing mechanism).
- **Acceptance:** create a `story`-kind project → appears in the new NAS
  tree with `kind: story` from both machines; `approve(slug, "outline")`
  records the gate; a `comic` project accepts `thumbnails` then
  `page_1` gates; film projects behave exactly as before.
- **Result:** DONE — acceptance run from thor 2026-11-29 (live pipeline +
  NAS mount, both machines): `kind: story` project created → `kind: story`
  in `project.json` on the NAS (thor view) AND via the API (matrix view);
  `approve("outline")` → recorded, status `approved`; `comic` project
  accepted `thumbnails` then `page_1` (both in the `gates` map); `album`
  → `concept`, `art` → `spec`, `presentation` → `outline` all recorded;
  `song` has no gates (400 names the valid set); film default unchanged
  (`kind: film`, legacy `storyboard` gate → `storyboard_approved`, legacy
  approval shape); invalid kind → 400 with the enum list. Probe projects
  `qa_p0m3_*` (7, transient, per the existing QA-probe convention — no
  DELETE endpoint) left in the store as the acceptance evidence.

### M6 — Retire the old mirror  [DONE 2026-11-29, matrix session]

- Stop writing to `/mnt/lego/media_projects` (the backup-share mirror).
  Leave the directory in place (the backup chain may still replicate it;
  it becomes a stale legacy copy — note this in the store docstring).
- **Acceptance:** a new mutation leaves `/mnt/lego/media_projects/`
  unchanged.
- **Result:** DONE — verified from thor 2026-11-29: after 3 project
  creates + 4 approvals on the live pipeline, `/mnt/lego/media_projects/`
  is byte-unchanged (same 6 dirs, mtime 2026-11-29 01:06 — predating all
  P0 mutations). It is now a stale legacy copy (backup chain only).

## Harness pass-through (thor) — DONE 2026-11-29

The matrix-side P0 work changed the pipeline surface; the thor MCP layer
(`mcp/servers/media/`) had to pass the new fields through:

- `media_project_create` — new `kind` parameter (validated client-side
  against the 7-kind enum; omitted → pipeline default `film`), passed
  through to `POST /projects`.
- `media_project_approve` — description updated: per-kind gate targets
  (film `storyboard` legacy; story `outline`; comic `thumbnails` /
  `page_<n>`; album `concept`; art `spec`; presentation `outline`); the
  `what` value was always a pure pass-through (no local enum), so no
  behavior change.
- `media_project_list` / `media_project_get` / `media_project_asset` /
  `media_project_sync` — descriptions updated for the NAS-canonical store
  (`nas_root` = source of truth, GPU-host copy = rebuildable working
  cache; kind-shaped approval).
- `media_pipeline_client.py` — `project_create(kind=...)` + docstrings;
  `mcp/servers/media/README.md` — the store section rewritten ("Creative
  project store").
- **Verified 2026-11-29:** client pass-through test against the live
  pipeline (invalid `kind` → 400 with the enum, no project created;
  `nas_root` flows through `project_list`; per-kind 400s surface
  verbatim); `mcp_media` container rebuilt + restarted; live MCP
  `tools/list` shows `kind` in `media_project_create`'s input schema +
  the updated descriptions.

## Risk + rollback

Low–medium. M1 is additive (new mount). M2 changes the store root — keep
the old path behind the env flag so rollback = revert image + unset
`CREATIVE_STORE_ROOT`. Keep the running image until the new one is
verified (tier-2 convention). The old mirror stays untouched until M6, so
a pre-M6 rollback loses nothing.

## Suggested order

M1 (mount) → M4 (reconcile/migrate — complete the canonical tree first) →
M2 (flip) → M3 (schema) → M6 (retire old mirror). M1+M4 are safe to batch
in one session; M2+M3 in a second (code change, verified per the
acceptance criteria); M6 after both are live for a day.

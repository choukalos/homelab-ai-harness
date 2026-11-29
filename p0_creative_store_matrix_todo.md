# Todo — P0 creative store: matrix-side work (mount + NAS-canonical flip + schema)

- date: 2026-11-29
- status: **IN PROGRESS — thor-side half DONE (2026-11-29); matrix M1
  (mount) DONE 2026-11-29 (write test + SMB cross-check verified on
  matrix); next: M4 reconcile → M2 flip → M3 schema → M6 retire**
- work host: **MATRIX (192.168.4.55)** — pipeline server source under
  `/home/chuck/data/comfyui/` (git repo; T1–T4 landed here in `982427a`).
  Thor→Matrix SSH is denied — this runs as a session on matrix (or chuck at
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

### M1 — CIFS mount: workspace share on matrix  [one-time, sudo]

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

### M4 — Reconcile + complete the migration  [data first, before the flip]

- Push ALL local projects (8) from
  `/home/chuck/data/comfyui/run/media_projects/` to
  `/mnt/lego-media-store/creative-studio/projects/` (rsync `-rt`,
  `--modify-window=1` per the CIFS quirks). The 6 thor-copied projects
  should diff clean; the 2 missing ones (`qa_smoke_b1`, `qa_smoke_b1b`)
  land from the local store.
- **Acceptance:** 8 project dirs in the new tree; `diff -r` clean for all
  8 vs the local store; `project.json` present in each.

### M2 — Flip the store to NAS-canonical  [the core change]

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

### M3 — Schema extension: `kind` + per-kind sections + gates  [additive]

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

### M6 — Retire the old mirror  [after M2/M3 verified]

- Stop writing to `/mnt/lego/media_projects` (the backup-share mirror).
  Leave the directory in place (the backup chain may still replicate it;
  it becomes a stale legacy copy — note this in the store docstring).
- **Acceptance:** a new mutation leaves `/mnt/lego/media_projects/`
  unchanged.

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

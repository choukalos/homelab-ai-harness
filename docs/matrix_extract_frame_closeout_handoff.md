# matrix handoff: `/extract_frame` submit-validation — git closeout (push + merge gate)

> **STATUS: RESOLVED 2026-12-01.** Step 1 done (branch pushed to the
> workstation origin) and Step 2 done (merged to workstation `main` as
> `5f0a89f`, `--no-ff`, exact message from Step 2). Verified from thor via
> `git ls-remote` on `choukalos/homelab-ai-workstation`: `main` = `5f0a89f`,
> `extract-frame-submit-validation` = `814a80e`. The only open item was a
> **cross-repo misunderstanding** (see the correction below) — no further
> matrix work remains.
>
> **⚠️ CORRECTION (2026-12-01, thor):** this handoff originally said
> `git pull origin main` would "pick up thor-side doc commits" and that
> origin was "the same as thor's". **Wrong: matrix's repo is
> `choukalos/homelab-ai-workstation` — a DIFFERENT GitHub repo from thor's
> `choukalos/homelab-ai-harness`.** The thor-side doc commits (proposal
> closeout `c271cdf`, media README `06bdbaf`, this handoff `36df0de`) live
> in homelab-ai-harness and were **never expected on the workstation's
> main** — they are not a dependency for the merge. The matrix agent's
> report ("thor-side doc commits expected on origin/main were not there")
> was this confusion, not a missing push.
>
> **Work host: MATRIX (192.168.4.55).** Self-contained: the deploy itself is
> DONE and verified (see §1) — this handoff is only the remaining git
> closeout. Run the steps below on matrix, either by hand or by handing this
> file to a matrix pi session (thor launcher: `scripts/matrix-agent-launch.sh`
> with this file's content as the prompt).
>
> **Origin:** `proposals/archive/2026-11-30-tier1-extract-frame-param-validation.md`
> (homelab repo) + the 2026-12-01 02:03 thor session (deploy launcher; log
> `/tmp/matrix-deploy-20261201b.log` on thor, exit 0).
>
> **Why this exists:** the running `media_pipeline` container was built from
> the **local-only branch `extract-frame-submit-validation` (814a80e)** on
> matrix. `main` does NOT contain the fix. A future
> `model-manager rebuild media-pipeline` from a clean `main` checkout would
> silently ship an image **without** the submit-validation. The merge makes
> `main` match what is running.

---

## 1. State already landed (verified 2026-12-01 — do not redo)

- `media-pipeline/server.py` carries `validate_extract_frame_payload()`,
  called from `POST /extract_frame` before job creation: exactly one of
  `frame`/`time`/`positions`/`n`; `frame`/`n` int or base-10-int string (bool
  rejected); `time` JSON number only; `positions` a list of exactly
  `first`/`middle`/`last`; violations → HTTP 400 JSON detail. Bad `frame`
  returns exactly:
  `frame must be an int frame index - use positions: ["last"] for named frames`.
- Deployed 2026-12-01 ~02:41Z: image rebuilt from branch 814a80e, container
  recreated after the GPU queue drained (gate PASS 02:40:57Z,
  `gpu_locked=false`, no running/queued).
- 4-case live verification passed (source
  `media_jobs/9dfe734ec1c4/seg_001.mp4`):
  | Case | Result |
  |---|---|
  | `frame: "last"` (bug case) | **400** + the exact hint ✓ |
  | `frame: 5` | job `04f3a0d0f9ba` → done, `frame_00005.png` ✓ |
  | `positions: ["last"]` | job `0fea46dda56a` → done (clamped 100 ms pre-end) ✓ |
  | `n: 3` | job `4fb0b90f5c50` → done, 3 PNGs ✓ |
- Live container `/app/server.py` md5 matches the new image; `/health` ok.
- **Note:** two branches implemented this proposal. The looser
  `stage/extract-frame-400-validation` (d2bbeb7 — accepts `time` strings and
  bool `frame`) was NOT deployed. 814a80e matches the spec exactly and is
  what is running.

## 2. Work

### Step 0 — sanity (read-only)

```
cd /home/chuck/homelab
git status -sb                      # expect: on extract-frame-submit-validation, clean tree
git remote -v                       # expect: origin = choukalos/homelab-ai-workstation
                                    # (matrix's OWN repo — NOT thor's homelab-ai-harness)
git log --oneline -3
curl -s -m 5 http://192.168.4.55:8189/health | python3 -m json.tool | head -5   # expect: ok
```

If the working tree is dirty or the checked-out branch is not
`extract-frame-submit-validation`: **stop and report** — do not proceed.

### Step 1 — push the branch (safe; do it)

```
git push origin extract-frame-submit-validation
```

### Step 2 — merge to main (GATE — chuck's explicit call)

The deploy is approved and verified; this step only makes `main` durable.
**Recommended, but run it only when chuck says go.** No image rebuild or
restart is needed — the running code is byte-identical to what the merge
lands (md5-verified at deploy time).

```
git checkout main
git pull origin main                # sync matrix's own main (homelab-ai-workstation) —
                                    # thor-side doc commits are in a DIFFERENT repo
                                    # (homelab-ai-harness) and are NOT a dependency
git merge --no-ff extract-frame-submit-validation \
  -m "media-pipeline: /extract_frame submit-time validation (proposal tier1-extract-frame-param-validation)"
git push origin main
```

Rollback (only if something is wrong after the merge):
`git revert -m 1 <merge-sha> && git push origin main` — then rebuild the
image from main (`model-manager rebuild media-pipeline`) when the GPU queue
is idle.

### Step 3 — optional cleanup (report, don't act)

- `stage/extract-frame-400-validation` (d2bbeb7) is superseded by 814a80e.
  Check whether it is pushed (`git ls-remote --heads origin | grep stage`);
  if local-only, it can be deleted (`git branch -D`) — otherwise leave it and
  note it.
- `/home/chuck/data/comfyui/EXTRACT_FRAME_VALIDATION_PATCH.md` references the
  stage variant and is now stale (the source is in the homelab repo, not
  under `/home/chuck/data/comfyui/`). Leave it; just note it in the report.

### Step 4 — report

Exact push sha, merge sha (or "gate not invoked"), `git log --oneline -3` on
main, `/health` output, and any surprises. No secrets in the report.

## 3. Constraints

- **Do NOT touch the running `media_pipeline` container** — no rebuild, no
  restart, no config change. The code is already live; this is a git-only
  closeout.
- Never restart the pipeline while jobs are running or queued.
- No force-push; no deleting branches you don't own or that the runner
  tracks.
- No secrets in the report or in any commit.

## 4. Thor-side follow-ups (already done — for the record)

All of these live in **`choukalos/homelab-ai-harness`** (thor's repo — a
different GitHub repo from matrix's `homelab-ai-workstation`); they are
recorded here only and were never expected on the workstation's main:

- `proposals/2026-11-30-tier1-extract-frame-param-validation.md` → status
  `applied` (markdown + MySQL row agree), moved to `proposals/archive/`,
  applied+verified note added.
- `mcp/servers/media/README.md`: the `media_extract_frame` row now says
  "deployed 2026-12-01" (was "staged, not yet deployed").
- `proposals/README.md` Current state refreshed (2026-12-01): tier1 0 open.
- Thor pushed all three commits to its own origin/main (`36df0de`,
  verified via `git ls-remote`). No pull needed on matrix for any of it.

# Creative Studio Smoke Run: M2 closeout + M1/M3/M4 watch

> **RETIRED 2026-12-05** — was `todo_creative_studio_closeout.md` (repo
> root). The checklist is CLOSED (all four milestones verified); kept as the
> durable closeout-evidence record.

- date: 2026-11-29 (M1 verified 2026-11-30; M3/M4 + smoke run closed
  2026-12-05)
- status: **SMOKE RUN COMPLETE — all four milestones verified (M2 2026-11-29,
  M1 + M3 2026-11-30, M4 2026-12-05 — evidence below)**. M3's creative
  verdict is NOT ACCEPTED (chuck) — the run proved the plumbing; the
  creative-layer gaps are codified into the skills (see Notes +
  `agents-skills/creative-studio/SKILL.md`). Gates were pre-approved by
  chuck 2026-11-29 (the gate is exercised — artifact + recorded approval —
  but no human stop).
- serves: `org/homelab/O1-KR1` (content output)
- related: `smoke-run-plan.md` (the plan — v12),
  `scripts/creative_spend.py` (per-milestone spend report),
  kanban project 13 "Creative Studio Smoke" (constraints = authoritative)

## M2 closeout (task #25 — STATIC SAINTS short story)

Task #25 reached `done` 2026-11-29; closeout verified 2026-11-29 ~19:10 UTC
(evidence below). Remaining: chuck's sign-off on the two flagged notes
(QA-row fields, library archive convention).

- [x] **Verify the run** — task state `done` (kanban DB, branch
      `task/25`, last_commit 3b87ff0), board 0 needs-attention; QA sessions
      ran (22 qa-role matrix-coder calls, $0.74). NOTE: the tasks row has
      `qa_rounds=0` / `resolution=null` — media tasks may not record the
      resolution field; chuck to confirm that's expected.
- [x] **Verify the gate was exercised** — `project.json` (NAS) gates:
      concept approved by chuck (alternates B/C rejected); outline approved
      16:09:58Z "chuck (pre-approval) — chuck pre-approved smoke-run gates
      2026-11-29"; continuity 17:38:29Z ("G4: validator clean 141 checks +
      critic continuity pass CLEAN"); handoff 17:38:29Z ("G5: production
      handoff"). Assets registered (concepts, outline, scenes, bible) and
      synced to the NAS.
- [x] **Verify the production chain** — drafts/ on the NAS: ch01.md (13.7 KB
      first draft) → per-act chunks (the degraded-writer pattern) → v2
      revisions → final-story.md (2,161 words, in the 2–3k target);
      critiques/ch01.md (independent matrix-coder critique) +
      continuity-report.md (validator clean, 141 checks); story bible on
      the NAS (`story-bible/story-bible.md` 3,738 words + world.md).
- [x] **Verify publish** — live at `https://choukalos.com/files/smoke-test/story/`
      (the task used `story/`, not the checklist's `m2-story/`): static-
      saints.md 200/11,995 B (exact match vs final-story.md), story-bible.md
      200/21,151 B, continuity-report.md 200/5,972 B; blog post committed
      (homelab-blog e8ba369) + deployed (200 at /lab/smoke-test-static-
      saints-a-short-story-through-the-story-studio-pipeline/).
- [x] **Verify archive** — `project.json` status = `complete_published`;
      canonical artifacts in the NAS project store, published copies in the
      drop zone + blog. NOTE: `creative-studio/library/` (comics/images/
      music/films) holds no story artifact — library appears to be for
      media outputs; chuck to confirm stories don't belong there (M1's
      comic will land in library/comics).
- [x] **Spend line** — task 25 attributable: $5.1676 (task) + $0.7440 (qa)
      = **$5.9116** (owner chuck; matrix-coder). Project 13 total in the
      window: $19.1670 (incl. M1 $6.786 + project-level grooming $6.4592).
- [x] **Plan status** — `smoke-run-plan.md` v10: M2 DONE +
      evidence (outline gate exercised, matrix-coder critique, clean
      continuity report, story bible on the NAS, published + deployed).
- [x] **Record lessons back** — degraded-writer time-boxed-chunk protocol
      codified in the story-studio skill (commit beb3629); creative-
      regression harness built + baselined (da0cb8a).

## M1 / M3 / M4 (tasks #26 / #27 / #28 — same closeout, per milestone)

Each: verify run + gate + production + publish
(`https://choukalos.com/files/smoke-test/<milestone>/`) + archive + spend
line + plan status, per the M2 checklist above.

- [x] **M1 comic (task #26)** — verified 2026-11-30 ~00:45 UTC:
      - **Run** — kanban state `done` (branch `task/26`, last_commit 9e17f62,
        1 QA round, `resolution=null`); board 0 needs-attention. The commit
        lives on the executor (task branches push at deploy, not mid-task —
        not on origin, not visible from thor).
      - **Gate** — `project.json` (NAS) `approval.gates`: **thumbnails**
        18:01:44Z + **page_1..page_5** 22:16–22:19Z, all recorded with
        "chuck pre-approved smoke-run gates 2026-11-29" (page gates carry
        vision-QC notes: lettered page + cross-panel montage CLEAN; P5-3
        distant-figure minor drift accepted). `GATE_REVIEW.md` (4,889 B)
        registered + synced. Pre-gate GPU spend = 4 character sheets only;
        thumbnails are local PIL (free).
      - **Production** — NAS store: 4 character sheets (voss/ada/cleaner/
        saint v1), 5 thumbnail pages + `thumbs-spec.json` +
        `visual-bible.md` (locked gritty-90s style + deterministic
        `comic_style.py gritty90s` post-pass), 24 lettered panels
        (6/6/6/6/4), 5 lettered pages P1–P5, exports `static-saints-comic.pdf`
        (3,672,113 B) + `.cbz` (36,181,596 B); `nas_sync` ok (49 files,
        22:30:24Z). NOTE: `takes.json` is an empty dict — job IDs were not
        recorded there (minor gap; the GPU jobs are also no longer in the
        ledger — it is capped at the 50 most recent, all taken by M3's jobs).
      - **Publish** — live at `https://choukalos.com/files/smoke-test/comic/`
        (the task used `comic/`, not the checklist's `m1-comic/` — same
        pattern as M2's `story/`): page-01..05.png + pdf + cbz, all sizes
        exact-match vs the NAS exports.
      - **Blog** — committed (homelab-blog `14bb73c`, clean tree) + live at
        `/lab/smoke-test-static-saints-a-5-page-comic-through-the-comic-
        book-pipeline/` (200, 8,025 B; listed on the /lab/ index).
      - **Archive** — `creative-studio/library/comics/static-saints/` holds
        all 5 pages + pdf + cbz (sizes match). `project.json` status =
        `approved` (vs M2's `complete_published`) — per-kind status
        vocabulary: the comic's terminal state is `approved` after the last
        page gate (story: `complete_published`; film in-flight:
        `storyboard_approved`). Schema difference, not a defect.
      - **Spend line** — task 26 attributable: $15.7014 (task) + $3.2671
        (qa) = **$18.9685** LLM (owner chuck; matrix-coder, 271 calls,
        24.55M tokens) + **$0.1188 GPU** (104 jobs, 70 done / 34 error,
        17:47–22:28Z — recovered 2026-11-30 via the fixed
        `creative_spend.py`, which now matches the `static-saints-comic`
        client-tag variant) = **$19.0873 total**.
      - **Style-block results** — recorded to the project store
        (`GATE_REVIEW.md` + `visual-bible.md` document the gritty90s
        deterministic post-pass params + per-page QC findings, incl. the
        accepted P5-3 drift). The comic-book / art-director workflow-doc
        updates ride the task-branch commit on the executor — not
        verifiable from thor until deploy; flag for the M3/M4 closeouts to
        re-check once task/26 lands on main.
- [x] **M3 video (task #27)** — DONE + published (2026-11-30 22:29 UTC):
      `static_saints_action.mp4` (1280×720, 24 fps, 38.5 s, 18 MB) at
      `smoke-test/action/` + blog post + NAS archive (`creative-studio/
      projects/static_saints_action`). 13 wan14b 81f 720p hero clips, 3
      reseed rounds, OOM-retry window, ~12 h serial GPU.
      **CHUCK VERDICT (2026-11-30, after watching): NOT ACCEPTED as a
      creative result** — "totally blows and took forever … there's really
      nothing to it … disjointed … no story conveyed in the video."
      Vision QC (2026-11-30, mcp_vision on 19-frame contact sheets) confirms:
      (a) most shots are ambient camera drift over static subjects — the
      I2V-from-keyframe signature — the "rooftop maglev chase" reads as a
      mostly-static platform scene with a few action beats; (b) hard cuts
      between unrelated framings with no positional / screen-direction
      continuity (a montage of moods, not one continuous action); (c)
      identity/wardrobe drift (the coat man gains a red shirt mid-sequence;
      the helmeted character appears only at the end); (d) the final ~2 s
      are near-black frames (final shot fades to black, action squeezed into
      the top-left corner) — passed final QC; (e) no readable arc: setup →
      sparse beats → confrontation → cut to black; no turn or resolution.
      **Diagnosis: the plumbing validated (gates, store, pipeline,
      assembly, publish all worked) but the creative layer is the weak
      point** — keyframe-driven I2V produces smooth consistent shots, not
      story; the shot plan optimized visual variety over narrative
      continuity; the storyboard was thin on cause-and-effect.
      → creative-layer rework before the next visual production run
      (see Notes: creative-layer gaps).
      **REWORK LANDED (2026-12-01..05):** (a) media-film deterministic
      final QC gate — black head/tail + duration (`b3e5e71`,
      `scripts/final_qc_check.py`); (b) comic-book panel-variety gate —
      deterministic near-duplicate check (`7b49073`);
      (c) media-storyboard: narrative spine (S1 — who/what/stakes/turn/
      button + cause-and-effect beat chain), continuity ledger (positions /
      screen direction / props, keyframes composed from ledger rows),
      motion-source rule (ambient vs action — coverage / FLF2V / chaining,
      no hero spend on a shot that can't deliver its motion), and the S5
      spine+variety self-check (2026-12-05); (d) all of the above encoded
      as the `creative-studio` meta-skill's routing-time quality gates.
- [x] **M4 album (task #28)** — verified 2026-12-05:
      - **Run** — kanban state `done` (branch `task/28`, last_commit 792c53d;
        `resolution=null` / `qa_rounds=0` — same media-task pattern as M1/M2).
      - **Gate** — concept gate exercised with chuck's 2026-11-29
        pre-approval recorded (per the task spec; concept + identity +
        tracklist + briefs).
      - **Archive** — NAS project store
        `creative-studio/projects/static_saints_album/` (artwork, briefs,
        masters, takes + takes.json, project.json) + library entry
        `creative-studio/library/music/static_saints_album/` — both present
        on the workspace-share mount.
      - **Publish** — live at `https://choukalos.com/files/smoke-test/album/`
        (the task used `album/`, not the checklist's `m4-album/` — same
        pattern as M1–M3): 01-understory / 02-neon_confession /
        03-saints_sermon (mp3 + wav masters) + cover.png — all HTTP 200,
        modified 2026-11-30 23:21.
      - **Blog** — live at `/lab/smoke-test-static-saints-the-low-life-
        album-through-the-album-production-pipeline/` (200, listed on the
        /lab/ index, 2026-11-30).
      - **Spend line** — task 28 attributable LLM: $10.2777 (task, 147 calls)
        + $2.4524 (qa, 53 calls) = **$12.7301** (owner chuck; matrix-coder;
        `creative_spend.py --slug static-saints-album --task 28`, run
        2026-12-05). **GPU recovered 2026-12-05** — the ledger was
        thor-unreachable, so the portable `creative_spend.py` (NAS copy at
        `/media-store/creative-studio/tools/`) was run on matrix itself:
        **$0.0683 GPU** (13 jobs, all done — 5 music takes ACE-Step,
        5 transcribe QC passes, 1 cover image; 621 s wall-time; report
        archived at `projects/static-saints_album/
        spend-report-2026-12-05.md`). **M4 attributable total:
        $12.7984.**
- [x] **After all four land** — DONE 2026-12-05: plan status flipped to
      smoke run complete (v12); `creative-studio` meta-skill BUILT
      (`agents-skills/creative-studio/SKILL.md` — intake, routing, handoff
      contract, the smoke-run quality gates, dashboard, spend wrap);
      creative-regression harness was already built + baselined (2026-11-29,
      LLM subset 8/8; GPU subset pending an idle-queue re-run).

## Notes

- **M3 creative-layer gaps (2026-11-30, from chuck's watch + vision QC):**
  the smoke run proved the pipeline plumbing; it exposed that story →
  visual execution is not yet solved. Gaps: (1) **I2V-from-keyframe =
  ambient motion, not action** — even dynamic keyframes resolve to slow
  drift; an action sequence needs coverage of ONE continuous action (the
  same run/leap from multiple angles, FLF2V end-frames to lock poses
  across shots) or a different motion source; (2) **shot plans need a
  narrative spine** (who / what / stakes / turn / button + cause-and-effect
  between beats) and a continuity ledger (positions, screen direction,
  props) — not just "visual beats"; (3) **final QC missed the black-tail
  ending + corner-squeezed final composition** — add ending + composition
  checks; (4) **comic (M1): the story reads** (dialogue carries it) but
  pages 3–4 are near-identical framing (face close-up + chip, running,
  edge-hang) — the character-reference lock is too strong; scene specs must
  force composition variety (angle / scale / environment per panel) + a
  no-repeated-framing check at the thumbnail gate.
- **M2's two flagged notes, answered by the M1 run (2026-11-30):** (a)
  `resolution=null` — consistent across both media tasks (M2 and M1 both
  `null`; M1 also has `qa_rounds=1`, so QA rounds ARE recorded — M2's 0 was
  the anomaly, not the null resolution). Still chuck's call whether that's
  the expected media-task behavior. (b) Library archive convention —
  CONFIRMED: the M1 comic landed in `creative-studio/library/comics/
  static-saints/` (5 pages + pdf + cbz); media outputs go to the library,
  stories don't (M2's story stayed in the project store + publish drop).
- **GPU job attribution root cause (2026-11-30, SUPERSEDED note below):**
  the first closeout pass reported M1's GPU cost as "not recoverable —
  ledger capped at 50 most recent." That diagnosis was WRONG. The ledger is
  durable (finished jobs survive restarts; 200-job pages via
  `GET /jobs?limit=200`) and all 104 comic jobs were still in it. The real
  root cause: the task tagged its jobs `static-saints-comic/<unit>`
  (hyphens) while `creative_spend.py` matched the store slug
  `static_saints_comic` (underscores) — and the script's default 50-job
  page hid the mismatch. FIXED 2026-11-30: `creative_spend.py` now matches
  underscore/hyphen slug variants (verified: M1 GPU cost $0.1188,
  attributable total $19.0873) and the comic-book skill now mandates the
  store slug as the client prefix.
- **takes.json empty (2026-11-30):** root cause — the comic-book skill had
  a `state.json` convention but NO `takes.json` convention (the store
  auto-creates an empty one), and the M1 run never synced `state.json` to
  the NAS either, so the job IDs lived only on the executor. FIXED
  2026-11-30: comic-book SKILL.md now carries the media-film F5 takes.json
  convention (per-unit job records, never overwritten, mirrored to the
  project store after each registration) + a Verification item requiring
  `state.json` + `takes.json` registered in the store (job IDs durable on
  the NAS). **M1 backfill:** all 104 job IDs reconstructed from the
  durable ledger (39 units, cost totals to $0.1188) and saved repo-durable
  at `docs/creative-studio/m1-smoke-run-takes-backfill.json` (with a
  `_meta` provenance block: reconstructed, active = last done job per
  unit inferred, seed not in the ledger). NOTE: the backfill could NOT be
  written into the project store — the store's per-kind asset validation
  rejects a root `takes.json` for kind `comic` (400: "path for kind
  'comic' must be under one of: characters, art-direction, panels, pages,
  exports") even though the store auto-creates the file (film allows it
  per the pipeline contract) — PIPELINE FOLLOW-UP: allow the root
  takes.json (and state.json) for all kinds so the new skill convention is
  enforceable for comics.
- **Follow-ups:** (a) *Per-project GPU cost rollup at publish time* —
  **DONE 2026-12-05**: `creative_spend.py --snapshot` registers the
  project's GPU rollup in the store as `spend/gpu-snapshot-<date>.md`
  (store-API route with a nas-direct fallback while the pipeline's
  per-kind asset roots don't include `spend/` yet — widening it is a
  matrix-side follow-up); the publish steps of media-film (P7),
  comic-book (P5), and album-production (A8) + the creative-studio
  meta-skill now carry it. Verified on static_saints_album (13 jobs,
  $0.0683). (b) *`resolution=null` on media tasks* — **CLOSED 2026-12-05
  (chuck)**: `resolution` is the needs-attention restart-note field, not
  a per-kind outcome field — null just means the task never went through
  the needs-attention flow. Expected for every task, media or not; no
  action needed.
- Spend attribution (2026-11-29): project 13's project-level usage rows
  (task_id NULL — the grooming sessions that finalized the smoke queue)
  carry `owner=chuck` in the kanban usage table (harness-stamped);
  `creative_spend.py` shows them as "— (project-level) / chuck". No data
  fix was needed — the report now surfaces the owner column.
- Writer XOR: matrix-copywriter is XOR-tenant with the media pipeline on
  GPU 1 — M2 ran degraded (time-boxed chunks) while the queue was busy.
  Expect the same on M1–M4 during GPU-heavy stages; degraded = slow, not
  broken (documented in the plan §3.2 + the skills).

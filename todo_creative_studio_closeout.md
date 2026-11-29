# Todo — Creative Studio Smoke Run: M2 closeout + M1/M3/M4 watch

- date: 2026-11-29
- status: **M2 task #25 DONE (2026-11-29 — kanban state `done`, verified
  2026-11-29 ~18:25 UTC)** — the M2 closeout below is READY to run (chuck
  runs it at the next check). M1 comic (task #26) RUNNING; M3 video
  (task #27) / M4 album (task #28) in the backlog, serialized behind M1
  (all kind=media); each gets the same closeout treatment. Gates were
  pre-approved by chuck 2026-11-29 (the gate is exercised — artifact +
  recorded approval — but no human stop).
- serves: `org/homelab/O1-KR1` (content output)
- related: `todo_creative_studio_plan.md` (the plan — v10),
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
- [x] **Plan status** — `todo_creative_studio_plan.md` v10: M2 DONE +
      evidence (outline gate exercised, matrix-coder critique, clean
      continuity report, story bible on the NAS, published + deployed).
- [x] **Record lessons back** — degraded-writer time-boxed-chunk protocol
      codified in the story-studio skill (commit beb3629); creative-
      regression harness built + baselined (da0cb8a).

## M1 / M3 / M4 (tasks #26 / #27 / #28 — same closeout, per milestone)

Each: verify run + gate + production + publish
(`https://choukalos.com/files/smoke-test/<milestone>/`) + archive + spend
line + plan status, per the M2 checklist above.

- [ ] **M1 comic (task #26)** — 5-page comic (gritty-90s), consistent
      characters, **thumbnail gate exercised**, proper lettering, PDF/CBZ →
      `smoke-test/m1-comic/`; style-block results recorded back into the
      comic-book + art-director workflow docs
- [ ] **M3 video (task #27)** — 30–60 s rooftop action sequence,
      **storyboard gate exercised** (art direction spec + 4-shot plan),
      I2V + assemble → `smoke-test/m3-video/`
- [ ] **M4 album (task #28)** — 3-song "LOW LIFE", **concept gate exercised**
      (concept + identity + tracklist + briefs), consistent identity, QC
      reports, artwork, metadata → `smoke-test/m4-album/` + NAS music library
- [ ] **After all four land** — plan status → smoke run complete (M1–M4
      acceptance met); then P5: `creative-studio` meta-skill + creative
      regression testing (the next build — see the plan)

## Notes

- Spend attribution (2026-11-29): project 13's project-level usage rows
  (task_id NULL — the grooming sessions that finalized the smoke queue)
  carry `owner=chuck` in the kanban usage table (harness-stamped);
  `creative_spend.py` shows them as "— (project-level) / chuck". No data
  fix was needed — the report now surfaces the owner column.
- Writer XOR: matrix-copywriter is XOR-tenant with the media pipeline on
  GPU 1 — M2 ran degraded (time-boxed chunks) while the queue was busy.
  Expect the same on M1–M4 during GPU-heavy stages; degraded = slow, not
  broken (documented in the plan §3.2 + the skills).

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

When task #25 reaches `done` (check `mcp_kanban_board_status`):

- [ ] **Verify the run** — task state `done`, QA verdict passed
      (task_status: qaRounds + resolution), board back to 0 needs-attention;
      read the task report
- [ ] **Verify the gate was exercised** — `media_project_get`
      (static_saints_story, kind=story): story bible + master outline +
      scene specs registered as assets, synced to the NAS, outline gate
      approved with the pre-approval note
      ('chuck pre-approved smoke-run gates 2026-11-29')
- [ ] **Verify the production chain** — draft (~2–3k words) → independent
      `matrix-coder` critique (new turn/session per the 2026-11-29 decision)
      → revision → continuity report clean (story-studio validator); story
      bible on the NAS
      (`/mnt/lego-media-store/creative-studio/projects/static_saints_story/`)
- [ ] **Verify publish** — final artifact at
      `https://choukalos.com/files/smoke-test/m2-story/` (HTTP 200 + size
      match) + blog post committed & deployed
      (`homelab-blog/content/lab/smoke-test/m2-story.md`)
- [ ] **Verify archive** — finished media in the NAS library
      (`creative-studio/library/`) + the project entry (mandatory before
      task end — confirm it happened)
- [ ] **Spend line** — `python3 scripts/creative_spend.py --slug
      static_saints_story --task 25 --project 13 --since 2026-11-29` →
      record the attributable cost (owner-attributed: task sessions +
      project-level grooming) in the plan's status line
- [ ] **Plan status** — `todo_creative_studio_plan.md`: M2 DONE + evidence
      (acceptance: 11 stages, outline gate exercised, matrix-coder critique,
      clean continuity report, story bible on the NAS)
- [ ] **Record lessons back** — smoke-run findings into the story-studio
      skill docs (degraded-writer time-boxed-chunk pattern, gate-protocol
      friction, anything that surprised) — the plan's "record results back"
      rule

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

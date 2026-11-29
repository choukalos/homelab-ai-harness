# Agent Org Tooling / Skills / Process — Review Brief (for frontier-AI adversarial review)

- date: 2026-11-29
- status: DRAFT — input pack for an external (frontier-model) design review
- author: chuck + local agent recon
- scope: the four standing agents (`product`, `strategist`, `marketing`, `analyst`) —
  their **tooling** (skills/scripts), **process** (workflows, handoffs, gates, state),
  and the gap vs. the **creative studio side** built in the same period (battle-tested
  through real production + queued smoke runs).
- out of scope: the creative studio skills themselves (they are the reference standard),
  the kanban harness internals (audit only), cycle-2026-12 goal changes (monthly-review
  territory — see Constraints).

## 1. What this review is (and is not)

An adversarial design review with one hypothesis to test:

> The org is ~80% built — the machinery (keys, cron, reviews, QA gate, OKR ladder)
> works — but the **process layer** (gates, deterministic done-checks, writer/critic
> separation, durable pipeline state) and the **last 20% of skills/tooling** (the
> quality multipliers the creative work found) are missing for the agent side. That
> gap is what separates "the mechanism runs" from "the outputs are good."

It is NOT: a generic org-design brainstorm, a re-derivation of OKR theory, a rewrite
of cycle-1 goals, or a review of the creative skills (they are the exemplars).

## 2. Deliverables (format contract)

Produce, in order:

1. **Pattern-gap analysis** — for each of the 8 creative-side patterns (§4): does an
   agent-side equivalent exist? Evidence (file + section, or skill + stage). If
   missing: what the equivalent would look like, which agent owns it, effort S/M/L.
2. **Per-agent skill/tooling gap list** — for each of the 4 agents: can it execute
   its charter KRs end-to-end with the current skills + tools? Gaps as missing
   skill / missing deterministic helper (validator, checker, script) / missing state,
   each with owner + effort.
3. **Process fixes** — the strategist → marketing → product chain, the PM workflow
   pipeline, and the measurement loop: which handoffs lack a gate artifact, a state
   file, or a deterministic done-check; where a failure would pass silently.
4. **Delete list** — what to delete, merge, or never build (over-engineering check).
5. **Prioritized build list** — what to build in cycle 2026-12 (December), in order;
   each item: what KR it unblocks, effort S/M/L, and which §4 pattern class it is
   (gate / validator / critic / state / deterministic-finisher). What defers to
   cycle 2 and why.

Format rules (hard):

- Every critique cites a file + section, or skill + stage. No uncited claims.
- Every recommendation is one of: (a) a diff to an existing file, (b) a spec for a
  new file/skill/script (name, inputs, outputs, where it lives), or (c) a config
  change with the exact key/value. No abstract advice.
- Severity rank every finding: blocker / major / minor.
- Anything you cannot verify from the provided artifacts goes in a
  **Could-not-verify** section. Never simulate board state, spend, or traffic.
- Target length ~2000 words. If it doesn't fit, cut minor items first.

## 3. Operating model (do not re-derive, do not re-propose)

- One human (chuck) + 4 standing LLM agents. An agent = a persona bound to: a
  LiteLLM key (per-agent spend visibility, no hard caps yet), a kanban owner
  identity, a skill bundle (`agents-skills/`), a private memory namespace, and a
  domain KB (Q15 three-tier knowledge: files / shared per-domain KB / private memory).
- **All agent work = kanban board cards** (single queue; exec TODOs included).
  Agents do **not** delegate to each other — board + files only, depth 1 (permanent
  decision, 2026-11-27).
- **OKR ladder**: org goals (`docs/org/goals.md`, monthly cycles) → agent objectives
  (charters) → KRs (4 fields: definition / source / target / cadence; mandatory
  quality KR per objective; outcomes over activity; `proxy` allowed with a
  validation note) → tasks carrying `serves:` tags (`org/<domain>/<O#>-KR#`,
  `agent/<agent>/<O#>-KR#`, `exec`, `bau`). Goals may change only at the monthly
  org review or by chuck's explicit direction.
- **Review machinery** (built, unit-tested, cron-scheduled): weekly 7-part review per
  agent (`docs/agents/<slug>/reviews/YYYY-WWW.md`; non-stacking gate; part 7 =
  chuck's feedback, the human-in-the-loop); monthly org review (first Friday; reviews
  the just-ended month; conservative-apply — the goals rewrite and `kb_forget` are
  PROPOSALS by default, applied only on explicit params).
- **Kanban pipeline**: mission brief from spec → task session → **QA gate** (separate
  fresh-context turn; the reviewer sees ONLY requirements + diff — never the
  worker's claims/summary) → deploy pushes the task branch → **`merge_task`**
  (admin-only; chuck merges after reviewing the diff). Main is touched only through
  the deploy gate (git-flow hard rule).
- **Model routing**: product/analyst → `matrix-coder`; strategist/marketing →
  `matrix-copywriter` (task work AND QA run on the owner model — cross-model QA is a
  known, deliberately-not-built gap; see §7.2).
- **Autonomy**: Q7 tier table per charter (agent suggests, chuck approves; org-doc
  edits = single-approval; blog publish = autonomous, quality-gated).
- **Creative side** (the reference standard — built + registered; smoke runs queued):
  story-studio, story-doctor, media-film, media-storyboard, art-director, comic-book,
  song-create, album-production, meme, infographic, video-analyze, digest family,
  one-page-arcade-2d/3d, presentation-build/update, ttrpg.

## 4. The "last 20%" pattern inventory (creative side → what to look for on the agent side)

These patterns emerged in the creative-studio work as the difference between
"it works" and "the output is good." For each: the creative-side evidence, then the
agent-side question the review must answer.

1. **Spend gates** — an explicit, user-approved gate artifact before expensive or
   irreversible work. Creative: art-director (art-direction spec approved before any
   GPU spend), comic-book (thumbnail gate — layout + panel boxes approved before
   panel art), album-production (concept gate), story-studio (outline gate),
   media-storyboard (approve gate before any I2V spend).
   *Agent-side Q: which agent-side work has no gate before it ships — a pitch, a PRD,
   a strategy doc, a publish? Which of those deserve one, and what is the gate artifact?*
2. **Deterministic validation** — machine-checkable validators with unit tests, not
   LLM judgment. Creative: story-studio scene-spec validator (canon, per-character
   knowledge ledger, open threads), `validate_album.py`, the digest checkers, the
   okr alignment checks.
   *Agent-side Q: is there a PRD/spec validator? A market-analysis structure check? A
   strategy-doc check (positioning present, pillars defined, calendar dated, KPIs
   named)? What would each validator assert?*
3. **Writer/critic separation** — the critic is always a different model than the
   writer; never self-critique. Creative: story-doctor (matrix-coder critiques
   matrix-copywriter drafts) as the independent editorial pass. Code-side analog:
   the kanban QA gate (fresh context, requirements + diff only).
   *Agent-side Q: who critiques the market analysis, the exec pitch, the strategy
   doc, the KPI digest? (content-qa exists for content only.) Where does
   self-grading still happen?*
4. **Durable state / crash-proofing** — on-disk state after every submit; durable job
   ledger; resume protocol. Creative: media-film (state file written after every
   submit, retried MCP calls, resume built on the job ledger).
   *Agent-side Q: the content pipeline (idea → spec → produce → QA → publish →
   inventory row) — is there a state file? If a session dies mid-pipeline, what
   resumes, and how does the next session know where it left off?*
5. **Bounded loops** — bounded regeneration/QC loops with a max round count.
   Creative: song-create (transcribe QC round-trips with bounded regenerate loops),
   kanban QA round budget.
   *Agent-side Q: which agent-side loops are missing or unbounded (a PRD that fails
   its own acceptance criteria, a content piece that fails content-qa — what happens
   after round 2)?*
6. **Deterministic finishing** — the LLM does the creative work; deterministic code
   does the mechanical work. Creative: PIL lettering (the image model never renders
   text), ffmpeg loudness/metadata, publish-file (validated, atomic, size-capped).
   *Agent-side Q: which "mechanical" steps are currently done by the LLM and should
   be scripts — inventory-row maintenance, KPI-digest collection/formatting,
   frontmatter, board-tag hygiene?*
7. **Provenance / archival** — full provenance, versioned bibles, NAS-canonical store
   with a library. Creative: creative-studio store (`projects/` + `library/`), asset
   provenance, versioned visual bibles.
   *Agent-side Q: are role artifacts versioned? Is there a provenance chain
   idea → spec → artifact → published URL? Where do role artifacts live and what
   happens to a superseded strategy doc?*
8. **Reference-based consistency** — locked bibles, consistency references, tested
   style blocks, knowledge bases. Creative: locked visual bibles, character-
   consistency refs, tested style blocks, the 12-doc genre KB.
   *Agent-side Q: is the strategy doc a locked "bible" that production references?
   Is there a house-style doc for bluebovine posts? A per-pillar style guide for the
   6 homelab pillars (arcade, guitar, songs/clips, RPGs, cars, build-learnings)?*

## 5. Input pack (read everything before answering)

Repo: `/home/chuck/homelab`. If files are provided inline, this list is the checklist.

### 5.1 Org + agent docs

| File | What it is |
|---|---|
| `docs/org/goals.md` | Cycle 2026-12 org OKRs — the setpoints (12 KRs across 3 objectives) |
| `docs/agents/{product,strategist,marketing,analyst}/charter.md` | The 4 charters (7 sections: Identity / Objectives / Key results / Projects / Constraints / Autonomy tiers / Quality metrics) |
| `docs/org/alignment/2026-11-26-first-pass.md` | First OKR alignment report (coverage, checks, flags) |
| `docs/org/kpi/2026-W48.md` | First KPI digest (baseline — 8 measured / 1 proxy / 3 missing) |
| `docs/agents/product/reviews/2026-W48.md` | First weekly review (bootstrap — honest zero-activity state) |
| `docs/agent-org-framework.md` | The framework — **audit the implementation against §6 "Minimal Viable Version — the 5 Rules"** and §5 "Failure Modes" |
| `todo_agentic_framework.md` | The build log — what's built, what's deferred, decisions Q1–Q15, items 1–19. **Source file retired 2026-11-29 (deleted) — full text preserved in the input pack §B.10** |

### 5.2 Role artifacts (first-cycle outputs — judge their quality)

| File | What it is |
|---|---|
| `docs/roles/README.md` + `docs/roles/{pm,marketing-strategist,content-marketer,business-analyst}/README.md` | Role docs (workflow steps, artifact contracts) |
| `docs/roles/pm/market-analysis-bluebovine-2026-11-27.md` | Product agent's first deliverable (Bluebovine O2 KR1 — done 18 days early) |
| `docs/roles/marketing-strategist/strategy/homelab.md` | Strategist's first deliverable (homelab content strategy) |
| `docs/roles/content-marketer/inventory.md` | Marketing's content inventory bootstrap (the declared KR1/KR2 source) |
| `docs/roles/business-analyst/report-contract.md` | BA's report contract (the G4 report contract) |

### 5.3 Skills (the tooling under review)

**Agent-side skills — the primary review target** (read each SKILL.md):

- product/PM: `pm-ideation`, `pm-market-analysis`, `pm-prioritization`,
  `pm-product-requirements`, `pm-exec-pitch`, `pm-analytics-review`,
  `story-breakdown`, `architecture`, `exec-problem-brief`
- strategist: `brand-strategy`, `content-marketing`, `market-research-brief`,
  `smarthome-homesecurity-brief`, `marketing-strategy`
- marketing (production): `content-writer`, `content-qa`, `content-inventory`,
  `publish-file`, `morning-brief`, `infographic`, `presentation-build`,
  `presentation-update`, `meme`, `one-page-arcade-2d`, `one-page-arcade-3d`,
  `video-analyze`, `song-transcribe`
- analyst/BA: `business-analyst`, `plausible-kpi`, `homelab-report`,
  `investment-brief`
- org machinery (audit only — do not redesign): `okr`, `weekly-agent-reviews`,
  `monthly-org-review`, `docs-housekeeping`, `git-flow`, `qa-verify`,
  `code-reviewer`, `security-code-review`, `security-review`, `debugging`,
  `spend-awareness`, `kanban-board`

**Creative-side exemplars — "what good looks like"** (read as the reference
standard for §4 patterns): `story-studio`, `story-doctor`, `media-film`,
`art-director`, `comic-book`, `album-production`.

**Shared/research**: `deep-research`, `research-brief`, `session-memory`,
`session-sync`, `memory-conventions`, `memory-review`, `siri-ask`, `siri-chat`,
`skill-authoring`, `demo-browse`, `demo-workflow`, `digest` (+ `digest-algo`,
`digest-book`, `digest-media`, `digest-music`), `ttrpg`.

Skill-to-agent mapping is approximate (agents share skills; the charters' Projects
sections + skill descriptions are the source of truth). Verify, don't assume.

## 6. Review questions

### A. Process (the missing piece)

1. **The dependency chain** strategist → marketing → product (strategy → calendar →
   production → spec → publish): map every handoff. For each: is there a gate
   artifact? a state file? a deterministic done-check? Or just "a file exists"?
   Where would a failure pass silently?
2. **The PM workflow** (`pm-market-analysis` → `pm-ideation` →
   `pm-prioritization` → `pm-product-requirements` → `pm-exec-pitch`): is this a
   pipeline with state + done-checks, or a set of one-shot generation skills? What
   is the minimum state layer (a file? a board convention?) that makes it a
   pipeline without new infra?
3. **Framework audit**: `docs/agent-org-framework.md` §6 lists 5 rules — (1) one
   objective, 3–5 machine-measurable KRs; (2) one supervisor, N workers, depth 1;
   (3) every task has a deterministic done-check, no self-grading at the gate; (4)
   three loops (per-task, per-batch fresh-context review, per-milestone KR scoring);
   (5) all state in files, every agent replaceable at any time. For each rule: does
   the agent-side implementation satisfy it? Cite evidence. Where does it hold for
   code tasks (kanban QA) but not for artifact tasks (analysis, strategy, content)?
4. **Measurement loop**: 3 of 12 org KRs are `missing` (Plausible + Cloudflare not
   wired — G3). Note: `plausible/` exists in the repo, `docs/plausible_ops.md`
   exists, and the `plausible-kpi` skill exists — the gap is the wiring/bootstrap,
   not the tooling. What is the minimum path to machine-checkable outcome KRs this
   cycle, and what should the review machinery consume once it lands?
5. **Failure modes**: the framework §5 lists what to watch for. Which of those
   failure modes has **no detection mechanism** in the current setup (e.g.
   sycophantic QA on artifact tasks, goal drift, `bau` eating the content ratio,
   an agent stuck in a loop, a silently-failed LLM call)?

### B. Skills / tooling (the missing 20%)

6. **Per-agent end-to-end check**: for each agent, trace its charter KRs through the
   available skills + tools. List gaps as missing skill / missing deterministic
   helper / missing state, each with owner + effort.
7. **Pattern equivalents**: for each of the 8 §4 patterns, the agent-side equivalent
   — build it / adapt an existing skill / not needed (say why).
8. **Mechanical steps**: which steps in the agent workflows are currently done by
   the LLM and should be deterministic scripts (inventory maintenance, KPI-digest
   collection, frontmatter, board-tag hygiene, anything else you find)?
9. **Single source of truth**: across the 4 agents, is there one place that says
   "what's planned / in flight / shipped" (board + inventory + strategy doc)? Where
   do two sources disagree or both claim ownership?

### C. Delete

10. What should be deleted, merged, or never built? (Skill overlap is fair game —
    e.g. `marketing-strategy` vs `brand-strategy` vs `content-marketing`;
    `morning-brief` vs `plausible-kpi` vs `business-analyst`. The 4-agent topology
    is a permanent decision — do not relitigate it, but do flag if a skill bundle is
    too thin or too fat for its agent.)

### D. Prioritization

11. **Cycle 2026-12 build list** (December): what to build, in what order. Each item:
    what KR it unblocks, effort S/M/L, §4 pattern class (gate / validator / critic /
    state / deterministic-finisher). Then: what defers to cycle 2027-01 and why.

## 7. Known weak spots (test cases — confirm or refute with evidence)

1. **Outcome KRs unmeasurable this cycle**: Plausible not wired (G3), Cloudflare not
   wired — 3 of 12 KRs `missing` per the W48 KPI digest. The "worth coming back to"
   goal (Homelab O1) has no outcome signal in cycle 1.
2. **Same-model QA for the writing agents**: per-owner model routing sends task work
   AND QA to the owner model — strategist/marketing QA runs on matrix-copywriter,
   the same model as the worker. Cross-model QA was explicitly not built (build-log
   items 15/17 correction). Writer/critic separation holds for creative work
   (story-doctor) and code (fresh-context QA) but **not for artifact tasks**.
3. **No critic for PM/strategy/BA artifacts**: `content-qa` covers content only.
   Nothing critiques the market analysis, the exec pitch, the strategy doc, or the
   KPI digest — the first-cycle deliverables shipped with no independent review pass.
4. **No PRD/spec validator**: the quality KRs check board specs for acceptance
   criteria, but there is no machine validator for a PRD file itself (the
   story-studio scene-spec validator has no PM-side analog).
5. **No gate artifact on the strategist → marketing chain**: the strategy doc exists
   (`strategy/homelab.md`), but is there an approved calendar / pillar map that
   production consumes as a locked input? Or does production start on "the doc
   exists"?
6. **No durable pipeline state for the content chain**: idea → spec → produce → QA →
   publish → inventory row. If a session dies mid-pipeline, what resumes? (The
   creative side has state files; the agent side appears not to.)
7. **Inventory performance column empty by design** until G3 lands — KR1/KR2 are
   countable, KR3 (revisit/traffic) is a guess this cycle.
8. **Thin first-cycle execution evidence**: the 4 first-work cards are done + merged
   (tasks 20–23), but the weekly review has run once (bootstrap) and the monthly
   review's first real fire is 2026-12-04 (reviewing November — pre-cycle).

## 8. Constraints (guardrails for the reviewer)

- **Do not re-propose what exists**: the OKR ladder + `serves:` tags, the
  weekly/monthly review machinery, the kanban QA gate, `merge_task`, the agents
  master switch, the Q7 autonomy tables, the no-delegation topology (permanent),
  git-flow rules.
- **Goal changes**: any recommendation that would change `docs/org/goals.md` must be
  labeled **"for the January 2027 monthly review"** (the only scheduled place goals
  change).
- **No fabricated data**: Plausible/Cloudflare not wired; the inventory performance
  column is empty; never invent numbers. Mark data-dependent recommendations as
  such.
- **Scale**: one human + 4 agents. Do not design for a real company org (no RACI
  matrices, no standups, no Jira, no 12-tool platform).
- **Cost**: per-agent keys, no hard caps yet. Prefer reusing existing models/skills.
  Anything that adds **recurring** LLM spend (a new critic loop, a second review
  pass) must justify it against the quality gain — the org has already chosen
  "one good critic over two cheap ones" for code (build-log item 17).
- **No board access**: the reviewer has no access to the kanban board, LiteLLM API,
  or live sites. Board-state claims come from the §5 artifacts (KPI digest,
  alignment report, build log). Anything board-dependent → Could-not-verify.

## 9. Current state (verified 2026-11-29 — built vs. left in TODO)

**Built and verified** (evidence in the build log — input pack §B.10, items
1–19; source `todo_agentic_framework.md` retired 2026-11-29):

- Framework: all design questions decided (Q1–Q15); `okr` skill (S13) built +
  registered; framework doc `docs/agent-org-framework.md`.
- Org goals cycle 2026-12 + alignment report + 4 approved charters (2026-11-27).
- Kanban harness: `AGENT_CONCURRENT_TASKS` slot, per-agent keys (security Phase 13
  `key add-agent`), cron jobs (weekly-agent-reviews Fri 15:00; monthly-org-review
  first Fri), `pi-agent-*` workspaces, agents master switch v2 (hard-kill +
  per-slug), mission-brief hardening, `merge_task` (admin), session loud-fail,
  per-owner pipeline models, per-model usage surfacing, fresh-context QA
  (requirements + diff only).
- Review skills: `weekly_agent_reviews` (83/83 tests), `monthly_org_review`
  (119/119 — byModel consumption + window-semantics fix).
- First-work cards: all 4 done + merged to main — task 20 (product: market
  analysis), task 21 (strategist: homelab content strategy), task 22 (marketing:
  inventory bootstrap), task 23 (analyst: KPI digest baseline).
- Creative side: P0 store done; P1–P4 skills built + registered (story-studio,
  story-doctor, art-director, album-production, comic-book); smoke runs M1–M4
  queued (kanban project 13, STATIC SAINTS concept, gates pre-approved).

**Left in TODO / open** (what the review should treat as pending, not missing):

- Creative: smoke runs M1–M4 in flight (queued 2026-11-29); **P5 not started**;
  style-block calibration pending on the M3/M1 runs.
- Agent org:
  - **G3**: Plausible not wired (P1 first-user bootstrap pending chuck) — blocks
    the 3 `missing` KRs. Tooling exists (`plausible/`, `docs/plausible_ops.md`,
    `plausible-kpi` skill); the wiring is the gap.
  - **Cross-model QA not built** (known, accepted for now — item 17 correction).
  - First real strategist/marketing run on `matrix-copywriter` has not happened yet
    (the first run completed on the pre-rebuild container — all matrix-coder).
  - 20 pre-existing key-sync drifts across 8 non-critical containers
    (`MEMORY_USER_KEYS` template + GitHub token) — flagged, not fixed.
  - Weekly review has run once (bootstrap, product only in the doc); monthly review
    first real fire 2026-12-04 (reviews November — pre-cycle).
  - Empty-but-successful LLM responses (matrix-copywriter reasoning quirk) —
    item 14 retries once; the quirk is documented, not fixed.
- Security: Phase 5 ready to execute (D4 resolved 2026-11-28; execute from a LAN
  session); Phases 0–4, 7, 8, 13 done.

**The key finding for the review**: the TODO list was about the *machinery*
(keys, cron, reviews, switches, pipeline) — and that is done. What was **never
specified as a TODO** is the *quality layer* for the agent side — gates,
validators, critics, pipeline state, deterministic finishers — which the creative
side got by design (R11–R14 insight docs) and the agent side has only in theory
(framework §6 "5 Rules") and partially in implementation (the QA gate covers code
tasks; nothing covers artifact tasks). That unspecified layer is the primary
subject of this review.

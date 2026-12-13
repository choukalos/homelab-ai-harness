# Harness Improvement TODO — Self-Learning + Preference Steering (v2)

Date: 2026-12-11 · v2 revises v1 after review: adopts "prune context, not
capabilities", promotes the golden suite to P0, adds procedural memory,
first-pass-success KPI, harness principles, and a declined-proposals record
(for the proposed memory-service rebuild).

Sources read:
- Lilian Weng, *Harness Engineering for Self-Improvement* (Jul 2026).
- marmelab, *The State of AI Harness Engineering 2026* (246 repos + 57
  publications; covers OpenAI harness-engineering, Vercel tool-removal,
  Azure SRE Agent, arXiv 2608.23550, the Reddit thread's sources).
- OpenAI *Harness engineering*, Vercel Academy *Build your own harness*,
  arXiv 2608.23550.
- ChatGPT advisory conversation (2026-12-11): personal-memory architecture
  ("Dreaming"), procedural memory, golden suite, quality gates, harness
  principles. Adopted/rejected per-item below — treated as hypotheses per
  our own new principles (see P0-3).

---

## 0. Governing principles (write as `HARNESS_PRINCIPLES.md` in repo root)

From the ChatGPT conversation, adopted wholesale because they're right and
they codify decisions we've already made informally:

1. **Primary objective:** first-pass user satisfaction and output quality.
   Latency, tokens, and architectural simplicity are secondary.
2. **Capability preservation:** remove capabilities only with explicit
   approval + regression evidence. Prefer selective/dynamic context loading.
3. **Articles are hypotheses, not directives.** Compare any harness change
   against a baseline; require regression tests; keep rollback configs.
4. **Definition of improvement:** equal-or-better user outcomes with better
   reliability/maintainability/efficiency. Lower tool count or token spend
   alone is *not* an improvement.
5. **Evaluator and approval gates live outside the self-improvement loop**
   (Weng; also our existing propose-only rule). No evolving component may
   touch verifiers, scores, or approval gates.
6. **Negative results are first-class:** declined proposals and null deltas
   get recorded with reasons, never silently dropped.

- [x] Create `HARNESS_PRINCIPLES.md` from the above; reference it from skill
      proposals and any OpenSpec-style change docs. **(2026-12-12: Created
      `/home/chuck/homelab/HARNESS_PRINCIPLES.md` — codifies the 6 governing
      principles + application guidance for skill proposals, harness changes,
      and dreaming loops.)**

---

## 1. What we already have (do not rebuild)

| Pattern (from the literature + ChatGPT plan) | Already shipped |
|---|---|
| Layered memory: explicit + implicit facts | `mcp_memory` (private/household scopes, semantic search, write-time dedupe/supersede) + `mcp_knowledge` KB |
| "Personal Dreamer" (cross-session memory consolidation) | `harness_reflection` Tier 0: supersede stale facts, promote corrections (≥2x) to preference memories, friction lessons — weekly, identity-scoped |
| "Performance Dreamer" (execution improvement) | `harness_reflection` Tier 1: propose-only harness changes, evidence refs required, ≤5/run, human accept/dismiss |
| Session archive for offline learning | `mcp_sessions` ingest + `/data/sessions` (privacy-gated) |
| Progressive skill disclosure | pi skills load name+description at startup, body on demand (`skill-authoring` guide); litellm skill catalog likewise |
| Creative quality regression | `creative-regression` skill (fixed challenge set, machine-checkable, diffed per run) |
| Media QC loops | media-film storyboard/QC gates, content-qa, qa-verify, code-reviewer, security-review |
| Loop anomaly detection | pi-loop-police |
| Guardrail hooks at the gateway | `litellm/homelab_guardrails.py` (proves the LiteLLM-callback integration path works) |

**Gap analysis:** we are ahead of the field on reflection loops. The genuine
gaps are (a) nothing *proves* changes help, (b) the user model is scattered
memories with no synthesized profile or steering behavior, (c) no execution
traces/usage telemetry, (d) personal memory conflated with procedural
lessons, (e) injected context (not capability count) is what needs trimming.

---

## 2. Improvements (prioritized)

### P0-1. Golden suite + eval harness — the objective arbiter 🔴

**Why first:** every other proposal (pruning, skill edits, model routing,
prompt changes) needs something to be measured against. Without it we're
arguing vibes. ChatGPT's framing is correct: this is "what I'd do this
weekend."

**Do:**
- [x] **Artifact baselines (P0a):** preserve Chuck's best past outputs —
      song, comic, infographic, presentation, research brief, video — as the
      quality baseline, with their workflow configs/prompts/seeds where
      applicable. These define "good" for each creative capability.
      **(2026-12-13: `evals/baselines.json` — 6 named capabilities with
      media-store path + sha256 + size + workflow provenance; drift check
      `python3 evals/baselines.py verify` → PASS 6/6; deliberate-refresh
      `capture` subcommand archives prior manifests + bumps
      `baseline_version`; procedure in `docs/harness/EVAL_PROTOCOL.md`.**)
- [x] **Task evals (P0b):** 20–50 frozen tasks mined from real failures
      (ingested sessions, skill_jobs friction, kanban friction logs), each
      with a deterministic scorer where possible; LLM-judge only where
      unavoidable. Stochastic media: multiple samples per run, never one
      lucky generation.
      **(2026-12-13: 24 frozen fixtures `evals/fixtures/f01–f24.json` mined
      from kanban cards 39/21/22/15/37/31/1/2/3/29 + creative-regression;
      8 deterministic check types, two-sided tested; every fixture's
      `sample_output` validated against its own rubric; LLM-judge evals
      excluded from the arbiter verdict by default; stochastic evals require
      every sample to pass. `python3 evals/golden.py validate` → PASS 24/24;
      `self-test` → ALL PASS 23 checks.**)
- [x] **Comparison protocol:** any proposed harness change runs the suite
      against current-config vs proposed-config, model fixed, one change at
      a time. Result recorded in the proposal file before accept/dismiss.
      **(2026-12-13: `python3 evals/golden.py run/compare` — flips +
      pass-rate delta + first-pass-KPI snapshot + verdict; protocol in
      `docs/harness/EVAL_PROTOCOL.md`; no-op dry-run comparison proof in
      self-test (verdict `no-change`, zero flips); reflection proposals now
      carry a required `## Eval` section — see below.)**
- [x] **Ablation pass (quarterly):** the same suite is what licenses removal
      of a skill/tool/guard — removal proposals need eval evidence + human
      approval (Principle 2). Never remove on "it looks unused".
      **(2026-12-13: procedure written — `docs/harness/ABLATION.md`:
      trigger data → baseline/ablated runs → compare → record incl. null
      results (Principle 6) → propose-only entries with rollback path; the
      ablation itself never removes anything.)**
- [x] Fold into the proposal template: required `## Eval` section
      (target case, before/after scores) filled by `harness_reflection`
      when a matching case exists.
      **(2026-12-13: `skills/harness_reflection/skill.py` proposal renderer
      emits `## Eval` (from the proposal's `eval` field, else the run-the-
      suite placeholder); prompt schema + rule added; test asserts the
      section — `test_skill.py` 106/106 PASS; `proposals/README.md` states
      the requirement for human-authored proposals.)**

**Sources:** Self-Harness (arXiv 2606.09498) held-in/held-out validation;
marmelab "Test/Eval Your Harness" (two-sided tests, ablation); ChatGPT
golden-suite + regression-comparison sections.

### P0-2. Preserve and version what works 🔴

- [x] Production skills/prompts/workflows already in git — keep it; ensure
      any dreamer/proposer output lands as a **candidate branch or
      `proposals/` entry**, never a direct edit (already true for proposals;
      extend explicitly to skill-body edits).
      **(2026-12-13: Inventory audit — no production prompt/skill/workflow
      missing from git (agents-skills/ 172 files, skills/ incl.
      memory_dreamer prompts, litellm configs+callbacks, scheduler,
      compose/, mcp/servers/, scripts/, cli/ all tracked; skill-runner
      container md5 == repo for harness_reflection/skill.py). Registries:
      `evals/preserved.json` + `python3 evals/preservation.py verify` →
      PASS (18 paths, 0 errors, 4 commit-pending warnings); two-sided
      tested (deleted-path cases fire). Direct-edit ban extended
      explicitly to skill bodies in `docs/harness/PRESERVATION.md` +
      `proposals/README.md`. Intentional out-of-git exclusions recorded
      (user-model data dir, media store, .env, generated state).**)
- [x] Retain successful artifact + workflow-config pairs (with P0-1a) so a
      "successful example" is retrievable as few-shot context per skill.
      **(2026-12-13: `evals/pairs.json` — 6 pairs (song, comic,
      infographic, presentation, market brief, video), each pinning
      artifact path + real sha256 + the workflow config(s)/prompt(s) that
      produced it + provenance (kanban card / ledger job / dates);
      `python3 evals/pairs.py list|query --skill|show|verify` →
      verify PASS 6/6 (paths exist, hashes match baselines.json, in-repo
      configs git-tracked); removal-protected per Principle 2.**)

### P1-1. User model: synthesized profile + steering gate 🔴

**The "knows what I like and steers me" ask.** Today: preference facts exist
in `mcp_memory` (corrections ≥2x → preference memories) but there is no
synthesized profile view, no session-start load of a curated model of Chuck,
and no behavior that pushes back on a wrong-direction ask.

**Do:**
- [x] **Two-layer profile** (merges my v1 playbook idea with ChatGPT's
      generated-profile idea, keeping the ETH-study safeguard —
      machine-generated context *hurts*, human-written helps ~4%):
      **(2026-12-13: `skills/runner/memory/profile.py` — layer 1 =
      synthesized `core` sections (machine-drafted from bullet evidence,
      Tier B; APPROVED sections frozen against auto-overwrite — ETH
      safeguard honored: drafts never overwrite sign-off, approve via
      `cli/memory-profile.sh approve-core`); layer 2 = itemized bullets
      with stable field keys, kinds (preference/pitfall/steer), domain
      tags, evidence refs, append-only change log, one-command revert.
      Steering gate: `skills/runner/memory/steering.py` — steer rules
      challenge (heads-up + better path + defer, never silent comply/
      refuse); unscoped rules never fire (scope discipline); steer kind
      is Tier C — auto-learn can NEVER produce it, only the human add
      path (`add_bullet` / POST /api/memory/profile/bullet /
      cli add). Injectable render `render_injectable` (budgeted,
      query-filtered). Tests: test_profile_p1_1.py 56/56,
      test_steering.py 43/43, test_profile_endpoints.py 23/23
      (throwaway container), test_profile_repo_guard.py 10/10.)**
      - **Core profile** (`/home/chuck/data/user-model/chuck.md`, ~500–1000
    tokens — **moved out of the repo 2026-12-11 per Chuck: personal info
    never in git; private data dir, backup-covered**. See
    `memory_todo.md` §5 Q4.):
        identity, communication style, decision style, top interests,
        long-term goals. Machine-*drafts* sections from memory evidence;
        Chuck edits/approves. Versioned like code. Never auto-overwritten.
      - **Itemized preference/steering bullets** with stable IDs and scope
        tags (ACE-style, no full-blob rewrites): taste bullets, pitfall
        bullets, and explicit steering rules —
        `steer-N`: "if a request contradicts a stated goal in
        docs/org/goals.md or a known pitfall, surface a one-paragraph heads
        up with a better path, then defer to Chuck" (challenge, never
        silently comply or silently refuse).
      - **Scope discipline:** every bullet carries its domain
        (mobile-app localization ≠ architecture docs ≠ anything at all).
        Retrieval applies a preference only inside its scope.
- [x] **Session-start load:** extend `session-memory` (or thin
      `user-model` skill) to load the core profile + relevant scoped bullets
      at the first substantive request, with provenance ("per pref-comm-1").
      **(2026-12-13: pi side — `agents-skills/session-memory/SKILL.md`
      step 1 loads the two-layer model via `memory_get_profile` (core +
      bullets + steering; apply bullets only inside their domain; cite
      provenance "per <field-key>" on correction; steer rules challenge
      then defer). Chat side — the LIVE M5 gateway injection
      (`litellm/homelab_memory_inject.py` → `/api/memory/context` →
      `interface.render_context(query=...)` → `_profile_layer(query=...)`)
      now renders the profile block with the steering block filtered to
      the rules the gate FIRES for the request (`render_injectable(doc,
      budget, query=...)`). MCP tool `memory_get_profile` description +
      runner response carry `core`/`core_rendered`/`steering` (additive).
      Runner-side deltas go live with Chuck's batched rebuild; the
      injection callback itself is already live and needs no change.)**
- [x] **Promotion pipeline:** `harness_reflection` proposes candidate bullets
      from repeated corrections/accepted steers (≥2–3 occurrences, with
      evidence refs); Chuck adds them. Same lifecycle as proposals.
      **(2026-12-13: `skills/harness_reflection/skill.py`
      `_apply_profile_bullets` — prompt schema + deterministic
      guardrails (kind whitelist, ≥2 occurrences,
      evidence-refs-must-resolve grammar, stable kebab field keys, dedupe
      vs live profile + open proposals, cap 5/run); preference/pitfall
      candidates → digest with the exact `cli/memory-profile.sh add`
      command (Chuck adds — propose-only, run NEVER writes the profile);
      steer candidates → Tier C proposals/ lifecycle (filed with ## Eval
      section). Dry-run over the 13 archived weekly digests
      (`skills/harness_reflection/dryrun_promote.py`) → exit 0, 0 stored
      correction lines archived (true negative — the digests record "0
      corrections" every week; guardrails themselves covered by
      test_skill.py 126/126 incl. promotion + dry-run-writes-nothing
      tests.)**
- [x] **Per-user:** son (and other family users) get their own profile file;
      household vs private scope rules from `memory-conventions` apply
      unchanged. Shared procedural lessons (P1-2) are the thing that *is*
      shared.
      **(2026-12-13: `profile_paths(user_id)` — one JSON+MD pair per user
      under MEMORY_PROFILE_DIR (0700 dir / 0600 files, outside git);
      chuck + dylan (son) tested end-to-end in test_profile_p1_1.py
      (distinct files, each sees only his own bullets, dylan's household
      memory scoped `household` — consent choke point routes
      household/private/medical unchanged; medical never learned.)**
- [x] **Decay:** monthly-org-review flags bullets untouched 90+ days;
      expiry condition per bullet.
      **(2026-12-13: `profile.run_decay` — FLAG-only, never deletes/mutates
      (read-only pass): bullets untouched ≥90d (`MEMORY_PROFILE_DECAY_DAYS`)
      or past a per-bullet `expires_at` are flagged with age + reasons;
      refresh = restate the fact (auto-learn merges evidence) or one-command
      revert. Surfaced by the weekly memory_review digest
      (`skills/memory_review/skill.py` "Profile decay flags" section — the
      weekly digest is a superset cadence of the doc's monthly-org-review
      surface and reuses the existing profile plumbing; test_skill.py
      67/67). Two-sided decay tests in test_profile_p1_1.py (89d no flag /
      91d flag / expiry-only flag / flag-only guarantees.)**

### P1-2. Procedural memory: skill-scoped lessons 🔴 (new in v2)

**Gap:** `harness_reflection` writes friction lessons into *personal* memory.
Execution knowledge ("how to make a good comic") is currently either baked
into SKILL.md by hand or lost. It also leaks: your aesthetic preferences
shouldn't ride along on a shared skill lesson.

**Do:**
- [x] Lesson store: `mcp_knowledge` facts (or a small table) keyed by skill,
      schema: `skill / category / observation / recommendation / scope
      (shared|private) / status (candidate|validated) / evidence (success +
      failure run refs)`.
      **(2026-12-13: the "small table" option — `skills/runner/memory/
      lessons.py`: append-only JSONL keyed by skill under
      MEMORY_LESSONS_DIR/MEMORY_PROFILE_DIR (0700/0600, outside git,
      no compose change), full schema per the doc; restatement refreshes
      the row (delta-only); Tier A candidate writes logged in the uniform
      tier log; validate = human-only (shared=C/private=B); retrieval =
      `query_lessons`/`render_lessons` + POST /api/memory/lessons +
      memory_get_lessons MCP tool + cli/memory-lessons.sh; 61/61 host
      tests, 15/15 throwaway-container endpoint tests.)**
- [x] `harness_reflection` split: personal-preference signals → user profile
      pipeline (P1-1); execution signals → skill-scoped lesson candidates.
      A validated shared lesson may become a SKILL.md edit **proposal**
      (P0-2 path: candidate, eval-checked, human-applied).
      **(2026-12-13: additive `skill_lessons` output class +
      `_apply_skill_lessons()` — execution signals tied to skills in the
      window's jobs route to the lesson store as status=candidate rows
      (cap 5/run, invented skills/evidence rejected); personal paths
      untouched (no capability deletion); digest gains the P1-2 section;
      skill.yml Tier A gains lesson_candidate_write; the store never
      edits a SKILL.md — validated shared lessons go through proposals/
      only; test_skill.py 156/156 incl. both-branch routing + degrade
      path.)**
- [x] Seed from existing archives: kanban friction logs, media-film handoff
      docs, creative-regression findings.
      **(2026-12-13: `lessons.seed_lessons()` — 12 deterministic seeds,
      each with provenance refs (fixture:/archive:): evals/fixtures
      f01–f24 kanban harvest, media-pipeline + extract-frame handoff
      docs, creative-regression failed challenges (writing/critic/
      music), story-studio handoffs. Per skill: media-film 4,
      media-pipeline 3, harness-reflection 1, content-writer 1,
      content-critic 1, song-create 1, story-studio 1. Idempotent;
      all rows land as candidate — a human validates (Tier C shared).)**

### P1-3. Context diet: prune context, not capabilities 🔴 (revised in v2)

**v1 said "cut the surface"; the correction is right** — the garage rule: you
don't throw away the torque wrench because it's rarely used; you don't put
every tool on the workbench every time. 173 tools + ~40 injected skill
descriptions is still too much *in-context*, but the fix is disclosure and
scoping, not deletion. (Vercel/Microsoft results are about per-request tool
count, which is exactly what scoping fixes.)

**Do:**
- [x] **Measure** (needs P2-1): which skills fire, which MCP servers get
      called from which project dir, over 30 days.
      **(2026-12-13: `skills/runner/context_diet.py` — `skill_firing_stats`
      (per-skill job outcomes over the 30-day window from the P2-1 trace
      store) + `mcp_usage_stats` (tool-call telemetry from the P2-1 sink;
      counts accumulate from gateway-telemetry activation — staged inert
      until `TELEMETRY_ENABLED=true` + the batched recreate, explicit
      zero-with-note until then). CLI: `python3 skills/runner/context_diet.py
      report`. Firing history starts 2026-12-13 (trace store new) — the
      window fills as jobs run. Tests: tests/test_context_diet.py 17/17.)**
- [x] **Scope MCP servers per context:** a session in `~/homelab` shouldn't
      carry office-admin/roadtrip/media surfaces. LiteLLM per-key/per-model
      tool allowlists or pi project config.
      **(2026-12-13: implemented as PROPOSE-ONLY per the C1 gate —
      `proposals/2026-12-13-tier2-context-diet-mcp-scoping.md`: gateway
      per-key MCP allowlists (config.proposed.yml at the batched recreate,
      Chuck's explicit-ask rule) + pi project config; the key→surface
      mapping waits for ≥30 days of measured firing counts (measure →
      scope, never guess). Nothing deleted — context scoping only.)**
- [x] **Tighten injected descriptions:** audit the ~40 litellm skill
      descriptions + 73 agent-skill descriptions for overlap; merge families
      (digest-*, review triad) behind router skills so the always-visible
      catalog shrinks while capability count stays flat or grows.
      **(2026-12-13: audit implemented — `description_inventory` measures
      both catalogs (runner 25 skills ~2,147 est. tokens; pi 72 skills
      ~8,302 est. tokens) + pairwise-overlap report. NULL RESULT (Principle
      6, §3 registry): no family exceeds the redundancy floor — digest-*
      is a pipeline of distinct consumers, the review triad has distinct
      scopes; strongest pair one-page-arcade-2d↔3d at Jaccard 0.288, left
      to Chuck. Merging families = Tier C skill-body edits — propose-only
      via the scoping proposal, never automatic (P0-2 direct-edit ban).)**
- [x] **Root context file = ~100-line table of contents** (OpenAI lesson:
      "when everything is important, nothing is"; "graveyard of stale rules").
      **(2026-12-13: `AGENTS.md` created — 109-line pure-TOC root context
      file (pointers to the authoritative docs, no restated rules); the
      repo previously had no root context file. Measured in the budget
      report: ~1,393 est. tokens.)**
- [x] **Deletion only via P0-1 ablation evidence + approval** (Principles
      2 & 4). "Never fired in 60 days" is a *proposal trigger*, not a
      removal warrant.
      **(2026-12-13: honored — this phase deletes NO capability; the
      measurement output marks never-fired skills as proposal triggers
      only (`never_fired()` docstring + report banner); ablation procedure
      already codified in `docs/harness/ABLATION.md` (P0-1).)**

### P1-3a. First-turn context budget — scoped plan (2026-12-11, Chuck-approved direction)

Context for this plan: studio-inkling-mini's real ~30k ceiling (config
claims 128k) is an **OMLX config issue Chuck is handling separately** on
Mac Studio. The LiteLLM-side safety nets stay available as optional quick
wins pending his OMLX outcome: (a) honest `max_input_tokens` (~28k) so
pre-call checks stop trusting the fake ceiling, (b) an actionable
over-limit rejection in `homelab_guardrails.py` (cf_guard pattern) instead
of a raw upstream error.

**C1 — First-turn cost measurement (the key item, per Chuck 2026-12-11).**
We manage context blind: inventory counts exist (~173 tools, ~40 litellm
skill descriptions, ~73 agent-skill descriptions) but nobody has measured
the *token weight* of what a session actually carries before the first
user message.

- [x] **Gateway side (free, immediate):** LiteLLM's prometheus callback
      already exports per-key/per-model token usage — query first-request
      `prompt_tokens` per client as the baseline. No new code.
      **(2026-12-13: no new code by design — the baseline query is written
      into `docs/harness/CONTEXT_BUDGET.md` (gateway row) and the
      scoping proposal's Eval section; runs at the batched recreate.)**
- [x] **Client-side breakdown (pi):** small pi extension/hook logging
      first-turn composition to `metrics.jsonl` (rides P2-1): system-prompt
      tokens · tool-definition tokens (count + total) · skill-catalog
      description tokens · injected memory-block tokens · root-context-file
      tokens. One line per session at start.
      **(2026-12-13: `pi-extensions/context-budget.ts` — one
      `context_budget` line per session at the first agent run (system
      prompt, tool count + snippet tokens, skill-catalog name+description
      tokens, per-context-file tokens; est. ceil(chars/4), labeled; counts
      only, never text; eval/benchmark exclusion; install per its README —
      Chuck-side). pi is skill-driven: no gateway memory-block injection
      (P2-3 scope discipline), so the memory-block component is n/a for
      pi. Syntax-checked (node --check).)**
- [x] **Chat side:** skill-runner logs total pre-user token estimate per
      request (memory-block instrumentation exists; extend it).
      **(2026-12-13: `_chat_direct` now logs `context-budget:
      est_pre_user_tokens=... system_chars=... memory_chars=...` per
      request (est. ceil(chars/4); metadata only). Live at Chuck's
      batched skill-runner rebuild; endpoint regression green
      (throwaway-container test_traces_endpoints.py 19/19).)**
- [x] **Deliverable — context budget report:** client × component × tokens
      (first turn) table + Grafana panel + weekly refresh (morning-brief
      pointer). Sets evidence-based per-client budgets (pi lean; chat has
      headroom per memory_todo Q8's ~4k memory cap).
      **(2026-12-13: `docs/harness/CONTEXT_BUDGET.md` — generated by
      `python3 skills/runner/context_diet.py report` (client × component ×
      tokens table, firing stats, inventory + overlap audit, C1 gate
      status). Grafana panel DEFERRED with reason → P3-3 (staged compose
      scope; /api/traces/summary + /metrics data surfaces ready). Weekly
      refresh = re-run the command (scheduler-able; the weekly reflection
      digest cadence exists); morning-brief pointer recorded as a
      propose-only one-liner in the state log (morning-brief is a
      published human news digest — behavior change beyond doc scope).)**
- [x] **Gate:** numbers exist for pi + at least one chat client BEFORE any
      C2 scoping cut is proposed; cuts cite report lines (measure → scope,
      never guess).
      **(2026-12-13: gate honored — the scoping proposal is propose-only
      and its apply conditions require the runtime numbers (pi extension
      sessions + chat per-request logs + gateway first-request baseline)
      to exist first; the report carries the gate-status section.)**

**C2 — Dynamic tool scoping: catalog + fetch-on-demand (direction agreed
with Chuck 2026-12-11).** The ChatGPT conversation described a router that
selects and loads relevant skill/tooling per request. The safe form of
that (Anthropic tool-use research, cited in the same conversation) is
*progressive disclosure with on-demand retrieval*, not upfront selection:

- [x] **Stage 1 — static scoping** (P1-3 bullet 2): per-project/per-key
      allowlists; a `~/homelab` session carries no media/roadtrip/office
      surfaces. Cheap, no classifier risk, do first.
      **(2026-12-13: propose-only via
      `proposals/2026-12-13-tier2-context-diet-mcp-scoping.md` — apply
      gated on ≥30 days of measured firing counts + the C1 runtime
      numbers + Chuck's explicit-ask recreate. Nothing deleted.)**
- [x] **Stage 2 — catalog + fetch:** small always-loaded core set;
      everything else ships as name + one-line description; full
      definitions retrieved on demand. Optional cheap-model pre-classifier
      on the first message *suggests* an initial subset — advisory only.
      **(2026-12-13: ALREADY SHIPPED by the mcp_skills tool-gateway
      pattern (`list_skills`/`run_skill`/`get_skill_job` — three tiny
      always-on tools; per-skill detail fetched on demand; mcp/servers/
      skills/server.py). The optional pre-classifier deliberately NOT
      built (adds a model call + failure mode for a suggestion the fetch
      path already makes recoverable) — recorded in §3 so it is not
      re-litigated.)**
- [x] **Misclassification is recoverable by design:** anything omitted can
      still be fetched mid-task; nothing is ever removed (Principle 2). A
      wrong pre-classification costs one fetch round-trip, not a missing
      capability.
      **(2026-12-13: design property upheld — the scoping proposal's Risk
      section mandates it (omitted surfaces stay fetchable; scoped-out
      surface that fires gets added back); no removal anywhere in this
      phase.)**
- [x] **Evidence gate:** C1 before/after per client; a scoping change that
      cuts first-turn tokens without raising correction rates (P2-1 KPI)
      is a win; the reverse reverts.
      **(2026-12-13: gate written into the proposal's Eval section with
      the concrete instruments (gateway prometheus first-request
      prompt_tokens; pi metrics.jsonl context_budget lines; chat
      est_pre_user_tokens logs; golden.py compare). Before/after runs
      pending the runtime numbers — the gate is what blocks any apply
      until they exist.)**

### P1-4. Dreaming cadence + explicit autonomy ladder 🟡 (new in v3)

**Idea (ChatGPT conversation, adopted):** name the background learning loops
explicitly ("dreaming") and codify — per operation, not per topic — what runs
automatically vs. what needs human approval. `harness_reflection` already
lives this (Tier 0 auto memory writes / Tier 1 propose-only); this makes the
ladder explicit and extends it to the new loops (P1-1 profile, P1-2 lessons,
P2-3 gateway extraction).

**Governing line:** autonomy is granted by **blast radius + reversibility**.
Reversible, own-data-scoped, provenance-carrying, behavior-neutral writes are
auto. Anything that changes how the agent *behaves* or what it *can do* — or
touches shared/household state or other users — requires approval.

| Tier | Operations | Autonomy |
|---|---|---|
| **A — automatic** | Memory fact writes/supersedes (current Tier 0) · personal friction lessons · execution traces + telemetry (P2-1) · successful artifacts archived as examples (with privacy scope) · confidence decay / expiry on inferred items · lesson *candidate* drafts (status=candidate) | Auto; always logged with evidence refs; user-visible in weekly digest + reviewable/deletable |
| **B — auto with periodic human review** | Contradiction resolution among existing memories · candidate→validated promotion *within personal memory* · regenerated **draft** sections of the profile / project summaries | Auto-applied but flagged in the digest; Chuck can veto/revert; drafts never overwrite an approved section without sign-off |
| **C — approval required** | Adding/editing steering rules + core profile sections · skill-body / prompt / workflow edits · removing or merging skills/tools · changes to shared (household) lessons or anything affecting another user · harness-architecture changes | Propose-only via the existing `proposals/` lifecycle (what Tier 1 already does) |

**Earned-autonomy mechanism** (the sharpened version of ChatGPT's
"promotion — configurable"): autonomy is granted **per operation type** on
evidence, and revocable by incident. Example: "lesson promotion within
personal memory: 10 consecutive eval-passing promotions + zero user
overrides → move Tier B→A, re-review quarterly." Nothing about skill-body
edits or steering rules moves tiers until the golden suite (P0-1) has
measured them safe AND Chuck approves the tier change.

**Standing consent — personal auto-sync (DECIDED by Chuck, 2026-12-11):**

> "I really want it to be frictionless and that's part of what I want for
> memory. As long as it's scoped to one's personal key that's fine and should
> be an automatic thing. Its storing info / accessing family memories is
> maybe a bit more challenging and we need a mechanism for that. That should
> be opt-in / explicitly stated perhaps?"

This is the quoted user statement the memory/session-scope guardrails require.
Design:

- **Personal key → frictionless (auto).** Sessions from a registered personal
  key/hostname sync automatically at closeout — no offer, no prompt. Consent
  registry on the homelab side (per-key, per-hostname allowlist, e.g. a
  `consent` table or config read by the sessions MCP server): chuck's key is
  enrolled; everyone else's stays prompt-per-session. Revocable with one
  command (`sessions-consent revoke <key|host>`), and the weekly digest lists
  what synced so it stays visible.
- **Exclusions (pragmatic, not perfect):** a "don't sync this session" voice
  /slash command that uploads nothing and marks the session; optional
  exclusion of sessions where medical-transcription skills ran (tag-based),
  so medical voice-note transcripts don't ride along by default. Exclusion
  rules are Tier C (explicit); default is sync.
- **Household/family scope → explicit (opt-in), mechanism needed.** Writing
  `household=true` memories, sharing a lesson/project state across identities,
  or any cross-user access stays a deliberate statement ("the family should
  know X") — Tier C in the ladder, unchanged. Review mechanism: the existing
  **`memory-review`** weekly digest (lists new/updated private + household
  memories with IDs so Chuck can correct/delete) is the standing safety net —
  extend it to also list *auto-synced session count + household writes
  proposed* per week, so household scope changes never happen silently.
- **Derived data follows the source:** deleting a session (or revoking
  consent) must also purge derived profile bullets/lessons that cite it
  (evidence-ref check), matching the P2-3 temp-chat/delete safeguard.

**Dreaming cadence:**

| Loop | Cadence | Surface |
|---|---|---|
| Per-interaction extraction | Async, post-response | Chat clients via the LiteLLM callback path (P2-3) **+ pi sessions for consent-enrolled personal keys (auto-sync above)**. Non-enrolled keys: prompt-per-session. |
| Weekly reflection | Sun 23:00 (exists) | `harness_reflection` Tier 0/1 + P1-2 lesson candidates + P1-1 profile-bullet candidates |
| Weekly memory-review | exists | Extended per above: synced-session list + household-write review |
| Monthly | New | Gardener (P2-4) + memory-quality pass: contradiction sweep, stale/expiry review, dedupe, backup verification |

- [x] Write the ladder into the repo (extend `proposals/README.md` or the
      principles file) so every future dreamer/proposer job declares its
      tier per operation in its `skill.yml`.
      **(2026-12-13: `proposals/README.md` gains an "Autonomy ladder (P1-4)"
      section — the A/B/C table (per operation, not per topic), the governing
      line, earned-autonomy + revocation rules, the human transition path via
      `cli/proposals.sh`, and the uniform-tier-logging contract. Per-job
      `autonomy_tiers:` declarations added/ reconciled in
      `skills/memory_dreamer/skill.yml` (supersede_repair moved A→B per the
      ladder table; profile_bullet_write added to A; core_section_draft added
      to B), `skills/harness_reflection/skill.yml` (A: supersede/correction/
      lesson writes; C: proposal/steer/proposal-bullet candidates — propose-
      only), `skills/memory_review/skill.yml` (read-only over user data;
      writes only its private artifact). Host tests: propose-only AST guard
      extended to tierlog.py + steering.py — 80 checks PASS.)**
- [x] Implement Tier A logging uniformly (every auto write lands in the
      weekly digest with evidence + a one-command revert path).
      **(2026-12-13: new `skills/runner/memory/tierlog.py` — ONE sink
      (`MEMORY_TIER_LOG`, default `/home/chuck/data/user-model/tier_log.jsonl`,
      0700/0600, rotated, text-free JSONL: ids/field-keys/evidence-refs only)
      + ONE format (at/tier/user/surface/operation/source/agent/scope/
      evidence/revert). Hooks wired into every auto-write surface:
      `interface.learn_from_turn` (fact_write / reflection_write / dedupe_
      refresh; household → Tier C), `interface.write_dreamer_fact`
      (dreamer_<kind>, tier from caller metadata — synthesis marks inferred-
      preference B), `profile.auto_learn` (bullet_create / bullet_update;
      household derivations → C), `profile.draft_core_sections` (core_draft
      → B), `harness_reflection` (tier_evidence carried into every Tier-0
      write; proposal_filed / steer_proposal_filed → C with dismiss revert).
      `memory_review` digest renders the new "Tier A/B auto-write log"
      section (counts + newest entries with evidence + revert path; empty
      window renders explicit _none_; broken sink degrades to a visible
      note). New suite `skills/runner/memory/tests/test_tier_log.py` 66/66;
      harness_reflection 139/0; memory_review 74/74; all 11 pre-existing
      suites re-run green with hermetic tier-log sinks.)**
- [x] Decide the chat-client extraction privacy posture explicitly (what the
      callback may store, retention, temp-chat exclusion) before P2-3 builds.
      **(2026-12-13: `docs/harness/EXTRACTION_PRIVACY.md` — cites the §3
      standing-consent quote (Chuck 2026-12-11) without inventing new consent;
      conservative durable-fact-only extraction; the full gate chain by env
      var NAME (MEMORY_CAPTURE_ENABLED default-false, MEMORY_CAPTURE_
      IDENTITIES enrollment, MEMORY_INJECT_MODELS, turn-char bounds, inflight
      cap, memory-echo self-block, fail-closed); temp-chat exclusion at the
      gate (`metadata.temp_chat` → skip); retention + provenance (transcripts
      stay in the privacy-gated session store; facts carry evidence refs;
      delete/consent-revoke cascade is a P2-3 build requirement); pi coding
      sessions stay skill-driven (no gateway injection); captured facts are
      Tier A in the ladder. No code changed — the M6 capture gate already
      implements the cited posture.)**

### P2-1. Execution traces + first-pass-success KPI 🟡

**Gap:** we capture conversations (sessions) but not execution outcomes, so
we know *that* Chuck was unhappy, not *why*. Also no harness-level KPI.

**Do:**
- [x] ~~pi extension/hook writing `metrics.jsonl` events~~ → **REVERSED in
      favor of a gateway/universal callback (Chuck, 2026-12-12).** A client-side
      pi extension (`pi-extensions/execution-tracer.ts`) was built and committed
      (`c6e5c76`), then **removed** (`git rm`) because the gateway approach is
      strictly better for the "all clients" goal — see the plan below. The
      extension covered pi only and required a per-machine install; the gateway
      covers pi + Siri + Dylan + guests + chat clients with one server-side
      callback and zero client software.
      **(Removed 2026-12-12. Tradeoff accepted: pi-NATIVE tool errors
      (`bash`/`read`/`write`/`edit` execute in the pi process, never through
      the gateway) and loop-police verdicts are NOT gateway-capturable. Fine
      for the primary KPI; revisit only if those specific signals are ever
      needed — that would be the one case for a pi-native hook.)**
- [x] For media/creative jobs: persist workflow config, prompts, model/
      checkpoint ids, seeds, reference images alongside artifacts (already
      partly done in the media job ledger — extend to skill-runner jobs).
      **(2026-12-13: skill-runner jobs now persist alongside artifacts via
      the durable job index (MySQL `skill_jobs`, whole job record as JSON:
      `params` carries prompts/seeds/reference-image refs, plus
      `tool_bundle`/`model_alias`/`checkpoint` through the checkpoint API)
      AND the new execution-trace store — `skills/runner/execution_traces.py`
      `record_job_terminal` (wired into `_persist_job` on terminal states)
      appends one row per terminal job: job/skill/status/user/run/channel/
      created+completed/duration_s/error clip/artifact_path/model_alias/
      tool_bundle/`workflow` flag/checkpoint_stage. The trace row LINKS the
      workflow config without duplicating free-form text; the media pipeline
      keeps its own jobs.jsonl ledger. 0700/0600, append-only, fail-safe
      (never fails a job). Tests: tests/test_execution_traces.py 18/18,
      throwaway-container tests/test_traces_endpoints.py 19/19.)**
- [x] **Primary KPI: first-pass task success rate** (task accepted without
      user-requested correction). Track explicitly: accepted / corrected /
      rejected / unknown — never infer success from silence. Supporting:
      revisions per task, correct-skill-selection rate, tool failure rate,
      time-to-acceptable, tokens (diagnostic only, never the goal —
      Principle 1/4). **(2026-12-12: Created `skills/runner/execution_metrics.py`
      — queries kanban MySQL (tasks + taskEvents + usage tables) and exports
      Prometheus metrics: `task_first_pass_success_total{outcome}`, QA rounds
      histogram, time-to-accept histogram, tokens by role. Classification:
      accepted (done with qaRounds ≤ 1 and no resolution) / corrected (done
      with resolution = went through needs_attention → restart) / rejected
      (needs_attention) / unknown (in progress). Wired into skill-runner
      /metrics endpoint. Tests: 10/10 green.)**
- [x] Feed metrics + traces into `harness_reflection` as first-class inputs
      (upgrades weakness mining from "read 4 transcripts" to population
      stats); small Grafana panel; weekly digest pointer already exists.
      **(2026-12-13: traces are a first-class reflection input —
      `skills/harness_reflection/skill.py` `_collect_trace_summary` feeds
      `execution_traces.trace_summary` (per-status/per-skill counts, duration
      p50/p95, telemetry tool-failure counts; metadata only, never text) into
      the analysis payload, the digest ("traces (P2-1)" lines), and the
      signal count; degrades to None when the store is empty/unavailable.
      Covered by test_skill.py 163/163 incl. `test_trace_summary_input`.
      Metrics side already live: `execution_metrics.py` on /metrics
      (Prometheus) + kanban spend as a reflection input. The gateway
      telemetry callback (`litellm/homelab_telemetry.py` → POST
      /api/traces/telemetry → telemetry.jsonl) is BUILT and STAGED INERT
      (compose mount + TELEMETRY_* env NAME passthrough default-false +
      `config.proposed.yml` callbacks entry, pre-validated 2026-12-13;
      tests/test_homelab_telemetry.py 26/26; no litellm restart/recreate).
      DEFERRED with reason: the small Grafana panel — staged compose/stack
      changes are P3-3 scope and the data surfaces (/api/traces/summary +
      /metrics) are ready; the panel JSON stages with the P3-3 compose
      work.)**

#### P2-1 gateway telemetry callback — PLAN (deferred until M6 settles)

**Decision (Chuck, 2026-12-12):** capture execution telemetry at the
**gateway** (universal, server-side), not via a client-side pi extension.
One callback covers pi + Siri + Dylan + guests + chat clients with zero
client software. The pi extension built for this was removed (see above).

**Do NOT build yet — two reasons:**
1. **M6 gateway capture is landing in parallel right now.** The M6
   memory-capture callback (`litellm/homelab_memory_capture.py`) is under
   active edit (uncommitted work on `main.py` capture endpoint, compose,
   apply script as of 2026-12-12). Building a competing gateway callback
   this second invites a conflict. Wait for M6 to commit/settle.
2. **Most of P2-1 is already covered server-side** (table below) — a new
   callback only adds the guard-fired + model-usage deltas.

**Distinction — M6 capture ≠ P2-1 telemetry (same infra, different payload):**
- **M6 `homelab_memory_capture.py`** captures conversation *text*
  (user+assistant turns) → POSTs to skill-runner `/api/memory/capture` →
  `interface.learn_from_turn` (memory extraction). Payload = messages.
- **P2-1 telemetry** would capture *execution events* (tool calls, errors,
  durations, model, identity, guard verdicts) → KPI/observability. Payload
  = telemetry events. **Different consumer, different sink — do NOT merge
  into the memory-extraction path.** Share the *pattern*, not the endpoint.

**Already covered server-side (no new capture needed):**

| P2-1 metric | Source (already live) |
|---|---|
| First-pass success KPI | `skills/runner/execution_metrics.py` (kanban DB) |
| Skill/job failure rate | `skills/runner/jobs_metrics.py` → `skill_jobs_total{status}` |
| Revision/rerun rate | `skills/runner/jobs_metrics.py` → `skill_jobs_rerun_total` |
| Token spend | LiteLLM spend tracking (per-key/per-model) |
| Job duration | `skills/runner/jobs_metrics.py` histogram |

**What a gateway telemetry callback would ADD (the only real deltas):**
- Guard fired/blocked events (`litellm/homelab_guardrails.py` precedent).
- Model-usage telemetry per identity (beyond spend totals).
- (Optional) MCP tool-call success/failure at the proxy edge.

**Implementation recipe (reuse the M6 capture pattern — proven, in-tree):**
- Model it on `litellm/homelab_memory_capture.py` once M6 lands. Reuse:
  - **Gating chain** (`_capture_target`-style): enabled flag → model
    allowlist → identity enrollment → fail-closed. Silent skip on any
    miss, never an error (telemetry must never break a chat turn).
  - **Identity resolution**: `end_user_id` then `user_id` off
    `user_api_key_dict`; enrollment via a comma-separated NAMES allowlist,
    keys resolved through the shared `MEMORY_INJECT_IDENTITIES` map (one
    rotation point).
  - **Transport**: fire-and-forget on `asyncio.to_thread` (the blocking-fetch
    self-deadlock lesson — the runner's extraction calls BACK into litellm,
    so the proxy event loop must stay free). Bounded live-task set with
    done-callbacks.
  - **Both hooks**: `async_post_call_success_hook` (non-streaming) +
    `async_post_call_streaming_iterator_hook` (wrap the chunk iterator,
    yield unchanged, fire only on a normally-completed stream).
  - **Logging**: attach the module's own flushing StreamHandler (litellm
    configures handlers only for its own namespaces; a bare logger falls to
    lastResort=WARNING+ and INFO receipts vanish — lesson recorded in the
    inject/capture modules 2026-12-12).
  - **Env conventions**: `*_ENABLED` default false (inert until Chuck flips),
    `MEMORY_CAPTURE_*` / `MEMORY_INJECT_*` naming, compose passthrough.
- **Sink:** a telemetry endpoint (NOT `/api/memory/capture`) or a Prometheus
  counter/gauge in the callback itself; keep it out of the memory-extraction
  path so the two never cross-contaminate.
- **Exclusion:** eval/benchmark sessions (the flow-next lesson) — tag via a
  metadata flag or model/identity allowlist, same as the extension did.
- **Go-live:** needs a litellm recreate (Chuck's explicit-ask rule, same as
  M5/M6). Batch with the M6 recreate if timing allows — one restart, not two.

**Sequencing:** (1) M6 capture commits + settles → (2) build the telemetry
callback on the same pattern → (3) batch the litellm recreate with M6's.
Until then, P2-1's headline KPI + supporting metrics are already live via
`execution_metrics.py` + `jobs_metrics.py` + LiteLLM spend.

### P2-2. Per-skill quality gates + bounded revision loops 🟡

**Do:**
- [x] Extend the `creative-regression` pattern beyond creative skills:
      task-specific rubric per major skill family (song, comic, infographic,
      presentation, research brief, video), scored by deterministic checks
      first, LLM-judge second, **calibrated against Chuck's real
      accept/reject history** (from P2-1).
      **(2026-12-13: `skills/runner/quality_gates.py` — 6 family rubrics
      (song/comic/infographic/presentation/research_brief/video), each
      with versioned deterministic checks (the evals/golden.py check
      vocabulary, self-contained for the runner path) + advisory
      LLM-judge criteria that NEVER flip a deterministic verdict (P0-1
      posture: judge second, excluded from the arbiter verdict by
      default; "no LLM in a check — ever" per creative-regression).
      Calibration hook `calibration()` reads the P2-1 outcome feed
      (execution_metrics accepted/corrected/rejected/unknown) best-
      effort + pure cross-tab of scored gate runs; zero-with-note until
      scored history exists (same posture as context_diet.py). Runner
      wiring: POST /api/quality-gates/evaluate,
      GET /api/quality-gates/rubrics, POST /api/quality-gates/calibration
      (additive, user-key auth; staged — live at the batched rebuild).
      Tests: skills/runner/tests/test_quality_gates.py 33/33 host +
      tests/test_quality_gates_endpoints.py 28/28 throwaway container.)**
- [x] Bounded auto-revision: max 1–2 cycles inside a skill before handing
      back with known-weak spots flagged. No agent-critic chains of
      unbounded depth.
      **(2026-12-13: `run_bounded_revision()` — hard cap
      `MAX_REVISION_CYCLES = 2` (default 1; any larger request clamps,
      two-sided tested); reviser receives deep copies and can never
      mutate the rubric/scorer/verdict (evaluator outside the loop,
      Principle 5); cap-out / reviser-failure / non-string output all
      escalate propose-only with weak spots flagged + an explicit
      "delivery BLOCKED — do not ship" note; the module never files or
      applies anything. Per-skill adoption (skill-body edits) is
      propose-only: proposals/2026-12-13-tier2-p2-2-skill-gate-adoption.md.)**
- [x] Critical failures (facts, privacy, functional breakage) block delivery
      regardless of score.
      **(2026-12-13: critical classes facts/privacy/functional on rubric
      checks + TWO universal critical checks for every family (empty
      output = functional breakage; secret-like-content scan via
      memory.policy.is_secret_like — fail-closed: policy unavailable
      blocks rather than waves through). Verdict `blocked` overrides
      pass/fail regardless of score — tested both sides (privacy block
      with all other checks passing; facts block on unsourced research
      brief; functional block on broken JSON/empty output; blocked +
      weak spots co-listed for handback).)**
- [x] Note the counter-evidence before doubling down: the one published
      ablation (NLAH arXiv 2603.25723) found a reviewer agent *lowered*
      success 8%, and >4 handoffs "almost always failed" (Microsoft). Our
      QA chain earns its keep only if the golden suite says so — A/B it.
      Cap handoff depth at 4.
      **(2026-12-13: counter-evidence recorded in the module docstring +
      this box + the adoption proposal (Principle 6 — null results
      first-class). `MAX_HANDOFF_DEPTH = 4` enforced in
      `run_bounded_revision` (depth 5 refused without running; depth 4
      allowed — two-sided tested). The A/B is the adoption gate:
      proposals/2026-12-13-tier2-p2-2-skill-gate-adoption.md carries the
      `## Eval` verdict rule (adopt a family only on a no-regression
      golden.py compare; otherwise dismiss + §3 registry). DEFERRED with
      reason: running the A/B itself — no scored gate-on baseline exists
      yet (first golden.py run after the batched rebuild is the "before"
      capture; consumes model budget, Chuck's call).)**

### P2-3. Automatic profile injection at the gateway (chat clients) 🟡 (new in v2)

**Gap:** today personalization depends on the agent choosing to call
session-memory / memory tools — inconsistent across clients (Siri,
OpenWebUI, pi, skill-runner). ChatGPT's LiteLLM-hook idea is sound; the
infrastructure precedent already exists in `litellm/homelab_guardrails.py`.

**Do:**
- [x] LiteLLM callback: for chat-class models/keys, resolve caller identity
      → inject core profile (~750 tok) + top scoped memories + active project
      summary (budget ~4k tokens total, adaptive to query type).
      **(2026-12-13: P2-3 audit vs live M5/G9 — SHIPPED, no rebuild
      needed. `litellm/homelab_memory_inject.py` (M5, LIVE since
      2026-12-12 — verified live: prompt_tokens 25→1513) resolves the
      server-validated identity → POST `/api/memory/context` →
      `interface.render_context` renders core profile (~750, query-
      filtered) + project summary (relevance-gated) + top scoped
      memories under `MEMORY_INJECT_BUDGET` (default 4000, Q8). Delta:
      none — audit table in `docs/harness/IMPROVEMENT_STATE.md`
      2026-12-13 P2-3 entry.)**
- [x] Safeguards (all from the ChatGPT list, all correct): server-validated
      identity only; private/household scopes enforced; exclude internal/
      agent/dreamer calls (no recursive memory); dedupe across retries/
      streaming; **memory failures non-blocking**; temp-chat and
      delete-the-derived-data support; work-confidential data kept out.
      **(2026-12-13: P2-3 audit — 6 of 8 safeguards SHIPPED in live M5 +
      staged M6 capture: server-validated identity (fail-closed identity
      map), scope enforcement (caller-key resolution + consent choke
      point; capture never writes household), internal/dreamer exclusion
      (service keys absent from the map + chat-model allowlist +
      memory-echo self-block), MARKER dedupe across retries/streaming,
      non-blocking on every failure path (asyncio.to_thread), temp_chat
      gate. TWO GAPS found NOT implemented — both behavior-changing,
      routed propose-only per shared constraint (d):
      `proposals/2026-12-13-tier2-p2-3-audit-remediation.md` — (1)
      delete/consent-revoke cascade (EXTRACTION_PRIVACY.md §4 build
      requirement; interim = weekly digest decay flag, flag-only);
      (2) work-confidential exclusion (no classifier/gate anywhere;
      §3 registry). No live behavior changed by the audit.)**
- [x] Coding-agent surfaces (pi) stay skill-driven — injected chat memory in
      a coding session is noise. Scope this to chat clients only.
      **(2026-12-13: P2-3 audit — SHIPPED: `MEMORY_INJECT_MODELS`
      allowlist excludes coding surfaces (empty allowlist = fail-closed,
      no injection); pi stays skill-driven via the session-memory skill
      path — P1-3a C1 measures pi WITHOUT a gateway memory block (n/a by
      design, CONTEXT_BUDGET.md).)**
- [x] `memory_get_profile` / `memory_explain` MCP tools ("why do you think
      this?") so injection is inspectable.
      **(2026-12-13: P2-3 audit — SHIPPED via M3/G9 (2026-12-12):
      `memory_get_profile` + `memory_explain` (plus `memory_correct` /
      `memory_get_project`) in `mcp/servers/memory/server.py`, backed by
      `skills/runner/memory/tools.py` — per-user scoping (model can never
      supply a user_id), ownership fail-closed, every evidence ref
      resolved against the real stores, never fabricated. Runner
      endpoints `/api/memory/{correct,project,explain}` +
      `/api/memory/context`. Activation: next `mcp_memory` restart + the
      batched runner rebuild (Chuck's call).)**

### P2-4. Rot control: expiry + doc-gardener 🟡

- [x] One-line provenance per guard/skill/hook: exists because <incident>,
      re-check when <model change/date> (registry doc; OpenAI's
      doc-gardener pattern).
      **(2026-12-13: `docs/harness/PROVENANCE.md` — 22 entries covering
      every harness-critical surface (4 gateway callbacks, the deploy
      gate, 7 runner guard modules, 4 harness skills incl. the new
      gardener, the pi context-budget extension, both eval arbiters,
      the proposals CLI, and the external loop-police hook), each a
      one-liner `exists because <incident/origin>, re-check when
      <condition/date>`. Executable control, not prose:
      `evals/provenance.py validate/verify/self-test` (inventory
      coverage + row well-formedness + no dangling paths) —
      `python3 tests/test_provenance_registry.py` 25 PASS incl. the
      full inventory listing; `evals/provenance.py verify` PASS
      (22 rows / 22 inventory). Scope rule (harness-critical surfaces
      only; content skills stay under SKILL.md provenance +
      evals/preserved.json) documented in the registry header.)**
- [x] Monthly gardener agent (reuses reflection plumbing, propose-only):
      scan sessions for harness-caused erratic behavior + stale docs →
      fix-up proposals. Prune-before-plant, with P0-1 evidence.
      **(2026-12-13: `skills/harness_gardener/` (skill.py + skill.yml +
      test_skill.py) — monthly doc-gardener reusing the reflection
      plumbing (scheduler dispatch, optional single-LLM-pass, tier-logged
      Tier-C proposal artifacts). Signals: (1) PROVENANCE.md re-check
      dates lapsed → fix-up proposals (never edits the registry);
      (2) P2-1 trace store: per-skill failure clusters (>=3 failed jobs)
      + gateway tool-fail ratio >=0.5 → investigate proposals. Evidence
      refs must resolve against real inputs (registry rows / trace
      skills / existing golden-ablation artifacts — never invented).
      PRUNE-BEFORE-PLANT enforced IN CODE: prune/delete/retire/merge
      proposals are dropped without a golden:/ablation: ref, and golden
      refs require an actual evals/results/latest.json. Caps: 5/run
      (<=3 deterministic + <=2 LLM). Writes ONLY proposals/ + its
      artifact dir (sandbox-canary tested). Scheduling staged INERT:
      `monthly-harness-gardener` entry in scheduler/schedules.json is
      `enabled: false` (1st of month 16:00 CT, clear of the 04:00 dreamer
      window) — activation is Chuck's. Tests:
      `python3 skills/harness_gardener/test_skill.py` 44 PASS (both
      sides: stale entry fires / fresh registry silent; prune gate both
      ways; LLM-failure degrade; dedup; cap; sandbox canary); added to
      test_propose_only_guard.py PIPELINE_MODULES (88 PASS); throwaway
      container import+run degradation check passed (no rebuild).)**

### P2-5. Rules → scripts, tested both ways 🟡

(From v1; ChatGPT didn't cover — stands.) Only 4–16% of prose security rules
in the wild have a real control (arXiv 2608.23550); our hard rules
(secrets, publish-zone, memory scope, deploy gates) are mostly prose.

- [x] Audit hard rules → convert the costly ones to executable guards
      (pi pre-tool hooks / git hooks / CI / LiteLLM callbacks).
      **(2026-12-13: audit table in `docs/harness/RULE_GUARDS.md` —
      11 hard rules dispositioned: 2 CONVERTED to
      `scripts/rule_guards.py` (secret-leak scan-text; destructive-command
      check-command incl. the doc's own `rm -rf /tmp/scratch` vs
      `rm -rf /` contract; opt-in pre-commit hook installer, never
      auto-installed), 1 CONVERTED as the P2-4 registry validator
      (`evals/provenance.py`), 5 ALREADY GUARDED (deploy gate →
      litellm-config-apply.sh; memory scope → consent/tierlog/steering;
      publish-zone → filebridge publish_engine.py; frozen fixtures →
      golden.py; no-litellm-restart → explicit-ask lifecycle), 3 NOT
      CONVERTED with reason (commit rule, dreamer-window timing, all
      process/human gates — a technical control would be too coarse or
      fight the sanctioned path). Declined conversion (publish-zone) in
      the §3 registry.)**
- [x] Two-sided tests per guard: must-fire AND must-not-fire cases
      (`rm -rf /tmp/scratch` allowed, `rm -rf /` blocked). Apply to
      loop-police config and existing validators too.
      **(2026-12-13: `python3 tests/test_rule_guards.py` 50 PASS —
      must-fire + must-not-fire per guard, redaction (findings never
      echo the secret value), CLI exit codes, hook installer
      idempotence. `python3 tests/test_loop_police_two_sided.py` 14
      PASS — runs the SHIPPED pi-loop-police detectors (byte-identical
      copy, sha256-verified) + SHIPPED loop-police.json through the pi
      install's jiti loader: semantic + character loops must fire,
      distinct content + code fences must not, config keeps detectors
      enabled; skips gracefully without the toolchain. Existing
      validators already two-sided: quality gates pass+fail paths
      (P2-2 suite), golden.py self-test.)**
- [x] "Scripts measure, agents judge": review/verify skills must cite
      script-produced facts, never self-reported success (qa-verify
      formalize).
      **(2026-12-13: `agents-skills/qa-verify/SKILL.md` hard rule 4 added
      — every verification claim must cite a script-produced fact
      (command + exit code + output excerpt); self-reported success is
      never evidence; claims with no measurable script go to `## Could
      not verify`; names the executable guards (rule_guards.py,
      evals/provenance.py) as the mechanical-check entry points, per
      docs/harness/RULE_GUARDS.md.)**

### P3-1. Failure-mining upgrades in harness_reflection 🟢

(From v1.) Enrich failure records (terminal cause + causal status + exactly
one targeted component); every proposal carries a falsifiable prediction
checked next cycle; maintain a "passing behaviors to preserve" list from the
golden suite; reflection agent greps the session store instead of ingesting
big prompts.

- [x] Failure records enriched: terminal cause + causal status + exactly one
      targeted component.
      **(2026-12-13: `skills/harness_reflection/skill.py` —
      `_CAUSE_PATTERNS` + `_classify_failure()` map trace failures to a
      terminal cause (timeout/connection/permission/resource/not_found =
      confirmed; config/validation = suspected); `mine_failures()` emits
      exactly ONE targeted component per record (skill name → first repo
      path in the error text → "harness" fallback), wired into
      `_job_signals()["failure_mining"]`, the analysis payload, and a new
      digest section "## Failure mining (P3-1)". Tests:
      `python3 skills/harness_reflection/test_p3_1_failure_mining.py`
      77 PASS.)**
- [x] Every proposal carries a falsifiable prediction, checked next cycle.
      **(2026-12-13: same file — the proposal prompt now requires a
      `prediction` field + a `prediction_checks` ledger; `_apply_proposals`
      SKIPS any proposal without a non-blank prediction (reason
      "<slug>: no falsifiable prediction (P3-1)"); `_proposal_markdown`
      renders "## Prediction (falsifiable — checked next cycle)"; next
      cycle reads predictions back from existing proposal files
      (`_prediction_from_proposal_file` / `_augment_predictions`; placeholder
      "_(…" and missing files → no check) and `_analyze` filters the ledger
      to real open slugs with verdicts normalized to held|failed|unknown;
      digest section "## Prediction ledger (P3-1)". `run()` returns
      `prediction_checks`. Tested both directions in
      `test_p3_1_failure_mining.py` (prediction-less proposal rejected /
      predicted proposal accepted; ledger verdict normalization).)**
- [x] "Passing behaviors to preserve" list from the golden suite.
      **(2026-12-13: `_collect_preserve_behaviors()` reads golden results
      (`HARNESS_REFLECTION_GOLDEN_RESULTS`, default
      `evals/results/latest.json`), keeps ONLY `passed is True` entries,
      caps at `MAX_PRESERVE=20`, degrades to `[]` on missing/malformed
      files; feeds the digest section "## Behaviors to preserve (P3-1)"
      and the `run()` inputs. Tested: pass-only filter / cap / degrade.)**
- [x] Reflection agent greps the session store instead of ingesting big
      prompts.
      **(2026-12-13: `_score_turn()` scores transcript turns (user
      correction +3 via `_CORRECTION_RE`, focus-term +1 via `_FOCUS_RE`;
      regex fixed — `(?<![A-Za-z])(no[.,]|…)` instead of a `\b` that never
      matched after punctuation); `_select_focused_turns()` keeps the
      highest-scored turns within `MAX_SESSION_CHARS` then re-emits them
      chronologically; `_read_transcript_excerpts` now parses the whole
      transcript and returns only the focused selection. Legacy whole-file
      mode retained behind `HARNESS_REFLECTION_GREP_FOCUS=0`.
      `skill.yml` gains config keys `max_failure_records`, `max_preserve`,
      `golden_results`, `grep_focus_sessions`. Regression:
      `python3 skills/harness_reflection/test_skill.py` 164 PASS.)**

### P3-2. Self-healing error messages 🟢

Sweep `scripts/`, `skills/runner/`, custom validators: error text contains
the fix (OpenAI: "inject remediation instructions into agent context").

- [x] Sweep complete: every error-emission site in the swept surfaces
      carries the fix; executable control + two-sided tests live; audit
      doc written.
      **(2026-12-13: swept `scripts/`, `cli/`, `evals/`, `skills/runner/`
      — 141 error-emission sites (raise/logger/sys.exit/stderr-print in
      Python; error-word echoes near exits in shell), 212 unhinted before
      the sweep, **0 after**. Fixes: degradation paths keep the embedded
      exception + add the action ("— fix: check the memory DB is reachable
      (docker logs skill-runner)"); validators name the exact re-run
      command (evals/baselines.py, golden.py, pairs.py); CLI usage errors
      point at the usage block / valid values (cli/run-skill.sh,
      proposals.sh, litellm-keys.sh, verify_attribution.sh); operational
      scripts point at the setup/verify script that fixes the precondition
      (backup family, 24 sites); refusal messages state the accepted input
      (write_dreamer_fact, tierlog, proposals). Executable control:
      `scripts/self_healing_scan.py` (report / `--gate` / `--json`;
      statement-position `raise` matching; multi-line implicit-concat and
      adjacent-fix-line awareness; report-content and HELP/TYPE skips;
      `# self-heal-ok` exemption registry — 6 uses, all message-template
      helpers + 1 usage block, each recorded in
      `docs/harness/SELF_HEALING_ERRORS.md`). Tests:
      `python3 tests/test_self_healing_scan.py` 36 PASS (8 must-fire /
      21 must-not-fire / 5 CLI / 2 sweep-claim). Regression: throwaway
      container `memory/tests/test_propose_only_guard.py` 88 PASS; AST
      clean on all 22 edited runner files. Gate wiring NOT done (opt-in
      pre-commit + periodic job are Chuck's calls) — recorded as
      Left-for-Chuck in `docs/harness/SELF_HEALING_ERRORS.md`.)**

### P3-3. Let the agent run the app 🟢

Per-working-copy staging compose (fast-start, mocked externals) so
qa-verify can boot services, drive them, read logs, prove the fix — then
freeze the manual check as a deterministic smoke script.

- [x] Per-working-copy staging compose (fast-start, mocked externals).
      **(2026-12-13: `compose/compose.staging.yml` — separate compose
      project `ai-staging` + container `skill-runner-staging`, localhost-only
      `127.0.0.1:18091` (production binds ${THOR_IP}:8091 — no collision,
      no LAN exposure), reuses the existing `skill-runner:local` image (NO
      build step = fast start; image rebuilds stay Chuck's batched
      production op), mounts the WORKING TREE read-only over /app (what
      runs is the working copy — proven by the working-tree-only
      /api/quality-gates/rubrics surface responding). Mocked externals:
      no litellm/MySQL/Qdrant/MCP services declared — every consumer
      degrades (in-memory job index, memory disabled, kanban inputs
      SKIPPED); scheduler loads ZERO schedules (fresh empty state under
      /tmp/staging — nothing can fire). No env_file, no secret values: the
      one key is a documented non-secret placeholder (`STAGING_SMOKE_KEY`
      env-NAME passthrough) mapped via `MEMORY_USER_KEYS=staging=...`.
      STAGED INERT by construction — never applied against production;
      litellm-proxy + skill-runner startedAt/restartCount verified
      unchanged after validation.)**
- [x] qa-verify can boot services, drive them, read logs, prove the fix.
      **(2026-12-13: `scripts/staging-smoke.sh` exercises the whole loop —
      boots the staging stack (`up -d --wait` on the healthcheck), drives
      /health, /metrics (skill_jobs_total exposition), /api/traces/summary,
      a telemetry POST→summary round-trip (the gateway-callback payload
      shape), /api/quality-gates/rubrics (working-tree proof), /skills,
      reads the container logs ("Scheduler loaded" line), and tears
      everything down via an EXIT trap (belt-and-braces `docker rm -f`).
      First live run: 10 PASS / 0 FAIL; teardown verified (no container
      left).)**
- [x] Freeze the manual check as a deterministic smoke script.
      **(2026-12-13: same script IS the frozen check — preflight refuses
      (exit 2, with fix hints, never improvises) on missing image/compose
      file/docker/a stale staging container; `up -d --wait`; 9 drive/read
      checks; guaranteed teardown; exit 0 = all PASS, 1 = any FAIL (logs
      the fix hint), 2 = preflight. No secret values anywhere.)**
- [x] Grafana panel JSON (deferred here from P2-1/P1-3a) staged inert.
      **(2026-12-13: `grafana/dashboards-staged/harness-execution.json` —
      4 panels over the ready /metrics surfaces (first-pass success KPI by
      outcome, skill jobs by status, job-duration p95, QA-rounds p50/p95).
      Staged OUTSIDE the provisioned `grafana/dashboards/` path (the live
      Grafana mounts it ro and provisions every 30 s) so nothing can reach
      the live stack; activation = copy the file into
      `grafana/dashboards/` (Chuck's call — exact steps in
      `grafana/dashboards-staged/README.md`). No compose/grafana change
      applied; the dashboards dir is already mounted, so the copy step
      needs no recreate.)**

---

## 3. Declined / deferred proposals (negative-results registry)

Per Principle 6, recorded so we don't re-litigate or accidentally rebuild.

| Proposal (source) | Decision | Why |
|---|---|---|
| Build a new Personal Memory Service — FastAPI + PostgreSQL + Qdrant + Redis + Nomic + `memory-dreamer` container (ChatGPT, §3–8) | **Declined** | Rebuilds what exists: `mcp_memory` (scopes, semantic search, write-time dedupe/supersede), `mcp_knowledge`, `mcp_sessions`, weekly reflection = the "dreaming" loops. A parallel store fragments memory — the opposite of the goal. The real gaps (profile synthesis, scoped steering, automatic chat injection, procedural separation) are addressed by P1-1/P1-2/P2-3 inside the existing system. Revisit only if `mcp_memory` hits a real capability ceiling (record the ceiling evidence when/if that happens). |
| Adopt Mem0 / LangMem / Letta as the memory layer (ChatGPT §11) | **Deferred** | Same reason; evaluation only if the row above is ever revisited. |
| 8-role video production pipeline as a new build (ChatGPT §8) | **Declined as new build** | `media-storyboard` + `media-film` + `art-director` already implement script→storyboard→keyframes→clips→audio→assembly→QC with regenerate-failed-shots. Improvement route: feed QC findings into skill-scoped procedural memory (P1-2), not a new pipeline. |
| v1 P1-3 "cut the tool/skill surface" as deletion-first (v1 of this doc) | **Revised** | Corrected by "prune context, not capabilities" + Principle 2. Deletion now requires golden-suite ablation evidence + approval (P1-3). |
| Auto-generate and auto-apply the user profile with no human review (ChatGPT §4) | **Declined** | ETH study: machine-generated context lowers success; human-written gains ~4%. Machine drafts, Chuck approves (P1-1). Note: draft *generation* is Tier B in the P1-4 ladder — the decline is only about auto-*application* to approved sections. |
| Per-interaction memory extraction for all clients incl. pi coding sessions (ChatGPT §7) | **Revised 2026-12-11 — adopted for personal keys, explicit for household** | Original v3 note declined pi auto-sync on the session-sync privacy rule. Chuck then gave the standing-consent decision (quote in P1-4): personal-key sessions auto-sync frictionlessly; sensitive-session exclusions + one-command revoke; household/family scope stays opt-in/explicit with the memory-review digest as the safety net. |
| Merge injected-description families (digest-*, review triad) behind router skills (P1-3 bullet 3) | **Declined as automatic — NULL RESULT (2026-12-13)** | Measured audit (`context_diet.py description_inventory`, both catalogs): no family exceeds the redundancy floor (Jaccard ≥ 0.25, ≥5 shared words) — digest-* is a pipeline of distinct consumers (digest → algo/book/media/music), the review triad has distinct scopes (pre-push checklist / OWASP deep pass / static code / content QA / runtime verify). Strongest pair one-page-arcade-2d↔3d at 0.288 — left to Chuck's discretion. Merging would lose routing precision; any merge is a Tier C skill-body edit needing its own eval-backed proposal (P0-2). Revisit only with evidence a family is actually redundant. |
| Optional cheap-model pre-classifier suggesting an initial tool subset (P1-3a C2 Stage 2) | **Not built — deferred (2026-12-13)** | The catalog + fetch-on-demand half of C2 Stage 2 already ships (mcp_skills tool-gateway: list_skills/run_skill/get_skill_job; per-skill detail fetched on demand). The pre-classifier adds a model call + failure mode for a suggestion the fetch path already makes recoverable (misclassification costs one round-trip, never a missing capability). Revisit only if fetch round-trips prove costly in measured data. |
| Weekly context-budget refresh pointer inside the morning-brief digest (P1-3a C1 deliverable) | **Propose-only (2026-12-13)** | Morning-brief is a published human news digest (choukalos.com); adding a harness-telemetry section is a behavior change to a published surface beyond doc scope — it goes through the proposals/ lifecycle per shared constraint (d). The refresh itself is scheduler-ready (`context_diet.py report`); the weekly reflection digest cadence already exists as the in-harness surface. |
| Delete/consent-revoke cascade for derived memory data (P2-3 safeguards list, "delete-the-derived-data support") | **Deferred → proposal (2026-12-13)** | P2-3 audit found no delete/cascade path exists (grep: only the M6 guest-unwind revoke in `admin.py`, a different mechanism) despite EXTRACTION_PRIVACY.md §4 naming it a P2-3 build requirement. It is a behavior-changing purge path, so per shared constraint (d) it goes through the proposals lifecycle: `proposals/2026-12-13-tier2-p2-3-audit-remediation.md` (purge-vs-flag is Chuck's apply-time decision; tier-logged with revert; should land WITH the session-sync delete path). Interim mitigation shipped: weekly memory_review digest decay pass flags derived data citing deleted sessions (flag-only, never silent). |
| Work-confidential data exclusion at the gateway capture/inject path (P2-3 safeguards list) | **Deferred → proposal (2026-12-13)** | P2-3 audit found NO classifier/gate for this anywhere — the phrase appears only in this doc's own P2-3 checklist; EXTRACTION_PRIVACY.md does not cite it. Partial mitigations shipped: the enrollment allowlists limit whose keys capture/inject at all, and the secret filter + medical fail-closed cover adjacent classes. A content classifier carries high false-negative risk + a new failure mode on a conservative-skip path — the proposal's default recommendation is key hygiene (work chats under unenrolled keys, zero code), classifier optional. Same proposal: `proposals/2026-12-13-tier2-p2-3-audit-remediation.md`. Revisit immediately on any work-data leak incident. |
| Convert the publish-zone rule to a new executable guard (P2-5 audit) | **Declined (2026-12-13)** | The rule is already executable-guarded: `mcp/servers/filebridge/publish_engine.py` enforces validation, atomic copy, size caps, idempotent republish, and the filebridge.yaml target registry — a new prose-to-script guard would duplicate shipped behavior (the fragmentation antipattern from the §3 memory-service decline). Recorded in docs/harness/RULE_GUARDS.md; revisit only if the publish engine's controls regress. |
| Block all commits technically (enforce "no commit unless explicitly asked") (P2-5 audit) | **Declined (2026-12-13)** | A blanket commit-blocking hook is too coarse for a solo repo where commits are the normal path once Chuck asks; the mechanical half (secrets in staged files) is covered by the opt-in `rule_guards.py` pre-commit hook. Process rule stays with the proposals lifecycle + Chuck's review. Recorded in docs/harness/RULE_GUARDS.md. |

---

## 4. Suggested order of attack

1. **P0-1/P0-2** — golden suite + baselines + principles file (the arbiter
   everything else needs; ~a weekend).
2. **P1-1 + P1-4** — user model + steering + autonomy ladder (highest
   day-to-day value; mostly writing + one skill wiring + reflection
   promotion rule; the ladder codifies what reflection already does).
3. **P1-2** — procedural memory split (rides on the reflection changes in
   step 2; lesson candidates land in Tier A/B per the ladder).
4. **P2-1** — traces + first-pass KPI (informs P1-3 and P2-2 calibration).
5. **P1-3** — context diet, scoped by telemetry, deletions only via ablation.
6. **P2-3** — gateway injection for chat clients (bounded, hook precedent
   exists).
7. **P2-2 / P2-4 / P2-5 / P3-\*** — fold into weekly/monthly cadence as
   capacity allows.

## 5. Standing guardrails (unchanged from v1, now codified in §0)

Evaluator + approval gates outside the loop · one change at a time, measured
· reward-hacking vigilance (KPIs are diagnostics, not goals) · negative
results recorded · humans move up the stack: accept/dismiss proposals, edit
the profile, review quarterly ablations.
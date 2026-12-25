# Harness Improvement State Log

> **Authoritative state file for all `harness_todo.md` phase work** (declared
> 2026-12-13, TODO 1 / P0-1). `docs/memory/IMPLEMENTATION_STATE.md` remains
> the record for the memory system (M1–M6, retired `memory_todo.md`); harness
> phases log here so the memory doc stays under its ~5K-token budget.
> Append dated entries; never rewrite history. No secret values — ever.

---

## 2026-12-13 — P0-1: Golden suite + eval harness arbiter (TODO 1)

**Built (commit-ready, nothing committed by the worker):**

- `evals/golden.py` — golden suite runner + comparator. Subcommands:
  `validate`, `self-test`, `run` (dry-run default; `--live` scores against
  the LiteLLM gateway, key from `LITELLM_KEY_INTERNAL`/`LITELLM_MASTER_KEY`
  env NAMES only), `compare` (flips + pass-rate delta + first-pass KPI
  snapshot + verdict). Deterministic check vocabulary (8 check types,
  two-sided tested); LLM-judge evals excluded from the arbiter verdict by
  default; stochastic evals require every sample to pass.
- `evals/fixtures/f01..f24.json` — **24 frozen task evals** mined from real
  failures: kanban cards 39 (VRAM retry storm, no-backoff producer), 21/22
  (key-model-mismatch 403s), 15 (QA infra fault misread), 37 (owner
  direction change), 31 (keyframe-inherited defects, QC wrong-subject,
  seek-drift false fails, stale-state race, ledger tag drift, verdict-format
  fragility, spec-vs-measurement, wrong-ABI shebang), 1/2 (operator-unblock
  staging), 3 (publish-claim verification), 29 (usage-row provenance), plus
  creative-regression/writing/research/presentation JSON-contract evals.
  Every fixture carries `source.refs`, a deterministic rubric, and a
  `sample_output` that satisfies its own rubric (rubric self-consistency is
  validated).
- `evals/baselines.json` + `evals/baselines.py` — **P0a artifact baselines**:
  6 named capabilities (song / comic / infographic / presentation / research
  brief / video) with media-store path + sha256 + size + workflow
  provenance; `verify` (drift check), `show`, `capture` (deliberate refresh:
  bumps `baseline_version`, archives the previous manifest as
  `baselines.<ts>.json`). Refresh procedure documented in
  `docs/harness/EVAL_PROTOCOL.md`.
- `docs/harness/EVAL_PROTOCOL.md` — comparison protocol: model fixed, one
  change at a time, flips are the signal, result recorded in the proposal's
  `## Eval` section; metric definitions incl. the live first-pass-success
  KPI (`skills/runner/execution_metrics.py`); baseline refresh procedure.
- `docs/harness/ABLATION.md` — quarterly ablation pass procedure producing
  Principle 2 removal evidence (trigger data → baseline/ablated runs →
  compare → record incl. null results → propose-only, never auto-remove).
- `## Eval` template gate: `skills/harness_reflection/skill.py`
  `_proposal_markdown` now renders a required `## Eval` section (from the
  proposal's `eval` field, else the standard "run the suite before
  accept/dismiss" placeholder); the LLM prompt schema gained the optional
  `eval` key + a rule; `skills/harness_reflection/test_skill.py` asserts the
  section; `proposals/README.md` documents the requirement for
  human-authored proposals.

**Test evidence (host, plain python3 — no pytest):**

- `python3 evals/golden.py validate` → PASS (24 fixtures, 0 errors)
- `python3 evals/golden.py self-test` → ALL PASS (23 checks; includes
  two-sided scorer units, rubric self-consistency, and the no-op dry-run
  comparison proving a zero-delta verdict)
- `python3 evals/baselines.py verify` → PASS (6/6 baselines match)
- `python3 skills/harness_reflection/test_skill.py` → PASS 106 / FAIL 0
  (incl. the new `## Eval` format assertion)
- Dry-run comparison demo: two `run` records compared → verdict `no-change`,
  delta `None`, flips `[]` (protocol no-op proof; demo artifacts removed).

**Staged inert vs live:** nothing touched litellm, compose, or the running
skill-runner. The `harness_reflection/skill.py` change is repo-side only —
it reaches production only with Chuck's batched runner rebuild (same as G6/G9;
expected and fine). The `--live` runner path is read-only toward the gateway
(chat completions with `user=golden-suite/<pid>` + metadata tagging; no
restarts, no config changes).

**Deferred:** live baseline run (`run --live --tag baseline`) — the arbiter
needs its first real scored record; deliberately left for the phase that
first needs it (any comparison), since a live run consumes model budget and
should be tagged against a real change. Fixtures f21–f24 are contract-style
(writing/JSON) evals; richer stochastic media evals (samples ≥ 2) can be
added as f25+ when the pipeline queue is idle.

**Left for Chuck:** none blocking. (Batched-rebuild note above only.)
---

## 2026-12-13 — P0-2: Preserve and version what works (TODO 2)

**Audit result: nothing missing from git.** All production surfaces
(agent skills + prompts, skill-runner skills + prompts, litellm configs +
callbacks, scheduler, compose, mcp servers, scripts, cli, proposals) are
tracked. Notable verifications: skill-runner container md5 == repo for
`harness_reflection/skill.py` (container mounts the working tree);
`/home/chuck/data/ai-kanban/harness/` is a synced mirror that LAGS the repo
(e.g. album packaging.md: mirror 2026-11-29 vs repo 2026-12-05) — repo is
source of truth, mirror refresh rides Chuck's batched deploys; recorded so
it isn't mistaken for a provenance gap.

**Built (commit-ready, nothing committed by the worker):**

- `docs/harness/PRESERVATION.md` — human-readable inventory: every
  production surface → git path → provenance; intentional out-of-git
  exclusions (user-model data dir per Chuck 2026-12-11, media store,
  .env, generated state); direct-edit ban extended EXPLICITLY to
  skill-body edits (dreamer/proposer output = proposals/ entry or
  candidate branch only); removal-protection mechanism; refresh
  procedure.
- `evals/preserved.json` + `evals/preservation.py` — removal-protection
  registry (18 preserved paths, 6 recorded exclusions). `verify` fails on
  deleted/untracked preserved surfaces (Principle 2 evidence required);
  new-but-uncommitted files WARN only (correct while the tree is
  uncommitted). Two-sided tested: injected deleted-path entries → FAIL
  with PATH GONE errors; live registry → PASS.
- `evals/pairs.json` + `evals/pairs.py` — P0-2 successful artifact +
  workflow-config pairs: 6 pairs (song-country-roads, comic-blue-cj7,
  infographic-battletech-lance, presentation-ml-beginners,
  brief-market-research-smarthome, video-high-noon-duel). Each pins the
  artifact path + REAL computed sha256 (hashes computed with hashlib, not
  transcribed), the workflow config(s)/prompt(s) that produced it
  (song-create genre ref, comic-book styles, presentation-build SKILL +
  metadata sidecar, market profile yml + pinned references json + engine,
  media-film contract + card template), and provenance (kanban:39, ledger
  job a9db7bfa757f, pipeline run 20261121T015910, dates). Queryable per
  skill as few-shot context: `pairs.py list|query --skill|show`.
  `verify` → PASS 6/6 (artifact paths exist, sha256 matches both the
  pair record and baselines.json, in-repo configs git-tracked, protected
  flags present).
- `proposals/README.md` — direct-edit ban (extended to skill bodies) +
  the P0-2 pointer; `evals/README.md` — pairs/preservation entries.
- `harness_todo.md` — both P0-2 boxes ticked with dated evidence.

**Test evidence (host, plain python3):**

- `python3 evals/preservation.py verify` → PASS (18 paths, 0 errors,
  4 commit-pending warnings) + two-sided fail test (deleted paths fire)
- `python3 evals/pairs.py verify` → PASS (6 pairs, 0 errors)
- `python3 evals/pairs.py list` / `query --skill song-create` → works
- `python3 evals/baselines.py verify` → PASS 6/6 (unchanged, re-run)
- `python3 evals/golden.py validate` → PASS (24 fixtures — unchanged,
  re-run for regression)

**Staged inert vs live:** nothing — no services, configs, or containers
touched. All new files are repo-side additions awaiting the coordinator's
commit.

**Deferred:** pair expansion beyond the 6 P0a capabilities (add pairs as
new successes are accepted — procedure documented in PRESERVATION.md);
mirror-lag fix for `/home/chuck/data/ai-kanban/harness/` (rides Chuck's
batched deploys, not a repo action).

**Left for Chuck:** none blocking.

---

## 2026-12-13 — P1-1: Two-layer user profile + steering gate (TODO 3)

Per-phase report: what was implemented, files touched, test evidence,
staged-inert vs live, deferred-with-reason, Left for Chuck. Resumes the
crashed first attempt (two timed-out worker sessions; the uncommitted
work below was audited against the original TODO 3 checklist, gaps closed,
and the never-executed endpoint suite run for the first time).

**Built (commit-ready, nothing committed by the worker):**

- `skills/runner/memory/profile.py` — two-layer profile store.
  Layer 1 (`core`): synthesized sections (identity, communication,
  decision_style, interests, goals) machine-DRAFTED from bullet evidence
  (`draft_core_sections`, Tier B — logged `op=core_draft` so the weekly
  digest flags them); `approve_core_section` freezes a section against
  auto-overwrite until a human changes it (ETH-study safeguard: machine
  drafts, Chuck approves — §3 registry decline is about auto-APPLICATION
  to approved sections, not draft generation). Layer 2 (`bullets`):
  itemized, stable field keys, kinds (preference/pitfall/steer), domain
  tags (scope discipline), evidence refs, append-only change log
  (200-entry cap), one-command `revert_field`. Auto-learn NEVER produces
  kind=steer (Tier C). `render_injectable(doc, budget, query=...)` —
  budgeted system-prompt block, whole-lines-only drops, steering block
  leads and is query-filtered to the rules the gate FIRES.
- `skills/runner/memory/steering.py` — the deterministic steering gate:
  kind→behavior policy map; the challenge directive verbatim ("surface a
  one-paragraph heads-up with a better path, then defer — never silently
  comply and never silently refuse"); relevance = domain-token or explicit
  trigger match; an unscoped rule (general domain, no triggers) NEVER
  fires. Never blocks a request, never mutates. Pure stdlib, two-sided
  tested.
- `skills/runner/main.py` — additive: `GET/POST /api/memory/profile` now
  carries `core`/`core_rendered`/`steering` (bullets shape unchanged);
  NEW `POST /api/memory/profile/bullet` (the human add path — where
  promotion approval lands; steer rules can ONLY enter here) and
  `POST /api/memory/profile/core/approve` (sign-off). Consent-gated via
  the standing-consent choke point; medical scope rejected fail-closed.
  This session's fix: core/approve consent-denial mapped 400 → 403
  (aligned with the sibling bullet endpoint's posture).
- `skills/runner/memory/interface.py` — `_profile_layer` passes the
  request `query` through, so the LIVE M5 gateway injection
  (`litellm/homelab_memory_inject.py`, already live, no change needed)
  renders the steering block filtered to the rules that fire for the
  actual request once the runner rebuild deploys.
- `skills/harness_reflection/skill.py` — P1-1 promotion pipeline:
  `profile_bullets` in the analysis schema + `_apply_profile_bullets`
  with deterministic guardrails (kind whitelist, ≥2 occurrences,
  evidence refs must resolve to real inputs, stable kebab field keys,
  dedupe vs live profile + open proposals, cap 5/run). Preference/
  pitfall candidates → digest section with the exact
  `cli/memory-profile.sh add ...` command (propose-only — the run NEVER
  writes the profile; "Chuck adds them"). Steer candidates → Tier C
  proposals/ lifecycle (filed with the required `## Eval` section).
- `skills/harness_reflection/dryrun_promote.py` — promotion dry-run over
  the ARCHIVED weekly digests (real guardrails, writes nothing).
- `skills/memory_review/skill.py` — weekly digest gains the
  "Profile decay flags" section + core-layer change lines
  (`op=core_draft`/`core_approve`); decay is FLAG-ONLY.
- `skills/runner/memory/profile.py::run_decay` — 90-day decay flagging
  (`MEMORY_PROFILE_DECAY_DAYS`): bullets untouched ≥ window or past a
  per-bullet `expires_at` are flagged with age + reasons; read-only pass
  (never deletes/mutates); refresh = restate the fact or one-command
  revert.
- `cli/memory-profile.sh` — new subcommands `core` (layer-1 + steering
  view), `add` (the human promotion path, --kind/--scope/--domain/
  --trigger/--evidence), `approve-core` (sign-off).
- `agents-skills/session-memory/SKILL.md` — session-start load: step 1
  loads the two-layer model (core sections ground truth when approved;
  bullets applied ONLY inside their domain; provenance "per <field-key>"
  on correction; steer rules challenge-then-defer).
- `mcp/servers/memory/server.py` — `memory_get_profile` description +
  tool docs updated for the two-layer shape (implementation passes the
  runner response through — additive, no code change needed).

**This session's audit + fixes (the crash-recovery delta):**

- `skills/runner/tests/test_profile_endpoints.py` — NEVER EXECUTED
  before; first run surfaced 2 failures, both resolved:
  (1) NEW endpoint `core/approve` returned 400 on consent denial while
  its sibling `bullet` endpoint returns 403 — fixed in main.py
  (consent → 403, no-core → 404, other → 400).
  (2) The test expected 403 for a service key on the profile READ; the
  SHIPPED M3 contract (committed code, same posture as
  `/api/memory/project` asserted in the committed
  `test_memory_tools_endpoint.py`) is a soft denial: 200 +
  `available=false` + consent block, never another user's bullets. Test
  aligned to the shipped contract (changing committed read behavior
  would be an out-of-scope behavior change); hard 403s on bad/unmapped/
  no keys and on all write paths retained and re-asserted.
- Four un-audited checklist items closed: per-user files (chuck + dylan
  tested end-to-end), session-start load wiring (pi SKILL.md + chat M5
  injection query path), promotion dry-run (executed — see evidence),
  90-day decay flagging (implemented + two-sided tested + digest-wired).

**Test evidence (host, plain python3; runner endpoints in a throwaway
container mounting the tree read-only — no production rebuild):**

- `python3 skills/runner/memory/tests/test_profile_p1_1.py` → ALL PASS
  (56 checks: kinds/domains, add_bullet + guards, core draft/approve/
  freeze, pass-drafts-core, decay two-sided, per-user chuck+dylan)
- `python3 skills/runner/memory/tests/test_steering.py` → ALL PASS
  (43 checks, two-sided: must-fire in-scope AND must-not-fire unscoped)
- `python3 skills/runner/memory/tests/test_profile_repo_guard.py` →
  ALL PASS (10 checks; test_steering.py allowlisted with synthetic-doc
  justification)
- `python3 skills/harness_reflection/test_skill.py` → PASS 126 / FAIL 0
  (incl. profile-bullet promotion + dry-run-writes-nothing tests)
- `python3 skills/memory_review/test_skill.py` → ALL PASS (67 checks,
  incl. the decay-flag digest section)
- `docker run --rm -v "$PWD/skills/runner:/app:ro" skill-runner:local
  python3 tests/test_profile_endpoints.py` → PASS 23 / FAIL 0
  (first execution ever; auth model, two-layer read shape, human add
  path, Tier-C steer entry, validation guards, core approve + freeze,
  revert of human-added bullets)
- Regression after the main.py fix: `tests/test_memory_tools_endpoint.py`
  → 33/33; `tests/test_memory_capture_endpoint.py` → 27/27 (both import
  main.py, run in the same throwaway pattern)
- Promotion dry-run over the archived digests:
  `python3 skills/harness_reflection/dryrun_promote.py` → exit 0 over 13
  archived weekly digests, 0 stored correction lines (true negative —
  every archived digest records "0 corrections"; the guardrails
  themselves are covered by the test_skill.py promotion tests)
- Regression re-check of the P0 arbiter (per task instructions):
  `evals/golden.py validate` PASS 24, `evals/baselines.py verify` PASS
  6/6, `evals/preservation.py verify` PASS, `evals/pairs.py verify`
  PASS 6 (no source files modified by the re-check).

**Staged inert vs live:**

- LIVE now: nothing new. The M5 gateway injection callback is already
  live and needs no change — it picks up the steering-filtered profile
  block automatically once the runner rebuild deploys.
- Staged (repo-side, awaiting the batched runner rebuild): the two-layer
  read shape, the bullet/core-approve endpoints, the query-filtered
  steering block, the reflection promotion pipeline, and the digest
  decay section.
- Repo-side only (no container action): `agents-skills/session-memory/
  SKILL.md` (pi loads skills from the tree), `cli/memory-profile.sh`,
  `harness_todo.md`, this state log.
- No litellm restart/recreate; no production rebuild; no commits.

**Deferred (with reason):**

- Live golden-suite before/after for the context delta: no scored
  baseline record exists yet (the first `golden.py run --live --tag
  baseline` was deliberately deferred in P0-1 — it consumes model budget
  and is Chuck's call). Deterministic context-delta evidence stands in
  the meantime: `render_injectable` is budget-capped with whole-line
  drops (no half-bullets), the steering block renders ONLY when a
  scoped rule fires for the request, and both are unit-tested.
- Monthly-org-review surface for decay: the weekly memory_review digest
  is used instead (superset cadence, reuses the existing profile
  plumbing; noted in the code).
- Per-key/per-hostname consent registry: enrollment = MEMORY_USER_KEYS
  membership for now (documented stub-safe note in consent.py; the full
  registry is P1-4/TODO 4 territory).

**Left for Chuck:**

- Batched skill-runner rebuild to make the P1-1 runner-side deltas live
  (two-layer read + bullet/core-approve endpoints + steering-filtered
  injection + reflection promotion + digest decay), scheduled outside
  the 04:00 CT dreamer window. Post-deploy spot-check:
  `cli/memory-profile.sh core` against the deployed runner.
- Core-profile sign-off: once the weekly pass drafts sections, review
  `cli/memory-profile.sh core chuck` and approve with
  `cli/memory-profile.sh approve-core <section>` (drafts never
  overwrite approved sections; Tier B digest-flagged).
- First steering rule(s): `cli/memory-profile.sh add <field> "<text>"
  --kind steer --domain <domain> [--trigger T]` — Tier C human-only
  path; set --domain/--trigger so the rule fires only inside its scope.
- First live golden-suite baseline run (carried from P0-1) — prerequisite
  for any live context-delta arbitration.

---

## 2026-12-13 — P1-4: Autonomy ladder + uniform Tier A/B logging (TODO 3)

Per-phase report: what was implemented, files touched, test evidence,
staged-inert vs live, deferred-with-reason, Left for Chuck.

**Built (commit-ready, nothing committed by the worker):**

- `skills/runner/memory/tierlog.py` (NEW) — the uniform Tier A/B audit
  sink: ONE sink + ONE format for every automatic write. Text-free
  JSONL (ids/field keys/evidence refs only — the module takes no free-text
  parameter by construction), 0700 dir / 0600 file, `MAX_LINES` rotation
  with one generation (`.1`), fail-safe contract (`record` never raises;
  `read_recent`/`render_digest_lines` degrade to empty). Env var NAME:
  `MEMORY_TIER_LOG` (default `/home/chuck/data/user-model/tier_log.jsonl`
  — same dir as the profile store, so the existing volume mount covers it
  with no compose change). Entry shape: at/tier/user/surface/operation/
  source/agent/scope/evidence/revert. Surfaces: memory, profile, docs,
  sessions.
- `skills/runner/memory/interface.py` — hooks on BOTH write surfaces:
  `learn_from_turn` (new `tier_evidence` kwarg — caller evidence refs ride
  into the log; ops: `fact_write`, `reflection_write` for
  source=harness_reflection, `dedupe_refresh`; household/shared writes
  log Tier C because they are human-approved operations) and
  `write_dreamer_fact` (op `dreamer_<kind>`, tier from the caller's
  metadata `tier` key — synthesis.py marks inferred-preference writes B,
  episodic/project default A; evidence = stored ids + the mandatory
  evidence_refs).
- `skills/runner/memory/profile.py` — `auto_learn` logs `bullet_create` /
  `bullet_update` (Tier A; household-scope derivations Tier C) with the
  one-command revert path (`cli/memory-profile.sh revert <user> <field>`);
  identical restatements (evidence-merge only, text unchanged) log
  nothing; `draft_core_sections` logs `core_draft` (Tier B) with the
  approve-core revert note. Approved sections are never re-drafted (no
  duplicate entries).
- `skills/harness_reflection/skill.py` — `_write_memory_fact` carries
  `tier_evidence` (the validated evidence refs) into every Tier-0 write;
  new `_tier_log_docs` logs the Tier-C propose-only artifacts
  (`proposal_filed`, `steer_proposal_filed`) with `cli/proposals.sh
  dismiss <slug>` revert paths. The log grants nothing — the proposals
  lifecycle remains the only approval gate.
- `skills/memory_review/skill.py` — new digest section "Tier A/B
  auto-write log" (counts by surface + tier, newest entries with evidence
  + revert paths; empty window renders an explicit `_none_`; a broken
  sink degrades to a visible note — the section never silently vanishes).
  This closes the P1-4 box "every auto write lands in the weekly digest
  with evidence + a one-command revert path".
- Ladder codified in the repo: `proposals/README.md` gains an "Autonomy
  ladder (P1-4)" section (A/B/C table per operation — not per topic; the
  governing line "autonomy is granted by blast radius + reversibility";
  earned-autonomy + revocation-by-incident rules; the human transition
  path via `cli/proposals.sh`; the negative-results note that tier changes
  require golden-suite measurement AND Chuck approval). Per-job
  `autonomy_tiers:` declarations: `memory_dreamer/skill.yml` RECONCILED
  (supersede_repair moved A→B — the ladder table places contradiction
  resolution at Tier B; `profile_bullet_write` added to A — Q13
  auto-learn is reversible/own-data/provenance-carrying;
  `core_section_draft` added to B — drafts never overwrite approved
  sections), `harness_reflection/skill.yml` (A: supersede/correction/
  lesson writes; C: proposal/steer/profile-bullet candidates),
  `memory_review/skill.yml` (read-only over user data; writes only its
  private artifact).
- `docs/harness/EXTRACTION_PRIVACY.md` (NEW) — the chat-client extraction
  privacy posture, decided BEFORE P2-3 builds: cites the §3 standing
  consent (Chuck 2026-12-11) without inventing new consent; conservative
  durable-fact-only extraction; the full capture-gate chain by env var
  NAME (`MEMORY_CAPTURE_ENABLED` default-false,
  `MEMORY_CAPTURE_IDENTITIES` enrollment, `MEMORY_INJECT_MODELS`,
  turn-char bounds, inflight cap, memory-echo self-block, fail-closed);
  temp-chat exclusion at the gate; retention + provenance (transcripts
  stay in the privacy-gated session store; the delete/consent-revoke
  cascade is a P2-3 build requirement); pi coding sessions stay
  skill-driven; captured facts are Tier A. No code changed — the M6
  capture gate already implements the cited posture.
- Test hermeticity: `MEMORY_TIER_LOG` guards added to the 11 host suites
  that exercise tier-logged write paths (module-level setdefault to a
  mkdtemp sink — the production sink never accumulates test entries);
  `test_propose_only_guard.py` PIPELINE_MODULES extended with
  `tierlog.py` + `steering.py` (the AST guard now audits the new pipeline
  modules for exec/shell/network capability and proposal-transition
  calls); `test_tier_log.py` sets its own sink per block.

**Test evidence (all host suites standalone `python3 <file>.py`):**

- NEW `skills/runner/memory/tests/test_tier_log.py` — 66/66: sink shape +
  file modes + validation drops + evidence cap/dedupe + fail-safe;
  read_recent filters/order/corrupt-line; rotation generation; digest
  renderer (counts, entries, empty `_none_`); profile hooks (create/update
  Tier A, household Tier C, unchanged logs nothing, core_draft Tier B,
  approved-section skip); learn_from_turn hooks (fact_write/reflection_
  write with tier_evidence carried, suppressed write logs nothing, shared
  unit → Tier C); write_dreamer_fact hooks (dreamer_episodic Tier B from
  metadata, default dreamer_write Tier A, refusal logs nothing).
- `skills/harness_reflection/test_skill.py` — 139 PASS / 0 FAIL (was 126;
  new `test_tier_log_wiring`: tier_evidence on supersedes/corrections/
  lessons, proposal_filed + steer_proposal_filed Tier-C entries with
  dismiss reverts, steer candidate still propose-only). Fake memory
  package now installs a `FakeTierLog`; fake `learn_from_turn` accepts
  `tier_evidence`.
- `skills/memory_review/test_skill.py` — 74/74 (was 67; new tier-log
  section tests: digest integration + ordering before the footer, None →
  absent, real-sink render via memory.tierlog, broken-sink degradation
  note, empty-window `_none_`, user filter).
- Regression re-run green: test_propose_only_guard 80, test_profile_p1_1
  56, test_profile 63, test_dedupe 40, test_steering 43, test_synthesis
  74, test_projects 52, test_records 43, test_spaces 79, test_unit 194,
  test_consent_enforcement 51, test_truncation_snapshot_key 33.
- Throwaway read-only containers (no production rebuild):
  test_profile_endpoints 23/23, test_memory_tools_endpoint 33/33,
  test_memory_capture_endpoint 27/27.
- `test_integration.py` NOT re-run on the host: it requires mem0 (a
  container-only dependency — pre-existing host limitation, not caused by
  this change; the hermetic guard added there is inert for container
  runs). The endpoint container suites above cover the changed
  interface.py/profile.py paths.

**Staged-inert vs live:**

- Everything above is code-on-disk, uncommitted (tree left commit-ready;
  no commits made). The runner-side deltas (tier hooks + digest section)
  go live with Chuck's batched skill-runner rebuild — the SAME rebuild
  already queued for the P1-1 deltas; no separate deploy and no litellm
  action (the gateway capture callback was NOT touched; EXTRACTION_
  PRIVACY.md is documentation only).
- The tier-log sink is created lazily on the first automatic write after
  the rebuild (default path resolves inside the existing
  `/home/chuck/data/user-model` volume mount; `MEMORY_TIER_LOG` env NAME
  is the override). No backfill: the log starts empty and the digest
  shows `_none_` until writes accumulate.
- No compose changes (the default sink path needs none). No capability
  deletions; nothing moved tiers without the recorded reconciliation
  notes above.

**Deferred (with reason):**

- Per-key/per-hostname consent registry: enrollment remains
  `MEMORY_USER_KEYS` membership (documented in EXTRACTION_PRIVACY.md §1;
  the registry is the P1-4/TODO-4 consent surface, not a ladder concern).
- Derived-data delete cascade (session delete / consent revoke → purge
  derived bullets/lessons citing the deleted evidence): documented as a
  P2-3 build requirement in EXTRACTION_PRIVACY.md §4; no delete path
  exists yet — the weekly digest decay pass (flag-only) provides
  visibility in the meantime.
- `sessions` surface in the tier log: the vocabulary exists (SURFACES
  includes it) but no session-sync code writes tier entries yet —
  session sync is P2-3-adjacent; the hook lands with that work.
- Earned-autonomy promotion/demotion mechanics: the RULES are codified
  (proposals/README.md), but no automatic tier transitions are built —
  by design: tier changes require golden-suite evidence AND Chuck
  approval (the mechanism is a human decision record, not a loop).

**Left for Chuck:**

- Batched skill-runner rebuild (carried from P1-1 — same deploy) to make
  the P1-4 runner-side deltas live; scheduled outside the 04:00 CT
  dreamer window. Post-deploy spot-checks: `cli/memory-profile.sh core`
  (P1-1) and, after the next weekly memory_review run, the new "Tier A/B
  auto-write log" section in the digest.
- Optional: set `MEMORY_TIER_LOG` (env var NAME) in
  `compose/compose.skill-runner.yml` if a non-default sink path is ever
  wanted — the default
  `/home/chuck/data/user-model/tier_log.jsonl` resolves via the existing
  volume mount with no compose change.
- Review the autonomy-tier reconciliation in
  `skills/memory_dreamer/skill.yml` (supersede_repair A→B,
  profile_bullet_write →A, core_section_draft →B) — the reasoning is
  recorded in the file comment; a veto is a one-line edit.

## 2026-12-13 — P1-2: Procedural memory — skill-scoped lessons (TODO 4)

Per-phase report: what was implemented, files touched, test evidence,
staged-inert vs live, deferred-with-reason, Left for Chuck.

**Built (commit-ready, nothing committed by the worker):**

- `skills/runner/memory/lessons.py` (NEW) — the skill-keyed lesson
  store, the "small table" option of the P1-2 doc ("`mcp_knowledge`
  facts (or a small table) keyed by skill"): append-only JSONL
  (`lessons.jsonl`, source of truth) + materialized `lessons.md` view,
  under `MEMORY_LESSONS_DIR` (env NAME) defaulting to the existing
  `MEMORY_PROFILE_DIR` volume (0700 dir / 0600 files, outside git —
  NO compose change needed; the mount already exists). Full P1-2
  schema per lesson: `skill / category / observation / recommendation /
  scope (shared|private) / status (candidate|validated) / evidence
  (success + failure run refs)`; ids are `(skill, recommendation)`
  fingerprints so restatement refreshes the row (evidence merges,
  newest observation wins — delta-only, no variant rows). Retrieval:
  `query_lessons` (validated-first ranking, skill/status/category
  filters) + `render_lessons` (budget-aware skill-startup block;
  candidates explicitly labeled `(candidate)`).
- Autonomy posture (P1-4 ladder, HARNESS_PRINCIPLES respected):
  candidate writes are Tier A (uniform tier log,
  `operation=lesson_candidate`, evidence-carrying, revert path);
  `validate_lesson` is the HUMAN path only (service/unknown rejected;
  shared-scope promotion logs Tier C, private logs Tier B); the code
  NEVER auto-validates, NEVER writes a SKILL.md, NEVER transitions a
  proposal — a validated shared lesson becomes a SKILL.md edit only
  via the `proposals/` lifecycle (P0-2: candidate, eval-checked,
  human-applied). `lessons.py` joined `test_propose_only_guard.py`
  PIPELINE_MODULES (AST guard: no exec/shell/network imports, no
  proposal transitions — 82/82 incl. self-checks).
- `skills/harness_reflection/skill.py` — the P1-2 SPLIT (additive):
  new `skill_lessons` output class in ANALYSIS_PROMPT + `_analyze` +
  `_apply_skill_lessons()`. Execution signals (failed jobs, retry
  storms, QC findings tied to a skill seen in the window's JOBS
  input) route to the lesson store as `status=candidate` rows; the
  personal-preference paths are UNTOUCHED (`corrections`/
  `profile_bullets` → P1-1 pipeline; `lessons` → personal memory —
  no capability deletion, Principle 2). Deterministic guardrails:
  skill must appear in the window's jobs (no invented skills), real
  evidence refs only, cap 5/run (`HARNESS_REFLECTION_MAX_SKILL_
  LESSONS`), degrade-to-error when the store is unimportable (the run
  never fails; the personal lesson path still writes). Digest gains a
  "Skill lesson candidates (P1-2)" section.
- `skills/harness_reflection/skill.yml` — `autonomy_tiers.A` gains
  `lesson_candidate_write` (+ a comment block: candidate→validated
  shared promotion is Tier C, human-only).
- Retrieval wiring (the "wired into skill startup" half):
  - `skills/runner/main.py` — `POST /api/memory/lessons` (query +
    rendered block; user-key scoped via `_resolve_caller_user`, same
    model as the profile endpoints) and `POST /api/memory/lessons/
    validate` (the human sign-off; 400 missing id / 404 unknown id).
  - `mcp/servers/memory/server.py` — new `memory_get_lessons(skill?,
    status?, category?, limit?)` MCP tool + instructions update.
  - `cli/memory-lessons.sh` (NEW) — list / rendered / show / validate
    / stats; same key env as `memory-profile.sh`
    (`MEMORY_PROFILE_API_KEY` / `MEMORY_PROFILE_KEY_FILE`).
  - `agents-skills/session-memory/SKILL.md` — session-start step 4:
    call `memory_get_lessons` for the skills the session will use;
    validated = ground truth, candidates = unreviewed hints.
- Archive seeding (P1-2 third box): `lessons.seed_lessons()` — 12
  deterministic seeds mined from the existing archives, each carrying
  its provenance one-liner (`fixture:` / `archive:` evidence refs):
  kanban friction refs harvested as golden-suite fixtures
  (`evals/fixtures/f01–f24`), the media-pipeline handoff doc
  (`docs/matrix_media_pipeline_improvements_handoff.md`), the
  extract-frame closeout handoff, the creative-regression failed
  challenges (writing/critic/music — `docs/creative-regression/
  results/*.json`), and the story-studio handoff reference. Idempotent
  (re-run skips; `force` refreshes, never duplicates). Seeded counts
  per skill: media-film 4, media-pipeline 3, harness-reflection 1,
  content-writer 1, content-critic 1, song-create 1, story-studio 1
  (12 total, all `candidate` — seeds are proposals until a human
  validates them).

**Test evidence (standalone `python3 <file>.py`, no pytest):**

- `skills/runner/memory/tests/test_lessons_p1_2.py` (NEW) — 61/61:
  schema keys, Tier A tier-log entries (evidence + revert),
  deterministic guardrails (skill/recommendation/evidence grammar),
  delta-only restatement (merge, no variants), human-only validation
  (service/unknown rejected; shared=C, private=B), retrieval ranking
  + budget-aware render, seeding idempotence + provenance + per-skill
  counts, env-dir resolution.
- `skills/harness_reflection/test_skill.py` — extended 148→156
  (156/156): `test_skill_lesson_routing_split` (one archived-style
  reflection routed down BOTH branches: execution signal → lesson-
  store candidate row + Tier A log; invented skill / invented
  evidence rejected; digest section; no proposals filed) +
  `test_skill_lesson_store_unavailable` (degrade path; personal
  lesson path intact — no capability loss).
- Throwaway container (NO production rebuild):
  `docker run --rm -v "$PWD/skills/runner:/app:ro" skill-runner:local
  python3 tests/test_lessons_endpoints.py` (NEW) — 15/15: auth model
  (no/bad key 403), query filters + bad status 400, validate guards
  (missing 400 / unknown 404), human validate → Tier C, validated-
  first ranking after sign-off, rendered labels.
- Regressions: `test_profile_p1_1.py` 56/56, `test_tier_log.py` 66/66,
  `test_steering.py` 43/43, `test_profile.py` 63/63, `test_unit.py`
  194/194, `test_dedupe.py` 40/40, `test_propose_only_guard.py` 82/82,
  `memory_review/test_skill.py` 74/74,
  `test_profile_repo_guard.py` 10/10 (allowlist entry added for
  `test_tier_log.py`'s synthetic profile fixture — no real content).
- Eval re-check (Shared Constraints): golden `PASS (24 fixtures, 0
  errors)`; baselines `PASS (6/6 … 0 drift, 0 missing)`;
  preservation `PASS (18 preserved paths … 4 warnings — all
  commit-pending)`; pairs `PASS (6 pairs verified; 0 errors)`.

**Staged-inert vs live:**

- LIVE on the host today: the lesson store module + seeding + the CLI
  (the store is pure stdlib over a volume dir; seeding is a manual/
  scheduled invocation, not a service).
- STAGED (goes live with Chuck's batched skill-runner rebuild — the
  SAME rebuild already queued for the P1-1/P1-4 deltas): the two
  `/api/memory/lessons*` endpoints and the reflection split
  (`skill_lessons` routing). No litellm action, no compose change, no
  container recreate (constraint (a)/(b) respected).
- The MCP tool goes live with the next `mcp_memory` container restart
  — Chuck's call, NOT done by this task (no restarts performed).

**Deferred (with reason):**

- Golden-suite scored baseline for lesson quality: no scored
  baseline record exists yet (P0-1 landed fixtures only); the P1-2
  boxes cite the four eval-script PASS lines as the regression
  evidence instead. Scored lesson-quality evals belong with P2-2
  (quality gates).
- Auto-retrieval injection into the skill RUNTIME (runner-side prompt
  assembly reading the store directly): the MCP tool + session-memory
  step cover skill startup per the doc; a runner-side injection hook
  would duplicate the M5 layered-injection surface — revisit only if
  the MCP path proves insufficient (record ceiling evidence first,
  §3 posture).
- Per-lesson decay/expiry: the profile has `run_decay`; lessons are
  append-only + restatement-refreshed, and a stale candidate is
  visible in the digest — a decay pass for lessons is a P2-2/P2-3
  candidate, not built here.

**Left for Chuck:**

- Batched skill-runner rebuild (same queued deploy) to make the two
  lesson endpoints + the reflection split live; post-deploy spot
  check: `cli/memory-lessons.sh list --skill media-film`.
- Seed the production store once: `docker exec skill-runner python3 -c
  "from memory import lessons; print(lessons.seed_lessons())"` (or a
  one-off host run with `MEMORY_LESSONS_DIR=/home/chuck/data/user-model`)
  — idempotent, all rows land as `candidate`.
- Review + validate seeds: `cli/memory-lessons.sh list` then
  `cli/memory-lessons.sh validate <id>` per lesson (shared-scope
  validation is Tier C — your sign-off IS the approval, logged).
- Next `mcp_memory` restart activates `memory_get_lessons` (no
  restart performed by this task).

## 2026-12-13 — P2-1: Execution traces + inert gateway telemetry callback (TODO 5)

**Built (commit-ready, nothing committed by the worker):**

- `skills/runner/execution_traces.py` (NEW) — the durable execution-
  outcome store the P2-1 gap called for ("we know *that* Chuck was
  unhappy, not *why*"). Two record kinds, one file family, separate
  sinks under `EXECUTION_TRACES_DIR` (env NAME; default
  `/home/chuck/data/user-model` — the existing volume, 0700/0600,
  outside git, NO compose change):
  - `traces.jsonl` — job lifecycle traces (`kind=job`): one row per
    terminal skill-runner job, written from `_persist_job`
    (`record_job_terminal`): job/skill/status/user/run/channel/
    created+completed/duration_s/error clip/artifact_path/model_alias/
    tool_bundle/`workflow` flag/checkpoint_stage/dry_run. This is the
    workflow-config persistence half for skill-runner jobs — params
    (prompts/seeds/reference-image refs), tool_bundle, model_alias and
    checkpoint ride the durable job record (MySQL `skill_jobs`, whole
    record as JSON) + the checkpoint API; the trace row LINKS them
    without duplicating free-form text. The media pipeline keeps its
    own jobs.jsonl ledger (unchanged).
  - `telemetry.jsonl` — the gateway telemetry callback's SINK
    (`kind=telemetry`): counts, latency, model names, identity NAMES,
    verdicts. PAYLOAD RULE enforced twice (callback builds metadata
    only; `record_telemetry`/`_sanitise_telemetry` strip any text-ish
    key defensively and reject out-of-vocabulary events — the event
    vocabulary is `tool_call` / `model_usage` / `guard_verdict`).
  - Read paths: `load_traces` / `load_telemetry` (newest-first, capped)
    + `trace_summary` (population stats: per-status/per-skill counts,
    duration p50/p95, telemetry tool-failure counts — metadata only,
    never text). FAIL-SAFE everywhere: trace capture never fails a job
    or a chat turn.
- `skills/runner/main.py` — three new user-key-authenticated endpoints:
  `GET /api/traces` (recent rows), `POST /api/traces/telemetry` (the
  callback's sink; caller's own key — the event is filed under the
  calling identity; invalid event → 400), `GET /api/traces/summary`
  (the reflection-input aggregate view). `_persist_job` now also calls
  `execution_traces.record_job_terminal(job)` on terminal transitions.
- `skills/harness_reflection/skill.py` — traces are a FIRST-CLASS
  input: `_collect_trace_summary` feeds `trace_summary` into the
  analysis payload, the digest ("traces (P2-1)" status/skill +
  duration lines), and the signal count (population stats alone justify
  one analysis call); degrades to None when the store is empty/
  unavailable. Metrics side already live via `execution_metrics.py`
  (/metrics, Prometheus) + kanban spend input.
- `litellm/homelab_telemetry.py` (NEW) — the P2-1 gateway telemetry
  callback, staged strictly INERT (Chuck 2026-12-12 decision: one
  server-side callback covers pi + Siri + Dylan + guests + chat
  clients). Same infra as M6 capture, DIFFERENT payload (doc
  invariant — the two never merge into the memory-extraction path):
  execution events (model-usage telemetry per identity, tool-call
  success/failure at the proxy edge, guard/error CLASS names) → POST
  /api/traces/telemetry. Gating chain (any miss = silent skip, never
  an error — telemetry must never break a chat turn):
  `TELEMETRY_ENABLED` (default false) → non-empty messages +
  non-temp-chat → eval/benchmark exclusion (the flow-next lesson) +
  `TELEMETRY_EXCLUDE_MODELS` → optional `TELEMETRY_MODELS` allowlist →
  identity resolution (end_user_id then user_id; `TELEMETRY_IDENTITIES`
  fail-closed allowlist, else `TELEMETRY_SKIP_IDENTITIES` default
  "service,unknown") → caller's own key required (no shared service
  key — user-scoped sink). Transport: fire-and-forget on
  `asyncio.to_thread` (deadlock lesson), bounded in-flight set. Both
  hooks (non-streaming + streaming passthrough with the usage event
  only on normally-completed streams) + optional failure hook (error
  CLASS name only). Own flushing StreamHandler (the 2026-12-12 logging
  lesson).
- `compose/compose.ai-core.yml` — telemetry mount
  (`../litellm/homelab_telemetry.py:/app/homelab_telemetry.py:ro`,
  mount-before-reference rule) + `TELEMETRY_*` env var NAME passthrough
  (`TELEMETRY_ENABLED` default false; names only, never values).
- `litellm/config.proposed.yml` — `litellm_settings.callbacks` gains
  `homelab_telemetry.telemetry` (the INSTANCE name). Pre-validated
  2026-12-13: YAML parse ok (6 models / 17 mcp servers), host-side
  module import ok (`HomelabTelemetry` instance present), compose-
  declared mount confirmed via `docker compose config`
  (`TELEMETRY_ENABLED: "false"`, source→target mount listed). NOT
  applied, NOT live — the live `config.yml` and the running container
  are untouched (litellm-proxy startedAt 2026-12-12T21:38Z,
  RestartCount=0, no restart/recreate during this task).
- `scripts/litellm-config-apply.sh` — telemetry pre-validation branch
  added alongside the memory-capture one: host-side module import +
  mount-present-in-container OR mount-declared-in-compose check (the
  2026-12-04 incident class).

**Staged-inert vs live:**

- LIVE (already): `execution_metrics.py` KPI on /metrics,
  `jobs_metrics.py`, LiteLLM spend tracking.
- LIVE once Chuck's batched skill-runner rebuild lands: the trace
  capture (`_persist_job` hook) + the three `/api/traces*` endpoints +
  the reflection trace-summary input (runner-side deltas — same queued
  deploy as the P1-1/P1-2/P1-4 deltas).
- STAGED-INERT (no process touched): the telemetry callback module +
  its compose mount + env NAMES + the proposed-config callbacks entry
  + the apply-script validation branch. Activates only at the batched
  litellm recreate WITH `TELEMETRY_ENABLED=true` (activation steps
  under Left for Chuck).

**Test evidence (all standalone / throwaway-container, 2026-12-13):**

- `python3 tests/test_execution_traces.py` → 18/18 PASS.
- `python3 tests/test_homelab_telemetry.py` → 26/26 PASS.
- `docker run --rm -v "$PWD/skills/runner:/app:ro" skill-runner:local
  python3 tests/test_traces_endpoints.py` → 19/19 PASS (no production
  rebuild).
- `docker run --rm ... python3 tests/test_lessons_endpoints.py` →
  15/15 PASS (P1-2 regression re-check).
- `python3 skills/harness_reflection/test_skill.py` → 163/163 PASS
  (incl. `test_trace_summary_input`: degrade-to-None, payload carries
  `trace_summary`, digest P2-1 line, run completes with trace input).
- Payload-rule grep: the callback reads `messages` ONLY for the
  non-empty gate check (content never read); `_usage_fields` touches
  token/latency metadata only; sink-side `_TEXT_KEYS` strip list
  enforced; secret scan of the new files clean (env var NAMES only;
  test keys are obvious `sk-test-*` fixtures).

**Deferred (with reason):**

- Small Grafana panel (P2-1 box wording): staged compose/stack changes
  are P3-3 scope; the data surfaces (`/api/traces/summary` +
  `/metrics`) are ready and the panel JSON stages with the P3-3
  compose work.
- Telemetry compaction/retention rewrite: read-side windows cap the
  append-only files (5k job rows / 20k telemetry rows); an ops
  compaction task is future work, not a runtime one.
- MCP tool-call success/failure at the proxy edge beyond the current
  `tool_call` event vocabulary slot: the sink + vocabulary exist; the
  callback emits model_usage/guard_verdict-class events today (the
  proxy-edge tool-call source needs a litellm mcp-telemetry surface —
  revisit when the callback goes live and the event stream is reviewed).

**Left for Chuck:**

- Activate the telemetry callback at the BATCHED litellm recreate
  (explicit-ask rule; batch with the M6/skill-runner deploys, avoid
  the 04:00 CT dreamer window):
  1. `scripts/litellm-config-apply.sh litellm/config.proposed.yml`
     (snapshots live config, pre-validates — the telemetry branch is
     already in the script — swaps atomically, force-recreates, waits
     + verifies health/completion/image-guard).
  2. Set `TELEMETRY_ENABLED=true` in `.env` BEFORE that recreate (the
     compose passthrough defaults it false — inert until then).
  3. Optional scoping at the same time: `TELEMETRY_MODELS`,
     `TELEMETRY_EXCLUDE_MODELS`, `TELEMETRY_IDENTITIES` (names only).
  4. Post-activation spot check: one chat turn, then
     `GET /api/traces/summary` with a user key (or
     `docker exec skill-runner` + `execution_traces.trace_stats()`);
     `telemetry.jsonl` rows must carry counts/latency/models/
     identities only — flag ANY text-looking field immediately (the
     payload rule is double-enforced; a violation is a stop-and-fix).
  5. Rollback if needed: the apply script snapshots the live config to
     `litellm/backups/` before every swap; reverting = restoring that
     snapshot + the usual recreate, or simply unset `TELEMETRY_ENABLED`
     (the callback then silently skips — zero-risk off switch).
- Batched skill-runner rebuild (same queued deploy) to make the trace
  capture + `/api/traces*` endpoints + the reflection trace-summary
  input live.
- Grafana panel JSON: stages with the P3-3 compose work (data surfaces
  ready).

## 2026-12-13 — P1-3 / P1-3a: Context diet — measure, then scope (TODO 6)

**Built (commit-ready, nothing committed by the worker):**

- `skills/runner/context_diet.py` (NEW) — the P1-3 measurement surface
  ("measure → scope, never guess"): `skill_firing_stats` (per-skill job
  outcomes over the 30-day window from the P2-1 trace store),
  `mcp_usage_stats` (tool-call telemetry from the P2-1 sink — explicit
  zero-with-note until the gateway telemetry callback activates),
  `description_inventory` (both injected-description catalogs: 25 runner
  skill.yml manifests ~2,147 est. tokens — the mcp_skills `list_skills`
  source; 72 agents-skills SKILL.md frontmatter descriptions ~8,302 est.
  tokens — the pi startup catalog; plus cross-catalog duplicate and
  pairwise-overlap audits), `never_fired` (proposal triggers ONLY —
  never a removal warrant), and the C1 report generator
  (`first_turn_components` + `render_report_md`). Token figures are
  labelled estimates (ceil(chars/4)). Pure stdlib + lazy pyyaml;
  fail-safe everywhere. CLI:
  `python3 skills/runner/context_diet.py report [--days N] [--out PATH] [--json]`.
- `docs/harness/CONTEXT_BUDGET.md` (NEW) — the C1 deliverable: client ×
  component × tokens (first turn) table, firing stats, description
  inventory + overlap audit, C1 gate status. Regenerable via the CLI.
- `pi-extensions/context-budget.ts` (NEW) + `pi-extensions/README.md` —
  the C1 pi client: ONE `context_budget` line per session at the first
  agent run to `~/.pi/metrics.jsonl` (rides the P2-1 sink): system-prompt
  tokens, tool count + snippet tokens, skill-catalog name+description
  tokens, per-context-file (AGENTS.md & friends) tokens. Counts/tokens
  only — never text; eval/benchmark exclusion; syntax-checked. pi is
  skill-driven (no gateway memory-block injection — P2-3 scope
  discipline), so the memory-block component is n/a for pi.
- `skills/runner/main.py` — chat-side C1 instrumentation: `_chat_direct`
  now logs `context-budget: est_pre_user_tokens=... system_chars=...
  memory_chars=...` per request (est. ceil(chars/4); metadata only;
  extends the existing memory-block instrumentation line).
- `AGENTS.md` (NEW) — the P1-3 bullet-4 root context file: 109-line
  PURE table of contents (pointers to the authoritative docs; no
  restated rules — the "graveyard of stale rules" lesson). The repo
  previously had no root context file. ~1,393 est. tokens.
- `proposals/2026-12-13-tier2-context-diet-mcp-scoping.md` (NEW, open) —
  C2 Stage 1 static scoping (per-key MCP allowlists at the gateway +
  pi project config) PROPOSE-ONLY, gated on ≥30 days of measured firing
  counts + the C1 runtime numbers + Chuck's explicit-ask recreate. Also
  records: C2 Stage 2 catalog+fetch already ships (mcp_skills
  tool-gateway); the optional pre-classifier deliberately not built;
  description-family merge NOT proposed (measured null result).

**Measurement null result (Principle 6, recorded in §3 registry):**

- Description-family redundancy: NO family exceeds the floor (Jaccard ≥
  0.25, ≥5 shared words). digest-* is a pipeline of distinct consumers;
  the review triad has distinct scopes. Strongest pair
  one-page-arcade-2d↔3d at 0.288 — Chuck's discretion, no action.
- Firing history starts 2026-12-13 (the P2-1 trace store is new): the
  30-day window fills as jobs run; gateway tool-call telemetry is staged
  inert until `TELEMETRY_ENABLED=true` + the batched recreate. The
  scoping proposal's apply gate enforces the wait — no guessing.

**Staged-inert vs live:**

- LIVE (no deploy needed): `context_diet.py` + the budget report (host
  scripts), `AGENTS.md` (file in tree), the proposal (markdown).
- LIVE at Chuck's batched skill-runner rebuild: the `_chat_direct`
  per-request `est_pre_user_tokens` log line.
- Chuck-side install (not performed here): `pi-extensions/context-budget.ts`
  → `~/.pi/agent/extensions/` + `/reload`.
- STAGED-INERT (no process touched): nothing new at the gateway this
  phase — the scoping allowlists stage into `config.proposed.yml` only
  at apply time (post-gate, explicit-ask recreate).

**Test evidence (2026-12-13):**

- `python3 skills/runner/tests/test_context_diet.py` → 17/17 PASS
  (estimate heuristic, firing windows/buckets, telemetry zero-with-note,
  inventory parsing + duplicates + overlap, never-fired, report render,
  CLI, degrade paths).
- `docker run --rm -v "$PWD/skills/runner:/app:ro" skill-runner:local
  python3 tests/test_traces_endpoints.py` → 19/19 PASS (main.py import +
  endpoints regression after the _chat_direct edit; no production
  rebuild).
- `node --experimental-strip-types --check pi-extensions/context-budget.ts`
  → exit 0.
- Secret scan clean (no values; env var NAMES only). No litellm
  restart/recreate; no commits.

**Deferred (with reason):**

- Grafana panel (C1 deliverable): → P3-3 (staged compose scope); data
  surfaces (/api/traces/summary + /metrics) ready.
- Morning-brief pointer for the weekly refresh: propose-only (§3
  registry) — morning-brief is a published human digest; the refresh
  itself is scheduler-ready.
- C2 Stage 1 apply: gated on measured firing counts + C1 runtime numbers
  + Chuck's explicit ask (the proposal carries the gate).

**Left for Chuck:**

- Install the pi context-budget extension:
  `cp pi-extensions/context-budget.ts ~/.pi/agent/extensions/` then
  `/reload` in pi sessions; inspect with
  `grep '"event_type":"context_budget"' ~/.pi/metrics.jsonl | tail`.
- Batched skill-runner rebuild (same queued deploy) to make the
  chat-side `est_pre_user_tokens` log live.
- After ≥30 days of trace/telemetry data + the C1 runtime numbers:
  review `proposals/2026-12-13-tier2-context-diet-mcp-scoping.md`
  (`cli/proposals.sh show tier2-context-diet-mcp-scoping`) — the
  per-key MCP scoping mapping is decided there from measured firing
  counts, applied only via `scripts/litellm-config-apply.sh` at the
  batched recreate.
- Discretion: the one-page-arcade-2d↔3d pair (Jaccard 0.288) is the only
  measured merge candidate — merge only if the redundancy is real
  (eval-backed Tier C proposal either way).
- Weekly refresh: `python3 skills/runner/context_diet.py report`
  (scheduler-able); regenerate the budget report after any scoping
  change for the C1 before/after gate.

## 2026-12-13 — P2-3: audit vs live M5/G9 (TODO 3)

Audit-only phase per the task definition: map every P2-3 requirement to
what already ships (live M5 gateway injection, G9/M3 MCP tools, staged
M6 capture), record findings INCLUDING negatives, and route
behavior-changing remediation to `proposals/` (propose-only). NO code,
NO live behavior change, NO litellm action, NO container rebuild.

**Audit table (requirement → shipped file → delta):**

| P2-3 requirement (harness_todo §P2-3) | Ships in | Delta |
|---|---|---|
| LiteLLM callback: chat-class models/keys, identity → core profile (~750 tok) + top scoped memories + project summary, ~4k budget, adaptive | `litellm/homelab_memory_inject.py` (M5, LIVE 2026-12-12; prompt_tokens 25→1513 verified) → `main.py /api/memory/context` → `interface.render_context` (`_profile_layer` query-filtered ~750 / `_project_layer` relevance-gated / memories remainder; `MEMORY_INJECT_BUDGET` default 4000, Q8) | none |
| Server-validated identity only | M5 `resolve_identity` (litellm-authenticated virtual key; end_user_id→user_id) + fail-closed `MEMORY_INJECT_IDENTITIES` map | none |
| Private/household scopes enforced | caller-key server-side resolution (`_resolve_caller_user`); consent choke point; capture never writes household (EXTRACTION_PRIVACY.md §1) | none |
| Exclude internal/agent/dreamer calls (no recursive memory) | service keys absent from the identity map; `MEMORY_INJECT_MODELS` chat allowlist; memory-echo self-block on the capture path | none |
| Dedupe across retries/streaming | M5 `MARKER` recursion guard (`already_injected`, incl. multimodal parts) | none |
| Memory failures non-blocking | every M5 failure path logs + returns None; fetch off-loop via `asyncio.to_thread` (self-deadlock lesson, 2026-12-12) | none |
| Temp-chat support | M5 `metadata.temp_chat` gate; capture gate mirrors it (EXTRACTION_PRIVACY.md §3) | none |
| Delete-the-derived-data support (cascade) | NOT BUILT — no delete/cascade path (grep: only the M6 guest-unwind revoke in `admin.py`, different mechanism); interim = weekly digest decay flag (flag-only) | **proposal** (propose-only) |
| Work-confidential data kept out | NOT BUILT — phrase appears only in harness_todo's own checklist; no classifier/gate; partial mitigations: enrollment allowlists, secret filter, medical fail-closed | **proposal** (propose-only; default rec = key hygiene, not a classifier) |
| Coding-agent surfaces (pi) stay skill-driven | M5 model allowlist excludes coding surfaces (empty = fail-closed); pi measures WITHOUT gateway memory block (P1-3a C1, n/a by design) | none |
| `memory_get_profile` / `memory_explain` inspectability tools | M3/G9 (2026-12-12): `mcp/servers/memory/server.py` + `skills/runner/memory/tools.py` (per-user scoping, ownership fail-closed, evidence refs resolved against real stores, never fabricated) + `/api/memory/{correct,project,explain}` endpoints | none (activation = next mcp_memory restart + batched runner rebuild, Chuck's call) |

**Findings:**

- P2-3 is substantially SHIPPED: 6/8 safeguards live, the layered
  injection live and verified, pi correctly excluded, the inspectability
  tool set landed via G9. The doc's P2-3 boxes are ticked with dated
  evidence; nothing was rebuilt — the audit's job was the mapping.
- TWO gaps, both behavior-changing, both routed to
  `proposals/2026-12-13-tier2-p2-3-audit-remediation.md` (propose-only,
  shared constraint (d)): the delete/consent-revoke cascade (already
  flagged deferred in the P1-4 entry — "no delete path exists yet"; the
  proposal notes it should land WITH the session-sync delete path, not
  as dead code) and the work-confidential exclusion (§3 registry entry
  records the null finding + the key-hygiene default recommendation).
- Both gaps also registered in `harness_todo.md` §3 (negative-results
  registry) so they are not re-litigated or silently dropped
  (Principle 6).

**Staged-inert vs live:**

- LIVE: nothing changed by this task. The M5 injection callback remains
  live exactly as deployed (no litellm restart/recreate performed).
- STAGED (files only): the audit bookkeeping (harness_todo.md ticks +
  §3 entries, this entry) and the new proposal file. No code, no compose
  change, no config change.
- NOT DONE (by design): the two remediations — propose-only until Chuck
  accepts; no capability deleted, no gate added inside any loop
  (Principle 5).

**Deferred (with reason):**

- Delete/consent-revoke cascade: → proposal; interim flag-only digest
  decay pass ships the visibility now. Reason: behavior-changing purge
  path; should land with the session-sync delete surface.
- Work-confidential exclusion: → proposal; default recommendation is key
  hygiene (zero code) over a false-negative-prone classifier. Reason:
  no incident evidence; the conservative-skip contract favors no new
  failure modes. Revisit immediately on any work-data leak.
- MCP tool activation (G9 restart) + runner endpoint activation
  (batched rebuild): Chuck's call, outside this task (no restarts
  performed).

**Left for Chuck:**

- Review `proposals/2026-12-13-tier2-p2-3-audit-remediation.md`
  (`cli/proposals.sh show tier2-p2-3-audit-remediation`): accept/dismiss
  the cascade + choose the work-confidential option ((a) marker
  filter / (b) key hygiene — audit default is (b)).
- Batched skill-runner rebuild (same queued deploy) activates the G9
  endpoints; next `mcp_memory` restart activates the G9/M3 MCP tools.
- No action needed for the six shipped safeguards — the audit confirms
  they are live/staged as designed.

**Verification:**

- Audit was read-only over the tree: `grep`/`sed` over
  `litellm/homelab_memory_inject.py`, `skills/runner/memory/
  {interface,tools,admin}.py`, `skills/runner/main.py`,
  `mcp/servers/memory/server.py`, `docs/harness/EXTRACTION_PRIVACY.md`,
  `docs/memory/IMPLEMENTATION_STATE.md` (G9 slice),
  `proposals/README.md`. No test suites touched (no code changed);
  eval regression re-check unchanged from the P2-1/P1-3 entries.
- Secret scan clean: proposal + bookkeeping carry env var NAMES only.

## 2026-12-13 — P2-2: Per-skill quality gates + bounded revision loops (TODO 4)

**Built (commit-ready, nothing committed by the worker):**

- `skills/runner/quality_gates.py` (NEW, pure stdlib) — the P2-2 gate:
  - 6 family rubrics (song, comic, infographic, presentation,
    research_brief, video), each versioned, with DETERMINISTIC checks
    first (the evals/golden.py check vocabulary, self-contained because
    evals/ is not on the runner's import path — same posture as
    creative-regression's own run_check) and the LLM-judge SECOND and
    ADVISORY ONLY (`judge_result` is recorded, never flips a verdict —
    P0-1: LLM-judge evals excluded from the arbiter verdict by default;
    creative-regression's "no LLM in a check — ever" holds).
  - Critical failure classes **facts / privacy / functional** block
    delivery regardless of score (`verdict: blocked` overrides
    pass/fail). Two universal critical checks for EVERY family: empty
    output (functional breakage) and a secret-like-content scan via
    `memory.policy.is_secret_like` — FAIL-CLOSED (policy unavailable →
    block, never wave through).
  - `run_bounded_revision()` — bounded auto-revision: hard cap
    `MAX_REVISION_CYCLES = 2` (default 1; larger requests clamp,
    two-sided tested); the reviser receives DEEP COPIES and can never
    mutate the rubric, scorer, or a verdict (evaluator outside the loop,
    Principle 5); reviser exception / non-string output escalate
    gracefully; cap-out escalates propose-only with weak spots flagged +
    "delivery BLOCKED — do not ship". The module NEVER files or applies
    anything (no write/exec/network/transition surface — it joins the
    AST-guarded pipeline, see below).
  - `MAX_HANDOFF_DEPTH = 4` enforced (Microsoft evidence: >4 handoffs
    almost always failed) — depth 5 refused without running, depth 4
    allowed (two-sided tested). Counter-evidence recorded before
    doubling down (NLAH arXiv 2603.25723: a reviewer agent LOWERED
    success 8%; Principle 6): the QA chain earns its keep only if the
    golden suite says so — the A/B is the adoption gate (below).
  - `calibration()` — the doc's calibration clause: best-effort read of
    Chuck's REAL accept/reject history (P2-1 outcome feed via
    execution_metrics: accepted/corrected/rejected/unknown) + a pure
    cross-tab of scored gate-run rows (honest agreement pairs only:
    pass+accepted, fail+corrected, fail+rejected, blocked+rejected;
    unknown outcomes never judged). No scored gate history exists yet →
    explicit zero-with-note (same posture as context_diet.py).
- `skills/runner/main.py` — THREE additive endpoints (user-key auth via
  `_resolve_caller_user`, same 403/503 model as the scoped routes;
  read-only, never write): `POST /api/quality-gates/evaluate`
  (unknown family → 400), `GET /api/quality-gates/rubrics`
  (inspectability), `POST /api/quality-gates/calibration`. Staged —
  live at Chuck's batched skill-runner rebuild (no rebuild by this task).
- `skills/runner/memory/tests/test_propose_only_guard.py` —
  `quality_gates.py` added to PIPELINE_MODULES: the VERIFIER is now
  AST-audited too (no exec/shell/network capability, no proposal
  transition, ever) — Principle 5 enforcement extended to the gate.
- `proposals/2026-12-13-tier2-p2-2-skill-gate-adoption.md` (NEW,
  propose-only) — per-skill ADOPTION of the loop (skill-body edits are
  Tier C / direct-edit-banned for automated loops, P0-2, and a behavior
  change to every production job): adopt family-by-family ONLY on a
  no-regression `golden.py compare` (verdict rule in the proposal's
  required `## Eval` section; otherwise dismiss + §3 registry). Song
  first (richest deterministic structure).

**Test evidence (standalone host + throwaway containers, no production rebuild):**

- `python3 skills/runner/tests/test_quality_gates.py` → **33/33 OK**
  (pass paths for all 6 families; fail paths with weak spots; critical
  blocks: privacy-with-all-else-passing, broken JSON, unsourced
  research brief, empty output every family, blocked-overrides-fail,
  placeholder critical; loop: pass at cycle 1, first-pass reviser-never-
  called, escalation at default cap AND hard cap 2 (max_cycles=99
  clamps), reviser exception/non-string graceful escalation, handoff
  depth 5 refused / 4 allowed, evaluator immutability (malicious
  reviser mutates copies only; RUBRICS frozen), no self-approval
  surface in source; calibration zero-with-note + synthetic cross-tab +
  real-feed degrade never raises).
- `docker run --rm -v "$PWD/skills/runner:/app:ro" skill-runner:local
  python3 tests/test_quality_gates_endpoints.py` → **28/28 PASS**
  (auth 403s, unknown family 400, pass/fail/blocked over HTTP, privacy
  block with format checks still passing, glowing judge cannot unblock
  a critical failure, calibration zero-with-note + supplied-history
  cross-tab; MySQL access-denied in the container degrades as designed).
- `python3 skills/runner/memory/tests/test_propose_only_guard.py` →
  **86/86 PASS** (was 82; +4 = the gate module's existence + audit
  entries; self-checks still flag a synthetic direct-apply module).
- Regressions after the main.py edit (throwaway containers):
  test_traces_endpoints.py **19/19**, test_lessons_endpoints.py **15/15**
  (counts unchanged from the P2-1/P1-2 entries).

**Staged-inert vs live:**

- LIVE: nothing. No litellm action, no compose change, no container
  recreate, no production rebuild (constraints (a)/(b) respected).
- STAGED (goes live with Chuck's batched skill-runner rebuild — the
  SAME queued deploy as the P1-1/P1-2/P1-4/P2-1 deltas): the three
  quality-gate endpoints. The gate module itself is importable by any
  runner-side code today (host-side use needs no deploy at all).
- Propose-only: per-skill adoption (the proposal above).

**Deferred (with reason):**

- Running the golden-suite A/B (does the gate chain earn its keep?):
  needs a scored gate-on baseline — the first `golden.py run` after the
  batched rebuild is the "before" capture; consumes model budget, Chuck's
  call. The proposal carries the verdict rule so the gate is auditable.
- Scored gate-history cross-tab in `calibration()`: the hook + pure
  cross-tab are built; real rows land with the adoption A/B runs.
- Per-skill adoption itself: gated on the A/B + Chuck's accept (skill
  bodies are production surfaces, P0-2).

**Left for Chuck:**

- Batched skill-runner rebuild (same queued deploy) to make the three
  endpoints live; post-deploy spot-check:
  `curl -s -H "X-API-Key: $SKILL_RUNNER_KEY" localhost:8091/api/quality-gates/rubrics`.
- Review `proposals/2026-12-13-tier2-p2-2-skill-gate-adoption.md`
  (`cli/proposals.sh show tier2-p2-2-skill-gate-adoption`): the A/B
  verdict rule + family-by-family adoption order (song first proposed).
- Rubric taste check (optional): the deterministic checks are structural
  by design (placeholders, shape, sources presence, secrets); if a
  family's checks misfire in practice, rubric edits are code changes
  (versioned, re-tested) — never runtime-editable by a loop.

---

## 2026-12-13 — P2-4 / P2-5: Provenance registry, doc-gardener, executable rule guards (TODO 5)

**Built (this phase):**

- P2-4 provenance registry: `docs/harness/PROVENANCE.md` — 22 one-line
  entries (exists because <incident/origin>, re-check when
  <condition/date>) covering every harness-critical surface: 4 gateway
  callbacks, the deploy gate, 7 runner guard modules, 4 harness skills,
  the pi context-budget extension, both eval arbiters, the proposals
  CLI, and the external loop-police hook. Executable control:
  `evals/provenance.py` (validate / verify / self-test) — inventory
  coverage, row well-formedness (date-or-condition re-check), no
  dangling paths, no absolute/`..` paths, duplicate detection.
- P2-4 monthly doc-gardener: `skills/harness_gardener/` (skill.py +
  skill.yml + test_skill.py) — propose-only, reuses the reflection
  plumbing (scheduler dispatch, optional single LLM pass, tier-logged
  Tier-C proposal artifacts). Signals: lapsed PROVENANCE.md re-check
  dates + P2-1 trace failure clusters (>=3 failed jobs/skill) +
  gateway tool-fail ratio (>=0.5 over >=10 calls). Evidence refs must
  resolve against real inputs; PRUNE-BEFORE-PLANT enforced in code
  (prune/delete/retire/merge dropped without golden:/ablation: refs;
  golden refs require an actual evals/results/latest.json). Caps:
  5/run (<=3 deterministic + <=2 LLM). Writes only proposals/ + its
  artifact dir. Schedule staged inert: `monthly-harness-gardener` in
  scheduler/schedules.json with `enabled: false` (1st of month, 16:00
  CT — clear of the 04:00 dreamer window and every existing job).
- P2-5 executable guards: `scripts/rule_guards.py` — secret-leak
  scan-text (PEM/sk-/AKIA/ghp_/xox*/JWT/assignment patterns; env-var
  NAMES + placeholders allowed; redacted findings) + destructive-command
  check-command (the doc's own contract: `rm -rf /tmp/scratch` allowed,
  `rm -rf /` blocked; system roots, home roots, tilde, glob roots,
  mkfs, dd raw disks, chmod 777 roots, fork bombs, disk redirection) +
  opt-in pre-commit hook installer (never auto-installed). Stdlib only,
  no subprocess/network — safe for the pipeline guard.
- P2-5 audit: `docs/harness/RULE_GUARDS.md` — 11 hard rules
  dispositioned (2 converted to rule_guards, 1 converted as the
  provenance validator, 5 already guarded, 3 not-converted with
  reason). §3 registry gains 2 decline rows (publish-zone new guard —
  already guarded by filebridge publish_engine; blanket commit block —
  too coarse).
- "Scripts measure, agents judge": qa-verify SKILL.md hard rule 4 —
  verification claims must cite script-produced facts; self-reported
  success is never evidence; unmeasurable claims go to
  `## Could not verify`.
- Guard integration: `skills/harness_gardener/skill.py` added to
  test_propose_only_guard.py PIPELINE_MODULES (AST guard: no
  exec/shell/network, no proposal transitions).

**Test evidence (standalone host + throwaway containers, no production rebuild):**

- `python3 tests/test_provenance_registry.py` → **ALL PASS (25 checks)**
  (real registry verifies; full inventory listing; validator self-test).
- `python3 evals/provenance.py verify` → **PASS (22 rows / 22 inventory)**;
  `self-test` → 10/10 (must-fire on 6 malformed-row classes + inventory
  gap + dangling path; must-not-fire on a valid registry).
- `python3 tests/test_rule_guards.py` → **ALL PASS (50 checks)** —
  must-fire + must-not-fire per guard, redaction, CLI exit codes,
  hook installer.
- `python3 tests/test_loop_police_two_sided.py` → **ALL PASS (14 checks)**
  — shipped pi-loop-police detectors (byte-identical copy, sha256-verified)
  + shipped loop-police.json via the pi install's jiti loader: semantic
  + character loops fire; distinct content + code fences silent; config
  keeps detectors enabled. (Skips gracefully without the toolchain.)
- `python3 skills/harness_gardener/test_skill.py` → **ALL PASS (44 checks)**
  (both sides: stale entry fires / fresh registry silent; dateless
  condition re-checks never lapse; trace cluster + ratio fire; below
  threshold silent; prune gate both ways; forbidden targets + invented
  refs dropped; LLM-failure degrade; cap; dedup; sandbox canary).
- `python3 skills/runner/memory/tests/test_propose_only_guard.py` →
  **ALL PASS (88 checks)** (was 86; +2 = gardener module existence +
  no-forbidden-imports/calls; self-check still flags a synthetic
  direct-apply module).
- Throwaway container (no rebuild): `docker run --rm -v
  "$PWD/skills/runner:/app:ro" ... skill-runner:local` importing +
  running harness_gardener with an unreadable registry → clean
  degradation (zero findings, zero proposals). No runner ENDPOINT
  changes this phase, so no endpoint container suite was required;
  the prior endpoint suites remain green per the P2-2 entry.
- Regression re-check: `evals/golden.py validate` PASS (24 fixtures);
  `evals/baselines.py verify` PASS (6/6); `evals/preservation.py
  verify` PASS (18 paths, 3 commit-pending warnings expected);
  `evals/pairs.py verify` PASS (6).
- `scheduler/schedules.json` re-parsed after the edit (entry present,
  `enabled: false`); `skills/harness_gardener/skill.yml` parses with
  the expected keys (autonomy_tiers A=[] B=[] C=[proposal_filing]).

**Staged-inert vs live:**

- LIVE: nothing. No litellm action, no compose change, no container
  recreate, no production rebuild (constraints (a)/(b) respected).
- STAGED (goes live with Chuck's batched skill-runner rebuild — the
  SAME queued deploy as the P1-1/P1-2/P1-4/P2-1/P2-2 deltas): the
  harness_gardener skill (discovery + CLI/scheduler dispatch). The
  registry, guards, and validators need NO deploy (host-side scripts).
- STAGED INERT (schedule): `monthly-harness-gardener` entry
  `enabled: false` — flipping it on is Chuck's activation step.
- Propose-only: the gardener's own output path (proposals lifecycle);
  no behavior change beyond doc scope was needed, so no new proposals
  were filed this phase.

**Deferred (with reason):**

- Enabling the monthly gardener schedule: Chuck's call (batched with
  the runner rebuild; avoids the 04:00 window by design at 16:00 CT).
- pi pre-tool-hook wiring for check-command: extension install is a
  Chuck action (pi-extensions/ pattern documented); the guard script
  ships now. Activation steps in docs/harness/RULE_GUARDS.md.
- CI wiring for the guards: no CI exists on this host yet — the
  validators are standalone-runnable and the pre-commit hook is the
  interim mechanical gate (opt-in).
- Golden-suite A/B for the gardener (does it earn its keep?): the
  gardener is propose-only and writes no harness surface, so the
  ablation bar doesn't apply; its value shows as filed proposals in
  the first monthly runs (Chuck's review).

**Left for Chuck:**

- Batched skill-runner rebuild (same queued deploy) so the scheduler
  can discover/dispatch harness_gardener; then flip
  `monthly-harness-gardener` to `enabled: true` in
  scheduler/schedules.json (or let the next scheduled-load pick it up).
- Optional: `python3 scripts/rule_guards.py install-hook` to wire the
  secret-leak pre-commit guard (idempotent; `--no-verify` remains the
  escape hatch).
- Optional: review the 2027-06-30 backstop re-check dates in
  docs/harness/PROVENANCE.md (taste check) — the gardener will file
  fix-up proposals when any lapse.
- First monthly gardener run produces proposals only — review with
  `cli/proposals.sh list` (slugs prefixed `gardener-`).

---

## 2026-12-13 — P3-1 / P3-2: Failure-mining upgrades + self-healing error messages (TODO 6)

**Built (this phase):**

- P3-1 failure-mining upgrades in `skills/harness_reflection/skill.py`:
  - Failure records enriched: `_CAUSE_PATTERNS` + `_classify_failure()`
    (timeout/connection/permission/resource/not_found = confirmed;
    config/validation = suspected); `mine_failures()` emits exactly ONE
    targeted component per record (skill → first repo path in the error →
    "harness" fallback); surfaced via `_job_signals()["failure_mining"]`,
    the analysis payload, and a new digest section.
  - Falsifiable predictions: proposal prompt requires `prediction` +
    `prediction_checks`; `_apply_proposals` SKIPS prediction-less
    proposals; `_proposal_markdown` renders the Prediction section; next
    cycle reads predictions back from existing proposal files and the
    ledger is filtered to real open slugs (verdicts held|failed|unknown);
    digest section "## Prediction ledger (P3-1)".
  - "Behaviors to preserve" list: `_collect_preserve_behaviors()` reads
    golden results (`HARNESS_REFLECTION_GOLDEN_RESULTS`, default
    `evals/results/latest.json`), keeps ONLY `passed is True` entries,
    caps at `MAX_PRESERVE=20`, degrades to `[]` on missing/malformed
    files; digest section.
  - Grep-the-session-store: `_score_turn()` (user correction +3,
    focus-term +1), `_select_focused_turns()` keeps highest-scored turns
    within `MAX_SESSION_CHARS` then re-emits chronologically;
    `_read_transcript_excerpts` no longer ingests whole prompts. Legacy
    mode behind `HARNESS_REFLECTION_GREP_FOCUS=0`. `_CORRECTION_RE` bug
    fixed (`(?<![A-Za-z])(no[.,]|…)` — the old trailing `\b` never
    matched after punctuation).
  - `skill.yml`: description + config keys `max_failure_records`,
    `max_preserve`, `golden_results`, `grep_focus_sessions`.
- P3-2 self-healing error messages: swept `scripts/`, `cli/`, `evals/`,
  `skills/runner/` — 141 error-emission sites, 212 unhinted before,
  **0 after**. Executable control `scripts/self_healing_scan.py`
  (report / `--gate` / `--json`; statement-position `raise` matching;
  implicit-concat + adjacent-fix-line awareness; report-content,
  HELP/TYPE, nested-echo, and info-stderr skips; `# self-heal-ok`
  exemption registry — 6 uses, all recorded). Audit doc:
  `docs/harness/SELF_HEALING_ERRORS.md` (rule, sweep table, fix
  patterns, exemption registry, scanner semantics, gate wiring notes).

**Test evidence (standalone `python3`, no pytest):**

- `python3 skills/harness_reflection/test_p3_1_failure_mining.py` →
  ALL PASS (77 checks) — new file; both directions for mining,
  predictions, preserve list, focused-turn selection.
- `python3 skills/harness_reflection/test_skill.py` → PASS: 164 FAIL: 0
  (proposal fixtures gained `prediction` keys; staleness test extracts
  the Stale section up to the next digest header).
- `python3 tests/test_self_healing_scan.py` → ALL PASS (36 checks):
  8 must-fire / 21 must-not-fire / 5 CLI modes / 2 sweep-claim checks.
- Throwaway container (no rebuild): `docker run --rm -v $PWD/skills/runner:/app:ro
  -v $PWD/skills:/skills:ro skill-runner:local python3
  memory/tests/test_propose_only_guard.py` → ALL PASS (88 checks) —
  the 22 edited runner files stay propose-guard-clean and importable.
- `ast.parse` clean on all edited Python files; `yaml.safe_load` clean
  on the updated `skill.yml`.

**Staged-inert vs live:**

- P3-1 changes live in the harness_reflection skill source — an EXISTING
  registered skill (no new discovery/rebuild needed for the scheduler to
  find it); the next scheduled reflection run picks the code up from the
  mounted skills tree, and the batched runner rebuild (Chuck's queue)
  covers it either way. No compose change, no gateway change.
- P3-2 scanner is host-side (no deploy). The `--gate` mode is NOT wired
  into any automatic gate (see Left for Chuck).
- No litellm action, no container recreate, no production rebuild —
  constraints respected.
- Propose-only: no behavior change beyond doc scope was needed, so no
  new proposals were filed this phase (the prediction requirement and
  the error-text sweep are both explicitly ordered by harness_todo.md
  P3-1/P3-2).

**Deferred (with reason):**

- Gate wiring for the scanner (opt-in pre-commit via the P2-5 hook
  installer + optional periodic `--gate` job): Chuck's call — same
  opt-in posture as rule_guards; no CI exists on this host yet.
- Extending the sweep beyond the default surfaces (mcp/servers/,
  pi-extensions/): deferred — those are not in the P3-2 doc scope; the
  scanner takes explicit paths, so extending is a one-liner when wanted.
- Golden-suite A/B for the P3-1 upgrades: the reflection skill is
  propose-only (its output is proposals + a digest); the prediction
  ledger IS the built-in A/B mechanism (held|failed|unknown verdicts
  next cycle), so a separate ablation pass doesn't apply.

**Left for Chuck:**

- Optional: wire `python3 scripts/self_healing_scan.py --gate` into the
  opt-in pre-commit hook (`scripts/rule_guards.py install-hook` path).
- First reflection run with the new digest: review the "Failure mining",
  "Behaviors to preserve", and "Prediction ledger" sections and the
  prediction quality of filed proposals (next cycle's ledger verdicts
  are the first falsification data).
- Taste-check the `MAX_FAILURE_RECORDS=12` / `MAX_PRESERVE=20` caps and
  the `_score_turn` weights (correction +3 / focus +1) after the first
  couple of digests.

---

## 2026-12-13 — P3-3: staging compose + consolidated handoff (TODO 7, FINAL phase)

**Built (this phase):**

- `compose/compose.staging.yml` (NEW) — the P3-3 per-working-copy staging
  compose: separate project `ai-staging` / container `skill-runner-staging`,
  localhost-only `127.0.0.1:18091`, reuses the existing `skill-runner:local`
  image (NO build step = fast start), mounts the working tree read-only over
  /app (the working copy is what runs), mocked externals (no litellm/MySQL/
  Qdrant/MCP declared — every consumer degrades; memory disabled; scheduler
  loads ZERO schedules so nothing can fire), no env_file and no secret values
  (one documented non-secret placeholder key via `STAGING_SMOKE_KEY` env-NAME
  passthrough, mapped `MEMORY_USER_KEYS=staging=SKILL_RUNNER_API_KEY`).
  Inert by construction: never applied against production; the litellm-proxy
  and skill-runner startedAt/restartCount were verified unchanged before and
  after all validation.
- `scripts/staging-smoke.sh` (NEW, executable) — the frozen deterministic
  smoke script: preflight (exit 2 + fix hints on missing image/compose/docker/
  stale container — never improvises), `up -d --wait` on the healthcheck,
  drives /health, /metrics (skill_jobs_total), /api/traces/summary, a
  telemetry POST→summary round-trip, /api/quality-gates/rubrics (the
  working-tree-only P2-2 surface — its presence PROVES the read-only
  working-tree mount is what runs, since the baked image lacks it), /skills,
  reads the container logs, and guarantees teardown via an EXIT trap.
  First live run: **10 PASS / 0 FAIL**, teardown verified (0 containers left).
- `grafana/dashboards-staged/harness-execution.json` + `README.md` (NEW) —
  the small Grafana panel deferred from P2-1/P1-3a (4 panels over the ready
  /metrics surfaces: first-pass KPI by outcome, skill jobs by status,
  duration p95, QA-rounds p50/p95), staged OUTSIDE the provisioned
  `grafana/dashboards/` path (live Grafana mounts it ro + provisions every
  30 s), so nothing can reach the live stack until Chuck copies it in.
- Bookkeeping: 4 P3-3 boxes ticked in `harness_todo.md` with dated evidence;
  this entry carries the per-phase report + the consolidated Left-for-Chuck
  handoff. harness_todo.md now has **0 unticked boxes**.

**Verification (this phase):**

- `docker compose -f compose/compose.staging.yml -p ai-staging config` →
  exit 0; rendered port `host_ip: 127.0.0.1, target: 8091` (localhost-only).
- `docker compose -f compose/compose.ai-core.yml config` → exit 0;
  `TELEMETRY_ENABLED: "false"` + homelab_telemetry.py mount declared
  (staged inert, unchanged).
- `./scripts/staging-smoke.sh` → 10 PASS / 0 FAIL, exit 0; no staging
  container remains afterwards (`docker ps --filter name=staging` = 0).
- litellm pre-validation (the apply script's steps 1–3, NO apply):
  `litellm/config.proposed.yml` YAML parse ok (6 models; callbacks include
  `homelab_telemetry.telemetry`); host import of `homelab_telemetry` ok;
  module file present (16329 B). litellm-proxy startedAt=2026-12-12T21:38:28Z
  restartCount=0 BEFORE and AFTER — no restart/recreate. skill-runner
  startedAt unchanged — no production rebuild.
- Final full standalone host sweep (all `python3 <file>.py`, no pytest):
  test_execution_traces 18 OK · test_homelab_telemetry 26 OK ·
  test_self_healing_scan 36 · test_provenance_registry 25 · test_rule_guards
  50 · test_loop_police_two_sided 14 · test_context_diet 17 OK ·
  test_quality_gates 33 OK · harness_reflection test_skill 164 ·
  test_p3_1_failure_mining 77 · harness_gardener test_skill 44 ·
  memory_review test_skill 74 · test_lessons_p1_2 61 · test_profile_p1_1 56 ·
  test_steering 43 · test_tier_log 66 · test_consent_enforcement 51 ·
  test_propose_only_guard 88 — **all PASS, 0 failures**.
- Eval arbiter re-check: golden validate PASS (24 fixtures) · baselines
  verify PASS (6/6, 0 drift) · preservation verify PASS (18 paths; 3
  commit-pending warnings expected on an uncommitted tree) · pairs verify
  PASS (6).
- Constraints: no commits (HEAD unchanged 5dc0246), no litellm
  restart/recreate, no production runner rebuild, no secret values, staged
  explicit paths only.

### Per-phase report — staged-inert vs live vs deferred (TODO 5–11 of this run)

| Phase | Shipped | Status | Deferred (reason) |
|---|---|---|---|
| P2-1 traces + telemetry (TODO 1) | execution_traces.py, /api/traces*, workflow-config persistence, traces/metrics as reflection inputs; homelab_telemetry.py callback | runner side LIVE at host; goes live in prod at the batched runner rebuild. Callback STAGED INERT (compose mount + TELEMETRY_* env NAMES default-false + config.proposed.yml entry pre-validated) | Grafana panel → shipped staged-inert this phase (P3-3) |
| P1-3/P1-3a context diet (TODO 2) | context_diet.py measurement + report, pi context-budget extension, chat-side token-estimate log, AGENTS.md TOC | host-side measurement LIVE; pi extension needs Chuck's install; chat-side log live at the batched rebuild | MCP scoping = propose-only proposal (apply gated on ≥30 days measured data); pre-classifier not built (§3); morning-brief pointer propose-only (§3) |
| P2-3 audit vs M5/G9 (TODO 3) | requirement→shipped→delta audit; 6/8 safeguards + injection + pi-exclusion + G9 tools confirmed | audit-only — NO live behavior change | 2 gaps (delete/cascade, work-confidential exclusion) → propose-only `tier2-p2-3-audit-remediation` (behavior-changing purge paths need Chuck's apply-time decision) |
| P2-2 quality gates (TODO 4) | quality_gates.py (6 rubrics, bounded revision loop, calibration), 3 additive endpoints, gate module AST-guarded (evaluator outside the loop) | staged; endpoints live at the batched runner rebuild | per-skill adoption = propose-only `tier2-p2-2-skill-gate-adoption` (A/B-gated); the A/B run itself needs a scored gate-on baseline post-rebuild |
| P2-4/P2-5 (TODO 5) | provenance registry + validator, harness_gardener (propose-only monthly), rule_guards.py executable guards, loop-police two-sided test, qa-verify hard rule 4 | host-side tools LIVE; gardener discovery needs the batched rebuild + schedule flag flip | hook installation opt-in (Chuck); gardener schedule ships enabled:false until rebuild |
| P3-1/P3-2 (TODO 6) | failure-mining upgrades + prediction ledger + preserve list + grep-focus in harness_reflection; self-healing error sweep (141 sites, 0 unhinted) + scanner + exemption registry | reflection skill source picked up from the mounted tree at the next scheduled run (batched rebuild covers it either way); scanner host-side, no deploy | scanner `--gate` wiring = Chuck's call (opt-in, same posture as rule_guards); sweep beyond scripts/cli/evals/runner deferred (out of P3-2 doc scope) |
| P3-3 staging compose (TODO 7, this phase) | compose.staging.yml + staging-smoke.sh + staged grafana panel | host-side, inert by construction (separate project, never applied to prod; smoke-verified 10/10 then torn down) | grafana panel activation = Chuck's copy step (see Left for Chuck) |

### CONSOLIDATED "Left for Chuck" (exact steps)

**A. The two batched deploys (schedule together, OUTSIDE the 04:00 CT
dreamer window; both are explicit-ask operations):**

1. **Batched skill-runner rebuild** (activates, in one deploy: P1-1 profile
   endpoints + steering-filtered injection, P1-2 lesson endpoints +
   reflection split, P2-1 trace capture + /api/traces* endpoints, P1-3a
   chat-side token log, P2-2 quality-gate endpoints, P2-4 gardener
   discovery). Post-deploy spot-checks:
   - `cli/memory-profile.sh core` (P1-1)
   - `cli/memory-lessons.sh list --skill media-film` (P1-2)
   - `curl -s -H "X-API-Key: $SKILL_RUNNER_KEY" localhost:8091/api/quality-gates/rubrics` (P2-2)
   - `curl -s -H "X-API-Key: $SKILL_RUNNER_KEY" localhost:8091/api/traces/summary` (P2-1)
   - then flip `monthly-harness-gardener` to `enabled: true` in
     scheduler/schedules.json (P2-4).
2. **Batched litellm recreate WITH telemetry activation** (P2-1 callback):
   1. Set `TELEMETRY_ENABLED=true` in `.env` BEFORE the recreate (compose
      passthrough defaults false = inert until then). Optional scoping at
      the same time: `TELEMETRY_MODELS`, `TELEMETRY_EXCLUDE_MODELS`,
      `TELEMETRY_IDENTITIES` (names only).
   2. `scripts/litellm-config-apply.sh litellm/config.proposed.yml`
      (snapshot → pre-validate → atomic swap → force recreate → wait +
      verify; the telemetry branch is already in the script; pre-validation
      re-confirmed green 2026-12-13).
   3. Post-activation spot check: one chat turn, then
      `GET /api/traces/summary` with a user key; telemetry.jsonl rows must
      carry counts/latency/models/identities ONLY — flag any text-looking
      field immediately (payload rule is double-enforced; a violation is
      stop-and-fix).
   4. Rollback: the script snapshots the live config to `litellm/backups/`
      before every swap; or simply unset `TELEMETRY_ENABLED` (the callback
      silently skips — zero-risk off switch).

**B. Separate restart:** next `mcp_memory` restart activates
`memory_get_lessons` (P1-2) + the G9/M3 MCP tools (P2-3 audit confirmed
they ship in the working tree).

**C. Pending approvals (propose-only; `cli/proposals.sh show <slug>`):**

- `tier2-context-diet-mcp-scoping` (P1-3a) — review after ≥30 days of
  trace/telemetry data + C1 runtime numbers; apply only via
  `scripts/litellm-config-apply.sh` at the batched recreate.
- `tier2-p2-3-audit-remediation` (P2-3) — accept/dismiss the delete/cascade
  proposal AND choose the work-confidential option ((a) marker filter vs
  (b) key hygiene — audit default is (b)).
- `tier2-p2-2-skill-gate-adoption` (P2-2) — A/B verdict rule + family
  adoption order (song first proposed); the A/B needs a scored gate-on
  baseline from the post-rebuild runner.

**D. One-time activations / sign-offs:**

- Grafana panel (P3-3): `cp grafana/dashboards-staged/harness-execution.json
  grafana/dashboards/` — provisioned within ≤30 s, no recreate needed
  (dir already mounted); open
  http://192.168.4.54:3001/d/harness-execution-p2-1.
- Pi context-budget extension (P1-3a):
  `cp pi-extensions/context-budget.ts ~/.pi/agent/extensions/` then
  `/reload`; inspect `grep '"event_type":"context_budget"' ~/.pi/metrics.jsonl | tail`.
- Seed the production lessons store once (P1-2):
  `docker exec skill-runner python3 -c "from memory import lessons; print(lessons.seed_lessons())"`
  (idempotent; rows land as `candidate`), then review + validate via
  `cli/memory-lessons.sh list` / `validate <id>` (shared-scope validation
  is Tier C — your sign-off IS the approval, tier-logged).
- Core-profile sign-off + first steering rule (P1-1):
  `cli/memory-profile.sh core chuck` → `cli/memory-profile.sh approve-core
  <section>`; first steer: `cli/memory-profile.sh add <field> "<text>"
  --kind steer --domain <domain> [--trigger T]`.
- First live golden-suite baseline run (carried from P0-1) — prerequisite
  for live context-delta arbitration.

**E. Optional (all opt-in, no urgency):**

- `python3 scripts/rule_guards.py install-hook` (secret-leak pre-commit
  guard; idempotent).
- Wire `python3 scripts/self_healing_scan.py --gate` into the same opt-in
  hook path + an optional periodic job (P3-2; scanner is host-side today).
- Review the 2027-06-30 backstop re-check dates in docs/harness/PROVENANCE.md.
- First monthly gardener run produces proposals only — review with
  `cli/proposals.sh list` (slugs prefixed `gardener-`).
- Autonomy-tier reconciliation review in skills/memory_dreamer/skill.yml
  (supersede_repair A→B, profile_bullet_write →A, core_section_draft →B).
- Weekly refresh: `python3 skills/runner/context_diet.py report`
  (scheduler-able); regenerate after any scoping change for the C1
  before/after gate.
- Discretion: the one-page-arcade-2d↔3d description pair (Jaccard 0.288) is
  the only measured merge candidate — merge only with eval-backed Tier C
  proposal.
- P3-1 taste-check after the first few digests: `MAX_FAILURE_RECORDS=12` /
  `MAX_PRESERVE=20` caps and the `_score_turn` weights.
- To exercise the new staging loop manually: `scripts/staging-smoke.sh`
  (boots the working-tree runner with mocked externals on :18091, drives
  it, reads logs, tears down — never touches production).

**Deferred items with reasons (all phases):** recorded in the table above
and in harness_todo.md §3 (negative-results registry: family-merge null
result, pre-classifier not built, morning-brief pointer, publish-zone guard
declined, commit-blocking declined, memory-service rebuild declined,
Mem0/LangMem/Letta deferred, video pipeline declined as new build).

---

## Addendum 2026-12-13 — production runner crash-loop: Dockerfile COPY list

**Incident:** the batched skill-runner rebuild (image built 2026-12-13
03:07 UTC) crash-looped at startup — `main.py` imports `execution_traces`
at top level (P2-1), but the Dockerfile's selective COPY list predated
the harness phases and never gained the new top-level modules
(`execution_traces.py`, `context_diet.py`, `quality_gates.py`). Same
incident class as the 2026-12-12 `execution_metrics.py` miss (recorded in
the Dockerfile comment).

**Fix:** Dockerfile COPY list extended with all three modules (+ comment
rule: a top-level import in main.py must gain its COPY line in the same
change). Rebuilt `skill-runner:local`, recreated the container.

**Verification:** container Up; `docker exec skill-runner python3 -c
"import execution_traces, context_diet, quality_gates"` → OK; `/health`
→ 200; `/api/traces` → 403 and `/api/quality-gates/rubrics` → 403 (routes
mounted, auth guard firing without a user key); startup logs clean
(mem0 + records init).

---

## Activation complete + harness plan retired (2026-12-13, late session)

The consolidated "Left for Chuck" list is fully actioned. This entry closes
the harness improvement plan (P0-1 → P3-3) and records the wait list.

### Telemetry LIVE (P2-1 activation verified end-to-end)

- Chuck ran the apply-script swap (`config.proposed.yml` → `config.yml`;
  receipt commit `c9138d8`), added `TELEMETRY_ENABLED=true` to `.env`, and
  recreated twice (second recreate to load the bug fix below).
- **Bug found during verification:** the callback resolved the runner key
  from `user_api_key_dict.api_key` — the proxy auth object does not carry
  it post-auth → keyless POSTs → 403 at the runner's caller gate. Fixed in
  `dbb8b4a`: mirrors the proven capture pattern — resolves the runner key
  from the shared `MEMORY_INJECT_IDENTITIES` map (`identity=literal-key`
  pairs; malformed entries skipped fail-closed). 26/26 tests
  (`tests/test_homelab_telemetry.py`).
- **Live verification:** post-recreate md5 host==container
  (`7ed8f84d…`); zero 403s in the window; the real hook logged
  `telemetry: stored event=model_usage model=matrix-coder ok=True`; sink
  row is metadata-only (event/model/identity/latency/tokens/ts — no text
  fields; the payload rule holds at the sink).
- Capture path audited in the same pass: NOT broken — its
  `model-not-allowlisted` skip is by design (`MEMORY_INJECT_MODELS` =
  matrix-copywriter, studio-inkling-mini; chat models are never captured).

### One-time activations (all done)

- **mcp_memory rebuilt** (targeted: `compose/compose.mcp.yml build
  mcp_memory` + `up -d`; other MCP servers untouched); `memory_get_lessons`
  present in the image; clean startup.
- **Lessons store seeded once:** 12 lessons (media-film 4, media-pipeline 3,
  harness-reflection / content-writer / content-critic / song-create /
  story-studio 1 each), 0 errors; rows land as `candidate` — reviewable via
  `cli/memory-lessons.sh list`.
- **Spot-checks:** `cli/memory-profile.sh core chuck` OK (core empty —
  awaiting the first weekly reflection draft); `cli/memory-lessons.sh list
  --skill media-film` → 4; `/api/traces/summary` → `telemetry.events_total`
  counting; `/api/quality-gates/rubrics` → 6 rubrics.
- **monthly-harness-gardener enabled** (`scheduler/schedules.json`, commit
  `1dde945`); scheduler hot-reloaded ("13 schedule(s)"). First run: 1st of
  month 16:00 CT, propose-only.
- **Grafana panel provisioned:** `grafana/dashboards/harness-execution.json`
  (commit `4741a03`); `GET /api/dashboards/uid/harness-execution-p2-1` → 200.
- **pi context-budget extension installed**
  (`~/.pi/agent/extensions/context-budget.ts`); effective next session;
  metrics land in `~/.pi/metrics.jsonl`.

### Proposal decisions (2026-12-13, chuck)

- `tier2-p2-3-audit-remediation` — **accepted with option-(b) scope**:
  work-confidential exclusion = key hygiene, documented in
  `docs/harness/EXTRACTION_PRIVACY.md` §8 (no classifier; option (a)
  marker-filter = documented fallback). Delete/consent-revoke cascade
  **deferred** to land WITH the session-sync delete path (standing build
  requirement; spec §4 updated). Lifecycle via `cli/proposals.sh`
  (accept → applied); file in `proposals/archive/`.
- `tier2-context-diet-mcp-scoping` — stays **open, DEFERRED (data gate)**:
  30-day telemetry window from today; revisit ~2027-01-12.
- `tier2-p2-2-skill-gate-adoption` — stays **open, DEFERRED (baseline
  prerequisite)**: first live scored gate-off baseline run, then song-family
  A/B; adopt only on a flat-or-better first-pass KPI.
- **Drift fixed:** the three 2026-12-13 tier2 proposal files had no DB rows
  (worker created files only); rows inserted via `proposals.insert`
  (INSERT IGNORE) — file↔DB now agrees (45 rows; `proposals/README.md`
  Current state refreshed in the same change).

### harness_todo.md retired

All phases complete + verified (this log, per-phase reports). Durable
content moved first: the §3 negative-results registry →
`docs/harness/DECLINED_PROPOSALS.md` (prior "harness_todo.md §3" references
point there; the two P2-3 rows updated to their decided final state);
standing guardrails live in `HARNESS_PRINCIPLES.md`. File removed per the
`memory_todo` retirement precedent (`14adfff`). Historical citations of
"harness_todo.md Pn-m" in docs/scripts stay as-is (they quote plan items,
not runtime file reads — verified by grep).

### Wait list — run for a bit before doing more (revisit triggers)

1. **~2027-01-12** — context-diet Stage 1 scoping: 30 days of
   telemetry/firing data + a measurement pass (`context_diet.py report`;
   `~/.pi/metrics.jsonl`).
2. **After chuck's budget go-ahead** — first live golden-suite baseline:
   `python3 evals/golden.py run --live --tag baseline` (prerequisite for
   the P2-2 A/B; first arbiter input).
3. **After the baseline** — P2-2 song-family gate A/B; adopt only on a
   flat-or-better first-pass KPI.
4. **After the first weekly reflection run** — core-profile drafts land;
   chuck signs off via `cli/memory-profile.sh core chuck` →
   `approve-core <section>` (application stays Tier C).
5. **When a session-sync delete path exists** — build the P2-3
   delete/consent-revoke cascade (standing build requirement,
   EXTRACTION_PRIVACY.md §4).
6. **On any work-data leak incident — immediately** — revisit the
   work-confidential exclusion (option (a) marker pre-filter fallback).
7. **Optional, no urgency** — `python3 scripts/rule_guards.py install-hook`;
   self-heal gate wiring; autonomy-tier reconciliation review
   (`skills/memory_dreamer/skill.yml`); arcade 2d↔3d description merge
   (chuck's discretion); weekly `python3 skills/runner/context_diet.py report`.

---

## Addendum 2026-12-21 — skill-runner execution metrics MySQL fix

- `skills/runner/execution_metrics.py` now uses the dedicated read-only
  `KANBAN_DB_*` connection (`ai_kanban`) instead of obsolete `MYSQL_AI_*`
  variables and the separate `AI_DB_*` homelab credentials.
- MySQL queries now use the live snake_case columns with aliases preserving
  the module's result contract, and backtick-quote the reserved `usage` table.
- Added regression coverage for both the environment mapping and schema query;
  standalone and throwaway-container runs: **12/12 passed**.
- Targeted production rebuild/recreate completed with Chuck's approval.
  `/health` returned 200; `/metrics` returned real outcome/token aggregates;
  post-deploy logs had no MySQL/metrics errors; Kanban remained on
  `matrix-main`; `scripts/key-sync-check.sh` reported **ALL IN SYNC**.
- Documentation updated in `skills/runner/README.md` and
  `docs/operations/kanban-capture-env.md`. The key-sync checker also now
  verifies repo `.env` bind-mount hashes to catch stale inode mounts.

---

## Addendum 2026-12-21 — matrix-main rollback/defaults follow-up (staged)

- `scripts/litellm-config-rollback.sh` now derives active/blocked models from
  the restored backup, verifies exact `/v1/models` reconciliation, optionally
  probes the restored upstream, and prints a default-model recommendation;
  it does not silently edit `.env` or Matrix state.
- Wired runtime last-resort defaults and MCP standalone fallbacks now resolve
  through `HARNESS_DEFAULT_MODEL` to `matrix-main`; the drift guard covers
  those surfaces. Creative-regression v2 critic aliases are staged on
  `matrix-main`; a fresh live baseline is still required.
- `docs/basalt_daily_swap_runbook.md`, `docs/thor_model_alias_registry.md`,
  the cost archive, and proposal state now distinguish normal proxy rollback
  from a full legacy matrix-coder/qwen38 revert. The proposed blocked-alias
  config and all consumer recreates remain unapplied pending Chuck's explicit
  window.

---

## Addendum 2026-12-22 — rollback verification and staged cutover review

- The literal full-legacy repo-side sequence was exercised in a disposable
  worktree: `switch-default-model.sh matrix-coder`, the backed-up/idempotent
  `.env` upsert, and the drift guard passed; restoring the recorded pre-cutover
  SHA `60cb6acddca3064fe7d8c337110341f312639217` produced the v1 challenge set
  (`16 challenges`) in a dry-run. No production files or live services were
  changed by that test.
- Offline regression evidence on the staged tree includes shell/Python
  syntax, YAML parsing, drift/guardrail/context-sync tests, creative v2 dry-run,
  Compose config validation, and Kanban **287 passed / 1 skipped**. The
  knowledge suite remains **2 failed / 55 passed** because two pre-existing
  `kb_recent_changes` fixtures use a hardcoded 2026-08-29 `now` against the
  real 2026-12-22 clock; those unrelated tests were not changed.
- The proposed `model_info.blocked: true` config is still unapplied. Chuck must
  choose full blocking versus hide-only `discoverable: false` before apply;
  the current apply/rollback verifiers implement full-block semantics. Live
  proxy recreation, DB-backed reconciliation, Basalt reasoning/vision probes,
  Matrix qwen38 rollback, and a fresh creative v2 baseline/spend measurement
  remain unverified.

---

## Addendum 2026-12-22 — full-block decision selected

- Chuck selected **full blocking** for `matrix-coder` and `matrix-coder-fast`
  (`model_info.blocked: true`); hide-only `discoverable: false` was not
  selected. This supersedes the pending-decision note above.
- The proposed config is committed on the task branch but remains unapplied;
  the live `litellm/config.yml` and running proxy are unchanged until the
  explicit idle-window apply. The commit/push records the staged migration;
  it does not mark the proposal applied.

---

## Addendum 2026-12-24 — live cutover verified; proposal applied

- The default-switch commit `2ba2e9d` and legacy-blocking commit `81c4250`
  are applied. Direct probes to both harness LiteLLM endpoints returned 200
  for `matrix-main` and `matrix-main-fast`, and 403 for `matrix-coder` and
  `matrix-coder-fast`. Basalt serves `nemochonk-95b-mxfp4`. This supersedes
  the staged/unapplied notes above.
- Consumer recreates, key-scope migration, and a fresh creative-v2 baseline
  were not re-verified in this review. The later closeout marked the proposal
  applied and archived its file; file↔DB drift was `0` at that closeout.

---

## Addendum 2026-12-24 — remote proposals MCP staged

- `task/remote-proposals-mcp-20261224` implements the general `mcp_harness`
  SSE namespace with caller-key-only proposal list/get/create/transition tools,
  runner-side Admin/Chuck/Dylan/unknown/guest/service role checks, idempotent
  open-only creation, and synchronized Markdown/MySQL lifecycle handling.
- Focused verification: endpoint **64/64**, lifecycle **38/38**, original
  proposal unit **67/67**, propose-only guard **93/93**, MCP client **15/15**;
  Compose/YAML parsing, CLI forwarding mocks, Python compilation, and diff
  checks passed. The staged Caddy deny for `/api/proposals*` prevents the
  generic public proxy from exposing the new routes and passes `caddy validate`;
  isolated MCP SSE and `tools/list` checks passed. No deployed MCP/LiteLLM
  route, service deployment, Caddy reload, access-group, or proposal transition
  was performed; `tier2-remote-proposals-crud` remains open for the normal
  acceptance/application gates.

## Addendum 2026-12-25 — remote proposals MCP accepted + applied

- `tier2-remote-proposals-crud` deployed live and verified: `mcp_harness`
  container, skill-runner rebuild (the Dec-24 image held pre-branch code;
  bind-mounted container tests had masked this), LiteLLM config apply,
  `family-mcp-full` grant (17 servers). Live role checks passed: chuck
  lifecycle, dylan propose-only with 403 on transition, other keys
  default-deny (0 tools).
- Golden comparison (matrix-main, fixed model): baseline 19/24 =
  post-change 19/24. Mechanical REGRESSION verdict from a single f01
  pass→fail flip root-caused as keyword variance via a 3-sample probe (f01
  passed 3/3 with "backoff"; f06 unstable without "keyframe"); neither
  fixture touches the changed surface. Accepted by Chuck 2026-12-25 with
  evidence recorded; proposal archived as applied (file + MySQL row in
  sync, drift 0).
- Pending separate ops gate: Caddy 404 deny for `/api/proposals*` is on
  disk; reload not yet performed.

## Addendum 2026-12-25 — Caddy 2.11.9 security bump + deny activation

- `tier2-caddy-security-update` (open → applied, Chuck): Caddy edge proxy
  bumped 2.11.7 → 2.11.9 (routine security-maintenance bump; no specific
  advisory recorded — Chuck does not have one at hand) and recreated. The
  recreate also loaded the staged `/api/proposals*` 404 deny from
  tier2-remote-proposals-crud, closing that pending ops gate.
- Verified live: container image ID matches `caddy:2.11.9`, clean startup
  logs, public routes intact (`/api/proposals*` and subpaths 404, pipeline
  upload 401 without key, llm vhost 200 with live SSE through the new
  proxy). No specific advisory was cited; the bump stands on Chuck's
  security-maintenance request.

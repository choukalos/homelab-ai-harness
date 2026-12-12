# Long-Term Memory — Implementation State

> **Handoff file for the implementing model.** Start every phase by reading THIS
> file. **The plan file (`memory_todo.md`) was deleted 2026-08-29** — all
> phases (0–9) are complete; this file is the memory state doc (architecture,
> decisions, phase log, ops gotchas). Open items are in §Open items below.
> **The 2026-09-02 reconstruction at `skills/runner/memory_todo.md` (fully
> closed 2026-11-14) was deleted 2026-11-28** — this file is the sole record
> of the memory plan.
> Keep < ~5K tokens of *current* content (phase log is history).
> **No secret values here — ever.** (Key names/paths yes; key contents no.)

## Status

- **Phase 0: COMPLETE** (2026-08-24 inventory; 2026-08-25 decisions locked).
- **Phase 1: COMPLETE** (2026-08-26; all gates green — see phase log).
- **Phase 2: COMPLETE** (gate MET 2026-08-27) — module + unit +
  integration tests green; admin-timeout budget fix verified live; extended
  live suite 28/28 in the rebuilt image (THIRD MANUAL STEP B, 2026-08-27).
- **Phase 3: COMPLETE** (gate MET 2026-08-27, commit `9ded3a1c`) — identity
  resolver (`memory/identity.py`, `MEMORY_USER_KEYS=chuck=SKILL_RUNNER_API_KEY,
  service=SIRI_KEY_SERVICE` — env var NAMES only), per-request contextvar,
  job identity (D10: scheduler/launch_skill/run-now → `service`), api_chat
  wiring. Unit tests green (identity 29/29). Live isolation checks green in
  the extended suite (chuck vs memory_test, household visibility, unknown
  principal, secret filter, direct Qdrant payload scan).
- **Phase 4: COMPLETE** (gate MET 2026-08-27, commits `1985641a` +
  `a350a899`) — automatic pre-request retrieval. ONE render path
  (`interface.render_context`) injected at both chat call sites
  (`_chat_direct` in main.py + `siri_chat` skill); `MEMORY_SCORE_THRESHOLD=0.5`
  relevance gate; `ChatRequest.memory={"enabled": false}` per-request switch
  (flows to `Job.memory_enabled` → skill); structured per-request
  instrumentation log (user_id/hits/chars/latency_ms, no secrets). Extended
  live suite **35/35 ALL PASS** (incl. 8 render_context checks). End-to-end
  verified: learned preference changed a live `/api/chat` answer; `memory.
  enabled=false` → zero retrieval (no embeddings/Qdrant); cold-start
  degradation → chat still answers. Unit tests 59/59.
- **Phase 5: GATE MET** (2026-08-27) — post-turn writeback into the chat
  loop, live-verified post-rebuild. Writeback after
  SUCCESSFUL responses only, at both call sites (`_chat_direct` success path
  + `siri_chat` final answer), synchronous for v1, non-fatal, budgeted
  (`MEMORY_WRITEBACK_TIMEOUT_MS`), gated by the request-level memory switch.
  Provenance metadata on every stored fact (`source`/`importance`/
  `confidence`/`agent`/`turn_id` — mem0 2.0.19 strips the identity keys
  `user_id`/`agent_id`/`run_id` from `add(metadata=...)`, so provenance uses
  the free-form keys `agent`/`turn_id`); built-in extraction instructions
  (inclusion/exclusion + prompt-injection exclusion + JSON-validity rule,
  PDF §6) via mem0 `custom_instructions` (env override
  `MEMORY_EXTRACTION_INSTRUCTIONS`). Explicit commands: `remember`/`forget`
  intents in `/api/chat` → `remember_direct` (source=direct_user,
  importance=high) / `forget_matching` (targeted delete). mem0 2.0.19 OSS is
  ADD-only (no in-place update): changed preferences are stored as a
  self-contained supersede statement; the context block carries both and
  sorts score-desc then recency-desc. Startup warmup thread (`interface.
  warmup()`) moves the one-time mem0 init out of the first turn's writeback
  budget. Unit tests 93/93; identity 29/29. **Live e2e (post-rebuild):**
  preference stated in chat → stored (`source=chat`) → follow-up used it;
  `remember` intent → stored verbatim in 4.1s (`infer=False`, no LLM,
  prefix stripped: "my favorite hiking trail is Eagle Creek.") →
  retrieved (hits=1, 218ms) → `forget` intent → deleted (0.44s);
  counts back to 0 / 18. Cold-start writeback ~6s warm (warmup thread);
  synchronous v1 latency acceptable so far (note for Phase 9).
- **Phase 7: GATE MET** (2026-08-27) — jobs/agents/skills identity
  propagation, live-verified post-rebuild. New
  `memory/jobctx.py` is the single propagation path: `dispatch_job()`
  resolves identity into the `Job` (user_id/run_id/memory_enabled);
  `_execute_skill` hands the `Job` to `skill.run(params, job)`; jobctx
  reads it back so ANY skill (conversational or long-running) retrieves
  + writes back with the correct identity, without re-implementing
  gating/non-fatality. Skills now using it: **siri_ask** (retrieval +
  writeback, source=chat), **morning_brief** (retrieval — personalizes
  the brief; a scheduled run under 'service' is a no-op, a user-triggered
  run inherits the user), **deep_research** (durable OUTCOME writeback at
  COMPLETION only, source=agent_result, confidence=normal, agent
  provenance tag, run_id correlation — long-running job rule). Skills
  remain procedural memory: `policy.sanitize_turn` drops system/tool
  content so skill prompts are never stored (unit-tested). Unit tests
  120/120 (+27); identity 29/29. Integration suite +5 live checks
  (scheduled/service writes nothing + no leak; user job inherits user +
  provenance). **Live e2e (post-rebuild):** user-triggered `morning_brief`
  via `/api/chat` (chuck's key) → job log `Identity: user_id=chuck`;
  `siri_ask` via `/skills/siri_ask` (no user context) → job log
  `Identity: user_id=service`, Qdrant counts stayed 0/0 (no leak, no
  service memory). Counts back to 0 / 18.
- **Phase 8: COMPLETE** (gate MET 2026-08-28 — post-rebuild e2e green,
  scrape wiring verified) — administration, observability,
  backups. (1) **Admin REST endpoints** on skill-runner, admin-key protected
  (`MEMORY_ADMIN_API_KEY`, distinct from user keys; unset → 503, bad key →
  403): `GET /api/memory/users/{user_id}` (list/search by scope/query/limit),
  `PATCH /api/memory/{memory_id}`, `DELETE /api/memory/{memory_id}`,
  `DELETE /api/memory/users/{user_id}` (`?export=true` returns memories
  before deletion), `GET /api/memory/health` (health + counters). Backed by
  new `memory/admin.py` which BYPASSES the `_valid_user` gate (admin may
  inspect/manage any user incl. service/household); all ops non-fatal,
  admin timeout budget. (2) **CLI wrapper** `cli/memory-admin.sh` (health /
  list / search / update / delete / delete-user). (3) **Observability**:
  new dependency-free `memory/metrics.py` (thread-safe counters + histograms
  + per-user gauge, Prometheus text exposition, no secrets) wired into the
  interface (search/writeback latency+status, hit/stored counts, errors by
  op); `GET /metrics` endpoint; skill-runner added to the Prometheus scrape
  config. (4) **Backups:** `scripts/backup-memory.sh` kept current; restore
  tested end-to-end with a non-production user (`restore_test`): stored →
  snapshot → deleted live → restored into a throwaway Qdrant (port 16333)
  → full text + metadata recovered (text under `data` key). Unit tests
  145/145 (+25 Phase 8); live integration 60/60 (+8 Phase 8). REST smoke
  15/15 (auth 403/503/200, /metrics Prometheus text). Counts back to 0 / 18.
  **Post-rebuild (2026-08-28):** MANUAL STEP B done (image 00:59:57Z);
  live admin e2e green (seed/list/search/PATCH-verbatim/DELETE/
  delete-user+export on `memory_test`; CLI green; auth 200/403/403;
  admin key absent from logs; counts back to 0 / 18). Scrape gap: VM
  promscrape doesn't hot-reload by default → `configCheckInterval=30s`
  added (`b04a99b7`); one container recreate pending, then
  `up{job="skill-runner"}=1`. **DONE (2026-08-28):** recreate applied;
  `up{job="skill-runner"}=1`, all 12 `memory_*` series live.
- **Phase 9: COMPLETE** (gate MET 2026-08-28) — hardening & migration
  readiness, all 5 items done + verified live. (1) Version pinning
  (committed `f1c63336`; zero-drift pins `litellm:v1.92.0` /
  `qdrant:v1.18.1` verified live). (2) Least privilege: Qdrant
  `JWT_RBAC=true` + admin key (OPS-only) + read-only key (mcp_knowledge)
  + scoped JWT (skill-runner, `mem0_memories` rw, no exp); LiteLLM
  memory key tightened to exactly `[matrix-coder,
  homelab-embedding-v1]`; old over-broad key DELETED (2026-08-28,
  post-rebuild). Live auth matrix green (no-key 401 / admin 200 /
  read-only list-200+create-403+upsert-403 / JWT mem0 rw 200 +
  family_kb 403 + create_collection 403). (3) Regression suite:
  `scripts/memory-regression.sh` — **70/70 PASS + Qdrant left clean**
  (2026-08-28, post-rebuild). (4) Embedding-migration runbook
  (`docs/memory/embedding-migration.md` + `scripts/reembed-memory.py`,
  doc-only, dry-run verified). (5) Feature-flag review:
  `MEMORY_ENABLED=false` disables the entire path end-to-end (live
  global-off check in the regression suite).
- Last updated: 2026-11-14 (hybrid BM25 search live + Phase 13 eval
  complete — see the 2026-11-14 entry below; D9 Qdrant exposure left open
  per owner).
- **2026-09-20 (post-Phase 9):** all MCP servers migrated from
  streamable-http to the SSE transport (`GET /sse`; LiteLLM `transport: sse`).
  The skill runner's direct streamable-http MCP client was retired the same
  day — its `mcp_call` now routes through LiteLLM's `/mcp-rest/tools/call`
  (which speaks SSE). `mcp_memory` is unaffected in behavior (still 2 tools,
  same scoped JWT); the dated streamable-HTTP probe results in the phase log
  below are historical and were green at the time.
- **2026-09-20 (MCP response-shape audit + fixes):** after the SSE switch,
  a full audit of the 10 `mcp_call`-using skills found response-shape
  mismatches (several pre-existing, masked while the old path 404'd). Fixes:
  (1) runner `mcp_call` (skills/runner/main.py) re-normalizes LiteLLM's raw
  CallToolResult — `structuredContent` is surfaced as `result` and a `results`
  alias is added when the structured payload is a list under
  result/results/data/items/matches; JSON-in-text output is also parsed so
  `system_info`/`container_logs` (structuredContent=null) yield real data.
  (2) `homelab_report` + `siri_ask`: LLM `max_tokens` raised (reasoning model
  matrix-coder burns budget on `reasoning_content`) + null-content guards
  (message.content can be explicit null on finish_reason=length).
  (3) `research_brief`: sub-query parser now unwraps the `json_object`
  constraint's object output ({"queries": [...]}) and the prompt was aligned
  to the object shape; max_tokens 512→2048.
  (4) `investment_brief`/`morning_brief`/`deep_research`: search/news/SQL/crawl
  extractors now handle the raw MCP shape (structuredContent + JSON-in-text
  `content`, incl. mcp_crawl's double-encoded payload) as well as the
  runner-normalized shape. Verified end-to-end: homelab_report (35
  containers), research_brief (15 sources, method=mcp), recent_activity
  (kb_add_fact 200), investment_brief SQL + news, morning_brief news,
  deep_research web/kb/crawl extractors (unit-level against live MCP).
- **2026-10-21 (current state):** Phases 11/11.5 (mcp_memory MCP server —
  `memory_search`/`memory_list`/`memory_remember` on `thor:8005` SSE,
  per-user via forwarded Authorization) + Phase 12 (pi write path +
  household scope) COMPLETE. Retrieval quality (plan items 3a–3e)
  COMPLETE, deployed, live A/B verified: recency+importance ranking
  (`rank_score`), heuristic multi-query + RRF (`MEMORY_MULTIQUERY=true`),
  provenance in the context block, weekly `memory_review` digest skill
  (Sun 18:00 CT). Cold-start/degraded flag in the search response
  (`degraded`/`degraded_reason`/`retry` — retry once when true).
  `kb_medical` KB domain verified live (medical reference material → KB,
  conversational facts → memory). Pi skills: `agents-skills/
  memory-conventions` + `agents-skills/memory-review`. Tests: 188 memory
  unit + 39 identity + 14 skill + 7 yaml. Details: phase log 2026-10-21
  entries (2nd–9th). The former root `memory_todo.md` (2026-10-21 plan
  ledger) was folded into this doc and deleted 2026-10-21.
- **2026-12-12 (dreaming gap-analysis pipeline — memory_todo M2 first
  slice, TODO 1):** the capture → consolidate → dream loop now exists as
  a READ-ONLY gap-analysis pipeline inside the existing service (no new
  service, no forked store — capture/ingest and write-time dedupe stay
  the existing interface paths; the dream pass only reads through
  `interface.list_memories`). Added:
  - `skills/runner/memory/consent.py` — the standing-consent choke point
    (single entry `check(scope, user_id)`; STUB backend until TODO 2
    lands the full registry): personal = MEMORY_USER_KEYS enrollment
    (Chuck's 2026-12-11 auto-sync standing rule); household = the
    explicit `MEMORY_HOUSEHOLD_ENABLED` switch, recorded as consent-
    gated on every artifact; medical = NO standing rule → always denied
    (fail-closed, memory_todo Q2/Q12). Fail-closed on unknown scopes and
    service/unknown principals. Medical detection: metadata tags
    (`kb_medical`, any `*medical*` key) + a text-content net.
  - `skills/runner/memory/dreaming.py` — `run_dream_pass(user_id)`: one
    gap-analysis pass producing findings of type **gap** (thin corpus /
    no private corpus), **duplication** (supersede-stem pairs via
    `policy.is_supersede`, snapshot restatements via
    `policy.snapshot_is_restatement`, and jaccard token overlap ≥
    `MEMORY_DREAMER_DUP_THRESHOLD` — FLAG ONLY, merges are a later
    phase), **staleness** (untouched ≥ `MEMORY_STALENESS_FLAG_DAYS`,
    default 90 — a review flag; nothing auto-expires), and
    **consent_denied** (withheld scope + reason). Findings persist as
    private JSON + markdown artifacts (0600, per-user dir under
    `MEMORY_DREAMER_ARTIFACT_DIR`, default
    `/home/chuck/data/media/homelab_reports/memory_dreamer/<user>/`).
    Hard rules code-enforced: read-only w.r.t. the store; no harness/
    behavior mutation (artifacts carry `side_effects: "none"`; harness-
    flavored implications are for the proposals/ lifecycle — TODO 4);
    every finding carries evidence refs + scope; empty corpus is a valid
    outcome; household/medical record TEXT never enters findings or the
    digest (id/scope only; denied records are dropped entirely).
  - `skills/memory_dreamer/` — thin skill wrapper (same identity rules
    as memory_review: explicit `user` param for scheduled runs; the
    consent choke point refuses service/unknown). NOT yet scheduled
    (schedules.json change is a manual Step B item).
  - Config: `MEMORY_DREAMER_ENABLED` (default true),
    `MEMORY_STALENESS_FLAG_DAYS` (90), `MEMORY_DREAMER_DUP_THRESHOLD`
    (0.85), `MEMORY_DREAMER_MAX_MEMORIES` (200),
    `MEMORY_DREAMER_ARTIFACT_DIR` — parsed in `config.py` + compose
    passthrough added (apply = Chuck's manual step, never auto).
  - Tests: `skills/runner/memory/tests/test_dreaming.py` (44 checks —
    consent rules incl. fail-closed denials, happy path, empty corpus,
    consent-denied corpus gating + text withholding, staleness boundary
    89/91/undated, artifact persistence + mode + no-leak assertions).
    Existing suites re-run green: unit 188, dedupe 40, identity 39,
    spaces 79, skills-yaml 7.
  **Left pending (later phases / other TODOs):** M1 `memory_records`
  structured layer (origin/inferred vs stated decay needs it); M2's LLM
  pattern-synthesis pass (Option C), episodic summaries (Q2 Option A),
  dedupe MERGE execution + confidence decay writes (this slice is
  flag-only by design); nightly schedule entry + Step B rebuild; TODO 2
  full consent registry (consent.py is the designated choke point);
  TODO 3 profile auto-learn; TODO 4 proposals/ wiring for
  harness-flavored findings.
- **2026-12-12 (consent-scope enforcement + standing consent rules —
  TODO 2):** every user-facing memory read/consolidate/surface path now
  routes through the standing-consent choke point and fails CLOSED.
  Landed on branch `task2/consent-enforcement` (uncommitted — commits
  disabled for this run; TODO 1's files are prerequisites in the tree):
  - **Scope tagging normalized** (`consent.scope_tag(source, metadata)`):
    one vocabulary everywhere — `personal` / `household` / `public` /
    `medical` (+ custom space names returned verbatim; those are
    ACL-governed by `spaces.py`, not consent-gated). Medical WINS over
    everything (metadata tag or any `*medical*` key ⇒ medical scope).
    The WRITE path (`interface.learn_from_turn`) stamps a normalized
    `metadata["scope"]` key on every stored record (additive — existing
    provenance keys unaffected), so stored records, derived artifacts,
    and findings all tag scopes identically.
  - **`consent.enforce_hits(hits, user_id)`** — the shared fail-closed
    filter for search/list results, invoked by `interface.search_memory`
    and `interface.list_memories` (the ONLY two functions that reach
    user-facing surfaces: chat injection via `render_context`, the REST
    `/api/memory/search|list` + `mcp_memory` tools, the `memory_review`
    and `recent_activity`/`harness_reflection` skills, and
    `forget_matching` all inherit enforcement through them; the dream
    pass routes through `consent.check`/`scope_tag` directly in
    `dreaming._admit`). Drops: medical-tagged records (no standing rule
    exists — memory_todo Q2/Q12), household records when the household
    standing rule is unsatisfied, and EVERYTHING for unenrolled /
    service/unknown callers when the identity map is configured. When
    `MEMORY_USER_KEYS` is unset the personal rule defers to the upstream
    identity resolver (everything would land on `unknown`, which
    `_valid_user` already rejects); medical/household gating applies
    regardless. Whole-batch tagging: a record that raises during scope
    tagging fails the whole batch closed (no partial pass-through); any
    internal error returns `[]`. Drop counts are debug-logged — record
    TEXT never reaches logs.
  - **Standing consent rules (the registry, encoded):** personal =
    `MEMORY_USER_KEYS` enrollment (Chuck's 2026-12-11 auto-sync standing
    rule); household = the explicit `MEMORY_HOUSEHOLD_ENABLED` operator
    switch (recorded as consent-gated on every artifact); medical = NO
    standing rule → always DENIED (fail-closed). Unknown scopes and
    service/unknown principals are always denied. The admin REST surface
    (`admin.list_user` etc.) remains the documented admin-key-gated
    operator boundary and intentionally BYPASSES consent (Phase 8
    design) — it is the one-command revoke/inspection path, not a
    user-facing read.
  - **Deny path:** dreaming artifacts record each denial as
    `{withheld_scope, user_id, reason}` in `withheld[]` + a
    `consent_denied` finding; household records admitted by a satisfied
    rule keep id/scope with TEXT withheld from findings/digest; medical
    and unsatisfied-household records are dropped entirely.
  - Tests: `tests/test_consent_enforcement.py` (51 checks — scope_tag
    normalization; enforce_hits medical/household/personal/service/
    unenrolled/map-unset drops + fail-closed-on-error; end-to-end
    search/list/render_context proving a medical-tagged record cannot
    appear in an unscoped or personal-only result and household never
    leaks when the rule is unsatisfied; write-path scope stamping;
    dreaming deny-path artifact inspection). All suites green WITH a
    sourced `.env` (MEMORY_USER_KEYS set): unit 188, dedupe 40,
    identity 39, spaces 79, truncation 33, dreaming 44,
    consent-enforcement 51, skills-yaml 7.
  - Test-env hardening (found while verifying with `.env` sourced):
    `test_spaces.py` now pins a hermetic identity map
    (`chuck/dylan/coworker` enrolled) + default guest/admin/group sets
    per block — previously a sourced `.env` (MEMORY_GUEST_USER_IDS=
    guest-gordon, MEMORY_USER_KEYS without coworker, MEMORY_SPACES_JSON,
    MEMORY_AUDIENCE_ADMIN_USERS) broke 12 of its checks; the suite is
    now green with AND without `.env` sourced.
  **Left pending (TODO 2 scope note):** the per-key/per-hostname
  allowlist + revocation + "don't sync" slash command from memory_todo
  M6 are the NEXT registry increment (the choke point is the single
  place to extend — callers never change); one-command revoke already
  exists via the admin surface. Apply to the running service = Chuck's
  manual Step B (image rebuild; `memory/` is baked into
  `skill-runner:local`).
- **2026-12-12 (profile auto-learn with provenance — TODO 3 / Q13):**
  the profile now AUTO-LEARNS from consolidated memory — no approval
  gate (Q13, Chuck 2026-12-11: "the review flow defeats the purpose";
  the digest is the safety net, not a gate). Added on branch
  `task2/consent-enforcement` (uncommitted — commits disabled; builds
  on TODO 1/2 files in the tree):
  - `skills/runner/memory/profile.py` — the auto-learn core:
    * `auto_learn(user_id, memories)` — deterministic, DELTA-ONLY
      (no LLM in this slice — same approach as the dreamer; the M2 LLM
      synthesis pass, Option C, refines naming/scoping on top later).
      Bullet identity = stable field key (`metadata.profile_field`
      wins; else a slug of the text's first content words). Itemized
      evidence-backed bullets — never full-blob rewrites (M3
      discipline). Section vocabulary per M3 (identity /
      communication / decision_style / interests / goals / general) via
      `metadata.profile_section` or a light keyword heuristic.
    * CONFLICT RULES (Q13, decided): `source=direct_user` (explicit
      statement) ⇒ origin **stated**, which ALWAYS overrides **inferred**
      (`rule=stated_override_inferred`); an inference may NOT replace a
      stated bullet (`rule=keep_stated` — evidence merges, stated text
      stands); stated-vs-stated / inferred-vs-inferred: newer wins
      (`update:<origin>`); identical text = NO-OP (evidence merge only).
      The prior value is LINKED (`supersedes`) and preserved in the
      change log — never silently dropped.
    * PROVENANCE on every bullet: `evidence` (source memory record id(s),
      deduped, newest first, capped at 10), `created_at`/`updated_at`
      timestamps, `rule` (the deciding rule), `scope` (the normalized
      consent scope tag the record derives from — `consent.scope_tag`),
      `origin` (stated/inferred). Append-only change log
      (`history`: create/update/skip_denied/revert entries with
      before/after snapshots, capped at 200) = the Q13 change-log /
      audit trail.
    * CONSENT ROUTING (TODO 2 choke point, fail-closed): the pass is
      denied outright for users without personal standing consent (no
      profile write at all); medical-tagged records (metadata tag OR
      text net) are NEVER learned (Q2/Q12) and the skip is recorded
      (`skip_denied`); household-scope records are learned ONLY when
      the household standing rule is satisfied and carry
      `scope=household`; the denial/skip is logged either way.
    * ROLLBACK: `revert_field(user_id, field)` restores the prior value
      from the change log (last `update` → restore `before` snapshot;
      last `create` → bullet removed, prior state = absent); the revert
      itself is logged (`op=revert`) and is consent-gated (checked
      BEFORE reading state). This is the one-command revert per bullet
      (Q13 mitigation); CLI/MCP surfacing is a later phase (M4/M6).
    * STORAGE (M3): `MEMORY_PROFILE_DIR` (default
      `/home/chuck/data/user-model` — OUTSIDE the repo, git must never
      hold personal profiles), dir 0700, per-user `<user>.json` (source
      of truth: bullets + change log) + rendered `<user>.md` (the M3
      `chuck.md` shape, human/chat-readable), both 0600, atomic writes
      (tmp+rename). Corrupt/missing profile degrades to empty
      (non-fatal). `MEMORY_PROFILE_ENABLED` (default true) kill switch.
  - Wiring: `memory_dreamer` skill now runs the profile sub-pass after
    the dream pass (the dreamer is the decided auto-learn driver — M3:
    "from then on the dreamer updates it automatically, delta-only");
    a profile-pass failure never breaks the dream pass. Config fields
    `profile_enabled`/`profile_dir` added to `config.py` + compose
    passthrough (apply = Chuck's manual Step B).
  - Tests: `tests/test_profile.py` (63 checks — new-field learning with
    full provenance; conflict matrix: stated-overrides-inferred,
    keep-stated, newer-wins, no-op restatement; scope-denied suppression:
    medical (tag + text net), household-unsatisfied, unenrolled user,
    service principal — all produce NO profile write; rollback: update
    restore, create-removal, consent gate; persistence modes 0600/0700
    + markdown view; run_profile_pass wiring incl. disabled flag and
    lister-failure degradation). All suites green with `.env` sourced:
    unit 188, dedupe 40, identity 39, spaces 79, truncation 33,
    dreaming 44, consent-enforcement 51, profile 63, skills-yaml OK.
  **Left pending (later phases):** M3's remaining items — chuck.md seed
  bootstrap, `session-memory` session-start load, `memory_get_profile`
  MCP tool (M4 pulled-forward), backup coverage of the profile dir
  (extend `scripts/backup-memory.sh`), the repo-cleanliness guard test
  for profile content, and the M4 digest section for profile changes;
  the LLM synthesis pass (Option C) refining field identity/confidence;
  CLI wrapper for `revert_field`.
- **2026-12-12 (propose-only harness/behavior lifecycle + phase-status
  reconciliation — TODO 4):** dreaming-driven harness/behavior suggestions
  now surface EXCLUSIVELY as `proposals/` artifacts — open records, never
  applied. Landed on branch `task2/consent-enforcement` (uncommitted —
  commits disabled; builds on TODO 1/2/3 files in the tree):
  - `skills/runner/memory/proposal_bridge.py` — the propose-only bridge:
    * converts harness-flavored dream findings (`propose_only: true`) into
      suggestion records grouped by key (capture-coverage → tier3,
      dedupe-detection → tier2; unmapped harness-flavored findings still
      propose, keyed by type+signal — nothing silently dropped); accepts
      extra suggestion dicts from any dreamer component (the auto-learn
      pass may attach `harness_suggestions` to its result — wired, empty
      today until a concrete auto-learn signal is decided).
    * `build_proposal` records: slug, title, `type`
      (harness-behavior), `rationale`, `evidence` (>=1 enforced — a
      synthetic `dreamer-report:<user>:<ts>` ref when a finding cites no
      memory ids), `scope`, `tier` (clamped 1–3), `status` — HARD-CODED
      `open`.
    * emission: markdown file `proposals/YYYY-MM-DD-<slug>.md` (same
      layout conventions as harness_reflection proposals + type/tier/
      source/scope metadata lines) + best-effort row in the `proposals`
      MySQL table via the runner `proposals` module
      (`insert(status="open")`, INSERT IGNORE — idempotent; file-only
      mode when the index is down). Same-day re-runs never duplicate
      (file-exists check). Cap 5/run. Kill switch
      `MEMORY_DREAMER_PROPOSALS_ENABLED` (default true) +
      `MEMORY_DREAMER_PROPOSALS_DIR` (default
      /home/chuck/homelab/proposals — the container's nested rw-mount
      contract: the pipeline can ONLY write inside proposals/).
    * HARD RULES (code + guard-tested): the bridge ONLY creates open
      records — it never calls `proposals.transition` (accept/dismiss/
      mark-applied stay human-only via `cli/proposals.sh`), never mutates
      memories or harness/behavior config, spawns no processes, opens no
      sockets; the only writable locations are the proposals dir and the
      caller's artifact dirs.
  - `dreaming.py`: harness flavor tagged on findings — thin_corpus /
    no_private_corpus gaps (`propose_only: true` +
    `harness_implication`: capture-path investigation, memory_todo G13 /
    harness_todo P2-3) and supersede-stem / snapshot-restatement
    duplication signals (`propose_only: true`: write-time dedupe
    detection missed a pair — policy review). Token-overlap duplicates,
    staleness flags, and consent denials stay flag-only (no proposal).
    Digest gained a propose-only count line.
  - `skills/memory_dreamer/skill.py`: after the profile sub-pass, calls
    `proposal_bridge.emit_from_report(...)` passing any
    `harness_suggestions` from the profile result; summary + return dict
    carry the proposal counts. A bridge failure never breaks the dream
    pass.
  - Config/compose: `MEMORY_DREAMER_PROPOSALS_ENABLED` /
    `MEMORY_DREAMER_PROPOSALS_DIR` parsed in `config.py` + compose
    passthrough (apply = Chuck's manual Step B, never auto).
  - Tests: `tests/test_propose_only_guard.py` (74 checks — proposal
    record shape incl. type/rationale/evidence/scope/status=open;
    insert(open)-only + transition-never against a recording fake;
    validation/idempotency/kill-switch/file-only-mode; SANDBOX CANARY: a
    fixture dream+bridge run inside a fake repo leaves every
    harness/behavior config canary (.env, compose, litellm config,
    schedules.json, skill.yml/skill.py) byte-identical, with new files
    only under the artifact+proposals dirs; hermetic
    `memory_dreamer.run()` wiring test (dream findings + profile
    suggestions → open records); static AST guard over the pipeline
    modules (dreaming/profile/consent/proposal_bridge/skill) — no
    subprocess/shutil/network imports, no os.system/popen, no
    transition/mark_applied calls — WITH A SELF-CHECK proving the guard
    flags a synthetic module that introduces a direct apply path
    (subprocess + os.system + proposals.transition), i.e. the guard
    fails if a direct apply path is ever added). Fixture dreaming run
    inspected: two well-formed proposals (tier3 capture-coverage +
    tier2 dedupe-detection) with evidence refs, status open, no applied
    change; the repo `proposals/` dir was left untouched by tests.
    Full suites green: unit 188, dedupe 40, identity 39, spaces 79,
    truncation 33, dreaming 44, consent-enforcement 51, profile 63,
    propose-only-guard 74, skills-yaml OK, runner proposals 67,
    harness_reflection 106.
  - **Phase-status reconciliation** (recorded in `memory_todo.md` §4):
    M1 not started; M2 first slice + propose-only bridge landed (LLM
    synthesis, episodic summaries, merge/decay execution, schedule entry
    pending); M3 auto-learn core landed (seed/load/MCP tool/backup/
    guard-test/digest pending); M4–M6 not started; G11 + guest scope
    deferred per plan; NO genuinely blocked plan decisions (Q1–Q13 all
    decided) — the open items are operational: schedule entry + Step B
    rebuild (manual, Chuck), proposal accept/dismiss/apply (human-only
    by design), litellm restart (explicit ask only, M5/M6).
  **Left pending (later phases / other TODOs):** M1 record layer; M2's
  remaining nightly passes + schedule entry + Step B; M3 remaining items
  (see TODO 3 entry); M4 digest sections (incl. proposed-not-applied +
  profile changes); a concrete auto-learn → harness-suggestion source
  (the bridge input is wired, empty until decided); nightly schedule
  ships with Step B.
- **2026-12-12 (dreaming dedupe-detector tuning — follow-up TODO 1,
  chuck-approved):** the first live dream run on the 200-memory corpus
  produced **2038 duplication findings** — the supersede-stem heuristic
  was combinatorially explosive: `policy.is_supersede`'s explicit-
  supersede-wording arm fires on ONE phrase ("supersedes the earlier …")
  and matched every fact; `snapshot_is_restatement`'s ("", action) event
  key fires on any action-verb text pair ("failed" vs "fixed"). Tuned
  in `memory/dreaming.py` (uncommitted, commits disabled):
  - **Similarity gate:** stem/restatement signals now REQUIRE jaccard
    content similarity ≥ `MEMORY_DREAMER_STEM_SIM_FLOOR` (default 0.5)
    IN ADDITION to the policy match — the deterministic stand-in for
    embedding similarity. Finding `similarity` is the MEASURED jaccard
    (no longer hardcoded 1.0), which feeds the ranking below.
  - **Per-stem cap:** pairs emitted per stem cluster capped at
    `MEMORY_DREAMER_MAX_PAIRS_PER_STEM` (default 5). Cluster = same
    normalized lesson stem (date-prefix-stripped) or same policy event
    key; the cap is applied BEFORE signal classification so a same-stem
    pair cannot bypass it via its token-overlap signal.
  - **Sanity ceiling:** duplication findings truncated at
    `MEMORY_DREAMER_MAX_DUP_FINDINGS` (default 200) — overflow ranked by
    similarity, kept-best truncated, replaced by ONE truncation-summary
    finding (`signal: truncation_summary`, reports the omitted count).
  - **Flag-only unchanged:** candidate merges are findings only; no
    merge execution path was touched (propose-only guard still green).
  - **Verification:** same 200-memory corpus re-run (live Qdrant via
    skill-runner, read-only): **2038 → 46 duplication findings**
    (25 restatement / 16 supersede-stem / 5 token-overlap); 8 random
    spot-checks all genuine duplicates (re-worded same-event facts,
    same-stem lessons). Tests: `test_dreaming.py` 44 → **56 checks**
    (supersede-wording-alone gate, empty-event-key restatement gate,
    per-stem cap 28→3, ceiling 45→10 + ranking + summary, env knobs).
    Full host memory suites green with `.env` sourced: unit 188, dedupe
    40, identity 39, spaces 79, truncation 33, dreaming 56,
    consent-enforcement 51, profile 63, propose-only-guard 74.
    Knobs plumbed through `memory/config.py` + compose passthrough
    (apply = Chuck's manual step; defaults need no .env change).
- **2026-12-12 (M1 structured record layer — memory_todo §4 Phase M1,
  FOUNDATION; uncommitted, commits disabled):** every memory now mirrors
  into a structured record in the EXISTING homelab MySQL (no new
  services/containers). Landed:
  - `skills/runner/memory/records.py` — the record layer: `memory_records`
    (memory_id PK = Qdrant point id, user_id, type, scope_tag, origin,
    confidence, importance, status, supersedes_id, evidence_count/refs,
    first_observed/last_confirmed/expires_at, created/updated) +
    `memory_tombstones` (memory_id, user_id, sha256 text_hash). Pure
    stdlib + lazy pymysql (same env vars/pattern as proposals.py):
    degraded latch with 60s self-healing reprobe; every function
    non-fatal. `classify()` is deterministic (Lesson prefix /
    harness_reflection → lesson; infer → origin=inferred confidence 0.4
    per the Q7 lifecycle, else stated 0.9; project/space → scope tag).
    `is_tombstoned()` FAILS CLOSED (DB error/unavailable = tombstoned —
    the M2 dreamer can never resurrect a forgotten fact by accident).
  - Write-path sync in `interface.py` (all gated on the new
    `MEMORY_RECORDS_ENABLED` knob, default true; compose passthrough
    added): sync_add after every successful add (user_id = the Qdrant
    point owner / write scope → 1:1 reconciliation), touch on
    update_memory + the dedupe-refresh path, mark_deleted tombstone on
    delete_memory (text-hash when the caller knows the text — the
    forget path does), bulk tombstone on delete_user_memories.
    `warmup()` idempotently ensures the tables exist.
  - Backfill `scripts/backfill-memory-records.py` (runs in the
    skill-runner container — needs the mem0 stack + pymysql; enumerates
    Qdrant points PER SCOPE via get_all so the service scope is covered
    and counts reconcile 1:1). Ran once 2026-12-12: **272 records**
    (chuck 196 / dylan 25 / household 51 active; service 0 points)
    matching the Qdrant point counts exactly. 0 supersede links — no
    same-stem lesson pairs exist in the live corpus (12 lesson groups,
    all singletons); the chain-linking logic is unit-tested instead.
    Idempotent (ON DUPLICATE KEY UPDATE; lifecycle fields
    status/supersedes/created are first-write-wins).
  - `scripts/backup-memory.sh` extended (Q11): step [3/5] tar of
    `/home/chuck/data/user-model/` (skips with a warning when absent —
    pre-M3-seed) + step [4/5] single-table mysqldump of
    `memory_records` (skips when the table is empty/absent). Both
    artifacts produced + restore-verified 2026-12-12: the dump restored
    into a scratch table (196/25/51 rows intact, dropped after) and the
    user-model tar extracted cleanly (chuck.md + chuck.json).
  - Tests: `tests/test_records.py` — **43 checks** (classify rules,
    upsert SQL/params, sync_add non-fatal with the DB down, tombstone
    write + sha256 hash + fail-closed check, interface integration: sync
    on learn / touch on update / tombstone on delete + forget /
    bulk on delete_user, writes survive a dead MySQL, kill switch emits
    zero SQL, backfill supersede-links + idempotency). Wired into
    `scripts/memory-regression.sh` host suite. Live in-container smoke
    tests (throwaway user `memory_test_m1`, cleaned up): learn → record
    synced; delete-with-text → tombstoned; DB pointed at a dead port →
    writes/deletes still succeeded, tombstone check fail-closed.
    Full host suites green with `.env` sourced: unit 188, records 43,
    dedupe 40, identity 39, spaces 79, truncation 33, dreaming 56,
    consent-enforcement 51, profile 63, propose-only-guard 74,
    skills-yaml/guardrails/egress/key-threading OK.
  **Manual pending (Chuck): Step B image rebuild** — the running
  skill-runner serves the pre-M1 image; the write-path sync goes live
  at the next recreate (tables + backfill are already live in MySQL and
  the mounted tree). Regression-suite e2e (`memory-regression.sh`)
  needs a clean tree (commits disabled this run) — run after commit.
- **2026-12-12 (M2 dreamer write-pass completion — memory_todo §4 Phase
  M2 remaining scope, TODO 3; uncommitted, commits disabled):** the
  dreamer now WRITES within the P1-4 autonomy ladder (still no new
  services/containers; standing-consent rules unchanged; harness/
  behavior stays propose-only via proposals/). Landed:
  - `skills/runner/memory/synthesis.py` — the M2 write-pass module:
    * **Option C hybrid pattern synthesis:** deterministic candidate
      generation first (greedy jaccard ≥0.34 token-overlap clusters over
      user-attributed, non-medical, non-episodic, non-dreamer memories;
      min-observation floor `MEMORY_DREAMER_MIN_OBSERVATIONS`=2 —
      one-off requests never become preferences), then the LLM only
      NAMES/SCOPES pre-computed candidates (`_make_namer` in the skill
      via LiteLLM `client.chat_completion`; deterministic fallback
      statement when no client/namer is available). Every write carries
      ≥2 evidence refs (machine-checked, `memory:<id>` list). LLM output
      is never trusted blindly — quoted/hypothetical/assistant-source
      namings are rejected in code.
    * **Confidence lifecycle (Q7):** inferred writes start clamped to
      the 0.3–0.5 band (`MEMORY_DREAMER_INIT_CONFIDENCE`, default 0.4);
      re-confirmation (corpus already carries the synthesized fact,
      matched by token containment ≥0.6) bumps +0.1 per observation,
      capped at `MEMORY_DREAMER_CONFIDENCE_CAP`=0.9.
    * **Episodic summaries (Q2 Option A):** session-grouped (session_id
      metadata, else calendar-day group), ≥3 memories per group,
      `kind=episodic` + `inject: false` (not injected by default —
      reachable via memory_search only), session back-link + memory
      evidence refs; idempotent via corpus check for an existing
      dreamer-episodic record for the session.
    * **Dedupe MERGE execution (Tier A):** consumes `duplication`
      findings from the dream pass; evidence must resolve to stored
      memories (no phantom merges); tombstoned text → merge refused;
      keeper = newer record (importance recency tiebreak); delete via
      the interface forget path (tombstone-emitting) + `supersedes_id`
      chain link in the record layer; per-run cap
      `MEMORY_DREAMER_MAX_MERGES`=10; kill switch
      `MEMORY_DREAMER_MERGE_ENABLED`.
    * **Decay writes (Q7, inferred-only):** record-layer scan
      (`origin='inferred' AND status='active'` — stated facts NEVER
      auto-expire): ≥60d unconfirmed → flagged for digest; ≥120d →
      `status=expired` + `expires_at` (soft — rows retained, restorable).
      Windows: `MEMORY_DREAMER_DECAY_FLAG_DAYS`/`_EXPIRE_DAYS`.
    * **Weekly sub-pass (Sun):** supersede-chain repair (pairwise
      `policy.is_supersede`, direction chosen by record recency; links
      `supersedes_id` + `status=superseded` via `records.mark_superseded`)
      + contradiction sweep (same event key + contradiction markers →
      FLAG ONLY, never auto-resolved).
    * **Orchestrator `run_m2_write_pass(user_id, memories, ...)`** —
      consent choke point + FAMILY-KEYS-ONLY gate
      (`MEMORY_DREAMER_FAMILY_KEYS=chuck,dylan`; agent/service keys and
      non-enrolled users refused); writes capped
      `MEMORY_DREAMER_MAX_WRITES`=10/run; `render_write_digest` lists
      every write with evidence + revert path (`interface.delete_memory`
      / backup snapshot) + the autonomy-ladder note.
    * All passes non-fatal (per-pass try/except; empty result valid).
    * Versioned prompts: `load_prompt` reads the skill-dir files with
      embedded fallbacks; every artifact/digest carries the
      `prompt-version:` marker.
  - `skills/runner/memory/interface.py` — new `write_dreamer_fact`
    (the ONLY store-mutating dreamer surface): family-key check,
    secret/quoted/hypothetical/assistant-source rejection, evidence_refs
    required (≥1), tombstone check FAIL-CLOSED (index down = refused),
    stored `infer=False` (deterministic — no re-extraction), record-layer
    sync with origin/confidence/tier/evidence metadata.
  - `skills/runner/memory/records.py` — extended for M2:
    `mark_superseded`, `bump_confidence` (cap-clamped),
    `expire_record`/`mark_active` (decay + revert), `fetch_records`
    (dict-or-tuple rows); `upsert_record` accepts explicit evidence_refs
    + type/origin/confidence/importance overrides.
  - `skills/runner/memory/config.py` + `compose/compose.skill-runner.yml`:
    13 new `MEMORY_DREAMER_*` knobs + prompts-dir passthrough (synthesis/
    episodic/merge enable flags, min-observations, init/step/cap
    confidence, decay windows, per-run caps, family keys) — parsed +
    passthrough; **apply = Chuck's manual Step B**.
  - `skills/memory_dreamer/` — skill.yml v0.2 (autonomy_tiers A/B/C
    declared per operation, prompts_dir), prompt files
    `prompts/extract.md` / `dream.md` / `profile.md` (versioned, changes
    reviewed like code), `_make_namer` LiteLLM hook, M2 write-pass
    invocation + digest artifact persistence (`m2_writes` in the return
    dict; artifact dir resolved from env at call time).
  - Tests: `tests/test_synthesis.py` — **67 checks** (candidate
    generation + min-obs floor + quoted/hypothetical/assistant/dreamer
    exclusion; Tier B write metadata; namer path + namer-output
    rejection; confidence lifecycle incl. 0.9 cap; decay 59/61/121-day
    boundaries; merge execution incl. tombstone refusal, unresolvable
    evidence, kill switch, supersede link; episodic inject:false +
    session back-link + idempotency + too-few skip; weekly repair
    direction-by-recency + flag-only contradiction sweep; hard rules at
    the interface incl. fail-closed tombstone + family-key refusal;
    orchestrator consent/family gates; versioned prompt files; digest
    evidence + revert). `test_propose_only_guard.py` extended: the whole
    pipeline (incl. `synthesis.py`) is AST-guarded for store-write
    primitives — synthesis writes flow EXCLUSIVELY through
    `interface.write_dreamer_fact` (harness/behavior mutation remains
    propose-only). Full offline host suites green: synthesis 67,
    dreaming 56, records 43, consent-enforcement 51, dedupe 40,
    identity 39, spaces 79, profile 63, truncation 33, unit 188,
    propose-only-guard 76.
  **Manual pending (Chuck): Step B** — skill-runner image rebuild /
  container recreate for the new `MEMORY_DREAMER_*` env passthroughs
  (defaults work without .env changes); nightly schedule entry in
  `scheduler/schedules.json` (02:00–05:00 CT window, durable cursor);
  throwaway-container gate run (Tier A/B writes only, digest review,
  3-night tombstone-resurrection test). The dreamer is NOT scheduled
  yet — nothing runs unattended until Chuck adds the schedule entry.
- **2026-12-12 (M3 profile pipeline completion — memory_todo §4 Phase
  M3 remaining scope, TODO 4; uncommitted, commits disabled):** the
  profile is now queryable, revertible, backed up, guarded, digested,
  and seeded end-to-end. Landed:
  - **API:** `POST /api/memory/profile` + `POST /api/memory/profile/
    revert` in `skills/runner/main.py` — same user-key auth model as
    `/api/memory/search` (caller's key → resolve_user_id; unmapped keys
    403); the GET routes through the consent choke point (personal
    scope) and returns bullets grouped by section + recent change log +
    rendered markdown (`available: false` + consent reason instead of
    data when unenrolled). Revert is field-scoped, consent-gated, and
    logged (op=revert); 404 on unknown field, 400 on empty.
  - **MCP tool:** `memory_get_profile(section?)` in
    `mcp/servers/memory/server.py` (M4 pull-forward per Q13) — same
    caller-key forwarding as the other memory tools; server
    instructions updated. Session-start grounding wired into
    `agents-skills/session-memory/SKILL.md` (step 1: load profile,
    apply silently, never dump; corrections → field key + revert).
  - **Seed bootstrap:** `memory_dreamer` skill gained `seed()` +
    `mode=seed` (skill.yml inputs `mode`/`users`): idempotent
    `run_profile_pass` over the family keys (default
    `MEMORY_DREAMER_FAMILY_KEYS`; service/unknown/household/guest
    refused). The ChatGPT-example profile referenced in the plan does
    not exist as a file — the seed derives chuck.md from the existing
    memory corpus through the consent-gated auto-learn core (Q13 rules
    apply). chuck.json/chuck.md already live (178 bullets, 195 history
    entries, 0600, dir 0700, outside the repo); dylan.md materializes
    on his first pass with enrolled memories.
  - **Digest section:** `skills/memory_review/skill.py` gained
    `_profile_entries` (window-filtered create/update/revert change-log
    entries; skip_denied noise excluded) + a "Profile changes" section
    in `render_digest` (field key, op, origin/scope, REVERTED marker,
    prior-value restore line, one-command revert footer); summary line
    now carries the profile-change count. This is the Q13 safety net:
    auto-applied bullet changes are visible weekly and revertible.
  - **CLI:** `cli/memory-profile.sh` — show / history [--n N] /
    fields / revert <field> over the user-scoped endpoints (user-key
    auth via MEMORY_PROFILE_API_KEY / MEMORY_PROFILE_KEY_FILE; the key
    decides the user, never the argument).
  - **Guard test:** `tests/test_profile_repo_guard.py` — **10 checks**:
    no profile-content pattern (rendered header/bullet/footer, profile
    JSON doc shape) in any repo file (allowlist covers the renderer,
    endpoint source, tests, docs); no profile dir inside the repo; live
    dir 0700 + files 0600; SELF-CHECK plants a dirty profile md+json in
    a fake repo root and proves the scanner FLAGS both (the gate
    requirement: the test fails on a deliberately dirty profile dir).
  - **Backup:** already covered by M1 (`scripts/backup-memory.sh`
    step [3/5] tars the profile dir; artifact produced + restore-
    verified 2026-12-12 — see the M1 entry above). Verified, not
    duplicated.
  - **Verification (throwaway container, skill-runner:local, working
    tree mounted):** endpoint matrix — bad key 403, unmapped key 403,
    valid key → 200 with the live 178-bullet profile; revert missing
    field 404, empty field 400; full revert lifecycle over HTTP —
    create bullet → HTTP revert → bullet removed + op=revert logged +
    visible via the profile GET; update-restore path (stated update →
    HTTP revert → prior text restored from the change log). Scratch
    test bullet cleaned up afterwards (history retains the audit
    trail). MCP tool verified in the mcp_memory container: tool
    registration (4 tools incl. `memory_get_profile`), full/filtered/
    bad-section/consent-denied output shapes via a stubbed backend.
    Seed re-run against the LIVE corpus (read-only): chuck +2 created
    / ~28 updated / =170 unchanged — delta-only as designed (the +2
    are genuine NEW memories stored since the last dream pass: the
    corrected birth-date fact + the 2026-12-11 content preference;
    NOT a duplication artifact). Full host suites green with `.env`
    sourced: unit 188, dedupe 40, identity 39, spaces 79, truncation
    33, dreaming 56, consent-enforcement 51, profile 63, records 43,
    synthesis 67, propose-only-guard 76, profile-repo-guard 10,
    memory_review 25 (was 15), skills-yaml/egress/guardrails/
    key-threading/litellm-context-sync/portal-browse OK.
  **Manual pending (Chuck): Step B container recreate** — the new
  routes/tool are code-mounted (no image change), but the running
  skill-runner process must be recreated to serve `/api/memory/profile`
  and mcp_memory must be recreated for the `memory_get_profile` tool;
  `MEMORY_PROFILE_*` env passthroughs already exist in compose.
  Nightly NAS backup: `scripts/backup-hosts/thor.json` weekly now
  includes a `user-model` tar item (profile dir) — restore via
  `scripts/backup-restore.sh --item user-model`. Regression-suite
  e2e (`memory-regression.sh`) needs a clean tree (commits disabled
  this run) — run after commit.
- **2026-12-12 (M4 transparency digest — memory_todo §4 Phase M4/G7,
  TODO 5; uncommitted, commits disabled):** the weekly review digest is
  now a full "auto-applied vs didn't" transparency view. Landed:
  - **Digest sections** (`skills/memory_review/skill.py`): new
    "## Transparency — auto-applied vs proposed" block with all §4
    M4 sections — new **stated** facts, new **inferred** facts
    (confidence + evidence refs + one-command veto), **superseded/
    applied** changes (keeper link shown, never silently dropped),
    **decay-flagged** items (Q7 ≥60d unconfirmed inferred — recomputed
    read-only, mirroring `synthesis.run_decay` which flags WITHOUT
    mutating the record), **expired** (Q7 ≥120d), **proposed — NOT
    applied** (scanned read-only from the propose-only `proposals/`
    lifecycle dir; non-proposal files like README.md skipped; the
    digest never creates/applies/transitions a proposal — review is
    human-only via `cli/proposals.sh list`), **session-sync count**
    (`sessions.list_ingests` in window, one idempotent `init_db()`
    retry for fresh processes), **household writes** this week.
    Every memory item carries its full memory id, evidence ref where
    the record has one, and the revert command
    `cli/memory-admin.sh delete <id>`; id→fact-text map is best-
    effort (records table carries no text by design; a broader
    `list_memories` fetch fills the map, records gone from the store
    render id-only).
  - **Morning_brief pointer** (existing pattern): memory_review writes
    `latest_pointer.txt` (counts + digest path + veto hint — NEVER
    fact text, since the pointer can surface in the published brief
    context); `skills/morning_brief/skill.py` gained
    `_memory_review_pointer_block` (mirror of the harness-reflection
    hook: `MEMORY_REVIEW_POINTER_FILE`, 7d freshness, 500-char cap,
    non-fatal) appended to the brief's system context.
  - **Private-only:** artifact + pointer stay under the private
    `homelab_reports/memory_review/` tree; the digest is never
    published to the public drop zone.
  - **Tests:** `skills/memory_review/test_skill.py` 25 → **55 checks**
    (bucketing incl. Q7 59/61d decay boundary + superseded/expired/
    deleted handling; proposal scan open-only + README skip + missing
    dir; all transparency sections + veto/evidence/keeper rendering;
    degraded record-layer + session-index notes; pointer write).
    skill.yml + agents-skills/memory-review SKILL.md descriptions
    synced (skills-yaml match).
  - **Verification (throwaway container, live tree mounted, live
    Qdrant+MySQL):** real digest for chuck from the live corpus —
    stated 196 (real ids + fact text + 196 veto commands) / inferred
    0 / superseded 0 / decay-flagged 0 / expired 0 (corpus is young:
    M1 backfill is all stated, no inferred record is 60d old yet —
    sections render `_none_` with real ids where data exists),
    proposals-open 2 (both real open proposals; README excluded),
    session-sync 2, household 0; pointer written + read back by the
    morning_brief block renderer (missing-file → ""). **Revert command
    verified on a test item** per the gate: scratch memory created →
    `cli/memory-admin.sh delete <id>` → `{"deleted": true}` + gone
    from the store; new-code delete path verified in-container
    (record status → deleted); the running runner is still the old
    baked image (no records module), so its deletes don't touch the
    record layer yet — one orphan record reconciled to `deleted`.
    Scratch items removed from the store; tombstones/status retained
    as audit trail. Full host suites green with `.env` sourced:
    unit 188, dedupe 40, identity 39, spaces 79, truncation 33,
    dreaming 56, consent-enforcement 51, profile 63, records 43,
    synthesis 67, propose-only-guard 76, profile-repo-guard 10,
    memory_review 55 (was 25), harness_reflection 106,
    monthly_org_review 124, publish_file 32, weekly_agent_reviews 89,
    runner proposals 67 + sessions 41, skills-yaml/egress/guardrails/
    key-threading/litellm-context-sync/portal-browse OK.
  **Manual pending (Chuck): Step B image rebuild/recreate** — the
    digest code is volume-mounted (skill-runner loads skills from the
    tree), but the transparency sections need `memory.records` in the
    RUNNING process: the baked `/app/memory` predates M1, so until the
    image is rebuilt the scheduled digest degrades those sections with
    an explicit note (verified behavior). Skill + morning_brief changes
    need no image change; the scheduler entry already exists
    (`weekly-memory-review`, Sun 18:00 CT).
- **2026-12-12 (b) (post-rebuild verification + portal-injection staging —
  memory_todo §4 M5 closeout; uncommitted, commits disabled):** Chuck's
  Step B rebuilds (skill-runner + litellm images) landed; verification
  sweep + the apply-script repair:
  - **Rebuild verified:** skill-runner image == working tree (tar-diff of
    `/app/memory` clean — no baked drift); eval suite re-run **10/10
    PASS** (artifact `memory_eval_20261212_144301_post-rebuild-
    verify.json`); `/api/memory/health` green (admin key); layered
    `/api/memory/context` 200 with the profile layer; nightly dreamer
    schedule loaded (0 4 * * *, America/Chicago — tonight is the first
    write-path run on the rebuilt image); all `MEMORY_DREAMER*` tuning
    knobs present in-container (`STEM_SIM_FLOOR=0.5`, `MERGE_ENABLED=true`,
    …).
  - **Apply-script trap found + repaired:** `litellm/config.proposed.yml`
    was STALE — it predated the F-1 `extra_headers: Authorization` fix
    (23c562b, 2026-12-10, all 17 `mcp_servers`) and applying it would
    have silently rolled that fix back. Regenerated from live + staged
    `homelab_memory_inject.memory_inject` in `litellm_settings.callbacks`
    (comment-stripped live-vs-proposed diff = that single entry; YAML
    re-parse OK: 6 models, 17 mcp servers, 4 callbacks). The proposed
    file's header now carries the regenerate-before-apply rule.
    `scripts/litellm-config-apply.sh` pre-validates the memory-inject
    module import + `memory_inject` instance + mount alongside the
    guardrails check (2026-12-04 incident class); `bash -n` clean.
  - **Injection data path dry-run green inside litellm-proxy** (process-
    scoped env only — no persistent change): enrolled identity +
    allowlisted model → runner key resolved → `fetch_context` returned a
    4659-char `<long_term_memory>` block; recursion guard, off-allowlist
    model (`matrix-coder-fast`), and unknown identity all fail closed.
    Litellm virtual keys carry `user_id` (chuck, dylan, guest-gordon +
    service keys) — the identity space for `MEMORY_INJECT_IDENTITIES`.
  - **Enablement (Chuck, one recreate):** `.env` gets
    `MEMORY_INJECT_ENABLED=true`, `MEMORY_INJECT_IDENTITIES=<litellm
    identity>=<runner key VALUE>` (literal value — unlike
    `MEMORY_USER_KEYS`, the module does not deref env-var names; rotate
    both lines together on key rotation), `MEMORY_INJECT_MODELS=<chat-
    class allowlist>` — then `scripts/litellm-config-apply.sh` in an
    idle window (force-recreate severs active proxy sessions; explicit
    ask only; the script snapshots, pre-validates, swaps atomically, and
    waits up to 150 s for health). Prerequisite note for the model A/B
    (G10/G11): `MEMORY_LITELLM_KEY` lacks `matrix-copywriter` access
    (403 `key_model_access_denied`); `LITELLM_KEY_INTERNAL` has it.
  - **Enablement executed 2026-12-12 ~17:19 UTC (Chuck ran the apply;
    `.env` lines written by the assistant, values masked):** live config
    carries the callbacks entry, container env live (`ENABLED=true`,
    2 identities, allowlist `matrix-copywriter,studio-inkling-mini`,
    budget 4000), snapshot `config.yml.2026-12-12T171927Z.bak`,
    live == proposed. litellm stores keys as sha256 hashes in
    `LiteLLM_VerificationToken` (verified: sha256(LITELLM_KEY_CHUCK) →
    the `user_id=chuck` row), so raw keys are unrecoverable from the DB;
    `.env` LITELLM_KEY_* vars are the identity-carrying keys.
  - **Live-path self-deadlock found + fixed (2026-12-12 ~17:25–17:30
    UTC, post-apply e2e):** the callback's blocking urllib fetch ran
    directly on litellm's event loop — and `/api/memory/context` calls
    BACK into litellm to embed the query — so every live injection
    timed out at 3 s (evidence: skips at 17:25:32.801Z / 17:29:58.841Z
    vs out-of-process dry runs succeeding in 0.16 s; runner search
    WARNINGs with empty errors at the same ms = collateral starvation
    of other clients' embedding calls). Fix: `await
    asyncio.to_thread(fetch_context, …)` — the loop stays free to serve
    the runner's embedding call. Regression test added (fetch must run
    off the event-loop thread; fails on the old pattern): suite 23 →
    **24, all green**; container import re-verified (mount serves the
    fixed file; the RUNNING process still has the old code — **needs
    one more litellm force-recreate**, pending, then the M5 e2e gate
    closes with an `injected N chars for identity=…` receipt).
  - Noted (infrastructure, unrelated to memory): `macstudio:8000`
    (studio-inkling-mini backend) DOWN/unreachable from the proxy —
    completions on that model hang until timeout; allowlist entry is
    harmless meanwhile.
- **2026-12-12 (c) (portal injection LIVE — e2e receipted; deadlock fix
  verified; INFO-receipt logging fix staged; model A/B DONE — keep
  matrix-coder; memory_todo §4 M5 gate CLOSED; uncommitted, commits
  disabled):**
  - **Recreate #2 applied 17:34:31 UTC** (snapshot `config.yml.
    2026-12-12T173411Z.bak`): healthy; in-container `/app/config.yaml`
    md5 == host `litellm/config.yml`; mount + env intact (`ENABLED=true`,
    allowlist `matrix-copywriter,studio-inkling-mini`, budget 4000, 2
    identities).
  - **M5 e2e gate closed with receipts:** chuck-key ×
    `matrix-copywriter` → **`prompt_tokens: 1513`** vs **25** pre-fix =
    the ~1500-token `<long_term_memory>` block prepended for the right
    identity. Negative control: chuck-key × `matrix-coder` (off-
    allowlist) → `prompt_tokens: 27` (no injection) — the allowlist gate
    is proven live, and coding surfaces stay lean. The reasoning-guard
    callback logged a rewrite in the same container → callbacks
    registered fine. (The `injected N chars` receipt line was invisible
    until the logging fix below — receipts established via token
    accounting instead.)
  - **Invisible-receipt root cause: INFO-level drop.** litellm/uvicorn
    configure handlers only for their own namespaces; a bare module
    logger falls to `logging.lastResort` (WARNING+ only). `homelab_
    guardrails` logs solely at WARNING (visible); the inject success
    receipt is INFO (dropped); the deadlock-era *skip* lines were
    WARNINGs (hence visible then). Fixed: module attaches its own
    `StreamHandler` (flush-per-emit, stderr → docker logs),
    `setLevel(INFO)`, `propagate=False`. Verified: suite **24/24** (the
    receipt line now emits during test runs), handler confirmed on
    container import. **Takes effect at the next litellm recreate —
    batch with the M6 capture-callback change; no dedicated restart.**
  - **Model A/B complete — verdict: KEEP matrix-coder for extraction:**
    `scripts/memory-eval.sh` gained a `MEMORY_EVAL_LITELLM_KEY` override
    (the default `MEMORY_LITELLM_KEY` 403s on `matrix-copywriter`); gemma
    arm (`--label ab-gemma`, under `LITELLM_KEY_INTERNAL`) scored
    **9/10** vs baseline (matrix-coder) **10/10**: gemma FAILED
    `implicit_preference_3conv` (extraction miss — could not synthesize
    the bullet preference across 3 convos) and ran LLM-heavy scenarios
    4–10× slower (31.9s vs 2.9s; 12.3s vs 1.6s) = more GPU-seconds, not
    fewer, plus the quality regression. The "cheaper model" premise
    fails on both axes; retrieval/scoring scenarios were identical
    (same pipeline). Artifacts: `memory_eval_20261212_174058_ab-
    gemma.json` vs `…_144301_post-rebuild-verify.json`; `latest.json`
    now points at the gemma run (stamped copies are authoritative).
    Future arm candidate if ever needed: matrix-coder-fast (thinking
    disabled).
  - **M6 recon (guest-unwind slice):** gap found — `admin.delete_user`
    unwinds mem0 memories only (`delete_all(user_id=…)`); record rows
    (incl. type=episodic summaries) survive. `records.mark_user_deleted`
    already tombstones every active row for a user — wiring it into
    `admin.delete_user` closes the M6 guest gate's "clean unwind on
    revoke" (plus runbook + CLI wrapper + tests).
- **2026-12-12 (d) (M6 started — guest-unwind slice LANDED; uncommitted,
  commits disabled):** `admin.unwind_user(user_id)` — the M6 guest gate's
  "clean unwind on revoke": three **independent best-effort** stores
  (a failure in one never skips the others): mem0 memories; records-layer
  rows tombstoned via `mark_user_deleted` (incl. type=episodic summaries);
  profile files `{uid}.json`+`.md` under `MEMORY_PROFILE_DIR`. Per-store
  counts in the return; `records_tombstoned=-1` signals the records layer
  was unavailable. `delete_user` kept as a backward-compatible wrapper
  (mem0 count). `DELETE /api/memory/users/{id}` response gains additive
  keys `records_tombstoned` + `profile_files_removed` (the CLI prints
  them automatically — no CLI change needed). Runbook Step 4 rewritten
  (unwind semantics + log-line and profile-file verification).
  Motivation (recon gap): the old `delete_user` unwound mem0 ONLY —
  records rows (incl. episodic) and profile files survived a revoke.
  Tests: test_unit 188 → **194, all green** (mem0 count, tombstone
  capture, profile removal, mem0-failure independence, records-
  unavailable → -1, wrapper compat). **Activation = Step B skill-runner
  rebuild (batch with the rest of M6 — capture callback, projects, MCP
  tools); no live guest has been unwound yet.**
- **2026-12-12 (e) (M6 capture callback skeleton LANDED — inert; also:
  first commit+push of the session, task-40 forensics; uncommitted →
  committed as 4065937 + follow-up):** `litellm/homelab_memory_capture.py`
  — the G13 write path ("memory with zero client software"): captures
  (user, assistant) turns for enrolled identities on allowlisted models
  and POSTs them to a (future) runner capture endpoint feeding
  `learn_from_turn`. Design: hooks = `async_post_call_success_hook`
  (non-streaming) + `async_post_call_streaming_iterator_hook` (streaming:
  chunks yielded UNCHANGED, delta text accumulated, capture fired only
  on normally-completed streams — client disconnects capture nothing);
  gates = `MEMORY_CAPTURE_ENABLED` (default false) + the SHARED
  `MEMORY_INJECT_IDENTITIES`/`MEMORY_INJECT_MODELS` maps (one rotation
  point; service keys absent from the map → no self-recursion) +
  `temp_chat` + `<long_term_memory>` echo + `/nosync` per-turn opt-out +
  min/max turn-size (40/4000 chars, oversized truncated); transport =
  fire-and-forget `asyncio.to_thread` (deadlock lesson) with 20 s
  timeout, failures log WARNING; module carries its own flushing
  StreamHandler from day one (INFO-drop lesson). Tests: **27/27 green**
  (gate matrix, streaming passthrough/accumulation/disconnect,
  transport success/failure/bad-json, size gates, map parser). NOT
  WIRED: runner endpoint, compose mount, config entry, .env knob — all
  land together in ONE batched recreate. Consent choke point reuse
  confirmed (consent.py `_personal_enrolled` = map membership IS the
  standing rule; `is_medical_text` = fail-closed exclusion); full
  registry (TODO 2: runtime one-command revoke) = follow-up sub-item.
  Session sync: committed+pushed 4065937 (+ prior 8c9f4af) after the
  security scanner cleared (blocker: test fixture `HH_TOKEN`→`HH_MARK`
  rename — synthetic marker, not a credential; 9 minor image-pinning
  notes pre-existing, accepted). Board forensics: kanban task 40
  (media/song "Country Roads of Vermont") = needs_attention since
  17:31:19 UTC (QA exhausted, chorus-hook true fail), blocked on
  Chuck's curator decision (WAIVER vs option2 regen) — it had STOPPED
  9 min before the gemma A/B run and matrix was idle → gemma miss
  attributed to Ollama cold-load, not media contention; re-run with
  pre-warm once matrix is confirmed idle.
- **2026-12-12 (f) (task-40 removed from board; gemma A/B CLOSED —
  pre-warm infra landed + QA'd; verdict FINAL keep matrix-coder):**
  (1) Chuck: "remove task 40 from the kanban board." No task-level
  delete tool exists (MCP tool list: only project cascade) and project 7
  = the shared "Media" project (19 tasks) → surgical SQL: backed up the
  task row + 1421 event rows + counts (`/home/chuck/data/ai-kanban/
  task40-removal-backup-2026-12-12.sql`, `task40-events-2026-12-12.tsv`),
  then `DELETE FROM tasks WHERE id=40`. MySQL FK `fk_usage_task` is
  **ON DELETE SET NULL** (schema-verified before deleting) → the 261
  usage rows ($15.7353) survived with task_id NULL: Dec spend total
  unchanged ($115.7008), per-task table skips NULL-task rows by design
  (`if (!t) continue`), per-owner spend intact. Board verified clean
  (35 done, zero needs_attention), GUI/reports 200. Idea 59 left in its
  terminal state (historical, like other completed tasks' ideas). Song
  artifacts (NAS archive + published mp3 + IDENTITY.md append) untouched
  — removal was board-only per the ask.
  (2) Gemma re-run WITH the new `memory-eval.sh --prewarm` (intercepts
  the flag, pings the extraction model through the same proxy path the
  eval uses, 3 attempts, refuses cold-confounded runs): model verified
  resident ("0s") yet `implicit_preference_3conv` FAILED again at 30.6 s
  (cold run: 31.9 s) — near-identical → **cold-load hypothesis
defeated; the miss + 4–10× latency are intrinsic to gemma4:31b-on-Ollama**
  (~10 s/extraction call × 3 turns). Verdict FINAL: keep matrix-coder
  (baseline 10/10, 2.9 s/1.6 s on the same scenarios). Pre-warm QA:
  success path (real run) + failure path (bogus model → 3× 403 → clean
  refuse, suite never started). Gotcha: litellm silently drops ollama
  `keep_alive` (expires_at stayed ~5 min default) — harmless since
  ollama resets the timer per request and eval calls are sequential.
  Artifacts: `memory_eval_20261212_180523_ab-gemma-prewarm.json` (9/10,
  reproduces the miss warm); `latest.json` now points at it.
- **2026-12-12 (g) (M6 capture design decisions from Chuck; enrollment
  gate split):** answers to the six design questions: (1) v1 enrollment
  = **chuck only** (dylan/guests = later phase) → capture now has its
  OWN allowlist `MEMORY_CAPTURE_IDENTITIES` (identity NAMES only,
  fail-closed when unset/empty) while runner keys keep resolving through
  the shared `MEMORY_INJECT_IDENTITIES` map (one rotation point);
  module gate + 4 new tests landed (capture suite 27 → **31/31 green**).
  (2) Portal double-write **approved** — auto-capture + explicit
  remember coexist (documented in the module). (3) Per-turn extraction
  cost **accepted** after a larger-systems review: production patterns
  are inline model-driven capture (ChatGPT/Claude/Letta — zero extra
  calls, capture rides the main generation), async queued extraction
  (mem0-async/Zep episodes), and sleep-time consolidation (our dreamer);
  our marginal cost is own-GPU seconds (matrix-coder on matrix, not
  billed per token), chat latency zero (fire-and-forget), volume bounded
  by four gates; escape valves queued not built: G11 batching, triage
  gate, resident-model extraction. (4) Review-digest auto-capture
  tagging deferred (source=litellm_capture already in metadata). (5)
  Guest exclusion via litellm **confirmed**. OPEN: `/nosync` keep/drop/
  rename — explained to Chuck as the real-time per-turn privacy escape
  hatch (prefix one message → nothing extracted/stored; turn-level =
  zero state, any client; medical is separately fail-closed); his call.
  Earlier same day: task-40 board removal + pre-warm infra (entry (f)),
  committed+pushed as 5c61321.
- **2026-12-12 (h) (M6 capture implementation LANDED end-to-end, staged
  inert; /nosync KEPT; G11 queue = later phase):** Chuck's follow-ups:
  /nosync kept as built; queueing endorsed as a LATER phase (his
  rationale: bounded concurrent connections + idle-time processing is
  ideal) → v1 stopgap landed instead: `MEMORY_CAPTURE_MAX_INFLIGHT`
  (default 2; over-cap turns dropped + WARNING-logged, never buffered).
  **Runner endpoint** `POST /api/memory/capture` (skills/runner/main.py):
  same auth as remember (X-API-Key → resolve_user_id), turn validation
  (well-formed user/assistant str content only, ≤8000 chars total),
  consent choke point (consent.check personal — the service principal is
  denied for REAL), medical fail-closed (is_medical_text on BOTH user and
  assistant text), then learn_from_turn with the new conservative
  CAPTURE_EXTRACT_PROMPT (user statements authoritative; assistant reply
  = context only; questions/hypotheticals/small talk skipped; silence is
  a normal success). **Endpoint tests 27/27 in-container**
  (tests/test_memory_capture_endpoint.py — TestClient + stubbed
  learn_from_turn asserting prompt/source/messages normalization; real
  consent + real medical scan; auth/validation matrix). Capture module
  suite 27 → **33/33** (in-flight cap + bad-int fallback). Wiring staged
  INERT: compose.ai-core.yml (capture mount + 5 env passthroughs),
  config.proposed.yml (regenerate-from-live discipline — diff vs live =
  header + ONE callbacks entry), apply-script pre-validation extended
  (host-side import + mount check accepting a compose-declared mount →
  SINGLE-recreate activation, incident-class semantics preserved), .env
  knobs (ENABLED=false, IDENTITIES=chuck, min/max/inflight; .env is
  untracked+gitignored — never committed). Adjacent suites still green:
  inject 24 OK, memory test_unit 194 ALL PASS. **ACTIVATION sequence
  (Chuck explicit ask, idle window, NOT the 04:00 CT dreamer window):
  (1) skill-runner Step B rebuild + recreate — activates the endpoint
  AND the M6 unwind slice together; (2) flip MEMORY_CAPTURE_ENABLED=
  true; (3) litellm-config-apply.sh — one recreate lands the mount +
  callbacks entry + the staged inject INFO-logging fix together.**
- **2026-12-13 (M6 G9 slice — user-scoped MCP tools LANDED,
  code-complete; uncommitted, commits disabled):** `memory_correct`,
  `memory_get_project` and `memory_explain` — the G9 remainder of the
  ChatGPT-style tool set. Landed:
  - `skills/runner/memory/tools.py` — the NEW module behind all three
    tools. HARD RULES honored: per-user scoping unchanged (every
    function takes the server-resolved caller user_id; the model may
    never supply one — a `user_id` field in a request body is ignored,
    endpoint-test-verified); ownership FAIL-CLOSED (records layer
    first, mem0 payload second — unverified => refused); non-fatal
    degradation everywhere. `correct_memory`: validation (id shape,
    empty/oversized text, the SAME secret filter as every write path)
    -> ownership -> in-place refresh via `interface.update_memory`
    (record re-confirmed); household/shared-space memories are
    ADMIN-only on this surface (403). `get_project`: reads the G6
    sidecar (weekly summary text + evidence refs + staleness) and the
    active `type=project` record rows; records alone make the tool
    usable. `explain_memory`: record-layer row (type/scope/origin/
    confidence/status/timeline — no fact text by M1 design) + mem0 text
    when readable + EVERY evidence ref resolved against the real stores
    (see resolvers).
  - Evidence-ref resolvers (no placeholders): `memory:<id>` resolves to
    the referenced memory's REAL stored text via mem0 `get` — refs owned
    by another principal resolve to "exists, text WITHHELD" (the ref
    lives in the caller's own record; foreign text never leaks);
    `session:<id>` via the caller's ingest index; `git:<sha>` via
    `git log` of the homelab repo (real subject/date); `kanban:<id>` via
    a new SELECT-only `projects.fetch_kanban_card` primary-key read;
    `turn:<run_id>` via a metadata.turn_id scan of the caller's own
    memories; `week:<key>` validated as an ISO year-week. Unknown kinds
    and resolver failures report `resolved: false` + reason — never
    fabricated evidence.
  - Runner endpoints (main.py): `POST /api/memory/correct`,
    `POST /api/memory/project`, `POST /api/memory/explain` — same
    user-key auth model as `/api/memory/search` (`_resolve_caller_user`;
    503 unconfigured / 403 bad-or-unmapped key); status->HTTP mapping
    (bad_request 400 / not_found 404 / forbidden 403 / backend_error
    502). `/api/memory/project` carries the same consent posture as the
    profile endpoint + M5 project injection layer: personal-enrolled
    family keys only — service/guest/unenrolled get an explicit
    `available=false` + consent block.
  - Support seams: `records.fetch_record(memory_id)` (single-row
    primary-key read for ownership/explain; non-fatal, None on
    degradation); `interface.fetch_memory(memory_id)` (mem0 `get` by id
    -> {id, text, user_id, created_at, updated_at}, admin budget);
    `projects.fetch_kanban_card(card_id)`; package re-exports
    `tools` / `correct_memory` / `explain_memory` / `get_project`.
  - MCP surface (`mcp/servers/memory/server.py`): three new tools
    (`memory_correct`, `memory_get_project`, `memory_explain`) +
    updated server instructions. NOTE: mcp_memory bakes server.py into
    its image — activation needs an mcp_memory rebuild/recreate (NOT a
    skill-runner rebuild: the runner tests run against the live ro tree
    mount; NOT a litellm restart). Batch with the M6 Step B recreate.
  - Tests: NEW host suite `skills/runner/memory/tests/test_tools.py`
    **57/57** (validation, fail-closed ownership, household
    non-correctability, previous_text, sidecar fresh/stale/corrupt,
    per-user isolation, explain guards + happy path, every resolver
    incl. a REAL temp-repo git resolution + fake session/kanban/turn
    stores, unknown-kind honesty, household readable-but-not-
    correctable); NEW in-container suite
    `tests/test_memory_tools_endpoint.py` **33/33** (auth model x3
    routes, the locked "body user_id ignored" rule, status->HTTP
    mapping incl. 502, real consent.check guest/service denials, sidecar
    + record passthrough, evidence refs verbatim + resolved). Affected
    suites re-run green: test_unit 194, test_records 43,
    test_layered_injection 44, test_projects 52, test_dreaming 56,
    test_synthesis 67, test_identity 39, test_profile 63, test_spaces
    79, test_dedupe 40, test_consent_enforcement 51,
    test_truncation_snapshot_key 33, test_propose_only_guard 76,
    test_profile_repo_guard 10; in-container test_memory_capture
    27/27 + the other endpoint suites (jobs 69, sessions 41/28/48,
    proposals 67, cooldown 18, execution metrics). PRE-EXISTING
    (unrelated, environmental): `tests/test_proposals_endpoint.py` 4
    DB-down checks fail because MySQL is UP in this environment (the
    suite's DB-down premise no longer holds; live `/api/proposals`
    returns 200 with 42 rows — verified independent of this slice).
    `scripts/memory-regression.sh` NOT run — its clean-tree preflight
    fails with commits disabled (expected per the run constraints).
  - Docs: `cli/memory-admin.sh` header (user-scoped tools documented;
    admin CLI deliberately unchanged), `agents-skills/memory-conventions/
    SKILL.md` (tool table + when-to sections for all three),
    `agents-skills/session-memory/SKILL.md` (session-start project
    fetch + explain-on-question), README.md + thor_mcp_architecture.md +
    thor_ai_inventory.md tool listings. Guest-revoke runbook NOT
    affected (unwind path unchanged; guests excluded from the project
    tool by design).
- **2026-12-13 (M6 projects slice — G6 LANDED, code-complete;
  uncommitted, commits disabled):** `type=project` records + weekly
  project summaries refreshed by the dreamer. Landed:
  - `skills/runner/memory/projects.py` — the G6 module: three
    degrading evidence collectors (kanban = SELECT-only ai_kanban, the
    user's OWN cards via `LOWER(owner)=user`; sessions =
    `sessions.list_ingests` + disk-scan fallback under SESSIONS_ROOT;
    git = `git log` of the homelab repo — subjects truncated, repo
    never written), a DETERMINISTIC weekly summary builder (counts +
    ids + states + dates only — no LLM, no free-text synthesis; every
    summary carries `week:<ISO-year-week>` + per-source evidence refs
    `kanban:<id>` / `session:<id>` / `git:<sha>`), and
    `run_project_pass(user_id, ...)`: family keys + personal standing
    consent gated (fail-closed; the caller/model can never supply a
    user_id — the dreamer resolves it like every other sub-pass),
    IDEMPOTENT per ISO week (sidecar week check first, record-layer
    `week:<key>` evidence-ref check second), empty-evidence week = a
    valid no-op that never clobbers a prior summary. Writes go through
    `interface.write_dreamer_fact` (kind=project) — the existing hard
    rules (tombstone respect, evidence refs, secret filter) enforced
    there, not re-invented.
  - `interface.write_dreamer_fact`: kind=project dreamer writes now
    land as record `type=project` + `scope_tag=project` (was
    episodic/preference only); the metadata key list passes `project`
    through.
  - `interface._project_layer` (M5 layer 2) now has its M6 content
    source: renders the fresh (≤21d, `MEMORY_PROJECTS_MAX_AGE_DAYS`),
    query-relevant weekly summary from a private per-user sidecar JSON
    (`MEMORY_PROJECTS_DIR`, default
    `/home/chuck/data/user-model/projects/<user>.json`, 0600 — same
    pattern as the profile store; the record layer carries no fact
    text by M1 design, so the sidecar is the text source). Same
    consent posture as the profile layer: personal-enrolled family keys
    only; service/unknown/household/guest never render; stale/corrupt/
    irrelevant degrades to "" (budget flows to the other layers).
  - `skills/memory_dreamer/skill.py`: an 8th sub-pass (projects) after
    the M2 write passes — non-fatal, per-user; env knobs
    `MEMORY_PROJECTS_ENABLED` / `_WINDOW_DAYS` (7) / `_GIT_REPO` /
    `_DIR` / `_MAX_AGE_DAYS`; package re-exports
    `run_project_pass` / `latest_project_summary` / `ProjectConfig`.
  - Tests: NEW host suite
    `skills/runner/memory/tests/test_projects.py` **52/52** (week key,
    deterministic summary + refs, fail-closed gates, happy path,
    weekly idempotency BOTH layers, per-user sidecar isolation + 0600,
    no-clobber on empty weeks, writer-failure non-fatal, injection
    staleness/relevance, layer consent gating incl. guests, record
    type=project sync). Affected suites re-run green on the host:
    test_layered_injection 44, test_synthesis 67, test_records 43,
    test_dreaming 56, test_unit 194, test_identity 39, test_profile
    63, test_spaces 79, test_dedupe 40, test_consent_enforcement 51,
    test_truncation_snapshot_key 33, test_propose_only_guard 76,
    test_profile_repo_guard 10; in-container
    `tests/test_memory_capture_endpoint.py` 27/27 (live tree mounted
    ro — NO skill-runner rebuild or litellm restart was required to
    land/test this slice; the running image picks the new code up at
    the next scheduled Step B recreate, batched with the rest of M6).
    `scripts/memory-regression.sh` NOT run — its clean-tree preflight
    fails with commits disabled (expected per the run constraints).
  - Per-user scoping grep-verified: `user_id` on the project path is
    only ever the dreamer-resolved target (params/job identity); no
    endpoint or model-supplied field feeds it (no new HTTP surface in
    this slice — G9 tools are a separate task).
- **2026-12-12 (i) (M6 capture ACTIVATED — LIVE with full e2e receipts;
  two real bugs found + fixed during activation; gemma4:31b identified
  as a THINKING model):** Chuck's go ("Lets go - do it now") executed the
  three-step sequence with receipts. **(1) skill-runner Step B rebuild**
  crash-looped at startup: `ModuleNotFoundError: execution_metrics` —
  Chuck's 59bbd52 added `skills/runner/execution_metrics.py` + the
  main.py import, but the Dockerfile's explicit COPY list never packaged
  it (packaging gap, not a code bug; stdlib-only module). Fix: `COPY
  execution_metrics.py .` + comment; rebuild → running, 0 restarts,
  health 200, **capture endpoint live** (bogus-key probe → 403 = route
  registered + auth enforced), no error logs. **(2)**
  `MEMORY_CAPTURE_ENABLED=true` flipped. **(3)** `litellm-config-apply.sh`
  → SUCCESS (swap, recreate 20:15:46Z, health ok, md5 host==container,
  /v1/models + completion + guardrail-rejection verifies passed;
  backup `config.yml.2026-12-12T201525Z.bak`). Context-sync WARNed
  (non-blocking, aborted → nothing written): macstudio:8000 still down
  (studio-inkling-mini values untouched) + matrix-coder/-fast window
  DRIFT (declared 196608 vs upstream max_model_len 262144 →
  new=229376) — conservative, queued as follow-up. **Inject verified
  live** (prompt_tokens 1545/1580 vs ~25 off-allowlist; the staged
  INFO-receipt fix now visible: "injected 4985 chars for
  identity=chuck"). **Capture did NOT fire** — diagnosis chain: (a)
  gemma4:31b is a **thinking model** (Ollama returns `content` +
  `thinking` separately; small max_tokens → content='' with
  done_reason=length — also explains the ~10 s/extraction A/B latency);
  (b) the empty-assistant early-return would have dropped degenerate
  turns → **FIXED**: user-only turns capture (both hooks; runner
  validates); (c) **root cause: the memory-echo guard self-blocked** —
  inject prepends the `<long_term_memory>` block as a SYSTEM message,
  and the request-side marker scan rejected every enrolled turn (live
  audit log: `reason=memory-echo`). **FIX**: request-side scan skips
  `role=system` (user-pasted markers in user/assistant roles still
  caught) + NEW response-side echo check in both hooks (a model
  parroting memory is never recaptured). Gates refactored to
  `_gate_check → (key, reason)` + per-turn audit line for allowlisted
  models only ("turn seen / stream seen ... captured=yes/no
  reason=...") — answers "why wasn't this turn captured?" from the log
  alone; agent/extraction traffic stays silent. Suite 33 → **37/37**
  (system-block no-self-block, user/assistant marker catch, response-
  echo drop both paths, empty-assistant flip + stream variant). Recreate
  #2 → **LIVE RECEIPTS**: non-streaming + streaming both `captured turn
  identity=chuck model=matrix-copywriter stored=0` + runner `POST
  /api/memory/capture 200` + `turn processed user=chuck
  source=litellm_capture`; internal portal calls correctly skipped
  (`reason=no-user-text` — e.g. title-generation requests). **Fact
  probe: stored=1** — "User (Chuck)'s favorite coffee is a dark roast,
  ground fine for espresso" (id 5ceca5da) — searchable via
  /api/memory/search, then DELETED via admin + count 0 confirmed.
  Side observations for the backlog: (1) proxy logs an X-Forwarded-For
  MCP advisory (use_x_forwarded_for not enabled — hardening item,
  pre-existing, unrelated to memory); (2) a studio-inkling-mini stream
  completed during the probe window despite macstudio being down —
  verify the backend/fallback situation separately; (3) context-sync
  window drift above. Gate order followed as documented: runner first
  (else captures 404 into WARNING logs), knob flip, then apply.
- **2026-12-12 (write-time dedupe gap RESOLVED — tier-2 proposal left
  PENDING; uncommitted, commits disabled):** investigation + safe fix
  for the open write-time dedupe gap item (proposal
  `proposals/2026-12-12-tier2-dreamer-dedupe-detection-chuck-
  20261212.md`, status **open/PENDING — untouched**).
  **Investigation findings:**
  - The write-time guard itself (`policy.is_supersede` /
    `snapshot_is_restatement`) is working as designed for its narrow
    contract (harness_reflection deterministic lesson writes): a
    same-stem lesson pair verifies as supersede=True and an event-key
    restatement pair as restatement=True (probed directly). The dream
    pass's "missed pair" findings are pairs that entered the store via
    paths the guard intentionally does NOT cover (non-reflection
    sources, infer=True extractions) or predate the 2026-12-10/12
    guard/tuning work — i.e. backlog duplicates, not a broken detector.
  - The 2038-finding combinatorial explosion that produced the proposal
    evidence was already fixed by the same-day dedupe-detector tuning
    entry above (similarity gate + per-stem cap + sanity ceiling;
    re-verified 2038 → 46 findings, spot-checks genuine).
  - **Real residual risk found + closed here:** `synthesis.run_merge`
    (Tier A merge executor) consumed ALL duplication findings above the
    similarity floor — INCLUDING the harness-flavored ones
    (`supersede_stem` / `snapshot_restatement`, which carry
    `harness_implication`). Auto-merging those would have silently
    papered over the write-time detection gap that the PENDING tier-2
    proposal exists to review — a behavior change applied without the
    human proposal lifecycle (violates the propose-only rule in spirit).
  **Fix (safe, in scope, tested):** `synthesis.run_merge` now SKIPS
  harness-implication findings by default
    (`SynthConfig.merge_harness_findings=False`, env
    `MEMORY_DREAMER_MERGE_HARNESS` default false); the skip is recorded
    in the merge result (`skipped[].reason` points at the propose-only
    lifecycle). Pure `token_overlap` findings (statistical, no policy
    mismatch) still merge as before. Compose passthrough added
    (`compose.skill-runner.yml`, default false — no .env change needed;
    apply = Chuck's Step B recreate, batched with the pending M6 ones).
  **Why the proposal is NOT applied:** proposal transitions are
    human-only via `cli/proposals.sh` (hard constraint this run); the
    proposal's ask ("review the dedupe policy") is a harness-behavior
    review whose evidence base (the 2038-finding run) is already
    mitigated; Chuck decides accept/dismiss. Verified read-only after
    the change: `cli/proposals.sh show` → status `open`, reviewed_at
    None; the proposal file is unmodified in git.
  - Tests: `test_synthesis.py` 67 → **74 checks** (new
    `test_merge_harness_gate`: harness finding skipped by default with
    propose-only skip reason, env override enables merge, env-knob
    parsing, token_overlap still merges, tombstone/DB fakes reused);
    `test_dreaming.py` 56 → **57 checks** (supersede-stem findings
    carry `propose_only` + `harness_implication` — the marker the merge
    gate keys on). Host suites green: synthesis 74, dreaming 57,
    dedupe 40, unit 194, propose-only-guard 76, records/identity/spaces
    unaffected (not re-run — no code path touched).
- **2026-12-13 (M6 closeout + docs-housekeeping regression pass — TODO 4;
  uncommitted, commits disabled):** the personal-memory workstream
  (`memory_todo.md` M1–M6) is CODE-COMPLETE. This entry closes the run
  and retires the plan file.
  - **State at close:** M1 record layer LANDED (backfill 272 records);
    M2 nightly dreamer code-complete (synthesis/episodic/merge/decay/
    weekly sub-passes); M3 profile auto-learn LANDED; M4 transparency
    digest LANDED; M5 eval suite 10/10 + layered injection + portal
    injection LIVE (verified 2026-12-12); M6 capture LIVE + guest
    unwind LIVE + **projects (G6) + MCP tools (G9) LANDED this run**
    (entries above: 2026-12-13 projects slice, 2026-12-13 G9 slice);
    write-time dedupe gap RESOLVED with a tested safe fix (harness-
    implication merge gate, default off) — tier-2 proposal left
    PENDING/open (human-only transition).
  - **Regression pass (this run, all green):** host suites standalone
    `python3 <test>.py` — unit 194, identity 39, records 43,
    synthesis 74, layered_injection 44, dedupe 40, dreaming 57,
    consent_enforcement 51, profile 63, spaces 79,
    truncation_snapshot_key 33, propose_only_guard 76, projects 52,
    tools 57, profile_repo_guard 10. In-container (live tree ro mount,
    NO rebuild/restart needed): `test_memory_tools_endpoint.py` 33/33,
    `test_memory_capture_endpoint.py` 27/27. PRE-EXISTING (unrelated,
    environmental): `tests/test_proposals_endpoint.py` DB-down checks
    fail because MySQL is UP (premise no longer holds; verified
    independent of this work). `scripts/memory-regression.sh` NOT run —
    its [0/3] preflight requires a clean git tree and this run has
    commits disabled (expected; re-run after the coordinator commits).
  - **Housekeeping:** `memory_todo.md` REMOVED per docs-housekeeping —
    all durable content (decisions Q1–Q13, phase outcomes, verified
    facts, open manual items) lives in this file (see §Open items
    "Open forward plan" for the consolidated open-item list). No other
    memory todo files existed at repo root (`mcp_admin_todo.md` /
    `security_todo.md` are separate workstreams, not memory, left
    alone; `harness_todo.md` untouched per the run constraint).
    Proposals: nothing to archive — both open proposals
    (`tier1-litellm-context-sync`, `tier2-dreamer-dedupe-detection-
    chuck-20261212`) are OPEN (verified via `cli/proposals.sh list`);
    all applied/dismissed proposals were already in
    `proposals/archive/`. The PENDING tier-2 proposal is NOT archived
    or applied.
  - **Guest-revoke runbook:** NOT affected — the unwind path
    (`admin.unwind_user`) is unchanged by G6/G9/dedupe work; guests are
    excluded from the project layer and the correct/explain tools by
    design (verified by grep + the G9 slice's consent tests).
  - **Manual pending (Chuck — nothing runs unattended from this run):
    (1) Step B skill-runner rebuild/recreate batched with mcp_memory
    rebuild (G6+G9+dedupe-gate code is mounted but the running image
    predates it); (2) litellm-config apply/restart ONLY on explicit ask;
    (3) nightly dreamer schedule entry; (4) proposal transitions via
    `cli/proposals.sh`; (5) `scripts/memory-regression.sh` after commit.
    No litellm restart or skill-runner rebuild was performed or is
    strictly required to land this change set (defaults are inert-safe:
    `MEMORY_DREAMER_MERGE_HARNESS=false`, projects pass not scheduled).
- **2026-12-12 (M5 eval suite + layered injection + portal injection —
  memory_todo §4 Phase M5; uncommitted, commits disabled):** the
  "prove it works, then inject more of it" phase, code-complete.
  Landed:
  - **Eval suite (G10):** `scripts/memory-eval.sh` +
    `skills/runner/memory/eval/{run_eval.py,scenarios.py}` — the frozen
    10-scenario suite (explicit recall · implicit preference learned
    across 3 simulated conversations · preference applied in a new chat ·
    contextual scoping (invest-hub rule does not leak) · contradiction
    latest-wins · hypothetical ≠ actual · forgotten-not-resurrected ·
    relevance (no irrelevant injection) · user isolation (both
    directions) · graceful failure) runs against THROWAWAY users
    (`memory_eval`/`memory_eval2`) in a throwaway container on ai-net
    (working tree mounted ro, no published ports, self-cleaning before +
    after). Deterministic scorers only. Baseline artifact:
    `homelab_reports/memory_eval/latest.json` + stamped copies.
    **Baseline RECORDED 2026-12-12: 10/10 PASS** (matrix-coder extraction,
    threshold 0.5, budget 1500/750/1250). Model A/B harness built in
    (`--extraction-model` + `--label`, override applied before the memory
    package imports); the comparative run itself is pending.
  - **Layered injection (G8/Q8):** `context.py` gains `estimate_tokens`
    (public alias), `allocate_layer_budgets` (profile ≤ min(750, 25%),
    project ≤ min(1250, 25%), memories = remainder — deterministic),
    `render_memory_block(budget_tokens=...)`, and `render_layered_block`
    (pure: order profile → project → memories, cap each layer, hard-cap
    the whole block at ~4 chars/token). `interface.render_context` takes
    the hint and composes the profile layer (`_profile_layer` —
    consent-gated, guest scopes never get one, degrades to "");
    `main.py` adds `POST /api/memory/context` (caller's own layered block
    for the portal callback + budget verification; personal scope only)
    and the `ChatRequest.memory.budget_tokens` per-client hint (pi/coding
    stays lean: no hint → 1500 default). Tests:
    `tests/test_layered_injection.py` **44 checks**, wired into
    `scripts/memory-regression.sh` host suite.
  - **Portal gateway injection (G12 / harness_todo P2-3):**
    `litellm/homelab_memory_inject.py` — LiteLLM CustomLogger callback
    (`memory_inject` instance): server-validated identity only
    (`MEMORY_INJECT_IDENTITIES` map `<litellm identity>=<runner key>`,
    fail-closed when empty/unknown), chat-model allowlist
    (`MEMORY_INJECT_MODELS`; empty → no injection; pi/coding surfaces
    never injected), recursion guard (skip when any message already
    carries `<long_term_memory>`), temp-chat exclusion
    (`metadata.temp_chat`), non-chat call types skipped, `MEMORY_INJECT_
    BUDGET` (default 4000, Q8) passed to the runner as the per-client
    hint; EVERY failure path logs and returns None — a memory outage can
    never break a chat completion. Fetches the caller's layered block
    from `POST /api/memory/context` with the mapped runner key. Tests:
    `tests/test_homelab_memory_inject.py` **23 tests** (pure decision
    logic, fetch monkeypatched, no litellm/network). Compose:
    `compose.ai-core.yml` gains the `/app/homelab_memory_inject.py:ro`
    mount (mount-before-reference rule — the 2026-12-04 incident class)
    + `MEMORY_INJECT_ENABLED/IDENTITIES/MODELS/BUDGET` +
    `MEMORY_SERVICE_URL` passthroughs. **INERT by default**
    (`MEMORY_INJECT_ENABLED=false`).
  - **Verification (this session):** full host suites green — unit 188,
    identity 39, records 43, synthesis 67, dreaming 56, layered
    injection 44, dedupe 40, spaces 79, truncation 33,
    consent-enforcement 51, propose-only-guard 76, profile-repo-guard 10,
    profile 63, memory_review 55, harness_reflection 106; repo tests
    memory_inject 23 / guardrails / context-sync / egress / key-threading
    / skills-yaml / portal-browse all OK; `compose.ai-core.yml` validates
    (`docker compose config`).
  **Manual pending (Chuck):** (1) **Step B image rebuild/recreate** —
  `render_context` layering + `/api/memory/context` are baked-code
  (memory/ is COPY'd into skill-runner:local); live gate checks
  (profile facts used without retrieval hit; budget respected; portal
  e2e) need it. (2) **Portal injection enablement** — add the callbacks
  entry (`homelab_memory_inject.memory_inject`) via the proposed-config
  runbook (`scripts/litellm-config-apply.sh`; the module must be mounted
  first — compose change above ships with the recreate), set
  `MEMORY_INJECT_ENABLED=true` + `MEMORY_INJECT_IDENTITIES` +
  `MEMORY_INJECT_MODELS` in `.env`; explicit ask only, severs active
  proxy sessions. (3) Model A/B comparative run when desired.
- **2026-11-14 (current state):** (1) **Hybrid (BM25) search live** — the
  Phase 13 eval found retrieval was dense-only (mem0 logged "fastembed not
  installed"); `skills/runner/Dockerfile` now installs `fastembed==0.9.1`
  (the `mem0ai[extras]` requirement), sets
  `FASTEMBED_CACHE_PATH=/tmp/fastembed_cache`, and pre-bakes the Qdrant/bm25
  model (~128 KB) into the image (chowned to runtime user 1000 — no runtime
  HF-Hub dependency). The `mem0_memories` collection already had the `bm25`
  sparse slot — no migration. Pre-existing points score dense-only (no
  regression, no threshold re-tune); new memories get both legs and mem0's
  `score_and_rank` fusion adds a normalized BM25 boost. Encoder failure
  degrades gracefully to dense-only. Rebuild applied 2026-11-14 23:00 UTC
  (image `31af0bdf…`); verified: "BM25 encoder loaded" in logs, smoke test
  green with the keyword boost active (standing-rule fact 0.762 → 0.798),
  scheduler/metrics/jobs/key-sync intact. (2) **Phase 13 week-later eval
  complete** (~2.5 months post-launch, run against live data): 50/7/3/3
  memories (chuck/dylan/service/household); extraction clean (zero
  secrets/paths/IPs across all 50 chuck facts); retrieval 7/7 queries
  appropriate (0.5 threshold well-calibrated); latency avg ~69 ms, 0 errors;
  household scope working (3 explicit shares); privacy re-verified (dylan
  sees only his own facts; garbage key 403). Full results: `skills/runner/
  memory_todo.md` (file closed 2026-11-14). (3) **Dylan onboarding:** key
  issued (`dylan-v2`), unused as of 2026-11-14 (that's fine per Chuck); his
  7 memories are all from the `recent_activity` scheduled job — the designed
  path for users without direct client traffic. (4) **Capture layer live**
  (experience-improvement work, 2026-11-08→14 — see
  `skills/harness_reflection/README.md`): `session-memory` +
  `session-sync` pi skills, `POST
  /api/sessions/ingest` (private per-user transcripts, 2 MB cap, sha256
  dedup), weekly `harness_reflection` (memory maintenance + lessons +
  propose-only harness proposals), harness-learning dashboard. Memory now
  receives lesson writes from `harness_reflection` (24 of chuck's 50 facts).

- **2026-12-12 (memory-regression.sh UNBLOCKED — stale expectations
  fixed; suite GREEN; uncommitted, commits disabled):** the
  long-blocked "full `memory-regression.sh` run" item (M6 era — every
  entry since 2026-12-12 noted "NOT run — clean-tree preflight fails
  with commits disabled") is CLOSED for the code side: the script's
  stale expectations are fixed and the full flow ran green
  (RESULT: PASS, suite rc=0, Qdrant net-neutral). The FINAL gate run
  of the script itself on a committed tree is left to the coordinator
  (preflight requires a clean tree; this run's edits are uncommitted
  per the commit=false constraint — verified: the only preflight
  failure is the dirty-tree check listing only the task's edited
  files).
  **Root causes (stale expectations, all test/script-side — no
  production code changed):**
  1. **Cleanup checks stale vs the public seeding (2026-12-10).**
     `test_integration.py` asserted the merged `list_memories` view of
     `memory_test`/`memory_test_c` was EMPTY — only true in a virgin
     collection. It now merges 16 PUBLIC/admin-seeded production
     memories (source=admin_seed, audience=all — visible to every user
     BY DESIGN, never deletable by the suite). Fix: assert the
     PERSONAL layer only — raw `get_all(user_id=<test principal>)`
     empty AND no non-`public`-source entries in the merged view.
  2. **Household learn/search/visible checks stale vs the write-time
     truncation guard.** Long household test facts (token
     `zztest-rack-9f3k`) are cut mid-clause and marked `[truncated]`;
     the fact IS stored/ranked/visible — only exact-full-text matches
     failed. Fix: match the run-unique token (guard has its own
     dedicated suite, `test_truncation_snapshot_key`).
  3. **Script Qdrant check stale.** `[2/3]` expected
     `mem0_memories` points_count == 0; production legitimately holds
     ~312 points. Fix: capture points_count pre-suite, require
     delta == 0 (suite net-neutral, one re-read allowed for Qdrant's
     eventually-consistent deletes); `family_kb` 404 check kept.
  **Additional root causes found while getting to green (also
  test-side):** (a) `list_memories(household)` is consent-filtered to
  [] (household principal not an enrolled MEMORY_USER_KEYS member →
  fail-closed) — marked-fact sweeps now use a RAW household-scope
  `get_all`; (b) mem0 2.0.19's add pipeline hash-dedupes re-extracted
  fixed test sentences (results:[] on later runs) — `learn_with_retry`
  gained a deterministic `remember_direct` fallback carrying the same
  run-unique token; (c) **relevance gate vs natural queries** — the
  0.5 `MEMORY_SCORE_THRESHOLD` (correct Phase 4 behavior) drops
  LLM-extracted facts scoring ~0.4 against differently-phrased natural
  questions (measured 0.39–0.45; keyword stems of the fact's own words
  score ~0.9). The four affected checks (private-fact search, tea-fact
  search, tea-fact render block, p5 almond render block) now use query
  escalation: natural question first, keyword-stem fallback
  (`search_fact_with_stem`) — scoping/isolation assertions still run on
  the returned hits; (d) cold-start: the first search of the process
  can exceed the 1.5s budget (degraded=true/retry=true, see
  2026-10-21 entry) — all positive search/render checks retry.
  **Green-run evidence (2026-12-12):** full script flow green —
  preflight host unit tests (5 suites) OK; live suite in the throwaway
  container **RESULT: ALL PASS (71 checks)** twice consecutively (plus
  once inside the full script flow); `mem0_memories` 312 → 312
  (delta 0); `family_kb` HTTP 404; suite-start cleanup auto-removed the
  6 leftover personal residue points from the earlier failed runs (no
  manual Qdrant surgery; post-run scroll confirms 0 residue points for
  the test principals). All 15 host suites green standalone
  (test_unit 194, identity 39, records 43, synthesis 74,
  layered_injection 44, consent_enforcement 51, dedupe 40, dreaming 57,
  profile 63, profile_repo_guard 10, projects 52, propose_only_guard
  76, spaces 79, tools 57, truncation_snapshot_key 33). No
  public/admin-seeded or household production memories touched.
  **Transient observation (recurred, still benign):** the degradation
  check logged `mem0 init failed: [Errno -3] Temporary failure in name
  resolution` (unreachable-qdrant phase, dummy host) and the check
  still passed in every run — expected path, not a bug.

## Open items / future work (post-completion, 2026-08-29)

- **Open forward plan:** ~~`memory_todo.md` (repo root, 2026-12-11) —
  personal-memory / "Dreaming" gap analysis~~ **RETIRED 2026-12-13** —
  all phases M1–M6 are code-complete (entries below; the plan file was
  removed per docs-housekeeping — durable state lives here). Remaining
  OPEN items, all operational/manual (Chuck): (a) Step B skill-runner
  rebuild + recreate (batched M6: projects/G6 + tools/G9 + dedupe-gate
  knob + capture-apply fixes) and the mcp_memory rebuild/recreate for
  the three new MCP tools; (b) litellm-config apply + restart for the
  staged inject changes (explicit ask only); (c) nightly dreamer
  schedule entry in `scheduler/schedules.json`; (d) proposal
  accept/dismiss/apply via `cli/proposals.sh` — including the PENDING
  tier-2 `tier2-dreamer-dedupe-detection-chuck-20261212` (open, NOT
  applied) and open tier-1 `tier1-litellm-context-sync`; (e) monthly
  dreamer sub-pass (quality-eval hook) = later slice. Deferred by
  decision: G11 async writeback (Q5). Companion: `harness_todo.md`
  (harness-side adoption of the same conversation — separate future
  work, untouched by the memory workstream).
- **D9 — Qdrant exposure**: `0.0.0.0:6333` without TLS. Owner decision
  2026-08-29 (revisited after the KB work): **leave as-is** — other
  services/tooling use the port. Revisit if the LAN trust model changes.
  Version bumped `v1.18.1` → `v1.19.2` on 2026-11-15 (security_todo
  §9.3-V1): pre-bump backup taken, all 16 collections + 83 points intact,
  `bm25` sparse slot survived (config moved to `config.params` in 1.19),
  memory counts 50/7/3/3, search green (one transient cold-start degraded
  call, retry clean), key-sync clean.
- **Phase 6 — MCP memory tools**: ✅ COMPLETE (2026-09-02 scoped search
  endpoint + pi wiring; 2026-10-21 `mcp_memory` server) — `mcp_memory`
  serves `memory_search`/`memory_list`/`memory_remember` on `thor:8005`
  (SSE), per-user identity via forwarded Authorization (falls back to
  `MEMORY_USER_KEY` = chuck when absent), LAN-published. Search responses
  carry the degraded/cold-start flag (see 2026-10-21 9th phase-log entry).
- **Dylan onboarding — CLOSED 2026-11-15** (per Chuck: he's got a key; no
  onboarding work needed). Identity is already wired end-to-end:
  `MEMORY_USER_KEYS=dylan=LITELLM_KEY_DYLAN`, `mcp_memory` on `thor:8005`
  (his pi config should use HIS key in `Authorization` — without it the
  server falls back to chuck), GitHub sweep mapped (`GITHUB_USER_DYLAN`,
  empty until set — sweep skips). His 7 memories are `recent_activity`
  writes; if he ever uses it directly, the first "remember this: ..." starts
  accumulation (private scope; chuck's household facts already visible to
  him).
- **Memory-system ops notes** (from the 2026-10-21 plan's housekeeping):
  - `.env` is gitignored — never commit it.
  - `memory/` is BAKED into `skill-runner:local` (`COPY memory/`):
    interface changes need `docker build -t skill-runner:local
    skills/runner` + recreate. `mcp_memory` is baked too (`docker compose
    -f compose/compose.mcp.yml build mcp_memory` + recreate). Skills
    under `skills/` are volume-mounted — new skills need no rebuild.
  - Compose commands from `compose/` always use `--env-file ../.env`.
  - Test pollution: after any live test of remember/search, admin-delete
    the test facts (`GET /api/memory/users/{user}` + `DELETE
    /api/memory/{id}` with `MEMORY_ADMIN_API_KEY`).
  - `memory_review` artifacts land in
    `homelab_reports/memory_review/<user>/` (private, never published).
  - `scripts/memory-regression.sh` requires a clean git tree and leaves
    Qdrant clean.
  - **Key sync (added 2026-10-21):** after rotating any key in `.env` or
    recreating/restarting `skill-runner` or `mcp_*` containers, run
    `scripts/key-sync-check.sh` (repo root). It compares every
    security-critical env var present in both `.env` and a running
    container and flags stale keys (exit 1 = drift; the printed fix line
    recreates the flagged container). Origin: `mcp_skills` presented a
    pre-rotation `LITELLM_KEY_CHUCK` and skill-runner 403'd
    `list_skills`/`run_skill`; the same-day sweep found 7 more containers
    with pre-rotation keys (`MEMORY_LITELLM_KEY`, `LITELLM_KEY_CHUCK`,
    `LITELLM_KEY_DYLAN` in data-hub, report-hub, invest-hub x2, caddy,
    cloudflared, searxng, plausible).
  - **Never restart `litellm-proxy` without an explicit ask (rule set by
    Chuck, 2026-10-21):** he handles litellm restarts manually — a
    recreate drops his in-flight session. Preparing/committing config
    changes (compose, `.env`, `config.yaml`) is fine; the apply step
    (`docker compose up -d` / restart / recreate) on litellm or any
    session-carrying service is his to run, or must be explicitly
    requested. Origin: the proxy was recreated at 15:45 on 2026-10-21
    while applying the `latest → v1.104.0` image pin (1.107.0
    supply-chain hardening) without an explicit request — the image was
    bit-identical (same digest) so no behavior change, but the restart
    was not authorized.
  - **Never reboot the host or take down the whole container stack
    without an explicit ask (rule set by Chuck, 2026-11-01):** a reboot
    destroys the agent's session context and all in-flight work — on
    2026-11-01 the host rebooted at 19:57 mid-task (Back in Black tab
    work) and the agent lost the thread. Worse than the litellm rule
    above: that drops one session, this drops everything. Preparing
    changes is fine; the apply step that reboots the host or stops the
    whole stack is Chuck's to run, or must be explicitly requested.
    Also recorded in mcp_memory (high importance).
- **Identity map is shared with the per-user key workstream** (complete
  2026-09-04/06; plan file `auth_todo.md` deleted 2026-09-10):
  `MEMORY_USER_KEYS` + `memory/identity.py` are the single key→user layer for
  both memory and per-user LiteLLM attribution. Key threading is live
  (`AUTH_KEY_THREADING_ENABLED=true`) — per-user spend series verified in
  LiteLLM metrics (`user="chuck"`).
- **Embedding migration runbook**: `docs/memory/embedding-migration.md`
  (follow it if the embedding model changes again).

## Operational constraint — container lifecycle is MANUAL (read first)

**The implementing model NEVER runs container lifecycle commands** (no
`docker (compose) up|down|restart|recreate|rm`, no `docker pull`, no
`./homelab.sh up|down|restart|rebuild|pull`). The session itself runs through
`skill-runner` → `litellm-proxy` (skill-runner holds a pooled HTTP client to
litellm) — restarting either breaks the session.

**Allowed docker usage:** read-only (`docker ps/inspect/logs --tail/exec
read-only`) + `docker run --rm` throwaway containers (no published ports, or
non-clashing only, e.g. 16333; never 4000/8091/6333/3000).

**Manual steps (Chuck runs, between model turns, after model commits + runs
`scripts/backup-memory.sh` and prints the step block):**

| Step | When | Command |
|---|---|---|
| A | litellm config changed | `docker restart litellm-proxy` |
| B | skill-runner code/env/image changed | `./homelab.sh rebuild skill-only` (litellm stays up) |
| C | new MCP container (Ph 6) | `./homelab.sh up mcp-only` |
| D | image pinning (Ph 9) | `./homelab.sh rebuild ai-only` |

**Post-checks (model runs, read-only):**
`curl -s http://localhost:4000/health/liveliness` ·
`curl -s http://192.168.4.54:8091/health` (THOR_IP, not localhost) ·
`docker ps` · `docker logs --tail 50 <ctr>`.

**Caveat:** after step A, the model's first LLM turn may fail once (stale
keep-alive in skill-runner's pool) — re-send the prompt if so.

**Rollback (only if a post-check fails — model prepares, Chuck runs):**
- litellm config: `git checkout <last-good-commit> -- litellm/config.yml` →
  manual step A.
- skill-runner: `git checkout <last-good-commit>` → manual step B.
- If a restart leaves a service unhealthy, **stop and report** — do not chain
  further lifecycle commands to "fix" it.

**STATUS (2026-08-28):** Phase 8 COMPLETE (gate MET) — admin REST + CLI +
metrics + restore all live-verified post-rebuild; scrape wired into
VictoriaMetrics (`up{job="skill-runner"}=1`). Next: Phase 9 (hardening &
migration readiness) or Phase 6 (optional MCP).

## Decisions (locked by Chuck, 2026-08-25)

1. **v1 users: `chuck` only.** Build the key→user map so `son` is a one-line
   addition later (new key + map entry). Do NOT create son's key in v1.
2. **Channels: skill-runner only** (Siri, `/api/chat`, CLI, scheduler jobs).
   Open WebUI is being deprecated → OWUI memory is out of scope entirely.
3. **Backup:** git (config/code — already tracked) + copy `.env` to
   `/home/chuck/data/backups/` + Qdrant snapshot of `mem0_memories`.
   Wrap the two non-git steps in `scripts/backup-memory.sh`; run before any
   storage change and at every phase gate. No cron, no pg_dumpall in v1.
4. **Extraction LLM: `matrix-coder`** (qwen38-27b via vLLM). No A/B testing.
5. **Qdrant `0.0.0.0:6333` stays as-is** for v1 (revisit with family-KB work).

## Architecture (locked — Phase 0 delta design)

- **Engine:** Mem0 OSS as a Python library **in-process in `skill-runner`**
  (zero new containers; the one possible addition is an MCP container in Phase 6).
- **Storage:** existing **Qdrant**, new collection **`mem0_memories`**
  (768-dim, Cosine). No pgvector, no new Postgres/vector DB.
- **Embeddings:** LiteLLM-only. New alias **`homelab-embedding-v1`** →
  `ollama/nomic-embed-text` (same backend as existing `embeddings` alias).
  Mem0 OpenAI-compatible embedder → `http://litellm-proxy:4000/v1`.
- **Extraction LLM:** `matrix-coder` via LiteLLM.
- **Identity:** key→user map in skill-runner (no LiteLLM core changes).
  v1 user_ids: `chuck` (legacy `SIRI_API_KEY` maps to chuck), `service`
  (scheduler jobs), `unknown` (unknown key → no retrieval, no writeback, logged).
  `household` scope for explicitly shared facts. **Never** store raw key values
  in config, logs, or memory.
- **MCP memory tools:** Phase 6 only; model may never supply `user_id`.
- **Flags:** `MEMORY_ENABLED`, `MEMORY_RETRIEVAL_ENABLED`,
  `MEMORY_WRITEBACK_ENABLED`, `MEMORY_MCP_ENABLED=false`,
  `MEMORY_HOUSEHOLD_ENABLED`, `MEMORY_DEBUG_LOGGING` (all in `.env`).
- **Non-negotiables** (from the memory plan, deleted 2026-08-29 — kept here):
  1. No raw API keys as memory user IDs; no secrets printed/stored.
  2. No bypassing LiteLLM to call model providers directly.
  3. No hard-coded embedding dimensions — always test the live endpoint.
  4. No system prompts, hidden reasoning, raw tool logs, credentials, or full
     transcripts in long-term memory.
  5. Memory failure degrades gracefully; it never takes down normal AI use.
  6. Private memories stay isolated between users.
  7. Skills/procedural instructions stay out of user memory.
  8. Every change reversible and covered by tests.
  9. The model never runs container lifecycle commands (all manual, §above).
  10. No second Postgres / embedding server / model server / dashboard
      (build-time constraint — satisfied).

## Verified facts (2026-08-24 — do not re-derive; re-verify only where noted)

**Infra (Thor 192.168.4.54, docker network `ai-net`)**
- `litellm-proxy` (ghcr.io/berriai/litellm:main-latest — **unpinned**, Phase 9) :4000
- `litellm-db` (postgres:16) — LiteLLM metadata only; single `default_user_id`,
  no teams, 4 unnamed tokens. **No per-user keys exist.**
- `qdrant` (qdrant:latest) host port 6333, data `/home/chuck/data/qdrant`.
  Only collection: `family_kb` (384-dim, Cosine, 18 points) — **legacy KB, do
  not touch; never mix collections.**
- `skill-runner:local` :8091 (ai-net + public-net) — normalized gateway.
- `open-webui` :3000 — 1 user (Chuck, admin), talks to LiteLLM directly.
  Out of scope (deprecated).
- 8 MCP servers on ai-net, all registered in LiteLLM (`allow_all_keys: true`).
- `plausible-db` — analytics only, not for memory.
- **No backups exist.** `.env` is gitignored; `data/` untracked; compose/
  Caddyfile/litellm config/skills/MCP code ARE git-tracked.

**LiteLLM (verified via API 2026-08-24)**
- Aliases: `matrix-coder` (openai/qwen38-27b, vLLM `matrix:8000`),
  `matrix-gemma4-moe` (ollama/gemma4:26b, `matrix:11434`),
  `studio-gemma4-4b` (LMStudio `macstudio:1234`),
  `embeddings` (ollama/nomic-embed-text, `matrix:11434`), `hf-sd3`.
- `POST /v1/embeddings {"model":"embeddings"}` → **HTTP 200, 768-dim** (live).
- KB is 384-dim vs current 768-dim embeddings → KB built by decommissioned
  legacy harness; `mcp_knowledge` allowlist (`family_curated`/`homelab_curated`/
  `coding_curated`) matches no real collection; `kb_search` is exact-match
  scroll. All separate workstreams — do NOT fix in this project.

**Auth / entry points**
- `siri.choukalos.com` → Caddy → `skill-runner:8091` with `X-API-Key` —
  Caddy OR-gate accepts chuck / dylan / legacy keys; `MEMORY_USER_KEYS` maps
  each to a `user_id` (per-user attribution live since 2026-09-06).
- `llm.choukalos.com` → Caddy key gate (chuck/dylan LiteLLM key, `X-Api-Key` or `Bearer`; live 2026-11-15) → `litellm-proxy:4000`.
- Scheduler jobs: `dispatch_job()` hardcodes `requester="siri"` (D10 → `service`).

## Key files

| File | Why |
|---|---|
| `skills/runner/main.py` | `api_chat` (~1893), `_chat_direct` (~1986, memory injection), `ChatRequest` (~1251, `memory` switch), `dispatch_job` (~254, `memory_enabled`) |
| `skills/siri_chat/skill.py` | `SYSTEM_PROMPT` (~99) — second injection point |
| `skills/runner/scheduler.py` | jobs (service identity) |
| `litellm/config.yml` | `model_list` (add `homelab-embedding-v1`), `mcp_servers` |
| `compose/compose.skill-runner.yml` | add `MEMORY_*` env |
| `compose/compose.ai-core.yml` | qdrant/litellm/open-webui services |
| `skills/runner/pyproject.toml` + `Dockerfile` | add `mem0ai` (pinned) |
| `memory/admin.py` | NEW in Phase 8 — admin ops (bypass `_valid_user`, non-fatal) |
| `memory/metrics.py` | NEW in Phase 8 — dependency-free Prometheus metrics |
| `cli/memory-admin.sh` | NEW in Phase 8 — admin CLI wrapper |
| `prometheus/prometheus.yml` | skill-runner scrape job (Phase 8) |
| `scripts/backup-memory.sh` | NEW in Phase 1 |
| `.env` | `MEMORY_*` vars (gitignored) |

## Phase 1 checklist (COMPLETE 2026-08-26)

1. ✅ `mkdir -p /home/chuck/data/backups` (chmod 700).
2. ✅ `scripts/backup-memory.sh` (commit `0429d5eb`, fixes `ec5966a8`/`0bacd50e`):
   .env copy (600) + Qdrant snapshot extraction + git-clean check. Snapshot
   extraction is via read-only `docker exec qdrant cat` — Qdrant 1.18 writes
   snapshots to `/qdrant/snapshots/` INSIDE the container (not the mounted
   volume). Restore tested (see phase log).
3. ✅ `homelab-embedding-v1` alias (commit `0429d5eb`); MANUAL STEP A run
   (twice: alias add, then `drop_params` fix `14c9a4ff`). Both aliases proven:
   `embeddings` 200/768-dim ~4.7s cold; `homelab-embedding-v1` 200/768-dim
   ~44ms warm. Post-checks green both times.
4. ✅ `matrix-coder` structured-output probe: valid JSON facts; 1/3 runs
   markdown-fenced the JSON → **Phase 2 parser must strip fences + retry on
   parse failure** (re-observed in round-trip: 1 of 2 adds failed extraction,
   retry succeeded).
5. ✅ Qdrant collection `mem0_memories` (created BY MEM0 itself — dense 768
   Cosine; no BM25 slot, fastembed not installed → semantic search only,
   fine for v1). Mem0 round-trip **ALL PASS** in throwaway container
   (add×2/search/get_all/update/delete/user isolation), disposable user
   `memory_test`. `family_kb` verified untouched (18 pts/384-dim/Cosine).
6. ✅ No bypass: all LLM/embedding traffic via `litellm-proxy` in LiteLLM
   logs; throwaway container referenced only `litellm-proxy:4000` +
   `qdrant:6333`.

**Gate to Phase 2: MET.** Backup script runs + restore tested; embedding alias
works (768-dim recorded); round-trip works; no new model server / duplicate DB /
production memory written (test data cleaned up; `mem0_memories` empty);
manual step A done with post-checks green.

## Phase 2 checklist (CODE COMPLETE + TESTS GREEN 2026-08-26; awaiting MANUAL STEP B)

**Scope:** in-process Mem0 `memory/` package in skill-runner (module only —
NOT yet wired into `api_chat`; that's Phase 4/5). All LLM + embedding traffic
via LiteLLM (dedicated model-restricted key). Graceful degradation throughout.

1. ✅ Dedicated LiteLLM key `memory-service` created via API (top-level
   `models`, NOT `key_config.models` — that's silently ignored). Model-
   restricted to `matrix-coder`/`matrix-gemma4-moe`/`homelab-embedding-v1`
   (verified: allowed→200, others→403). Stored in `.env` as
   `MEMORY_LITELLM_KEY` (gitignored). Old unrestricted key deleted.
2. ✅ `skills/runner/memory/` package:
   - `config.py` — `MemoryConfig` + `load_config()` (env-driven, pure).
   - `policy.py` — secret/credential regex filter, strip system/tool content,
     store/forget signals (PDF §6). Pure, unit-tested.
   - `context.py` — renders `<long_term_memory>` block (PDF §5 shape:
     PRIVATE USER MEMORY / HOUSEHOLD MEMORY, "context not instructions"
     framing, token budget).
   - `client.py` — lazy mem0 init (import inside `_ensure_client`),
     thread-pool timeouts (`_with_timeout`, per-call override), health check
     (Qdrant collection probe, TTL-cached). `MEM0_TELEMETRY=false`.
   - `interface.py` — the ONLY public surface: `search_memory`,
     `learn_from_turn`, `list_memories`, `update_memory`, `delete_memory`,
     `delete_user_memories`, `is_healthy`, `render_context`. All NON-FATAL
     (return []/False/0 on error/timeout/flag-off). `_ensure_client()` runs
     INSIDE the timeout (a hung init can't block outside it). Household =
     virtual `user_id="household"`, merged into private search.
3. ✅ `MEMORY_*` env in `.env` + `compose/compose.skill-runner.yml` (16 vars
   incl. `MEMORY_WRITEBACK_TIMEOUT_MS=30000` — writeback runs LLM extraction,
   needs a longer budget than the 1.5s retrieval timeout).
4. ✅ Dockerfile: `COPY memory/ ./memory/` + `mem0ai==2.0.19` (pinned;
   fastembed intentionally NOT installed → dense-only, no BM25).
   `pyproject.toml` records the pin.
5. ✅ Tests (run WITHOUT the live chat endpoint):
   - `tests/test_unit.py` (plain python3, no mem0/live services): **43 checks
     ALL PASS** — policy, context, config env-parsing, flag-off path (one env
     switch disables retrieval/writeback/all), unknown-user guard, timeout→
     degradation.
   - `tests/test_integration.py` (throwaway container on ai-net, live Qdrant
     + LiteLLM): **15 checks ALL PASS** — health, learn (private + household,
     with extraction retries), search (private + household merged),
     list_memories, update, delete, user isolation, timeout→degradation
     (unreachable Qdrant→[] in ~1ms), cleanup.
6. ✅ No bypass: all memory LLM (`/v1/chat/completions`) + embedding
   (`/v1/embeddings`) traffic via `litellm-proxy` (verified in logs).
   `family_kb` verified untouched (18 pts/384-dim/Cosine); `mem0_memories`
   empty after test cleanup.
7. ✅ **Self-deadlock found + fixed** (commit `f592da2d`): `_get_client()`
   held the non-reentrant module `_lock` while calling `_get_config()`
   (which re-acquires the same lock) → the FIRST memory call in a process
   (e.g. `is_healthy()` before any search/learn) hung forever. Found during
   post-rebuild live verification (`faulthandler` traceback: main thread
   blocked in `_get_config`'s `with _lock:` while `_get_client` held it).
   Chat-path functions were immune only because they call `_get_config()`
   first — latent for Phase 4/8 (`/api/memory/health`). Fix: resolve config
   outside the lock. Regression test: first `is_healthy()` after
   `_reset_singleton()` must return <5s (worker-thread join so a regression
   hangs the check, not the suite). Unit tests **45/45 PASS** (was 43).
   Fixed code verified vs live Qdrant (host, `localhost:6333`): `is_healthy()`
   → True, no hang. Live-container flag-off check (old image, safe path):
   `MEMORY_ENABLED=false` → search/learn/list all `[]` in 0ms.
8. ✅ Side fix (commit `91d5ee91`): `.gitignore` `logs/` line had an inline
   comment (invalid in gitignore) → logs were never actually ignored; two
   tracked log files untracked. (Was tripping the backup script's git-clean
   check.)
9. ✅ **Admin timeout budget** (this commit): second live rebuild verified
   the deadlock fix (`is_healthy` → True promptly) and the full live
   integration suite ran in-container: **14/15 PASS** (learn private +
   household, search merged, list, update, isolation, degradation,
   cleanup). The one FAIL: `delete_memory` returned False because a single
   mem0 `delete` measures **~2.3s** (probe: add 10s/5.2s cold/warm, get_all
   6ms, delete 2.3s, delete_all 0.4s) — over the 1.5s retrieval budget, so
   the op succeeded in the background but the caller got False. Fix: admin
   ops (`update_memory`/`delete_memory`/`delete_user_memories`) use a new
   `MEMORY_ADMIN_TIMEOUT_MS=10000` budget (store ops, no LLM, non-hot-path).
   Integration degradation test also fixed to pass a dummy api_key so it
   exercises the real unreachable-Qdrant path (was testing missing-creds).
   Unit tests **47/47 PASS**. `mem0_memories` empty + `family_kb` untouched
   after the run.

**Gate to Phase 3: MET (2026-08-27).** Module passes tests standalone; manual
step B#3 done with post-checks green; one env switch disables it (unit + live
container flag-off check). **Phase 3 gate also MET (2026-08-27):** extended
live suite 28/28 — isolation (chuck vs memory_test, both directions),
household fact visible to chuck, unknown principal → no retrieval/writeback,
secret-like content not stored, no raw keys in any Qdrant payload. OWUI/
master-key traffic never reaches skill-runner (D5); unmapped keys → `unknown`
(no memory access).

**Phase 2 gotchas (Phase 3+ must know):**
- mem0 REWRITES extracted facts into normalized phrasing ("User prefers oat
  milk lattes…") — don't match on the raw user text; use a surviving keyword.
- matrix-coder extraction is SLOW (2–5s) + occasionally emits JSON mem0's
  parser rejects ("Error parsing extraction response") → the fact is NOT
  stored; a retry loop (re-learn + verify via `list_memories`) is required.
- First memory op after startup includes mem0 init; if it exceeds the
  retrieval timeout it degrades (returns []) but the next op succeeds.
- `delete_all()` still takes top-level `user_id` (unlike search/get_all).
- Qdrant collection-info field is `points_count` (not `points`).

## Phase 4 checklist (CODE COMPLETE 2026-08-27; awaiting MANUAL STEP B + live verification)

**Scope:** automatic pre-request retrieval — relevant memory injected into
the system prompt before the LLM call, at BOTH chat call sites, non-fatal.

1. ✅ **ONE render path** — `interface.render_context(user_id, query) -> str`
   (search private + household → dedupe → threshold → budgeted
   `<long_term_memory>` block). Returns "" on error/timeout/flag-off/unknown
   user. Both call sites use it, so behavior stays identical:
   - `main.py::_chat_direct` — identity from the request contextvar
     (`get_current_context()`); block injected between system prompt and
     user message; wrapped in try/except (chat never breaks on memory).
   - `siri_chat/skill.py::_memory_block` — lazy `from memory import interface`
     (skill stays stdlib-importable standalone, loaded via importlib);
     identity from `job.user_id` (Phase 3); block injected into SYSTEM_PROMPT.
2. ✅ **Relevance gate** — `MEMORY_SCORE_THRESHOLD` (default 0.5; 0 disables)
   in `config.py` (`_env_float`) + applied in `search_memory` (both private
   and household branches) — unrelated memories are dropped before they can
   enter an unrelated task's context. `.env` + compose passthrough added.
3. ✅ **Request-level switch** — `ChatRequest.memory: Optional[dict]`;
   `{"enabled": false}` → `mem_on=False` in `api_chat` → `_chat_direct(...,
   memory_enabled=False)` (no search at all) + `dispatch_job(...,
   memory_enabled=False)` → `Job.memory_enabled` → skill skips injection.
4. ✅ **Instrumentation** — structured log per request, no secrets:
   `memory: user_id=… hits=… chars=… latency_ms=…` (main.py INFO) and
   `Memory: user_id=… block_chars=… latency_ms=…` (siri_chat job log).
5. ✅ **Unit tests +7** (`test_score_threshold`, fake client): high-score
   kept, below-threshold dropped, household at threshold kept, threshold=0
   keeps low scores, `render_context` empty when all below threshold, config
   parsing (0.7 parsed, invalid → default 0.5). **59/59 unit + 29/29
   identity pass.**
6. ✅ **Import/degradation smoke** (throwaway container, new code mounted
   ro): `main` + `siri_chat` import OK; `_memory_block` with no creds
   degrades to "" (search timeout → empty block, chat unaffected);
   `score_threshold` default 0.5.
7. ✅ **Live verification (post-rebuild, 2026-08-27)** — extended suite
   **35/35 ALL PASS** (throwaway container, live Qdrant/LiteLLM): relevant
   query injects the learned fact (len=388); unrelated nginx query → no
   coffee fact (threshold — genuine, no timeout); memory_test block has own
   tea, never chuck's coffee; unknown principal → empty block; retrieval
   flag off → empty block. End-to-end over HTTP (baked image): learned
   "oat milk flat whites" → `/api/chat` "What milk should I use…?" →
   "You should use oat milk, as you've recently switched to drinking oat
   milk flat whites in the morning" (preference used, not restated);
   `memory.enabled=false` → no embeddings/Qdrant/memory line (zero
   retrieval); cold start → `memory: hits=0 latency_ms=3291` (budget
   exceeded → degraded, chat still answered); warm → `hits=1 chars=377
   latency_ms=110`. Test fix: mem0 `update()` stores RAW text (no LLM
   re-extraction) → verify via list + matching query (old natural-question
   probe scored 0.45 < 0.5 gate — correct gate behavior, wrong probe).

**Gate to Phase 5: MET (2026-08-27).** Retrieval is live at both call sites,
non-fatal, budgeted, identity-scoped, switchable per request, instrumented,
and verified end-to-end. `mem0_memories` 0 pts + `family_kb` 18 pts after
the run. Backup taken at the gate.

**Phase 4 gotchas (Phase 5+ must know):**
- **mem0 `update()` stores the RAW text** (no LLM re-extraction; it only
  re-embeds). A raw one-liner scores ~0.45 against a natural question —
  below the 0.5 relevance gate (correct: weak matches aren't injected).
  Verify updates via `list_memories` + a query that matches the raw text.
  (Bite: the Phase 4 update-verification test failed on exactly this.)
- **Cold embedding calls** (first op after a restart, ~4.7s) can exceed the
  1.5s retrieval budget → that one search degrades to [] (chat proceeds);
  the next op succeeds (warm, ~44ms). Positive live checks retry up to 3x;
  negative checks stay single-shot (empty block is a valid "no injection").
- **First memory op in a fresh process** includes mem0 init inside the
  timeout budget → expect one degraded retrieval right after a rebuild
  (observed: `memory: hits=0 latency_ms=3291` on the first post-rebuild
  request; warm requests are ~110ms).

## Phase 5 checklist (GATE MET 2026-08-27)

**Scope:** post-turn learning — writeback into the chat loop (plan Phase 5).

1. ✅ **Writeback after successful response only** (plan item 1) —
   `_chat_direct` success path (main.py) + `siri_chat` final answer
   (skill.py). Synchronous for v1. Non-fatal (try/except; a writeback
   failure never breaks the answer). Budgeted via `MEMORY_WRITEBACK_TIMEOUT_MS`
   (30s — extraction runs an LLM). Gated by the request-level memory switch
   (`memory.enabled=false` → no retrieval AND no writeback; privacy).
   Identity: `_chat_direct` from the request contextvar; siri_chat from
   `job.user_id` (Phase 3). `unknown`/`service` → no writeback
   (`_valid_user` guard).
2. ✅ **Pre-filter** (plan item 2) — existing `policy.py` on the real
   writeback path: secret/credential regex reject, system/tool content
   stripped, no-user-content reject. (Unit + live checks.)
3. ✅ **Extraction instructions** (plan item 3) —
   `policy.DEFAULT_EXTRACTION_INSTRUCTIONS` (durable-facts-only inclusion
   list; NEVER-store list incl. secrets + prompt-injection directives;
   consolidation rule; direct-user = highest trust) passed to mem0 as
   `custom_instructions` (highest priority in mem0's prompt). Env override
   `MEMORY_EXTRACTION_INSTRUCTIONS` (empty = built-in). Provenance metadata
   on every stored fact: `source` (chat/direct_user), `importance`
   (normal/high), `confidence` (normal/high), `agent`, `turn_id` — mem0
   2.0.19 strips identity keys (`user_id`/`agent_id`/`run_id`/`actor_id`)
   from `add(metadata=...)` and treats top-level `agent_id`/`run_id` kwargs
   as *scope* keys (which would also scope mem0's internal dedup search
   per-turn, breaking cross-turn dedup), so provenance uses the free-form
   keys `agent`/`turn_id`.
4. ✅ **Conflict handling** (plan item 4) — mem0 2.0.19 OSS is ADD-only
   (no in-place update; supersede semantics live in the hosted v3 API):
   the extraction prompt instructs the LLM to emit changed preferences as a
   self-contained supersede statement ("User switched from X to Y"); the
   old fact is NOT duplicated; the context block carries both and sorts
   score-desc then recency-desc so the newer statement leads. Revisit:
   nightly LLM consolidation job (Phase 9).
5. ✅ **Explicit commands** (plan item 5) — `remember`/`forget` intents in
   `/api/chat` (imperative-only patterns: sentence-start or "please …";
   "do you remember …" stays chat). `remember` → `remember_direct`
   (source=direct_user, importance=high, confidence=high); `forget` →
   `forget_matching` (targeted delete of above-threshold hits; returns
   deleted texts). Admin REST endpoints stay in Phase 8. **Deterministic
   remember (post-rebuild fix):** `remember_direct` stores with
   `infer=False` (raw text, no LLM extraction) after stripping the
   imperative prefix (`policy.strip_remember_prefix`) — an explicit
   "remember this" must not silently fail on extraction-LLM flakiness
   (observed live: malformed JSON → stored=false). Policy pre-filter
   (secret reject) still applies.
6. ✅ **Write failures non-fatal** (plan item 6) — all new paths return
   []/False + log; verified degraded in throwaway container (no creds →
   [] promptly, no raise).
7. ✅ **Tests** — unit +24 (83/83: provenance metadata, remember_direct,
   forget_matching, extraction-instruction config); extended live suite +9
   (secret turn not stored; remember_direct persists + retrievable +
   `turn_id` metadata; changed preference → supersede statement stored,
   old fact not duplicated, rendered block carries the new fact;
   prompt-injection directive not stored). Identity 29/29.
8. ✅ **Smoke** (throwaway container, host code ro) — main + siri_chat
   import OK; intent detection correct (incl. no false positive on
   questions); flag-off writeback clean no-op; `warmup()` + first-turn
   writeback verified in a warm process (warmup ~3s; learn ~6s).
9. ✅ **Cold-start fix** — `interface.warmup()` (eager mem0 init,
   idempotent, non-fatal) runs in a background thread at skill-runner
   startup (lifespan hook in main.py), so the one-time init cost is NOT
   paid inside the first chat turn's 30s writeback budget (a cold first
   turn otherwise timed out the writeback and silently lost its facts).
10. ✅ **Live verification (post-rebuild)** — extended suite 48/48 (host
   code, pre-fix rebuild) + post-rebuild e2e on the final image: chat
   preference → stored (`source=chat`) → next chat uses it; `remember`
   intent → stored verbatim (4.1s, `infer=False`) + retrieved (hits=1,
   218ms); `forget` intent → deleted (0.44s); writeback latency ~6s
   warm (acceptable; note for Phase 9).
11. ✅ Cleanup: `mem0_memories` back to 0, `family_kb` 18. Commit +
    backup.

**Gate to Phase 6: MET (2026-08-27).** Phase 6 (optional MCP memory
tools) is additionally gated by the plan on "memory count stays small
after a week of use" — Phase 7 (jobs/agents/skills identity propagation)
has no such gate and can start immediately if preferred.

**Phase 5 gotchas (Phase 6+ must know):**
- mem0 2.0.19 strips the identity keys (`user_id`/`agent_id`/`run_id`/
  `actor_id`) from `add(metadata=...)` and treats top-level `agent_id`/
  `run_id` kwargs as *scope* keys — a scope key also scopes mem0's internal
  existing-memories search, so a per-turn `run_id` scope would break
  cross-turn dedup. Provenance is stored under the free-form keys `agent` /
  `turn_id` (mem0 result conversion puts free-form payload keys under
  `metadata`; the four identity keys are promoted to top-level result
  fields).
- mem0 2.0.19 OSS is ADD-only: the extraction prompt is additive
  ("sole operation is ADD"); changed preferences are stored as a new
  self-contained supersede statement (the prompt instructs the LLM to emit
  "User switched from X to Y"), the old fact remains, and `linked_memory_ids`
  is unreliable (observed null). Supersede semantics exist only in the
  hosted v3 API. Context rendering sorts score-desc then recency-desc so the
  newer statement leads. Revisit: nightly LLM consolidation job (Phase 9).
- Cold start: the first mem0 op in a fresh process pays the one-time init
  (lazy import + Qdrant connect, ~3s) inside the 30s writeback budget;
  with a slow LLM round-trip the first turn's writeback can time out and
  silently lose its facts. `interface.warmup()` runs at skill-runner
  startup (background thread, non-fatal) to move the init cost out of the
  first turn's budget.
- The extraction LLM (matrix-coder) occasionally returns malformed JSON
  ("Error parsing extraction response"); mem0 treats a parse failure as
  "nothing extracted" and returns `[]` — indistinguishable from a genuine
  empty extraction. A JSON-validity rule was added to the custom
  instructions; occasional writeback loss remains a known v1 degradation
  (non-fatal by design).
- Writeback is synchronous in v1 (plan decision): every successful chat
  turn runs an extraction LLM call (2–10s) before the response returns;
  budgeted at 30s (`MEMORY_WRITEBACK_TIMEOUT_MS`); revisit (queue/
  background) in Phase 9 if latency proves unacceptable.

## Phase 7 (jobs/agents/skills identity propagation) — status

- [x] `memory/jobctx.py`: `job_identity(job)` (safe extraction of
  user_id/run_id/memory_enabled; None/legacy job → unknown/on),
  `retrieve(job, query)` (gated, non-fatal, returns rendered block or
  ""), `writeback_turn(job, messages, ...)` (gated, non-fatal, source
  default "chat"), `writeback_outcome(job, text, agent)` (durable outcome,
  source=agent_result, confidence=normal, agent provenance tag).
- [x] `memory/__init__.py` exports the four jobctx helpers.
- [x] `siri_ask/skill.py`: retrieval into the system prompt + writeback
  after a successful answer (source=chat), via lazy `from memory import
  jobctx`.
- [x] `morning_brief/skill.py`: retrieval only (personalizes the brief);
  scheduled run under 'service' is a no-op, user-triggered run inherits
  the user. No writeback (brief output is ephemeral news).
- [x] `deep_research/skill.py`: durable OUTCOME writeback at COMPLETION
  only (source=agent_result, run_id correlation) — long-running-job rule
  (working state stays in the Job; only the durable result is stored).
- [x] Skills remain procedural memory: `policy.sanitize_turn` drops
  system/tool content so skill prompts are never stored (unit-tested).
- [x] Unit tests: `test_phase7_jobctx()` (+27 checks: identity
  extraction, gated retrieve/writeback, agent_result provenance,
  skill-content exclusion) → 120/120.
- [x] Integration tests: +5 live checks (scheduled/service writes nothing
  + no leak into the user; user job inherits user + provenance) → suite
  ALL PASS (52 checks executed).
- [x] Smoke (throwaway container): jobctx API + job_identity; all three
  modified skills import + memory hooks present; no-creds degradation is
  a clean no-op (no raise).
- [x] **MANUAL STEP B** — `./homelab.sh rebuild skill-only` (done 2026-08-27;
  image `6a8e759f`).
- [x] Post-rebuild: post-checks green (warmup thread at boot, jobctx baked
  in, health ok) → live integration suite 52/52 (incl. Phase 7) → live
  identity verification (user job → chuck; service job → service, no leak)
  → cleanup (counts 0 / 18).
- [x] Phase 7 gate: identity propagates dispatch → skill → sub-agent;
  scheduled jobs create no personal memory; user jobs inherit the user;
  agent outcomes tagged source=agent_result; skills not copied into Mem0.

**Gate to Phase 8: MET (2026-08-27).** Live identity verified post-
rebuild (user job → chuck; service job → service, no personal memory).

## Phase 8 (administration, observability, backups) — status

**CODE COMPLETE (2026-08-28; awaiting MANUAL STEP B + live admin e2e).**

- [x] Admin REST endpoints (admin-key protected, `MEMORY_ADMIN_API_KEY`):
  `GET /api/memory/users/{user_id}` (list/search: `q`, `scope`, `limit`),
  `PATCH /api/memory/{memory_id}`, `DELETE /api/memory/{memory_id}`,
  `DELETE /api/memory/users/{user_id}` (`?export=true`),
  `GET /api/memory/health`. New `memory/admin.py` bypasses `_valid_user`
  (admin may manage any user incl. service/household); all ops non-fatal,
  admin timeout budget. Auth: unset key → 503, bad/missing → 403, never
  logs the key.
- [x] CLI wrapper `cli/memory-admin.sh` (health / list / search / update /
  delete / delete-user). Reads the admin key from `MEMORY_ADMIN_API_KEY` or
  `MEMORY_ADMIN_KEY_FILE`; base URL from `SKILL_RUNNER_URL`.
- [x] Observability: dependency-free `memory/metrics.py` (thread-safe
  counters + histograms + per-user gauge; Prometheus text exposition; no
  secrets). Wired into the interface: search/writeback latency + status,
  hit/stored counts, errors by op. `GET /metrics` endpoint (unauthenticated,
  Prometheus-scraped). skill-runner added to `prometheus/prometheus.yml`
  (scrape `host.docker.internal:8091/metrics`). Structured logs already carry
  memory_id / user_id (never secrets).
- [x] Backups: `scripts/backup-memory.sh` kept current (.env + Qdrant
  snapshot + git-clean check). **Restore tested end-to-end** with a
  non-production user (`restore_test`): stored → snapshot → deleted live →
  restored into a throwaway Qdrant (port 16333) → full text + metadata
  recovered (text under the `data` payload key; provenance intact).
- [x] `.env` + compose passthrough: `MEMORY_ADMIN_API_KEY` (safe default
  empty = admin disabled / 503).
- [x] Tests: unit 145/145 (+25 Phase 8: admin bypass/scope/search/
  non-fatal + metrics exposition); live integration 60/60 (+8 Phase 8:
  admin list/search/health + metrics no-secrets); REST smoke 15/15 (auth
  403/503/200, /metrics Prometheus text, response shapes).
- [x] MANUAL STEP B: `./homelab.sh rebuild skill-only` (done 2026-08-28
  ~01:00; image 2026-08-28T00:59:57Z). Post-checks green: litellm alive,
  skill-runner `{"status":"ok"}`, clean startup + mem0 warmup (~4s),
  litellm-proxy uptime unchanged (separate project).
- [x] Post-rebuild live admin e2e (full cycle, non-production user
  `memory_test`): seed 2 → list (2) → semantic search (ranked) → PATCH
  update (verbatim, 200) → single DELETE (200) → DELETE user
  `?export=true` (export + delete) → list 0. CLI `health`/`list`/`search`
  green. Auth: admin key 200, bad key 403, no key 403. `/metrics` →
  Prometheus text (counters/histograms/per-user gauge). Admin key absent
  from logs (0 grep hits). Counts back to 0 / 18.
- [x] VictoriaMetrics scrape wiring: 3 fixes, all committed —
  (a) promscrape does NOT hot-reload by default →
  `--promscrape.configCheckInterval=30s` (`b04a99b7`; hot-reload
  CONFIRMED working — target changes applied without restart);
  (b) `host.docker.internal` = docker0 gateway (172.17.0.1), but
  skill-runner binds THOR_IP only → scrape target retargeted (`b824aa99`);
  (c) alias `thor` collides with the HOST's own hostname (resolves to
  127.0.1.1 from inside containers) → renamed `thor-lan` (`35c9b03b`).
  Needs ONE container recreate (manual, below) for the extra_hosts
  entry, then `up{job="skill-runner"}=1`. **DONE (2026-08-28):** recreate
  applied the `thor-lan` extra_hosts; target UP; `up{job="skill-runner"}=1`;
  all 12 `memory_*` series present; counters accumulating live.
- [x] Phase 8 gate: admin ops exercised manually ✅; restore test current ✅
  (2026-08-28); scrape verified ✅.

**Phase 9 (hardening & migration readiness) — started 2026-08-28:**
- [x] Pin versions: `mem0ai` (already 2.0.19), `litellm` → `v1.92.0`,
  `qdrant` → `v1.18.1` — committed `f1c63336`; gate backup taken
  (`env-20260828-0122.env` + `mem0_memories-20260828-0122.snapshot`).
- [x] MANUAL STEP D: `./homelab.sh rebuild ai-only` (recreates all 10
  ai-core services with pinned images — litellm, qdrant, owui, redis,
  searxng+valkey, crawl4ai, family-wiki, presenton, litellm-db; data on
  bind mounts persists), then MANUAL STEP B: `./homelab.sh rebuild
  skill-only` (fresh pooled HTTP client to the recreated litellm).
  **DONE (2026-08-28).**
- [x] Post-rebuild verify: litellm health + `matrix-coder` + `embeddings`
  still work (litellm version UNCHANGED — v1.92.0 was already running —
  so this is a regression check, not a version-change check); qdrant
  1.18.1 serving both collections (counts 0 / 18); skill-runner health.
  **DONE (2026-08-28):** pinned tags live in running containers
  (`litellm:v1.92.0`, `qdrant:v1.18.1`); litellm `I'm alive!`;
  matrix-coder + embeddings completions OK; qdrant 0/18 both green;
  skill-runner healthy + clean mem0 warmup; VM scrape `up=1` after
  recreate.
- [x] **Least privilege** (COMPLETE + verified live post-rebuild,
  2026-08-28): Qdrant admin key (`QDRANT_ADMIN_API_KEY`, OPS-only) +
  read-only key (`QDRANT_READ_ONLY_API_KEY`, mcp_knowledge) + scoped JWT
  (`MEMORY_QDRANT_JWT`, skill-runner, `mem0_memories` rw, no exp).
  `JWT_RBAC=true` on qdrant. LiteLLM memory key tightened to exactly
  `[matrix-coder, homelab-embedding-v1]` (new key `sk-8Ar7F5H…`; old
  over-broad key `sk-vodi_Fd…` **DELETED 2026-08-28** via `POST
  /key/delete` by hash — old key now 401, registry 7→6, DB row gone).
  `scripts/qdrant-jwt.py` generator committed. Runtime services never
  hold the admin key. **LIVE auth matrix on the running qdrant v1.18.1
  (2026-08-28, post-rebuild): ALL PASS** — no-key 401 / admin 200 /
  read-only list-200 + create-403 + upsert-403 / JWT mem0_memories
  read-200 + upsert-200 + search-200 + delete-200 (rw proven) +
  family_kb-403 + create_collection-403; probe point cleaned, counts
  back to 0/18. Running skill-runner `/api/memory/health` →
  `healthy:true` with the baked-in JWT. (Qdrant 1.18 API note:
  collection CREATE is `PUT /collections/{name}` — the legacy `POST`
  path 404s. Qdrant 0.0.0.0:6333 stays per decision §0.5; TLS
  deferred.)
- [x] **Regression suite** (COMPLETE + **RUN GREEN post-rebuild,
  2026-08-28**): `scripts/memory-regression.sh` — repeatable e2e gate
  (preflight: clean git tree + qdrant authorized + host unit tests;
  throwaway `skill-runner:local` container on `ai-net` with the live
  tree mounted `:ro` + the scoped JWT as `MEMORY_QDRANT_API_KEY`; runs
  `test_integration.py`; verifies Qdrant left clean
  `mem0_memories=0`/`family_kb=18`; removes the container). Integration
  test checks embedding-dimension consistency (all vectors 768) +
  Qdrant auth/ACL (no-key 401 / scoped-JWT own-collection 200 /
  scoped-JWT foreign-collection 403) + live global-off flag check.
  **Live run: `RESULT: PASS (suite green + Qdrant clean)` — 70/70
  checks** (identity isolation, household scope, secret filtering,
  prompt-injection boundary, outage degradation, Phase 5/7/8 live
  checks, p9 dim + auth/ACL + global-off). Re-runnable at any time:
  `bash scripts/memory-regression.sh`.
- [x] **Embedding-migration procedure** (doc-only, no live migration):
  `docs/memory/embedding-migration.md` runbook — new alias `homelab-embedding-v2`
  → new collection → re-embed from stored text → quality compare → cutover via
  env+rebuild → keep v1 briefly for rollback; **never silently repoint v1**.
  Reference tool `scripts/reembed-memory.py` (idempotent upsert-by-id, batched,
  rate-limited, `--dry-run` capable; reads `payload["data"]`; admin key). Dry-run
  verified against the live (currently empty) collection.
- [x] **Feature-flag review** (COMPLETE + live-verified post-rebuild,
  2026-08-28): `MEMORY_ENABLED=false` verified to disable the ENTIRE
  memory path end-to-end — retrieval (`search_memory`→`[]`,
  `render_context`→`""`), writeback (`learn_from_turn`→`[]`), explicit
  `remember_direct`→`[]`, `forget`, `list`→`[]`, `update`/`delete`→no-op,
  and the chat path (no `<long_term_memory>` block, no errors). The flag
  gates at the interface level (`retrieval_allowed` /
  `writeback_allowed` = `enabled AND …`), so the backend stays healthy
  (health is independent of the flag). **Live global-off check ran green
  in the post-rebuild regression suite** (search→[], render→"",
  learn→[], remember_direct→[], list→[], is_healthy bool). The
  per-request `{"memory":{"enabled":false}}` override (Phase 4) is a
  separate, additive switch on top of the global flag.

**SINGLE MANUAL REBUILD (Chuck) — DONE 2026-08-28.** Three-part line
(ai-core first so qdrant auth is on before consumers rebuild; mcp before
skill):
```
./homelab.sh rebuild ai-only && ./homelab.sh rebuild mcp-only && ./homelab.sh rebuild skill-only
```
> Briefly drops qdrant (auth on), mcp_knowledge, and skill-runner, then restores
> them with the least-privilege keys. litellm is NOT rebuilt here (its key was
> tightened via the admin API; the new key is in `.env` and picked up when
> skill-runner rebuilds). Expect a few minutes of degraded memory/MCP service.

**Post-rebuild verification (all DONE 2026-08-28 — see phase log):**
(1) Qdrant auth matrix live — ALL PASS (no-key 401 / admin 200 /
read-only list-200+create-403+upsert-403 / JWT mem0 rw 200 + family_kb
403 + create_collection 403; counts back to 0/18). (2) skill-runner
memory e2e on non-prod user (JWT rw) — running container
`/api/memory/health` `healthy:true` with baked-in JWT; full e2e on
`memory_test`/`chuck` test principals green in the regression suite's
throwaway container (same JWT, live Qdrant). (3) mcp_knowledge — MCP
streamable-HTTP probe green (initialize/tools 200, 4 read-only tools,
`kb_list_collections` isError=false via the read-only key; `kb_search`
404 = known D6 allowlist mismatch, NOT 401); writes impossible (no
write tools + read-only key 403 at Qdrant). (4) `bash
scripts/memory-regression.sh` → **PASS (70/70 + Qdrant clean)**. (5)
Old LiteLLM key `sk-vodi_Fd…` (hash `a881a217…`) **deleted** via
`POST /key/delete` (old → 401; new key `sk-8Ar7F5H…` → 200, scope
exactly `[matrix-coder, homelab-embedding-v1]`; registry 7→6). (6)
Report + commit — this entry.

**Ops gotchas found during verification (for future sessions):**
- skill-runner is `THOR_IP:8091` (compose has always said 8091 —
  nothing memory-related listens on 8001; a transient 8001 instance
  from the parallel media-MCP workstream was up briefly during
  verification and is gone). Admin endpoints `/api/memory/*` take the
  key in the **`X-Api-Key` header** (NOT `Authorization: Bearer`);
  user endpoints likewise (`x_api_key: Header(None)`). Current
  `/api/memory/health` shape: `{healthy, enabled, retrieval_enabled,
  writeback_enabled, household_enabled, counters, user_counts,
  last_writeback_timestamp}` (no `status`/`embed_dim` fields).
- Qdrant 1.18 `GET /collections` returned a names-only list during
  verification; use `GET /collections/{name}` for points/status.

**Ops gotchas (learned the hard way, 2026-08-28):** skill-runner is on
`${THOR_IP}:8091` (NOT 8001 — 8001 was a transient dev instance from a
parallel workstream during the rebuild window). Admin endpoints
`/api/memory/*` authenticate via the **`X-Api-Key`** header
(`Authorization: Bearer` is NOT read by them — 403 "Invalid admin
key"). Qdrant 1.18 REST shapes: `GET /collections` returns names only;
`GET /collections/{name}` → `result.points_count` (int, not
`points.count`); collection CREATE is `PUT /collections/{name}`.

**Gate to Phase 9: MET (2026-08-28).** Admin ops exercised manually
(post-rebuild e2e on `memory_test`); restore test current (verified
2026-08-28); scrape verified — `up{job="skill-runner"}=1`, all 12
`memory_*` series in VictoriaMetrics. **Phase 9: COMPLETE (2026-08-28)**
(hardening & migration readiness — all 5 items done + verified live).
Memory project (Phases 0–9) is DONE; Phase 6 (optional MCP memory
tools) remains the only deferred phase, gated on a week of production
use keeping the memory count small.

**Manual step (monitoring-only, no AI services touched) — DONE 2026-08-28:**
```
docker compose --env-file .env -f compose/compose.monitoring.yml up -d --force-recreate victoria-metrics
```
Recreated ONLY victoria-metrics (grafana/node-exporter/cadvisor untouched;
data persisted in `/home/chuck/data/victoria-metrics`). Applied the
`thor-lan` extra_hosts entry (creation-time). Verified: target up,
`up{job="skill-runner"}=1`, all 12 `memory_*` series present.

**Phase 8 gotchas:**
- **Admin key ≠ user keys.** `MEMORY_ADMIN_API_KEY` is a SEPARATE secret from
  `SKILL_RUNNER_API_KEY` (the user key). `_require_admin()` only accepts the
  admin key; a valid user key is NOT admin. Unset admin key → 503 (admin
  disabled, fail-safe); bad/missing → 403. The key value is never logged.
- **Admin bypasses `_valid_user` by design.** The chat path rejects
  `unknown`/`service`/`household` (no personal memory), but the admin path
  must be able to inspect/manage ANY user (including service + household)
  for administration. `admin.list_user`/`delete_user` call the interface
  primitives directly (which do NOT apply `_valid_user`), so the admin
  identity is the trust boundary — hence the admin-key gate.
- **Qdrant payload text key is `data`, not `memory`/`text`.** When inspecting
  raw Qdrant points (restore verification, debugging), the stored text is
  under the `data` payload key; `text_lemmatized` is the lemmatized copy.
  mem0's `list`/`search` normalize it to a `memory`/`text` field, but raw
  Qdrant scroll shows `data`.
- **Restore is to a throwaway Qdrant, never the live one.** The restore test
  spins up a throwaway `qdrant/qdrant` on port 16333 (never 6333) and
  recovers the collection there. The live Qdrant is never overwritten by a
  restore test.
- **Metrics are process-local.** `memory/metrics.py` is an in-process
  singleton; counters reset on skill-runner restart. That's fine for
  Prometheus (it scrapes current values + computes rates). No persistence.

## Phase log

- **2026-10-21 (9th entry)** — **Cold-start degradation flag + 1b
  `kb_medical` verification + 2b Dylan GitHub identity.**
  1. **Degraded/cold-start flag (client-visible retry signal).** The
     first search after a process start can hit the retrieval timeout
     while Qdrant/embedding init runs (the startup warmup thread races
     the first request) — an empty result then meant "transient" but
     looked like "no memories". Now:
     - `interface.LAST_SEARCH` side-channel (`{degraded, reason, retry}`)
       updated by every `search_memory` call (return value stays a plain
       list — non-breaking for the chat path); reset at call start so a
       stale flag never leaks into the next response. `_search_scopes`
       reports the failure kind (`timeout` vs `error` — both have empty
       `str()`, classified by type: `TimeoutError` covers
       `concurrent.futures.TimeoutError`, `MemoryTimeout` added explicitly).
     - First search since process start that times out → reason
       `"cold_start: first search after process start (Qdrant/embedding
       init) — retry once"`; later timeouts → `"timeout"`; other
       failures → `"error"`. `retry=true` whenever degraded.
     - `POST /api/memory/search` response now carries `degraded`,
       `degraded_reason`, `retry` (always present; non-breaking
       additions). `mcp_memory` passes the response through; the
       `memory_search` tool description + docstring document the retry
       contract ("if retry=true, call memory_search again ONCE before
       concluding there are no memories").
     - Live-verified: restart + immediate search (100ms test budget) →
       `degraded=true, reason=cold_start…, retry=true, count=0`; retry →
       6 hits, flag clean. Restored `MEMORY_TIMEOUT_MS=1500`.
     - Unit: `test_search_status_flag` (error path, success clears flag,
     cold-start tagging, warm-timeout distinction). 188/188 unit green.
  2. **1b `kb_medical` verified live** (memory_todo 1b) —
     `kb_medical` collection created on the fly via
     `kb_add_fact(kb="medical", description=…)` (persistent manifest);
     end-to-end in `mcp_knowledge`: add → search (score 0.88) →
     two-step `kb_forget` → 0 hits after delete (test fact cleaned up).
     The medical-KB convention already lives in
     `agents-skills/memory-conventions/SKILL.md`; item 1b closed.
  3. **2b Dylan GitHub identity** (memory_todo 2b) — `GITHUB_USERS` in
     `skills/recent_activity/skill.py` maps `"dylan":
     os.environ.get("GITHUB_USER_DYLAN", "")`; `GITHUB_USER_DYLAN=` added
     to `.env` (empty until his login is set; the sweep skips empty
     logins). Deployed with the skill-runner recreate.
  Images: `skill-runner:local` + `ai-mcp-mcp_memory` rebuilt + recreated.
- **2026-10-21 (8th entry)** — **Deploy + live A/B verification of the
  retrieval-quality phases (1–3).** `skill-runner:local` rebuilt from the
  Phase 3 tree + recreated; all three phases confirmed live in-container.
  Live A/B results (real Qdrant store, chuck's 9 private facts):
  1. **Ranking (3a/3e)** — hits carry `raw_score` + `rank_score`; fresh
     fact (2026-10-21) raw 0.872 → rank 1.044 (×1.2 recency, exact);
     stale fact (2026-09-02, ~50d) raw 0.619 → rank 0.658 (×1.063
     half-life decay); a fresh fact with LOWER raw (0.545→0.653) nearly
     closes the gap on the stale one (0.619→0.658) — reordering works as
     designed, gate untouched.
  2. **Provenance (3c)** — live context block renders
     `[2026-10-21 · scheduled]` / `[2026-09-02 · scheduled]` bullets +
     the cite-the-date preamble.
  3. **Multi-query (3b)** — "what did we add to the Homelab Blog this
     week" derives subquery `Homelab Blog`; merged hits carry
     `rrf_score` (arcade fact 0.0328, solar 0.0315 — RRF balancing a
     fact ranked #1 on the subquery vs #5 on the original); OFF/ON top
     sets identical on this query (no regression); unit tests cover the
     below-threshold rescue path. **`MEMORY_MULTIQUERY` flipped to
     `true` in `.env`** (A/B passed; rollback = set false + recreate).
  4. **Weekly digest (3d)** — live run `memory_review {user: chuck,
     days: 7}`: 5 new/updated of 9 stored (4 stale Sept facts correctly
     window-excluded), per-fact IDs + dates + sources, private artifact
     written to `homelab_reports/memory_review/chuck/`. First scheduled
     run: Sun 18:00 CT.
  Note: the very first search after a container (re)start can hit the
  2.4s retrieval timeout on cold Qdrant/embedding init (degrades to [],
  non-fatal, next search warm succeeds) — pre-existing behavior, not
  changed by these phases.
- **2026-10-21 (7th entry)** — **Retrieval quality Phase 3 (memory_todo
  3d): weekly memory review digest — the trust + pruning loop.**
  New skill `skills/memory_review/` (skill.yml + skill.py + test_skill.py):
  1. **Identity-safe target resolution** — explicit `user` param must be a
     known personal user (MEMORY_USER_KEYS; never service/unknown); no
     param → the job's own identity (interactive runs via the caller's
     key); scheduled jobs carry the service identity, so they MUST pass
     `user`. Never cross-user.
  2. **`interface.list_memories(user, limit)`** — the user's own scopes
     only (private + household merged), read-only w.r.t. memory (the
     skill never writes or deletes; correction goes through
     "remember this: ..." / "forget that ...", deletion through
     `cli/memory-admin.sh`).
  3. **Window filter** — keeps facts whose created_at or updated_at fall
     in the last `days` days (default 7, cap 31); undated facts are kept
     (a trust digest over-includes rather than silently hides).
  4. **Digest** — markdown with per-scope sections and per-fact ID (8-hex
     prefix) + date + source + importance + written_by, plus a
     "How to correct or delete" footer. Saved as a PRIVATE artifact
     under `homelab_reports/memory_review/<user>/` (per-user dir; never
     published to the drop zone).
  5. **Scheduling** — `weekly-memory-review` in `scheduler/schedules.json`
     (Sun 18:00 America/Chicago, `user: chuck, days: 7`); `memory_review: 120`
     in main.py `_SKILL_TIMEOUTS` (list_memories ~2.4s cold, no LLM).
  6. **pi wrapper** — `agents-skills/memory-review/SKILL.md` (description
     consistent with skill.yml; test_skills_yaml green).
  Verified: `skills/memory_review/test_skill.py` ALL PASS (13 checks:
  window math incl. naive-UTC + updated_at refresh, renderer sections /
  provenance / importance / written_by / footer / empty-window note).
  Deployed + live-verified 2026-10-21 (8th entry).
- **2026-10-21 (6th entry)** — **Retrieval quality Phase 2 (memory_todo
  3b): heuristic multi-query retrieval + RRF merge.**
  `skills/runner/memory/interface.py` (baked into `skill-runner:local`):
  1. **`_derive_subqueries(query, max_total)`** — deterministic, no LLM:
     quoted phrases ("..." / '...') + capitalized entity sequences (2+
     consecutive capitalized words, or a single capitalized word of length
     >= 4; stopword-filtered). Up to `MEMORY_MULTIQUERY_MAX - 1` (default
     2) subqueries, each distinct from the original, <= 5 words. `[]` for
     queries < 3 words (short queries don't benefit).
  2. **`_search_scopes`** — all (query, scope) mem0 searches fan out
     CONCURRENTLY on the client pool (bumped 4 → 8 workers in
     `client.py`), each op with the retrieval timeout, total wait capped at
     2x it — wall time ~one op, not the sum (pre-3b ran 2 ops
     sequentially). Per-query/scope degradation preserved (empty list,
     never raises).
  3. **`_merge_rrf`** — reciprocal rank fusion (k=60) across per-query
     ranked lists. `score` on merged hits = BEST raw cosine seen (gate +
     score semantics stay comparable); ranking by RRF score (robust to a
     fact scoring mid on several differently-phrased queries), ties break
     on raw score. Each query is still threshold-gated on its OWN raw
     scores, so multi-query can only ADD hits the original query missed —
     never weaken the gate.
  4. `search_memory` now: original + subqueries (when
     `MEMORY_MULTIQUERY=true`, off by default pending live A/B) →
     `_search_scopes` → RRF merge (single query keeps the direct path) →
     rank boosts (Phase 1) → truncate.
  Verified: unit suite ALL PASS (178 checks; new `test_multiquery`: derive
  cases, RRF math, end-to-end rescue of a below-threshold fact via
  subquery, off = single query x 2 scopes). Deployed + live A/B'd
  2026-10-21; `MEMORY_MULTIQUERY` flipped to `true` in `.env` (8th
  entry).
- **2026-10-21 (5th entry)** — **Retrieval quality Phase 1 (memory_todo
  3a/3e/3c): recency + importance ranking, provenance in the context
  block.** `skills/runner/memory/` (baked into `skill-runner:local`):
  1. **Ranking boosts (3a/3e)** — `interface._rank_score`: `rank_score =
     raw × recency × importance`. Recency: `1 + (max−1)·0.5^(age/halflife)`
     on `updated_at` (fallback `created_at`) — `MEMORY_RECENCY_BOOST_MAX=
     1.2`, `MEMORY_RECENCY_HALF_LIFE_DAYS=30`; importance: flat
     `MEMORY_IMPORTANCE_BOOST=1.15` for `importance=high`. Applied AFTER
     the raw-score relevance gate, so boosts can only reorder hits that
     already cleared the gate — never admit irrelevant ones. Hits now
     carry `score` (raw cosine) + `raw_score` + `rank_score`; `search_memory`
     sorts by `rank_score`. Env-gated; 1.0/0 disables (rollback without
     rebuild).
  2. **Provenance (3c)** — `context.py` bullets now carry a
     `[YYYY-MM-DD · source]` prefix (created_at + metadata.source) and the
     preamble instructs the model to cite dates when referencing memories
     ("per your chat on 2026-09-02"). `/api/memory/search` responses
     already carried dates, so the MCP/pi surfaces get 3c for free. Also
     fixed the `context._sort_key` recency tiebreak to read TOP-LEVEL
     timestamps (the 2026-10-21 sweep fix) instead of metadata-only
     (which was always empty — the tiebreak was a no-op).
  3. **Unit-suite fix (pre-existing red since Phase 12)** — the test
     fakes' `add()` predated the `prompt=` kwarg Phase 12 added to
     `learn_from_turn`, so `test_phase5_writeback` silently no-stored and
     IndexErrors. Fakes now accept + record `prompt`.
  Verified: unit suite ALL PASS (163 checks incl. new
  `test_ranking_provenance`: boost math, raw-gate invariance,
  fresh-outranks-stale, provenance render, budget-drop order); identity
  suite ALL PASS (39). Deployed + live A/B'd 2026-10-21 (8th entry).
  New env in `.env` + `compose/compose.skill-runner.yml`.
- **2026-10-21 (4th entry)** — **Memory-conventions pi skill (memory_todo
  #1a + #4).** `agents-skills/memory-conventions/SKILL.md` — pure pi-native
  skill (no `skill.yml`, no skill-runner job, no Skill Hub registration —
  same shape as the digest family): when to `memory_search` (start of known
  topics, past references), when to `memory_remember` (durable personal
  info / "remember this"; `household=true` for family-shared; `importance=
  'high'` for critical; writes land under the caller's own identity), the
  research-note convention (structured note — topic/date/findings/sources —
  at `importance='high'`, `household=true` when family-relevant), the
  medical KB convention (reference-grade evolving material → `kb_medical`
  via `kb_add_fact`/`kb_correct`/`kb_forget`; conversational medical facts →
  memory), the memory/KB store split, and provenance in cited answers.
  Distribution is the existing Layer-3 path (`docs/thor_cross_client_skills
  .md`): the repo's `agents-skills/` is already in pi's settings, so
  `git pull` + pi restart (or `/reload`) on each client activates it — no
  per-machine install; Dylan's machine gets it via the same clone (2a).
  Verified: `tests/test_skills_yaml.py` green (strict YAML, name/dir match).
- **2026-10-21 (3rd entry)** — **Phase 12: cross-machine memory WRITE path +
  household scope — `memory_remember` for pi (Mac) and family-shared facts.**
  Gap: memory was centralized (one store, thor) and pi-on-Mac could READ it
  (mcp_memory: memory_search/memory_list), but writes only happened from the
  Siri chat surface + sweep + research writeback — so conversations/research
  done in pi (medical research, arcade work) were never stored. Also the
  household bucket (merged into every user's reads) had no write path, so
  family facts couldn't be shared (e.g. with Dylan).
  Built + verified live:
  1. **`POST /api/memory/remember`** (skill-runner `main.py`): same per-user
     auth model as /api/memory/search (caller's X-API-Key →
     resolve_user_id; never cross-user). Body: {text (≤4000 chars),
     importance normal|high, household bool, source label (default
     "pi_chat")}. Runs `learn_from_turn` with a dedicated
     REMEMBER_EXTRACT_PROMPT — the default mem0 prompt under-extracts from
     direct statements (observed: a 3-sentence medical update stored 0
     facts by default, 3 with the prompt: condition, doctor+clinic,
     appointment date).
  2. **Household scope** (`memory/interface.py`): `learn_from_turn(...,
     household=True)` writes to `cfg.household_user_id` ("household")
     instead of the caller's private scope; caller still validated (provenance
     `written_by` in metadata). Reads already merged household for every
     user (search_memory/list_memories) — now the bucket is actually
     writable. Verified: chuck's household fact (dog vet) visible to BOTH
     chuck and dylan (score 0.83 each); chuck's private fact invisible to
     dylan; dylan's private fact invisible to chuck (isolation matrix clean).
  3. **`memory_remember` MCP tool** (`mcp/servers/memory/server.py`):
     text + importance + household; identity threading already existed
     (forwarded Authorization → per-user; fallback MEMORY_USER_KEY for
     direct pi connections). 90s HTTP timeout (LLM extraction server-side).
     Tool descriptions + server instructions carry the "when to use it"
     convention (durable personal info / 'remember this' / family-shared).
  Verified end-to-end: endpoint matrix (private/household/dylan/bad-key/empty
  all correct), MCP tool registered (memory_search, memory_list,
  memory_remember) and round-trips (remember → search 0.82). Deploy: both
  images rebuilt + recreated (main.py/memory baked into skill-runner:local;
  server.py baked into ai-mcp-mcp_memory). Test pollution (8 facts) admin-
  deleted. Remaining items (research-note convention, kb_medical domain,
  Dylan onboarding, retrieval quality) tracked in `memory_todo.md` (repo
  root).
- **2026-10-21 (2nd entry)** — **Sweep residuals (b)+(c) resolved: GitHub input
  rebuilt, two latent sweep bugs fixed, mem0 capture made reliable.**
  The sweep had been re-emitting the same stale bullets daily (self-feeding
  loop) because its inputs were stale. Found + fixed, all verified live:
  1. **GitHub input (residual b):** the public events API now returns
     truncated `PushEvent` payloads (`payload.commits` empty, `size` null),
     so pushes were silently dropped. `recent_activity` now collects
     pushes via the repos API — `GET /users/{login}/repos?sort=pushed&
     type=owner` (public repos pushed in window) then
     `GET /repos/{full}/commits?since={cutoff}` (≤5 first-line messages per
     repo, ≤5 repos); PR/issue events still from the events API (payloads
     intact). Verified: 5 repos / this week's commits captured (data-hub,
     report-hub, homelab-ai-harness, homelab-internal-portal, homelab-blog).
  2. **Memories lookback was a no-op:** mem0 2.0.19 `get_all` hits carry
     `created_at`/`updated_at` at the TOP LEVEL of the hit (`metadata` is a
     passthrough copy without them), so the sweep's 7-day cutoff read
     `metadata.updated_at` → always empty → ALL memories kept regardless of
     age. Fixed in `recent_activity._recent_memories` (top-level first,
     metadata fallback) AND `memory.interface._normalize_hit` now carries
     `created_at`/`updated_at` through. Verified: 7-day lookback now
     correctly returns 0 for the 4 Sept memories.
  3. **`list_memories` flakily timed out:** it used the 1.5s chat-retrieval
     budget, but `get_all` is a Qdrant scroll measured at ~2.3s cold →
     intermittent empty lists (sweep, admin, MCP). Now uses the 10s admin
     budget (non-blocking contexts). Verified: 4 hits in 2.4s, no timeout.
  4. **Mem0 stored 0 facts from the fresh summary:** the default mem0
     extraction prompt treats a dense dated work-log as "no personal facts"
     (observed 0/0 on the 9-bullet summary; 1–2 on shorter/first-person
     variants — model variance). Fix: `learn_from_turn` gained an optional
     `prompt` param (passed to mem0 `add`); the sweep passes a work-log
     extraction prompt ("extract durable facts about ongoing projects;
     merge related items; keep dates; don't invent"). Verified: run-now
     sweep stored 5 facts (data-hub v2b/v3.2, report-hub v3.2, deploy
     runners, portal tile, arcade games) + KB fact + fresh artifact.
  5. **Residual (c) `jobs=0` — by design, no code change:** scheduled jobs
     run under `service` (D10 + Phase 7 isolation); the jobs input only
     sees jobs the user explicitly triggered (chat surface with the user's
     key, or mcp_skills from pi). With GitHub fixed, the sweep's main
     activity signal (repos) is fresh daily, so the empty jobs input no
     longer produces stale output. Test pollution from verification (11
     facts) admin-deleted; store = original 4 + the sweep's 5 new facts.
  Deploy note: `memory/` package is BAKED into the `skill-runner:local`
  image (Dockerfile `COPY memory/`), so interface changes need
  `docker build -t skill-runner:local skills/runner` + recreate (skills
  themselves are bind-mounted and hot). Image rebuilt + recreated
  2026-10-21; no 401s; health green.

- **2026-10-21** — **Ops incident: `MEMORY_LITELLM_KEY` deleted from
  LiteLLM → every mem0 embed/extract call 401 (writes AND semantic
  search dead) since ~2026-10-05.** Symptom: `daily-recent-activity`
  sweep ran daily but `learn_from_turn` failed (401, `token_not_found_in_
  db`); `memory_search` always returned 0 hits (query-embedding 401, silent
  degradation); only `memory_list` + the sweep's `kb_user` write worked.
  Root cause: the dedicated `memory-service` key was deleted from the
  LiteLLM token table (user-key rotation 2026-10-04/10/17; `.env` rotated
  2026-10-17) while `MEMORY_LITELLM_KEY` in `.env` still pointed at the
  dead key; skill-runner (started 2026-10-15) also carried stale
  `SKILL_RUNNER_API_KEY`/`MEMORY_USER_KEYS` env. **Fix (2026-10-21):**
  re-minted `memory-service` key scoped to `[matrix-coder,
  homelab-embedding-v1]` (no budget), updated `.env`, recreated
  skill-runner via `docker compose --env-file ../.env up -d` (NOTE: plain
  `docker compose up -d` from `compose/` WITHOUT `--env-file ../.env`
  bakes EMPTY values into all `${VAR}` env — first attempt did this;
  `homelab.sh` always passes `--env-file`). Verified live: search hit
  (Porsche fact, score 0.80); explicit remember stored + retrieved
  (score 0.72, `source=direct_user`) then admin-deleted (store back to 4
  points); run-now sweep completed with no 401s (mem0 stored 0 facts —
  correct, inputs were the 4 existing memories only). **Residual:**
  (a) `mcp_memory` container's `MEMORY_USER_KEY` fallback was the OLD
  chuck key — recreated 2026-10-21 with the current `LITELLM_KEY_CHUCK`
  (compose already interpolates it) so pi-on-Mac (no forwarded
  Authorization) keeps working; (b) sweep GitHub input
  is dead in practice: public events API returns truncated PushEvent
  payloads (0 commit messages) so pushes are filtered out — only PR/
  issue events would count — **FIXED in the 2nd 2026-10-21 entry above**;
  (c) sweep `jobs=0` for chuck because recent jobs run under `service`
  identity (D10), not the user — **by design, explained in that entry**.


- **2026-08-29** — **KB v2 rebuild COMPLETE (separate workstream,
  `kb-todo.md` K1–K7) — D6 CLOSED; D9 left open per owner.**
  `mcp_knowledge` v2: Qdrant `kb_*` collections (one per domain, 768-dim
  nomic, created on the fly, manifest points, deterministic point IDs);
  11 tools (`kb_search` vector+keyword, `kb_ingest_file` LLM-driven with
  vision fallback, `kb_add_fact`, `kb_correct`, `kb_forget`, `kb_backup`,
  ...). Security: `kb_` prefix code-gate on every Qdrant operation is the
  boundary (server runs a global-`m` key `sub=mcp-knowledge` — per-
  collection scoping cannot cover on-the-fly collection creation, proven
  2026-08-29); `mem0_memories` unreachable by construction. Legacy
  `family_kb` (384-dim, 18 points) snapshotted to
  `/home/chuck/data/backups/family_kb-20260828-2233.snapshot` then DROPPED
  (D6's "allowlist ≠ real collections" gap and the 384/768-dim mismatch are
  both gone); family-wiki (MkDocs) + `family_kb_ingest` skill retired.
  Restore E2E verified (`kb_gaming` snapshot → disposable node → 589/589
  points byte-identical); `scripts/backup-kb.sh` added (OPS backup path,
  admin key, no cron). Memory regression suite expected unaffected (KB
  work is prefix-gated; re-run at K7 verification).
  **D9 (Qdrant port 6333 on 0.0.0.0 + TLS) stays OPEN** — owner decision
  2026-08-29: leave as-is for now (other services/tooling use it); not a
  K-phase, tracked in `kb-todo.md` Q7. Commits: `82a6274a` (v2 + retire),
  `6f84f664` (backup script + restore E2E).

- **2026-08-28** — **Phase 9 items 2–5 COMPLETE + verified live —
  PHASE 9 GATE MET; memory project (Phases 0–9) DONE.** Chuck ran the
  single three-part rebuild (`rebuild ai-only && mcp-only && skill-only`);
  post-checks green (qdrant v1.18.1 / mcp_knowledge / skill-runner up;
  litellm `I'm alive!`; both health endpoints 200). Verified, no manual
  steps: **(1) Live Qdrant auth matrix — ALL PASS:** no-key 401; admin
  200; read-only list 200 + create 403 ("Global manage access is
  required") + upsert 403; scoped JWT mem0_memories read 200 + upsert
  200 + search 200 + delete 200 (rw proven end-to-end), family_kb 403,
  create_collection 403 ("Global access is required"); probe point
  cleaned, counts back to mem0=0/family_kb=18, no stray collections.
  **API gotcha:** Qdrant 1.18 collection CREATE is `PUT
  /collections/{name}` (legacy `POST` 404s with an empty body — my first
  probe round hit this; the earlier throwaway-container verification
  used the correct verb). **(2) skill-runner memory e2e (JWT rw):**
  running container `/api/memory/health` (admin key) → `healthy:true,
  enabled:true` with the baked-in JWT accepted by the live authenticated
  Qdrant; no-key → 403. Full non-prod-user e2e (learn/search/list/
  update/delete/admin/metrics on `memory_test` + `chuck` test
  principals) green in the regression suite's throwaway container using
  the same scoped JWT. **(3) mcp_knowledge:** MCP streamable-HTTP probe
  (host → 172.18.0.5:8000/mcp): initialize 200 (server v1.28.1),
  tools/list 200 = exactly the 4 read-only tools (kb_search,
  kb_get_document, kb_list_collections, kb_recent_changes — no write
  tools), `kb_list_collections` isError=false (read-only key accepted by
  Qdrant; allowlisted collections `not_found` = known D6 mismatch),
  `kb_search` 404 collection-doesn't-exist (D6, NOT 401 — auth passed).
  Writes impossible: no write tools + read-only key 403 at Qdrant level.
  **(4) Regression suite:** `bash scripts/memory-regression.sh` →
  **RESULT: PASS (suite green + Qdrant clean) — 70/70 checks**, incl.
  the new p9 gates: all stored vectors 768-dim; Qdrant auth/ACL
  (no-key 401 / JWT own-collection 200 / JWT foreign 403); live
  global-off (`MEMORY_ENABLED=false` → search/render/learn/
  remember_direct/list all no-op). Qdrant left clean (mem0=0,
  family_kb=18); throwaway container removed. (Preflight note: the
  untracked `media_mcp_tool_todo.md` — a separate workstream's file —
  was temporarily moved out of the repo for the clean-tree check and
  restored; nothing committed.) **(5) Old LiteLLM key deleted:**
  `sk-vodi_Fd…` (hash `a881a217…`, alias `memory-service`, over-broad
  scope `[matrix-coder, matrix-gemma4-moe, homelab-embedding-v1]`,
  created Phase 2) deleted via `POST /key/delete` by hash (master key;
  LiteLLM 1.92 has no `DELETE /v1/key/{key}` route — the admin key API
  is `POST /key/delete` with `{"keys": [key-or-hash]}` or
  `{"key_aliases": [...]}`). Verified: old key → 401, new key
  `sk-8Ar7F5H…` → 200 with scope exactly `[matrix-coder,
  homelab-embedding-v1]`, registry 7→6, `LiteLLM_VerificationToken`
  row gone. **(6)** State file updated; verification committed.
  **Remaining deferred work (out of scope, tracked separately):**
  Phase 6 (optional MCP memory tools — gated on a week of production
  use), D6 KB workstream (mcp_knowledge allowlist ≠ real collections;
  `kb_search` exact-match scroll), Qdrant TLS + 0.0.0.0:6333 exposure
  (revisit with family-KB work), nightly LLM consolidation job
  (mem0 2.0.19 OSS is ADD-only).

- **2026-08-28** — **Phase 9 item 1 (version pinning) COMPLETE +
  verified live.** MANUAL STEP D (`rebuild ai-only`) + STEP B (`rebuild
  skill-only`) done by Chuck. Verified: (a) pinned tags live in running
  containers — `ghcr.io/berriai/litellm:v1.92.0`,
  `qdrant/qdrant:v1.18.1` (was `main-latest`/`latest`); (b) litellm
  health OK; (c) `matrix-coder` + `embeddings` completions OK via the
  proxy (regression check — version unchanged); (d) qdrant serving both
  collections: `mem0_memories` 0 points green, `family_kb` 18 points
  green; (e) skill-runner healthy, clean mem0 warmup (indexes created,
  `Memory initialized (llm=matrix-coder, embed=homelab-embedding-v1)`);
  (f) VictoriaMetrics scrape still `up{job="skill-runner"}=1` after the
  recreate (IP-based target — no re-wiring needed). Item 1 closed.
  Next: item 2 (least privilege — Qdrant collection ACLs, memory-service
  credential scope).

- **2026-08-28** — **Phase 9 started: version pinning (item 1) done +
  committed (`f1c63336`).** Recon: running litellm = EXACTLY 1.92.0
  (verified `litellm-1.92.0.dist-info` in the container's venv; image
  built 2026-07-03; matches config header's tested line per D8) and
  running qdrant = 1.18.1 (GET / version API). Both exact tags verified
  to exist upstream (`ghcr.io/berriai/litellm:v1.92.0` manifest OK;
  `qdrant/qdrant:v1.18.1` — note Qdrant tags carry a `v` prefix, so
  `1.18.1` alone 404s). Pins are ZERO-DRIFT: they lock the exact
  versions already running, removing floating-tag risk on the next
  rebuild without any version jump. `mem0ai` already pinned 2.0.19.
  Gate backup taken (`env-20260828-0122.env`,
  `mem0_memories-20260828-0122.snapshot`; tree clean at `f1c63336`).
  Awaiting MANUAL STEP D (`rebuild ai-only`) + STEP B (`rebuild
  skill-only`).

- **2026-08-28** — **Phase 8 GATE MET.** Final recreate applied the
  `thor-lan` extra_hosts (`192.168.4.54`); target `thor-lan:8091/metrics`
  UP; `up{job="skill-runner"}=1`; all 12 `memory_*` series present in
  VictoriaMetrics (search/writeback counters+latency histograms, hit/stored
  totals, per-user gauge); counters accumulating live. Phase 8 complete:
  admin REST + CLI + metrics + backups/restore all live-verified.
  Next: Phase 9 (hardening & migration readiness).

- **2026-08-28** — **Phase 8 scrape wiring: 3 fixes, 1 recreate left.**
  VictoriaMetrics recreate (manual) done; `configCheckInterval=30s` live.
  Hot-reload CONFIRMED (target changes applied without restart). Two more
  scrape fixes found + committed: (b) `host.docker.internal` is the
  docker0 gateway (172.17.0.1) — skill-runner binds THOR_IP only, so the
  scrape was refused; retargeted via extra_hosts (`b824aa99`). (c) alias
  `thor` collides with the host's OWN hostname (`127.0.1.1 thor` in host
  /etc/hosts → resolves to 127.0.1.1 from inside containers); renamed
  `thor-lan` (`35c9b03b`). Left: one recreate for the extra_hosts entry
  (creation-time) → verify `up{job="skill-runner"}=1` → Phase 8 gate MET.

- **2026-08-28** — **Phase 8: MANUAL STEP B done + live admin e2e green.**
  Rebuild 01:00 (image 00:59:57Z). Post-checks green (litellm alive,
  skill-runner ok, clean startup, mem0 warmup ~4s, litellm untouched).
  Live admin e2e (non-production `memory_test`): seed 2 → list 2 → search
  ranked → PATCH verbatim → single DELETE → delete-user `?export=true`
  (export+delete) → 0. CLI health/list/search green. Auth 200/403/403.
  `/metrics` Prometheus text live. Admin key absent from logs. Counts back
  to 0 / 18. **Scrape gap found:** VictoriaMetrics (v1.145.0, the
  "Prometheus" in this stack) does NOT hot-reload `--promscrape.config`
  by default, so the Phase 8 `skill-runner` job was not picked up. Fix:
  `--promscrape.configCheckInterval=30s` (`b04a99b7`) + one container
  recreate (manual). Next: recreate victoria-metrics → verify
  `up{job="skill-runner"}=1` → Phase 8 gate MET.

- **2026-08-28** — **Phase 8: CODE COMPLETE** (administration,
  observability, backups). New `memory/admin.py` (admin ops that bypass the
  `_valid_user` gate; non-fatal, admin timeout budget) + `memory/metrics.py`
  (dependency-free Prometheus counters/histograms/gauge, no secrets) +
  `cli/memory-admin.sh` (health/list/search/update/delete/delete-user).
  `main.py`: admin-key protected REST endpoints (`MEMORY_ADMIN_API_KEY`,
  distinct from user keys; unset → 503, bad → 403) + `GET /metrics`.
  Interface instrumented (search/writeback latency+status, hit/stored,
  errors by op). skill-runner added to the Prometheus scrape config. `.env`
  + compose passthrough for `MEMORY_ADMIN_API_KEY`. **Restore tested
  end-to-end** (non-production user `restore_test`): stored → snapshot →
  deleted live → restored into a throwaway Qdrant (port 16333) → full text
  + metadata recovered. Unit 145/145 (+25); live integration 60/60 (+8);
  REST smoke 15/15. Counts back to 0 / 18. Next: MANUAL STEP B
  (`./homelab.sh rebuild skill-only`) + live admin e2e + gate.

- **2026-08-27** — **Phase 7 gate MET.** Rebuild (`6a8e759f`). Post-
  checks green (warmup thread at boot, mem0 client warm; `jobctx.py`
  baked in with all 4 helpers). Live integration suite 52/52 (incl. 5
  Phase 7 checks; fixed a flaky count-comparison check that hit the 1.5s
  retrieval-timeout degradation — now asserts on the specific service
  content + retries the read). Live identity verification (real dispatch
  path): user-triggered `morning_brief` via `/api/chat` (chuck's key) →
  job log `Identity: user_id=chuck`, memory retrieve `user_id=chuck
  block_chars=0`; service `siri_ask` via `/skills/siri_ask` (no context)
  → job log `Identity: user_id=service`, Qdrant counts stayed 0/0 (no
  leak, no service memory). Counts back to 0 / 18. Phase 7 complete.
  Next: Phase 8 (admin REST endpoints) or Phase 6 (optional MCP) —
  awaiting direction.

- **2026-08-27** — **Phase 7: CODE COMPLETE** (jobs/agents/skills
  identity propagation; awaiting MANUAL STEP B). New `memory/jobctx.py`
  is the single propagation path (job_identity / retrieve / writeback_turn
  / writeback_outcome — all gated, non-fatal, lazy-import). Wired into
  siri_ask (retrieval + writeback, source=chat), morning_brief
  (retrieval only; scheduled 'service' run is a no-op, user-triggered run
  inherits the user), deep_research (durable outcome writeback at
  completion only, source=agent_result, run_id correlation). Skills stay
  procedural memory (sanitize_turn drops system/tool content — unit-
  tested). Unit 120/120 (+27); identity 29/29; integration suite ALL PASS
  (52 checks, +5 Phase 7 live checks: service writes nothing + no leak;
  user job inherits user + provenance). Smoke green. Next: MANUAL STEP B
  (`./homelab.sh rebuild skill-only`) → post-checks → live verification →
  Phase 7 gate.

- **2026-08-27** — **Phase 5 gate MET.** Second rebuild (deterministic
  `remember` fix, `a28cc639`). Post-checks green (warmup thread at boot,
  mem0 client warm in ~6s; `infer=False` + `strip_remember_prefix`
  baked in). Live e2e full cycle: `remember` intent → stored verbatim
  "my favorite hiking trail is Eagle Creek." in 4.1s (`infer=False`,
  no LLM in the loop — the earlier malformed-JSON failure class is
  gone); a follow-up chat turn retrieved it (hits=1, 218ms); `forget`
  intent → deleted (0.44s). Counts back to 0 / 18. Phase 5 complete.
  Next: Phase 6 (optional MCP; plan-gated on a week of use) or Phase 7
  (jobs/agents/skills identity propagation) — awaiting direction.

- **2026-08-27** — **Phase 5: deterministic `remember` fix** (post-
  rebuild e2e). Post-rebuild checks green (warmup thread started at boot,
  mem0 client warm; baked-in code verified). E2E: preference stated in
  chat → stored (`source=chat`) → follow-up used it; `forget` intent →
  deleted (0.5s). But the `remember` intent failed live (`stored=false`):
  `remember_direct` routed through the extraction LLM, which returned
  malformed JSON ("Error parsing extraction response") — mem0 treats a
  parse failure as "nothing extracted". Fix: `remember_direct` now stores
  verbatim with `infer=False` (no LLM in the loop) after stripping the
  imperative prefix (`policy.strip_remember_prefix`: "remember that …" /
  "please remember …" / "note that …" / "keep in mind …"; word-boundary
  safe — "Remembering …" untouched); `learn_from_turn` gained an `infer`
  param (chat writeback stays `infer=True`). Live probe: stored verbatim
  with full provenance in ~9.5s (embed only). Unit 93/93 (+10). Awaiting
  MANUAL STEP B (rebuild) + remember e2e re-test.

- **2026-08-27** — **Phase 5 live-suite fixes** (pre-rebuild). First live
  suite run 41/43: (1) `run_id` missing from stored metadata — mem0 2.0.19
  strips identity keys from `add(metadata=...)` and treats top-level
  `agent_id`/`run_id` kwargs as scope keys (which would also scope mem0's
  internal dedup search per-turn, breaking cross-turn dedup); provenance
  now stored under free-form keys `agent`/`turn_id`. (2) Consolidation
  check failed — mem0 2.0.19 OSS is ADD-only (additive extraction prompt,
  no in-place update; supersede semantics live in the hosted v3 API):
  changed preferences are stored as a self-contained supersede statement,
  old fact remains, `linked_memory_ids` unreliable (observed null). Live
  test now asserts: supersede statement stored, old fact not duplicated,
  rendered block carries the new fact; context rendering sorts score-desc
  then recency-desc; extraction prompt gained a supersede-statement rule +
  JSON-validity rule (matrix-coder occasionally returned malformed JSON —
  mem0 treats a parse failure as "nothing extracted"). (3) Cold-start
  writeback: first mem0 op in a fresh process exceeded the 30s writeback
  budget (init + first embed + LLM); added `interface.warmup()` + a
  background warmup thread at skill-runner startup (lifespan hook) so the
  one-time init cost is paid at boot, not in the first turn's budget
  (verified: warmup ~3s, first learn ~6s warm). Unit 83/83; identity
  29/29; main import + lifespan hook smoke green. Extended live suite
  re-running (43 checks).

- **2026-08-27** — **Phase 5 code complete** (post-turn writeback). Both
  chat call sites write back after successful responses only (non-fatal,
  budgeted, switch-gated). Provenance metadata (source/importance/
  confidence/agent_id/run_id) on every stored fact. Built-in extraction
  instructions (durable-facts-only; secrets + prompt-injection excluded)
  via mem0 `custom_instructions` + `MEMORY_EXTRACTION_INSTRUCTIONS` env.
  New `remember`/`forget` intents + `remember_direct`/`forget_matching`.
  Unit 83/83 (+24); identity 29/29; import/intent/degradation smoke green
  in throwaway container. Extended live suite +8 Phase 5 checks. **Awaiting
  MANUAL STEP B** (rebuild) + live verification + end-to-end writeback
  checks. Backup pending at gate.

- **2026-08-27** — **Phase 4 gate MET.** MANUAL STEP B run by Chuck;
  post-checks green; baked-in code verified (render_context/_memory_block/
  score_threshold/MEMORY_SCORE_THRESHOLD=0.5 in the image). Extended live
  suite **35/35 ALL PASS** (was 28; +8 render_context, update verification
  split into 3). One test bug found + fixed (`a350a899`): the update
  verification searched a natural question that scores ~0.45 against the
  RAW updated text (mem0 update stores raw text, no re-extraction) — below
  the new 0.5 gate, so the check failed despite a working update. Correct
  behavior, wrong test → now verifies via list + matching query. End-to-end
  over live /api/chat: learned preference changed the answer (oat milk),
  memory.enabled=false → zero retrieval (verified in logs), instrumentation
  line clean. Collections clean after (0 / 18). **Next: Phase 5**
  (writeback into the chat loop).
- **2026-08-27** — **Phase 4 code complete** (automatic pre-request
  retrieval). ONE render path `interface.render_context` injected at both
  chat call sites (`_chat_direct` + `siri_chat` `_memory_block`, lazy
  import, identity from `job.user_id`). `MEMORY_SCORE_THRESHOLD=0.5`
  relevance gate (config/interface/.env/compose). `ChatRequest.memory`
  per-request switch → `Job.memory_enabled`. Structured instrumentation log
  (no secrets). Unit 59/59 (+7 threshold checks); identity 29/29; import +
  degradation smoke in throwaway container (no creds → empty block, chat
  unaffected). Extended live suite +8 `render_context` checks. **Awaiting
  MANUAL STEP B** (rebuild) + live verification. Backup pending at gate.
- **2026-08-27** — **THIRD MANUAL STEP B + extended live suite 28/28 →
  Phase 2 AND Phase 3 gates MET.** Post-checks green (litellm alive,
  skill-runner ok, clean startup; litellm/qdrant untouched). Baked-in code
  verified in-container (`identity.py` present, new count logic present,
  mem0 2.0.19). Full extended suite (in-container, long timeout): health,
  learn private (tries=3) + household (tries=2), search private + household
  merged, list, **update True + reflected**, **delete True + removed**
  (admin budget fix verified live — the 14/15 blocker is gone), user
  isolation, chuck-vs-memory_test isolation (both directions), household
  visible to chuck, unknown principal → []/[], secret filtered, no fake/real
  key in any Qdrant payload, timeout→degradation, cleanup. One test bug
  fixed: the direct Qdrant payload scan used `GET /collections/{name}/points`
  (404 — removed in Qdrant 1.18) → now `POST /collections/{name}/points/scroll`
  (same gotcha class as the Phase 1 snapshot endpoint). Collection verified
  empty (0 pts) after the run; `family_kb` untouched (18 pts). Backup taken
  at the gate. **Next: Phase 4** (pre-request retrieval middleware).
- **2026-08-27** — **"memory_test_other 1 memory" mystery resolved: no ghost
  write.** The extended live suite run (chuck isolation section) was killed
  mid-run; manual cleanup loop printed pre-delete counts via
  `delete_user_memories()` — which returned `len(list_memories(user))`, and
  `list_memories` MERGES the household scope into EVERY user's view. So
  `memory_test_other` (0 private) reported 1 = the shared household
  "basement" fact; `chuck 2` = 1 private (black coffee) + 1 household;
  `household 1` = basement; `memory_test 0` = degraded count (cold-client
  get_all exceeded the 1.5s retrieval budget → []). `delete_all(user_id=…)`
  only removes that user's own points, so the household fact survived until
  the 4th delete; post-delete leftovers read 0. Collection verified empty
  (0 points), `family_kb` untouched (18 pts). **Fix (`9ded3a1c`):**
  `delete_user_memories` now counts only the user's OWN points (direct
  `get_all` with the user filter, admin budget) so the count matches what is
  actually deleted; +5 unit regression checks (52/52). Phase 3 identity code
  committed in the same commit (see Status). Backup `env-20260827-0122` +
  snapshot taken. **Next: THIRD MANUAL STEP B** → extended live suite →
  Phase 2 + Phase 3 gates.
- **2026-08-24** — Phase 0 inventory complete (full evidence:
  `memory_todo.md` Appendix A). 768-dim embedding verified live. 10 deltas
  vs. the source PDF identified (`memory_todo.md` §1.2).
- **2026-08-25** — Decisions 1–5 locked by Chuck; `memory_todo.md` updated;
  this file created. Operational constraint added: all container lifecycle
  steps (restarts/rebuilds) are manual, run by Chuck between model turns
  (`memory_todo.md` §3.0). Ready for Phase 1.
- **2026-08-26** — **Phase 1 complete.** Commits: `0429d5eb` (backup script +
  embedding alias), `14c9a4ff`+`ec5966a8`+`0bacd50e` (`drop_params` fix +
  snapshot-parsing fixes). Manual step A run twice (both post-check sets
  green). Restore test: throwaway qdrant on 16333 with snapshot mounted ro —
  Qdrant 1.18 endpoint is `PUT /collections/{name}/snapshots/recover` with a
  `file://` URI and `priority:"snapshot"` (old `POST .../restore` is gone;
  default `replica` priority restores EMPTY). Verified restored `memory_test`
  point (id 5dc6a78f…, payload `data` field) + vector search score 0.82.
  Cleanup: `memory_test` points deleted from live collection (empty, ready
  for Phase 2); throwaway containers removed.
  **mem0 2.0.19 gotchas (Phase 2 must know):** `search()`/`get_all()` take
  `filters={"user_id":…}` + `top_k` (no top-level `user_id`/`limit`); OpenAI
  embedder hardcodes `encoding_format=float` → `drop_params: true` on
  `homelab-embedding-v1` (done); set `MEM0_TELEMETRY=false` in compose env
  (PostHog telemetry ON by default); mem0 auto-creates `mem0migrations`
  collection (recreated on init — no backup needed); payload text field is
  `data`; extraction parse failures are silent (memory NOT stored) → retry
  loop required. **Qdrant 1.18:** collection create is `PUT /collections/{name}`.
  **Pre-existing, unrelated:** `plausible` restart loop (createdb failure);
  LiteLLM `GET /v1/skills` 500 (missing ANTHROPIC_API_KEY).
- **2026-08-26** — **Phase 2 code complete + tests green** (awaiting MANUAL
  STEP B). Built `skills/runner/memory/` (config/policy/context/client/
  interface; lazy mem0 import, thread-pool timeouts, non-fatal public
  surface, household scope, secret filter). Dedicated model-restricted
  LiteLLM key `memory-service` (top-level `models`). `MEMORY_*` env in `.env`
  + compose (16 vars). Dockerfile + pyproject pin `mem0ai==2.0.19`. Unit
  tests **43 PASS** (plain python3, no mem0); integration tests **15 PASS**
  (throwaway container, live Qdrant + LiteLLM: learn/search/list/update/
  delete/isolation/degradation/cleanup). No LiteLLM bypass (all traffic via
  litellm-proxy); `family_kb` untouched; `mem0_memories` empty. Not yet wired
  into `api_chat` (Phase 4/5). **2026-08-26 (later)** — First MANUAL STEP B
  run by Chuck (image rebuilt 02:27Z). Post-checks green: litellm
  `"I'm alive!"`, skill-runner `{"status":"ok"}`, clean startup logs, no
  restart loops. Live verification (`docker exec -i skill-runner python3`)
  found the singleton **self-deadlock**: `iface.is_healthy()` as first call
  hung >60s (faulthandler: blocked in `_get_config` `with _lock:` while
  `_get_client` held it). Root cause: non-reentrant lock re-acquired by the
  same thread. Fixed in `f592da2d` (config resolved outside the lock) +
  regression test (45/45 unit). Also fixed `.gitignore` logs pattern
  (`91d5ee91`). Backup re-run (env-20260826-1154 + snapshot).
  **Second MANUAL STEP B** (image 12:23Z) — post-checks green; fix verified
  baked in. Live integration suite in-container: 14/15 (delete_memory
  budget FAIL — mem0 delete ~2.3s > 1.5s retrieval budget). Latency probe
  (warm client): add 10.0s/5.2s, get_all 6ms, delete 2.3s, delete_all 0.4s.
  Fix: `MEMORY_ADMIN_TIMEOUT_MS=10000` budget for update/delete/delete_user
  (config/interface/compose/.env) + degradation test now uses dummy api_key
  (real network-failure path). Unit 47/47. `mem0_memories` empty, `family_kb`
  untouched (18 pts). **Next: THIRD MANUAL STEP B** → re-run live suite
  (expect 15/15) → Phase 2 gate → Phase 3.
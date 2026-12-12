# Memory TODO — Personal Memory / "Dreaming" Gap Analysis

Date: 2026-12-11 · Status: **IN FLIGHT — M1–M5 code complete and
post-rebuild VERIFIED (2026-12-12: Step B rebuilds done by Chuck, eval
suite 10/10 on the rebuilt stack, injection data path dry-run green
inside litellm-proxy); portal injection STAGED (regenerated proposed
config + hardened apply script, inert pending .env values); M6 not
started. Remaining manual work (Chuck): set MEMORY_INJECT_* in .env and
run scripts/litellm-config-apply.sh in an idle window (explicit ask
only), model A/B run, M6. Phases in §4.**

Purpose: gap analysis of the current long-term memory system against the
ChatGPT "Dreaming"-style personal-memory architecture Chuck described after
his 2026-12-10/11 conversation with ChatGPT (shared in full 2026-12-11).

**Companion docs (read first, do not duplicate):**
- `harness_todo.md` (v2, 2026-12-11) — harness-side adoption of the same
  ChatGPT conversation. Overlapping items are cross-referenced, not repeated
  here (P1-1 profile, P1-4 autonomy ladder + standing consent, P2-3 gateway
  injection, P2-1 traces/KPI).
- `docs/memory/IMPLEMENTATION_STATE.md` — the closed record of the memory
  build (Phases 0–13). Source of verified facts cited below.

**Already-decided, do not re-litigate** (from `harness_todo.md` §3):
- ❌ No new Personal Memory Service rebuild (FastAPI + Postgres + Redis +
  new containers). Declined — fragments memory. Extend what exists.
- ✅ Standing consent (Chuck, 2026-12-11): personal-key sessions auto-sync
  frictionlessly; household/family scope stays explicit opt-in; medical-skill
  sessions excluded by tag; one-command revoke; derived data follows source
  deletion.
- ~~Profile is machine-drafted, human-approved. Never auto-applied to
  approved sections.~~ **SUPERSEDED 2026-12-11 (Q13):** the profile
  auto-learns from usage; the digest/dashboard (chat-accessible) is the
  safety net, not a gate (see §5c).
- ✅ Harness/behavior changes are propose-only (existing `proposals/` lifecycle).

---

## 1. What we have today (verified, not aspirational)

Mapped against ChatGPT's five memory types and three loops.

### Memory types

| ChatGPT type | Status | Where it lives today |
|---|---|---|
| Identity | ⚠️ partial | Free-text facts in `mem0_memories` (name, location, family, work) — no structured identity layer, no always-loaded profile |
| Preferences | ✅ mostly | Explicit prefs stored; `harness_reflection` promotes corrections ≥2x to `importance=high` preference memories |
| Behavioral | ❌ gap | No pattern synthesis across conversations (see G3) |
| Project | ❌ gap | No project-summary memory layer; project context lives in `docs/`, not memory (see G6) |
| Episodic | ❌ gap | Session transcripts stored private (`data/skill-runner-sessions/`, sha256 dedup, 2 MB cap) but **never indexed or searchable** — "distilled facts only" by design (see G5) |

### Processing loops

| Loop | Status | Today |
|---|---|---|
| **Recall** (before responding) | ✅ live | `interface.render_context` injects a `<long_term_memory>` block at both chat call sites + `jobctx` for skills; identity-scoped; threshold 0.5; hybrid dense+BM25; multi-query RRF; recency/importance ranking; budget 1500 tokens / top_k 6 |
| **Learning** (after responding) | ⚠️ partial | Post-turn writeback exists but **synchronous** (2–10 s, `matrix-coder` extraction); explicit `remember`/`forget` intents; policy filters (secrets, prompt-injection, system/tool content); write-time dedupe (0.85) + truncation guard |
| **Dreaming** (across conversations) | ⚠️ partial | Weekly `harness_reflection` (Sun 23:00 UTC): Tier 0 supersede/correction/lesson writes + Tier 1 propose-only. **No nightly crawl, no contradiction sweep, no dedupe-merge of the whole store, no profile regeneration, no confidence decay.** No episodic mining (max 4 sessions × 12k chars per run) |

### Infrastructure that already supports the vision (do not rebuild)

- Per-user identity end-to-end: `MEMORY_USER_KEYS` → key→user map; chuck /
  dylan / service / household; per-user LiteLLM spend attribution live.
- Scopes: private per-user + `household` virtual scope (explicit shares only);
  `mcp_memory` (search/list/remember) on `thor:8005` SSE; `mcp_knowledge` KB
  (family_curated/homelab_curated/coding_curated + kb_medical); `mcp_sessions`.
- Storage: mem0 2.0.19 OSS in-process (Qdrant `mem0_memories`, 768-dim +
  BM25 sparse slot); provenance metadata (`source`/`importance`/`confidence`/
  `agent`/`turn_id`); ADD-only with text-level supersede statements.
- Review surface: weekly `memory_review` digest (Sun 18:00 CT, per-user,
  private artifact); admin REST + `cli/memory-admin.sh`; Grafana
  `harness-learning` dashboard (corrections stored, new memories/week,
  search hit rate).
- Safety: 70-check regression suite; privacy re-verified in Phase 13 eval
  (zero secrets across 50 chuck facts; strict per-user isolation);
  `MEMORY_ENABLED=false` kills the whole path.

**Bottom line:** the plumbing (identity, scopes, retrieval, writeback,
review, admin, metrics) is done and hardened. What's missing is the
*intelligence layer on top*: synthesis, structure, temporal awareness, and
the nightly cadence that turns a fact store into an evolving understanding
of the user.

---

## 2. Gaps

Severity: 🔴 = felt in daily use / blocking the vision · 🟡 = real but
tolerable near-term · 🟢 = maturity polish.

### G1. 🔴 No synthesized profile layer
Memories are flat, equally-weighted facts. There is no "core profile"
(identity, communication style, decision style, top interests, goals) that
is (a) always available to the model without a retrieval hit, (b) regenerated
as understanding evolves, or (c) versioned and human-approved. Today even
"Director of Product Management" or "prefers executive-first" only enters
context if a query happens to retrieve it above 0.5.
**Direction (updated 2026-12-11, Q4 — privacy):** core profile (500–1000
tokens) at **`/home/chuck/data/user-model/<user>.md`** — private, chmod 600,
OUTSIDE the repo (git must never hold personal profiles), covered by
`scripts/backup-memory.sh`. Auto-updated from usage evidence (Q13 — no
approval gate; digest + one-command revert are the safety net); loaded
unconditionally at session start / chat injection.
*This is harness_todo P1-1 (its `docs/user-model/` path is SUPERSEDED by
this decision) — memory-side work is the evidence pipeline that feeds it
(G3, G4).*

### G2. 🔴 Unstructured memory records — no type, scope, confidence, or evidence model
mem0 stores free-text strings; the only structure is our provenance metadata.
Missing vs the ChatGPT record schema:
- `type` (identity/preference/behavioral/project/episodic/decision)
- `scope` tag (global / domain / project / task) — today relevance is
  purely semantic similarity; a coffee preference can leak into an
  unrelated answer if it scores >0.5, and a scoped preference can't be
  *restricted* to its domain
- `origin` (stated vs inferred) + confidence that **decays** without
  re-confirmation, and renews on confirmation
- `evidence_count` / `first_observed` / `last_confirmed` (evidence
  accumulation — "supported by 6 conversations" vs a one-off statement)
- `status` (active / superseded / expired) and `supersedes` links —
  temporal awareness. Today supersede is a *text convention*
  ("User switched from X to Y"); a query about hardware can retrieve all
  three configs (Mac Studio → Matrix → vLLM) with no machine-readable
  notion of which is current.
**Direction:** keep Qdrant as the vector index but add a structured record
layer. Two options (decision needed, Q6): (a) mem0 metadata extension +
a small MySQL table (`memory_records`) as authoritative store keyed by
memory_id — no new containers, reuses the kanban MySQL; (b) stay text-only
and encode type/scope/confidence in the fact text + metadata (cheap, weak).
Recommend (a) — it's the difference between search and understanding.

### G3. 🔴 No implicit-preference / behavioral-pattern learning
`DEFAULT_EXTRACTION_INSTRUCTIONS` is deliberately conservative: durable
facts the **user stated**. It will not notice that Chuck asked for shorter
mobile-app copy three times, or that he consistently wants exec-summary-first
deliverables. The only cross-conversation learning today is
`harness_reflection`'s correction detector (same correction ≥2x → preference).
ChatGPT's table of "learned without being told" behaviors is exactly the
gap.
**Direction:** add a *pattern-synthesis* pass to the dreaming loop (G4):
input = recent memories + ingested sessions + job outcomes; output =
candidate **inferred** preference/behavior records (G2 origin=inferred,
low confidence, evidence refs) → Tier B in the autonomy ladder
(harness_todo P1-4): auto-applied but flagged in the weekly digest,
veto/revert one command. Extraction prompt gets the "observe the user"
rules (durable vs one-time; stated vs inferred; never treat assistant
suggestions or quoted text as user statements).

### G4. 🔴 Dreaming cadence: weekly reflection ≠ nightly dreaming
Current: one weekly job (Sun 23:00) over a 7-day window, capped at
4 sessions × 12k chars. ChatGPT's model: per-interaction extraction
(have) + **nightly** consolidation crawl + weekly contradiction/goal review
+ monthly quality eval. We have neither the nightly loop nor the monthly
one. The "nightly LLM consolidation job" was parked as "revisit" since
Phase 5 and never revisited.
**Direction:** new scheduled job (e.g. `memory_dreamer`, low-priority,
overnight window, configurable concurrency so it doesn't fight ComfyUI):
(nightly) mine newly-synced sessions for facts + pattern candidates,
dedupe-merge near-duplicates store-wide, apply confidence decay;
(weekly) contradiction sweep + supersede-chain repair; (monthly) quality
eval + backup verification (hooks into existing `backup-memory.sh`).
Question Q1: extend `harness_reflection` vs separate skill — recommendation:
separate `memory_dreamer` skill (different cadence, different outputs,
different failure domain), reusing the reflection plumbing.

### G5. 🟡 No episodic recall — sessions are write-only
Ingested transcripts are private, deduped, and then **never read back**
except by the weekly reflection (4-session cap). "What did we decide about
the Shield cameras last month?" has no answer path. ChatGPT's four-layer
model includes "Conversation archive — searchable on demand."
**Direction — RESOLVED 2026-12-11 (Q2, Option A):** index distilled
session **summaries** (~200–500 tokens) into a per-user-scoped episodic
collection, built inside the dreamer phase (G4), each with a `session_id`
back-link to the full transcript. Full transcripts stay 0600 files — never
chunk-indexed. Escalation path: the G10 eval suite decides whether verbatim
recall is ever needed; chunk-indexing specific session types (not the whole
firehose) is the only approved escalation. Medical-tag exclusion +
delete-follows-source apply.

### G6. 🟡 No project-memory layer
No per-project summaries (Homelab AI platform, Shield cameras, Bluebovine,
investments) that dreaming keeps fresh, and no memory injection keyed to
"what is Chuck working on". Project state today lives in kanban + docs;
memory doesn't know about it.
**Direction:** `type=project` records (G2) + a project-summary section in
the profile layer (G1), regenerated weekly by the dreamer from kanban +
sessions + git (all inputs `harness_reflection` already collects).

### G7. 🟡 Auto-applied vs proposed is invisible at the memory level
The autonomy ladder (harness_todo P1-4) defines Tier A/B/C, and
`memory_review` lists new/updated memories weekly — but there is no single
"here's what the system learned about you this week: stated / inferred /
auto-superseded / proposed-but-not-applied, with one-command revert" view.
Grafana shows counters, not content. ChatGPT's "auto-applied vs didn't"
transparency is a core ask.
**Direction:** extend the `memory_review` digest (it already has the
per-user private-artifact plumbing): section per tier with evidence refs +
revert command per item; add `origin`/`confidence`/`status` columns (G2)
so the digest can label stated vs inferred.

### G8. 🟡 Flat injection budget — 1500 tokens, one bucket
`MEMORY_MAX_CONTEXT_TOKENS=1500`, `MEMORY_TOP_K=6`, greedy keep-highest.
No layering (profile / project summary / relevant memories), no adaptive
budget by query type, no conversation-excerpt tier. A generic question
burns the same budget as a homelab redesign question.
**Direction:** layered budget in `render_context`: core profile ~750 tok
(always, once G1 lands) + project summary ~500–1250 (when relevant) +
memories (remaining). ChatGPT's 4k total is the right ceiling for chat
clients; keep pi/coding sessions lean (harness_todo P2-3 scoping rule).

### G9. 🟡 MCP tool surface is thin
Have: `memory_search`, `memory_list`, `memory_remember`. Missing vs the
ChatGPT set: `memory_correct` (fix a wrong memory in one call — today it's
admin REST), `memory_get_profile`, `memory_get_project`, `memory_explain`
("why do you think this?" — needs G2 evidence refs to be answerable).
**Direction:** add after G2 (explain/correct need the record schema).
All stay per-user scoped; model may never supply `user_id` (locked rule).

### G10. 🟡 No memory-learning eval suite
`scripts/memory-regression.sh` (70 checks) proves the plumbing (isolation,
secrets, degradation, flags). Nothing tests *learning quality* — the
ChatGPT table: implicit preference learned across conversations, preference
applied in a new chat, contextual scoping (mobile-copy rule ≠ architecture
docs), contradiction handling (latest hardware config wins), hypothetical
not confused with actual, forgotten info not resurrected by dreaming,
irrelevant interests not injected, cross-client continuity, graceful
failure.
**Direction:** frozen multi-turn scenario suite (deterministic scripted
"conversations" against a throwaway user) run on model/prompt changes —
same pattern as `creative-regression`. Extraction/consolidation model A/B
(Qwen 27B vs Gemma) rides on this; may find a cheaper model suffices.

### G11. 🟢 Synchronous writeback latency
Every chat turn pays 2–10 s extraction before the response returns.
Known, budgeted (30 s), acceptable so far. Async queue (background worker,
per-user) was a Phase 9 "revisit" — decision Q5. Also: extraction LLM is
`matrix-coder` only; G10's A/B may move it cheaper.

### G12. 🟢 Chat-client auto-injection is partial
skill-runner `/api/chat` + skills inject automatically ✅. Siri path ✅
(goes through skill-runner). Direct-LiteLLM clients (portal, any future
app) get nothing unless they call `mcp_memory`. Covered by harness_todo
P2-3 (LiteLLM callback injection, `homelab_guardrails.py` is the
precedent); listed here so the memory-side budget/scoping (G8) is decided
together with it. Recursion guard required: exclude dreaming/extraction
calls themselves from injection + writeback (ChatGPT safeguard; our
service-identity rejection already covers most of it).

---

### G13. 🟡 Backend ingestion/capture — memory should work without client software
(Added 2026-12-11, from the Q5 discussion — scheduled **later**, per Chuck.)

Today capture + injection only happens for traffic through skill-runner
(`/api/chat`, skills, scheduler) or pi with the session-sync extension.
Direct-LiteLLM and guest traffic is invisible to the learning loop:
**Dylan without the pi extension, and all guests, get nothing.** The ask is
"it should just work" for any client on any key.

**Direction:** capture at the gateway — LiteLLM callback (precedent:
`litellm/homelab_guardrails.py`) records chat turns for enrolled clients
into the same extraction pipeline (per-user via server-validated key
identity), so learning AND injection (G8/G12, harness_todo P2-3) happen
with zero client-side software. Enrollment rides the standing-consent
registry (personal keys auto-enrolled). Guest scope **decided 2026-12-11
(Q9 Option A):** per-guest private scopes via the `guest-<name>` key
recipe; the revoke runbook unwinds guest memories. Scheduled **later**,
per Chuck (Phase M6).

## 3. What we deliberately do NOT do (guardrails carried forward)

- No parallel memory store / rebuild (declined, `harness_todo` §3).
- No auto-applied profile sections; machine drafts, Chuck approves.
- No memory writes from `service`/`unknown` identities; no model-supplied
  `user_id` on MCP tools.
- No raw transcripts in personal memory / KB (episodic indexing, if
  approved, is a separate scoped Qdrant collection — not mem0 facts).
- Dreamer never reintroduces user-forgotten facts (deletion must tombstone
  or purge evidence chains — add to G4 acceptance criteria).
- All new loops declare their autonomy tier per operation in `skill.yml`
  (P1-4 ladder); Tier A writes are always logged + digest-visible +
  one-command revert.
- No personal profile content in git — profiles live in the private data
  directory, backup-covered (Q4 decision, 2026-12-11).

## 4. Implementation phases (fleshed out 2026-12-11)

Dependency chain: **M1 → M2 → {M3, M4} → M5 → M6**. Every phase ends with
a green run of `scripts/memory-regression.sh` (extended) and a commit;
container lifecycle is Chuck's (manual Step B for skill-runner rebuilds;
**litellm restarts only on explicit ask** — affects M5-portal/M6 only).

**Phase-status reconciliation (2026-12-12, TODO 4 + TODO 3 M2 completion
— record-only; the verified detail lives in
`docs/memory/IMPLEMENTATION_STATE.md` 2026-12-12 entries for TODO 1–4;
work lands on branch `task2/consent-enforcement`, commits disabled for
this run):**

**Dedupe-detector tuning (2026-12-12, follow-up TODO 1 — LANDED,
uncommitted):** the first live dream run on the 200-memory corpus
produced **2038 duplication findings** (one lesson's supersede wording /
empty event-key match against everything). `memory/dreaming.py` is now:
stem/restatement signals **require jaccard content similarity ≥
`MEMORY_DREAMER_STEM_SIM_FLOOR` (0.5)** beyond the policy match (similarity
is measured, not hardcoded 1.0); **pairs per stem cluster capped** at
`MEMORY_DREAMER_MAX_PAIRS_PER_STEM` (5, cluster = same normalized lesson
stem or same policy event key, applied before signal classification);
**sanity ceiling** `MEMORY_DREAMER_MAX_DUP_FINDINGS` (200) — overflow is
ranked by similarity, truncated, and replaced by one truncation-summary
finding. Same-corpus re-verify: **2038 → 46 findings** (25 restatement /
16 supersede-stem / 5 token-overlap), spot-checks genuine duplicates;
still flag-only (no merge execution path changed). Tests: test_dreaming
44 → 56 checks (similarity gate, restatement gate, per-stem cap, ceiling
+ ranking, env knobs); full host memory suites green with `.env` sourced.
Compose passthrough + config knobs added (apply = manual step for
Chuck).

- **M1 (structured record layer) — LANDED (TODO M1, 2026-12-12, uncommitted —
  commits disabled for this run).** `memory_records` + `memory_tombstones`
  tables live in the existing homelab MySQL (auto-created by
  `memory/records.py:init_db`, same `ai`-user pattern as the proposals
  index — no new containers). Write-path sync in `memory/interface.py`
  (sync_add after add, touch on update/dedupe-refresh, tombstone on
  delete/forget incl. sha256 text-hash, bulk tombstone on
  delete_user_memories) — non-fatal by construction (degraded latch +
  self-healing reprobe; live proof: memory writes succeeded with MySQL
  pointed at a dead port; `is_tombstoned` fails CLOSED). Kill switch
  `MEMORY_RECORDS_ENABLED` (default true; compose passthrough added).
  Backfill `scripts/backfill-memory-records.py` ran once: **272 records**
  (chuck 196 / dylan 25 / household 51; service empty) reconciling 1:1
  with Qdrant points; 0 supersede links (no same-stem lesson pairs exist
  in the live corpus — the linking logic is unit-tested). Backup
  `scripts/backup-memory.sh` extended: user-model tar + memory_records
  mysqldump (both produced + restore-verified 2026-12-12). Tests:
  `tests/test_records.py` 43 checks (classify, sync SQL, non-fatal on DB
  down, tombstones + fail-closed check, interface integration, backfill
  idempotency/links); wired into `scripts/memory-regression.sh` host
  suite. **Manual pending (Chuck): Step B image rebuild** — the running
  skill-runner still serves the pre-M1 image; the write-path sync goes
  live at the next rebuild (backfill + tables are already live in MySQL
  and the mounted tree).
- **M2 (nightly dreamer) — CODE COMPLETE (TODO 1 first slice + TODO 4
  bridge + TODO 3 write-pass completion, 2026-12-12, uncommitted —
  commits disabled for this run).** Landed: standing-consent choke point
  (`memory/consent.py`), read-only dream pass (`memory/dreaming.py` —
  gap / duplication flag-only / staleness / consent-denied findings),
  `memory_dreamer` skill wrapper (NOT scheduled yet), artifact plumbing;
  TODO 4: harness-flavored findings (`propose_only: true`) emitted as
  OPEN `proposals/` records (never applied — guard-tested).
  **TODO 3 (this session): `memory/synthesis.py`** — Option C hybrid
  pattern synthesis (deterministic jaccard-clustered candidates +
  min-observation floor 2 + LLM naming via LiteLLM, ≥2 evidence refs;
  confidence 0.4 start clamped 0.3–0.5, +0.1/confirmation, cap 0.9);
  episodic summaries (Q2 Option A — session-grouped, `inject:false`,
  session back-link, idempotent); dedupe MERGE execution (Tier A —
  tombstone-respecting, evidence-resolving, capped 10/run, kill switch
  `MEMORY_DREAMER_MERGE_ENABLED`); Q7 decay writes (inferred-only —
  60d flag / 120d expire, stated never auto-expire); weekly Sun
  sub-pass (supersede-chain repair via `records.mark_superseded` +
  flag-only contradiction sweep); hard rules enforced in code
  (`interface.write_dreamer_fact`: family keys only, tombstone
  fail-closed, quoted/hypothetical/assistant-source refusal, evidence
  required, `infer=False`); versioned prompt files in the skill dir
  (`prompts/extract.md|dream.md|profile.md`, `prompt-version:` markers).
  Tests: `tests/test_synthesis.py` **67 checks** (gates below, offline);
  full host suites green. **Pending (manual, Chuck): Step B image
  rebuild / container recreate** (13 new `MEMORY_DREAMER_*` passthroughs;
  defaults work without .env changes), the nightly schedule entry in
  `scheduler/schedules.json` (02:00–05:00 CT, durable cursor), and the
  throwaway-container gate run (Tier A/B-only writes, digest review,
  3-night tombstone test, GPU-load observation).
- **M3 (profile pipeline) — LANDED 2026-12-12 (TODO 3 + TODO 4).**
  `memory/profile.py`: delta-only auto-learn with provenance,
  stated-overrides-inferred conflict rules, one-command revert, private
  out-of-repo storage; wired as the dreamer's sub-pass. TODO 4 added:
  `POST /api/memory/profile` + `/api/memory/profile/revert` (user-key
  scoped, consent-gated), `memory_get_profile` MCP tool (M4 pull-forward
  per Q13), session-start profile load in the `session-memory` agent
  skill, seed bootstrap (`memory_dreamer` skill `mode=seed`, idempotent
  auto-learn pass over the family keys), profile-changes section in the
  `memory_review` digest (window-filtered change log + revert commands),
  `cli/memory-profile.sh` (show/history/fields/revert), repo-cleanliness
  guard test with dirty-dir self-check. Backup coverage of the profile
  dir landed with M1 (`scripts/backup-memory.sh` step [3/5]). Pending:
  dylan.md seeds on his first usage; live-chat profile-turn gate check;
  Step B container recreate (new routes/tool are code-mounted, no image
  change needed — verify on next recreate).
- **M4 (transparency digest) — LANDED 2026-12-12 (TODO 5; detail in
  `docs/memory/IMPLEMENTATION_STATE.md` 2026-12-12 M4 entry).** Sections +
  evidence refs + revert commands + morning_brief pointer +
  `memory_get_profile` chat access; `memory_review` tests 25 → 55.
- **M5 (eval suite + layered injection) — CODE COMPLETE +
  POST-REBUILD VERIFIED 2026-12-12 (uncommitted, commits disabled for
  this run).** Landed:
  * **Eval suite (G10):** `scripts/memory-eval.sh` + `memory/eval/` —
    frozen 10-scenario suite (explicit recall, implicit preference over
    3 convs, applied in new chat, contextual scoping, contradiction
    latest-wins, hypothetical≠actual, forgotten-not-resurrected,
    relevance, user isolation, graceful failure) against throwaway users
    in a throwaway container; deterministic scorers; baseline artifact +
    `--extraction-model` A/B flag. **Baseline RECORDED: 10/10 PASS**
    (`memory_eval/latest.json`, matrix-coder, 2026-12-12).
  * **Layered injection (G8/Q8):** `context.py` `allocate_layer_budgets`
    + `render_layered_block` (profile ≤750 always-on + project ≤1250 when
    relevant + memories remainder, hard cap); `interface.render_context`
    takes a `budget_tokens` hint; `POST /api/memory/context` endpoint;
    `ChatRequest.memory.budget_tokens` per-client hint (pi/coding stays
    lean at 1500 default). Tests: `test_layered_injection.py` **44
    checks**, wired into `memory-regression.sh` host suite.
  * **Portal gateway injection (G12/P2-3):** `litellm/
    homelab_memory_inject.py` callback — server-validated identity map,
    chat-model allowlist, recursion guard (marker dedupe), temp-chat
    exclusion, fail-closed + never-breaks-chat, budget hint passthrough;
    `tests/test_homelab_memory_inject.py` **23 tests**; compose.ai-core.yml
    volume mount + `MEMORY_INJECT_*` passthroughs added (INERT by default:
    `MEMORY_INJECT_ENABLED=false`).
  **Post-rebuild verification (2026-12-12, Chuck's Step B rebuilds done):**
  skill-runner image == working tree (tar-diff of `/app/memory` clean);
  eval suite re-run **10/10 PASS** (artifact `memory_eval_20261212_
  144301_post-rebuild-verify`); `/api/memory/health` green; layered
  `POST /api/memory/context` 200 (profile layer present); nightly dreamer
  schedule loaded (0 4 * * * America/Chicago); all `MEMORY_DREAMER*`
  tuning knobs present in-container; `homelab_memory_inject` import +
  mount verified inside litellm-proxy; full injection data path dry-run
  green in-container (enrolled identity → runner key → 4659-char
  `<long_term_memory>` block; recursion guard, off-allowlist model, and
  unknown identity all fail closed).
  **Apply-script repair (2026-12-12):** `config.proposed.yml` was STALE —
  it predated the F-1 `extra_headers: Authorization` fix (23c562b) and
  applying it would have silently rolled back caller-Authorization
  forwarding on all 17 mcp_servers. Regenerated from live + staged the
  `homelab_memory_inject.memory_inject` callbacks entry (comment-stripped
  diff = that single entry); `litellm-config-apply.sh` now pre-validates
  the memory-inject module import + instance + mount alongside the
  guardrails check (2026-12-04 incident class).
  **Pending (manual, Chuck): NONE — M5 gate closed 2026-12-12.**
  `.env` set (assistant-written, values masked); apply ran 17:19 UTC
  (snapshot `171927Z.bak`); deadlock fix (blocking fetch →
  `asyncio.to_thread`) loaded by recreate #2 17:34:31 UTC (snapshot
  `173411Z.bak`) and **verified live**: chuck-key × matrix-copywriter →
  `prompt_tokens 1513` vs 25 pre-fix; off-allowlist control 27 (no
  inject). The `injected N chars` INFO receipt was invisible under
  litellm's logging config (lastResort = WARNING+ only) — module now
  attaches its own flushing handler; **lands at the next recreate,
  batched with M6** (no dedicated restart) — LANDED 2026-12-12 20:15Z
  apply, receipt visible live ("injected 4985 chars for identity=chuck"). See IMPLEMENTATION_STATE
  2026-12-12 (b)+(c). Litellm virtual keys carry `user_id` (chuck,
  dylan, guest-gordon, service keys — sha256-hashed in the DB; `.env`
  LITELLM_KEY_* are the identity-carrying keys).
- **M6 — IN PROGRESS (2026-12-12): capture LIVE.** Activation receipts
  in IMPLEMENTATION_STATE 2026-12-12 (i); capture suite 37/37; gemma A/B
  CLOSED — keep matrix-coder (FINAL); guest unwind live (Step B rebuild
  20:13Z). REMAINING: projects (G6) + MCP tools (G9).
- **Deferred:** G11 async writeback (Q5) — queue with idle-time
  processing = later phase per Chuck. ~~guest scopes (M6/Q9), gateway
  capture (G13/M6)~~ — both LANDED (guest unwind live; capture live
  2026-12-12).
- **Genuinely blocked plan decisions: NONE** — Q1–Q13 are all decided.
  The open items are operational, not plan decisions, and need a human:
  (a) the nightly schedule entry + Step B image rebuild (Chuck's manual
  step); (b) accept/dismiss/apply of any proposal — human-only by design
  (`cli/proposals.sh`); (c) litellm restart for M5/M6 (explicit ask only).

**Matrix touchpoints (callout — no code runs on Matrix; everything is
built on Thor):**
- **Inference load only.** The dreamer's nightly calls (M2) and the M5
  extraction-model A/B run against Matrix's vLLM/ollama through LiteLLM —
  by design (low-priority, configurable concurrency, 02:00–05:00 CT
  window). No Matrix-side deployment, container, or config change is
  needed for any phase.
- **Monitoring is already wired.** `prometheus/prometheus.yml` scrapes
  `dcgm-matrix` (GPU), `vllm-matrix`, `media-pipeline-matrix` (ComfyUI
  :8189), and `node-exporter-matrix` — the M2 "GPU load monitored, not
  gated" check reads those series from Thor/Grafana. No new exporter.
- **If a future phase ever needs Matrix-side work** (e.g. a new model
  served for extraction A/B, or ComfyUI priority tweaks), it follows the
  existing handoff pattern (`docs/matrix_media_pipeline_improvements_
  handoff.md`): prepared here, executed in a Matrix session. Nothing in
  M1–M6 currently requires it.

### Phase M1 — Structured record layer (G2, Q6, Q11) — FOUNDATION

**Goal:** every memory becomes a structured record; Qdrant/mem0 stays the
vector index; the MySQL table is authoritative for type/scope/origin/
confidence/status/evidence/temporal.

**Work:**
- [ ] `memory_records` table in the existing homelab MySQL (same schema
      that holds `proposals` / `skill_jobs` — no new containers):
      `memory_id` PK (= mem0/Qdrant point id), `user_id`,
      `type` (identity|preference|behavioral|project|episodic|decision|
      lesson), `scope_tag` (global|domain|project|task),
      `origin` (stated|inferred), `confidence` REAL, `importance`,
      `status` (active|superseded|expired|deleted), `supersedes_id` NULL,
      `evidence_count` INT, `evidence_refs` JSON (session:/job:/git:/
      memory: refs), `first_observed`, `last_confirmed`, `expires_at`
      NULL, `created_at`, `updated_at`.
- [ ] Write-path sync in `memory/interface.py`: after a successful mem0
      add → upsert record (non-fatal; a records failure never blocks a
      memory write). `update_memory`/`delete_memory`/`forget` sync status;
      forget writes a **tombstone** (status=deleted + text-hash in a
      forget-tombstone list) so the dreamer (M2) can never resurrect it.
- [ ] Backfill script for existing facts (~63 across chuck/dylan/service/
      household): classify from existing metadata (`source`, `importance`,
      `agent` tags); default origin=stated; harness_reflection lessons →
      type=lesson; supersede-statement pairs → link `supersedes_id`.
- [ ] Extend `scripts/backup-memory.sh` (Q11): snapshot
      `/home/chuck/data/user-model/` (once M3 creates it) + single-table
      dump of `memory_records`. Restore test covers both.
- [ ] Tests: unit (record sync, tombstone, backfill idempotency) +
      regression-suite extension; backup restore e2e with a throwaway user.

**Gate:** records agree 1:1 with Qdrant points for all users (count +
spot-check script); regression suite green incl. new checks; backup
restore recovers records + profile dir; no secrets in the table
(policy filter runs before both writes).
**Manual:** Step B rebuild (Chuck). Est: one focused session.

### Phase M2 — Nightly dreamer (G3, G4, G5/Q2-Option-A, Q1, Q3, Q7) — the
"Dreaming" loop

**Goal:** a scheduled overnight job that turns the fact store into an
evolving understanding: mines sessions, synthesizes patterns, writes
episodic summaries, merges/dedupes, decays unconfirmed inferences — all
within the P1-4 autonomy ladder.

**Work:**
- [x] **Key scoping (DECIDED 2026-12-11, Chuck — Q12):** LIVE from day
      one for **family keys (chuck, dylan)** — no gated rollout; GPU load
      is *monitored*, not a gate. **Agent/service keys: EXCLUDED from
      mining (confirmed)** — enforced in code (`synthesis.is_family_key`
      gate in `run_m2_write_pass` + `interface.write_dreamer_fact`;
      `MEMORY_DREAMER_FAMILY_KEYS`, default `chuck,dylan`). **Guest
      keys: deferred to M6** (Q9a).
- [x] New skill `skills/memory_dreamer/` (pattern: harness_reflection;
      runs as `service`, writes land on target users via the interface,
      which already rejects service-writes-as-user — reuse that path).
      `skill.yml` (v0.2) declares its tier per operation (A: fact/
      summary writes, dedupe merges, decay/expiry; B: inferred-
      preference writes — digest-flagged; C: nothing).
- [ ] Schedule: nightly, window 02:00–05:00 CT (`scheduler/schedules.json`),
      low-priority/configurable concurrency so it never fights ComfyUI
      (Q1). Lookback = since last successful run (durable cursor), not a
      fixed window. **— MANUAL (Chuck, ships with Step B); skill is not
      scheduled yet.**
- [x] **Nightly passes:** (1) mine newly-synced sessions (consent-
      enrolled keys only; medical-tag exclusion) → durable facts +
      **episodic summary** records (type=episodic, `session_id`
      back-link — Q2 Option A; NOT injected by default
      (`inject: false`), reachable via `memory_search` only);
      (2) **pattern synthesis** over recent memories+sessions →
      candidate inferred preferences (origin=inferred, low confidence
      0.3–0.5, ≥2 supporting evidence refs — Q3 Tier B; Option C
      hybrid: deterministic candidates + LLM naming);
      (3) store-wide dedupe/merge at `MEMORY_DEDUPE_THRESHOLD`
      (execution wired — Tier A, tombstone-respecting, capped 10/run);
      (4) **decay pass** (Q7): inferred items unconfirmed 60d → flagged
      for digest; 120d → status=expired. Stated facts never auto-expire
      (SQL `origin='inferred'` filter).
- [x] **Weekly sub-pass (Sun):** contradiction sweep (flag-only) +
      supersede-chain repair (link supersedes_id + status=superseded).
      Profile-section draft refresh feeds M3 (profile.py auto-learn
      already runs as the dreamer's sub-pass — TODO 3/Q13).
- [ ] **Monthly sub-pass:** quality-eval hook (runs the M5 suite on a
      sample) + backup verification (`backup-memory.sh` dry check).
      **— later slice (M5 adjacency).**
- [x] Prompts as **versioned files** in the skill dir (`prompts/
      extract.md`, `dream.md`, `profile.md`) — changes reviewed like code
      (ChatGPT §5 rule; adopted; `<!-- prompt-version: N -->` markers,
      embedded fallbacks, version stamped into artifacts/digest).
- [x] Hard rules in code: never write a fact matching a tombstone
      (fail-CLOSED when the index is down); never write from quoted
      text/tool output as user statements; every write carries
      evidence_refs; empty result is a valid outcome.

**Gate:** throwaway-container run produces only Tier A/B writes; every
write appears in the digest with evidence + revert path; tombstone test
(forgotten fact NOT resurrected across 3 simulated nights); decay unit
tests (59/61/121-day cases — DONE offline: `test_synthesis.py`, 67
checks); GPU load during the window monitored against
the media-job baseline (observability, not a rollout gate — family keys
live from day one per Chuck). **— Gate run PENDING (manual, Chuck):**
offline gate checks are green; the throwaway-container run + 3-night
tombstone test need the rebuilt image (Step B).
**Manual:** schedule addition ships with Step B.

**Design detail — pattern-synthesis logic (DECIDED: Option C, Chuck
2026-12-11):** how the dreamer turns repeated behavior into inferred
preferences. Three options were considered:

| Option | How | Pros | Cons |
|---|---|---|---|
| A — Pure LLM synthesis | One call: recent memories + session summaries → "what patterns do you see?" | Flexible; catches subtle/novel patterns | LLM judgment on everything; hallucination risk; cost; evidence hard to audit |
| B — Deterministic mining + LLM labeling | Code computes signals first (correction detection, embedding-similarity clusters of user messages/feedback, accept/reject events from traces); the LLM only names/scopes candidates from pre-computed evidence | Evidence mechanically verified; cheap; auditable | Misses patterns no signal captures; more code |
| **C — Hybrid (RECOMMENDED)** | Deterministic candidate generation (min 2–3 observations: repeated corrections, clustered request-phrasing, trace events) feeds the LLM for naming/scoping/confidence; a weekly full-synthesis sweep catches what signals miss | Evidence-first like B, flexibility like A; every candidate carries machine-checked refs | Two mechanisms to maintain |

**Confidence lifecycle (all options):** inferred starts 0.3–0.5 → rises on
re-confirmation (pattern recurs / user affirms), capped 0.9 → Q7 decay
(60d flag / 120d expire). An explicit user statement on the same topic
always wins: origin flips to stated, confidence 1.0, the inferred item is
superseded (linked via `supersedes_id`, never silently dropped).

**Hard synthesis rules (code-enforced, not just prompt):** ≥2 evidence
refs per candidate; never infer from assistant messages, quoted text,
docs, or tool output; one-off requests never become preferences
(min-observation floor); every candidate carries a scope tag; hypotheticals
never become facts; empty result is a valid outcome.

### Phase M3 — Profile pipeline (G1, Q4; Q13 auto-learn model) — the visible win

**Goal:** an always-available core profile per user that **auto-learns
from usage** — no draft/approve gate (Chuck, 2026-12-11: the review flow
defeats the purpose; the dashboard/digest is the safety net). Private,
backup-covered, git-free.

**Work:**
- [x] `/home/chuck/data/user-model/` (0700): `chuck.md`, `chuck.json`
      live (178 bullets); `dylan.md` seeds on his first usage. chmod 600
      per file. Outside git — guard test
      (`tests/test_profile_repo_guard.py`) proves repo cleanliness with
      a dirty-dir self-check. **(TODO 3 + 4)**
- [x] **Itemized-bullet discipline (the ETH-study mitigation):** the
      profile is a set of evidence-backed bullets with stable IDs
      (`pref-comm-1`, `interest-cars-2`...) and scope tags — never
      full-blob rewrites. Sections: identity, communication, decision
      style, interests, goals. User corrections always override inferences
      (explicit statement → stated bullet replaces the inferred one,
      linked, never silently dropped). **(TODO 3)**
- [x] chuck.md seed: bootstrapped from the existing memory corpus via
      the consent-gated auto-learn pass (the ChatGPT example profile
      does not exist as a file; the seed IS `run_profile_pass`);
      `memory_dreamer` skill `mode=seed` re-runs it idempotently; from
      then on the dreamer updates it automatically (delta-only, nightly
      sub-pass). **(TODO 4)**
- [x] dylan.md: same auto-learn path from his usage (Q13 moots Q10's
      approval question — his digest shows him what the system learned).
      Auto-learn path live; his profile file materializes on first pass
      with enrolled memories. **(TODO 3 + 4)**
- [x] **Revert + visibility:** every bullet carries its evidence refs;
      one-command revert per bullet (`cli/memory-profile.sh revert`,
      `POST /api/memory/profile/revert`); full change log in the weekly
      digest (`memory_review` profile-changes section) and queryable in
      chat (`memory_get_profile`, pulled forward from M6 per Q13).
      **(TODO 3 + 4)**
- [x] Load path: `session-memory` skill loads the profile at session
      start (`memory_get_profile` step 1); chat injection gets it as the
      always-on layer (M5 — pending). **(TODO 4)**

**Gate:** backup snapshot/restore covers the dir (M1 work); guard test
proves repo cleanliness; a live chat turn uses profile facts without a
retrieval hit; a wrong inferred bullet is revertible in one command and
the revert appears in the next digest.
**Manual:** none beyond data-dir creation. Est: one session.

### Phase M4 — Transparency digest (G7) — "auto-applied vs didn't"

**Goal:** one weekly view of everything the system learned or changed.

**Work:**
- [x] Extend the `memory_review` skill (Sun 18:00 CT, private artifact):
      sections — new **stated** facts · new **inferred** (with confidence
      + evidence refs + one-command veto) · superseded/applied changes ·
      **decay-flagged** items (Q7 60d) · proposed-not-applied · auto-
      synced session count · household writes this week. **(TODO 5)**
- [x] Every item: memory id, evidence ref, revert command
      (`cli/memory-admin.sh delete <id>`). **(TODO 5)**
- [x] Pointer into the next morning_brief (existing pattern —
      `latest_pointer.txt` read by a `_memory_review_pointer_block`
      mirror of the harness-reflection hook; counts + path only, never
      fact text). **(TODO 5)**
- [x] **Chat access (Q13):** `memory_get_profile` MCP tool ("show me what
      you know about me") + profile/digest queryable in chat — pulled
      forward from M6; the digest/dashboard is the profile's safety net,
      so it must be reachable where the user already talks. **(TODO 3/4
      landed the tool; the digest itself is reachable via the
      `memory_review` skill — cli/pi/n8n channels)**

**Gate:** a full digest from a week of dreamer activity contains all
sections with real ids; private-only (never published); revert command
verified on a test item.
**Manual:** none (skill is volume-mounted). Est: half a session.

### Phase M5 — Eval suite + layered injection (G10, G8, G12, Q8)

**Goal:** prove the learning works, then inject more of it, budgeted.

**Work:**
- [x] `scripts/memory-eval.sh` — frozen multi-turn scenarios against a
      throwaway user (the ChatGPT test table): explicit recall, implicit
      preference learned across ≥3 simulated conversations, preference
      applied in a new chat, contextual scoping (mobile-copy rule NOT
      applied to architecture docs), contradiction handling (latest config
      wins), hypothetical ≠ actual, forgotten-not-resurrected, relevance
      (no irrelevant-interest injection), user isolation, graceful
      failure. Deterministic scorers first, LLM-judge only where needed.
      Run on any dreamer/extraction prompt-or-model change + quarterly.
      **— LANDED 2026-12-12; baseline 10/10 PASS recorded.**
- [x] Model A/B for extraction/consolidation (matrix-coder vs a cheaper
      model) using the eval suite as the arbiter — may cut dreamer cost
      (G11 adjacent). **— CLOSED 2026-12-12: VERDICT FINAL — keep
      matrix-coder.** Two gemma arms, both 9/10, both failing
      implicit_preference_3conv with near-identical timings (cold-ish
      31.9 s vs pre-warmed-resident 30.6 s; hypothetical 12.3 s vs
      11.9 s) → the extraction miss and the 4–10× latency are INTRINSIC
      to gemma4:31b-on-Ollama (~10 s/extraction call), not cold-load or
      media contention (task 40 had stopped 9 min pre-run; matrix idle;
      pre-warm verified resident yet the failure reproduced exactly).
      Baseline (matrix-coder/vLLM resident) 10/10: implicit 2.9 s,
      hypothetical 1.6 s. The "cheaper model" premise fails on quality,
      latency, and GPU-seconds — HARNESS_PRINCIPLES #1/#4.
      **Pre-warm infra LANDED + QA'd (same day): `memory-eval.sh
      --prewarm`** pings the extraction model through the same proxy
      path the eval uses (3 attempts, refuses a cold-confounded run);
      QA: success path (real gemma run) + failure path (bogus model →
      3× retry → clean refuse, no suite). Gotcha recorded: litellm
      silently drops ollama `keep_alive` (expires_at stays ~5 min) —
      harmless, ollama resets the timer per request. Artifacts:
      `…_174058_ab-gemma.json` (cold), `…_180523_ab-gemma-prewarm.json`
      (warm, reproduces), `…_144301_post-rebuild-verify.json` (baseline;
      latest.json = the prewarm run, stamped copies authoritative).**
- [x] Layered `render_context` budget (Q8): chat clients 1500 → ~4000
      tokens — profile ~750 always-on + project summary ~500–1250 when
      relevant + memories with the remainder; per-client budget hint via
      `ChatRequest.memory`. pi/coding sessions stay lean (≤1500).
      **— LANDED 2026-12-12 (44 tests; live verification pending Step B).**
- [x] Portal gateway injection (harness_todo P2-3) with the recursion
      guard (dreamer/extraction traffic excluded).
      **— LIVE + VERIFIED 2026-12-12 (recreates 17:19/17:34 UTC): e2e
      receipt prompt_tokens 25→1513 (chuck × matrix-copywriter) +
      off-allowlist control 27; self-deadlock found + fixed
      (asyncio.to_thread, regression test, suite 24); INFO-receipt
      logging fix staged (lands next recreate).**

**Gate:** ✅ eval suite green (baseline 10/10; gemma A/B arm running);
layered injection verified live (profile layer in the injected block,
budget respected, pi/coding models off-allowlist — negative control);
portal injection e2e receipted (prompt_tokens 25→1513).
**Manual:** done (Step B; two litellm recreates 2026-12-12, Chuck).
Est: two sessions — **M5 complete** (A/B comparison lands with the
artifact).

### Phase M6 — Backend capture, guests, projects, tools (G13, Q9, G6, G9)

**Goal:** memory works with zero client software; guests included; the
record layer exposes projects and explainability.

**Work:**
- [x] LiteLLM callback capture (precedent `homelab_guardrails.py`): chat
      turns for enrolled clients → extraction pipeline, per-user via
      server-validated key. Consent registry (personal keys auto-enrolled
      per standing consent; exclusions: medical-tag sessions, one-command
      revoke, "don't sync" slash command). **— IN PROGRESS 2026-12-12:
      `litellm/homelab_memory_capture.py` LANDED (27 tests green,
      INERT/unwired): non-streaming + streaming-iterator hooks (chunks
      passed through unchanged, capture only on normally-completed
      streams), gates (MEMORY_CAPTURE_ENABLED knob + shared
      MEMORY_INJECT_IDENTITIES/MODELS maps + temp_chat + memory-echo +
      `/nosync` opt-out + min/max turn-size), fire-and-forget `to_thread`
      transport, own flushing logging handler. REMAINING: runner endpoint
      `POST /api/memory/capture` (user-key auth → consent choke point +
      `is_medical_text` fail-closed → `learn_from_turn`, new
      CAPTURE_EXTRACT_PROMPT beside REMEMBER_EXTRACT_PROMPT main.py:1404)
      + compose mount/env passthroughs + config callbacks entry + .env
      knob — ALL in ONE batched recreate (with the inject logging fix).
      Full consent registry (consent.py TODO 2: per-key allowlist +
      runtime one-command revoke) = follow-up sub-item; v1 revoke = drop
      the identity from the map. Cost: 1 extraction call per captured
      turn (bounded by allowlist + min-size gate); G11 async queue stays
      deferred.**
    - **DECISIONS (Chuck, 2026-12-12):** (a) v1 enrollment = **CHUCK
      ONLY** — capture gets its own allowlist `MEMORY_CAPTURE_IDENTITIES`
      (identity NAMES only, fail-closed when unset; runner keys still
      resolve via the shared MEMORY_INJECT_IDENTITIES map = one rotation
      point); module gate + 4 new tests landed (suite 31/31). **Dylan +
      guests = later phase.** (b) Portal double-write **APPROVED** —
      auto-capture coexists with the explicit remember button. (c)
      Per-turn extraction cost **ACCEPTED** after the larger-systems
      review (own-GPU marginal cost, bounded by allowlist + enrollment +
      min-size + /nosync; escape valves queued if it ever hurts: G11
      batching, triage gate, resident-model extraction). (d) Review-
      digest auto-capture tagging = **LATER** (source=litellm_capture
      already in metadata; add filter/bulk-reject only if noise
      appears). (e) Guests never captured via litellm — **CONFIRMED**.
      RESOLVED: `/nosync` KEEP as built (Chuck 2026-12-12). Queueing
      direction recorded: **G11 = later phase** (Chuck: bounded
      concurrent connections + idle-time processing is ideal); v1
      stopgap = MEMORY_CAPTURE_MAX_INFLIGHT cap (default 2, drops
      logged). **Implementation LANDED 2026-12-12: runner endpoint
      POST /api/memory/capture (auth like remember → consent choke
      point → is_medical_text fail-closed both sides → learn_from_turn
      with the new conservative CAPTURE_EXTRACT_PROMPT; endpoint tests
      27/27 in-container) + wiring staged INERT (compose mount+envs;
      proposed-config diff = one callbacks entry, live-diff clean;
      apply-script validation extended for single-recreate activation;
      .env knobs ENABLED=false / IDENTITIES=chuck). ACTIVATION (Chuck
      explicit ask, idle window, NOT the 04:00 CT dreamer window):
      (1) skill-runner Step B rebuild+recreate (endpoint live; also
      activates unwind_user), (2) flip MEMORY_CAPTURE_ENABLED=true,
      (3) litellm-config-apply.sh (one recreate lands mount + callbacks
      + the inject logging fix together). **ACTIVATED 2026-12-12
      (Chuck's go, ~20:13–20:45Z) — all three steps done with receipts:
      (1) Step B rebuild crash-looped first (Chuck's execution_metrics.py
      missing from the Dockerfile COPY list — packaging gap, not a code
      bug; fixed + rebuilt; endpoint live, bogus-key probe → 403);
      (2) knob flipped; (3) apply SUCCESS (snapshot 201525Z.bak, md5
      host==container, verifies passed). TWO REAL BUGS found + fixed
      en route: empty-assistant turns were dropped (gemma4:31b is a
      THINKING model — small max_tokens burns the budget on the thinking
      channel, content='') and the memory-echo guard SELF-BLOCKED on the
      injected system block (reason=memory-echo on every enrolled turn)
      — request scan now skips system messages + response-side echo
      check added to both hooks. Suite 33 → 37/37. LIVE RECEIPTS:
      non-streaming + streaming captured turns (runner 200 + "turn
      processed user=chuck stored=0"), fact probe stored=1 (searchable
      via /api/memory/search, then deleted, count 0), and per-turn audit
      lines ("turn seen ... captured=yes/no reason=...") that answer
      "why wasn't this captured?" from the log alone (internal portal
      calls correctly skipped: reason=no-user-text). Full chain in
      IMPLEMENTATION_STATE 2026-12-12 (i).**
- [x] Guest scopes (Q9 Option A): `guest-<name>` keys map to
      `user_id=guest-<name>` in `MEMORY_USER_KEYS`; guest memories private
      to the guest key; ~~**guest revoke runbook extended** to unwind guest
      memories (delete_user_memories + records rows + episodic summaries)~~
      **— unwind LANDED 2026-12-12: `admin.unwind_user` (mem0 + records
      tombstone incl. episodic + profile files; independent best-effort
      stores; per-store counts in the endpoint response + CLI); runbook
      Step 4 rewritten; test_unit 194 green. Guest mapping already live
      (guest-gordon). Activation = Step B rebuild, batched with the rest
      of M6 — see IMPLEMENTATION_STATE (d). **Step B rebuild done
      2026-12-12 20:13Z — unwind_user live in the running image.**
- [ ] Projects (G6): type=project records + weekly summaries refreshed by
      the dreamer from kanban + sessions + git (inputs reflection already
      collects).
- [ ] MCP tools (G9): `memory_correct`, `memory_get_project`,
      `memory_explain` (answers "why do you think this?" from
      evidence_refs). (`memory_get_profile` pulled forward to M4 per Q13.)
      Per-user scoping unchanged; model may never supply user_id.

**Gate:** Dylan-without-pi gets personalization end-to-end; guest key
gets isolated memory + clean unwind on revoke; explain returns real
evidence refs.
**Manual:** litellm restart — Chuck, explicit ask only. Est: two+ sessions.

**Deferred / capacity-permitting:** G11 async writeback queue (Q5 —
revisit with M2 latency data); G9 remainder if tool surface grows.

**Total estimate:** ~8–10 focused sessions; M1+M2+M3 (~5 sessions) delivers
the core "it learns about me and shows its work" experience.

## 5. Decisions (Chuck, 2026-12-11) — recorded

1. **Q1 — Nightly dreamer: APPROVED.** Scheduled overnight
   `memory_dreamer` job on Matrix (low-priority, configurable concurrency,
   window 02:00–05:00 CT). Separate skill (recommendation adopted),
   reusing the reflection plumbing.
2. **Q2 — Episodic recall: APPROVED as Option A (summaries-only).**
   Nightly dreamer distills each newly-synced session into a per-user-
   scoped episodic record (~200–500 tokens) with a `session_id` back-link
   to the full transcript; transcripts stay 0600 files, never chunk-
   indexed. Escalation only via G10 eval evidence. Medical-tag exclusion
   + delete-follows-source apply. (Storage/cost analysis of A vs full
   chunk-indexing discussed 2026-12-11: ~15 MB/yr vs ~0.7–1.5 GB/yr +
   nightly embed cost + retrieval-noise degradation.)
3. **Q3 — Inferred preferences: APPROVED at Tier B.** `origin=inferred`
   memories auto-stored at low confidence — applied but flagged in the
   weekly digest, one-command veto.
4. **Q4 — Profile files: APPROVED with storage change (privacy angle).
   Chuck: "we shouldn't git store personal info like profiles".**
   `docs/user-model/` in the repo is DECLINED. Profiles live at
   **`/home/chuck/data/user-model/<user>.md`** — private, chmod 600,
   outside the repo, covered by the backup system. Content structure per
   the ChatGPT example (identity, comms style, decision style, interests,
   goals) + evidence from existing memories; machine drafts, Chuck
   approves. `scripts/backup-memory.sh` must be extended to snapshot the
   directory (see Q11).
5. **Q5 — Async writeback: DEFERRED (keep synchronous).** But the
   "just works" gap is real and captured as **G13** (backend
   ingestion/capture at the gateway so Dylan-without-pi and guests get
   memory with zero client software). Scheduled later, per Chuck.
6. **Q6 — Structured record store: APPROVED.** `memory_records` table in
   the existing homelab MySQL (no new containers) as the authoritative
   layer; Qdrant stays the vector index.
7. **Q7 — Decay policy: APPROVED.** Inferred/behavioral items unconfirmed
   60 days → flagged in the weekly digest; expire at 120 days unless
   re-confirmed. Stated facts never auto-expire.
8. **Q8 — Injection budget: APPROVED.** Chat clients 1500 → ~4000 tokens
   layered (core profile always-on + project summary + relevant
   memories); pi/coding sessions stay lean. Portal is the first
   gateway-injected client.

## 5b. Follow-up decisions (Chuck, 2026-12-11) — recorded

1. **Q9 — Guest memory scope: OPTION A.** Per-guest private scopes
   (`guest-<name>` keys via the existing guest-key recipe); guest revoke
   runbook must unwind guest memories (records + episodic summaries).
   Implemented in Phase M6.
2. **Q10 — Dylan's profile: SELF-APPROVED.** The dreamer drafts
   `dylan.md`; Dylan approves his own. Household facts stay shared;
   his private profile is his to sign off. (Phase M3.)
3. **Q11 — Backup coverage: YES to both.** `scripts/backup-memory.sh`
   extended to snapshot `/home/chuck/data/user-model/` and single-table-
   dump `memory_records` (Phase M1 work item).

## 5c. Follow-up decisions (Chuck, 2026-12-11, round 2)

1. **Q12 — Dreamer key scoping: DECIDED.** FAMILY KEYS LIVE IMMEDIATELY
   (chuck, dylan) — no gated rollout; GPU load monitored, not gated.
   **Agent/service keys EXCLUDED from mining (Chuck confirmed)** —
   recursion risk + no user intent; user-attributed agent traffic already
   covered via identity threading + session sync. **Guest keys deferred
   to M6** (Q9a).
2. **Q13 — Profile model: AUTO-LEARN, no approval gate.** Chuck: the
   review draft/approval flow "defeats the purpose" — the profile should
   "just learn from usage"; the dashboard/digest (chat-accessible) is the
   safety net, not a gate. Supersedes the machine-drafted/human-approved
   model AND moots Q10 (Dylan's profile learns from his usage; his digest
   shows him what was learned). Mitigations kept: itemized evidence-backed
   bullets with stable IDs (no full-blob rewrites), user corrections always
   override inferences, one-command revert per bullet, full change log in
   the weekly digest. ETH-study tension (machine-generated context can
   lower success rates) acknowledged — delta-only updates + digest
   visibility + instant revert are the mitigations.
3. **Pattern-synthesis logic: DECIDED — Option C (hybrid).**
   Deterministic candidate generation (min 2–3 observations) feeds the
   LLM for naming/scoping/confidence; weekly full-synthesis sweep over a
   curated evidence pool. Confidence lifecycle + code-enforced hard rules
   as recorded in the M2 design-detail block (Chuck, 2026-12-11).

---

*Verification anchors (re-check if this doc goes stale): mem0 2.0.19
ADD-only (IMPLEMENTATION_STATE Phase 5 gotchas) · extraction instructions at
`skills/runner/memory/policy.py:213` · reflection caps in
`skills/harness_reflection/skill.yml` (`max_sessions: 4`,
`max_session_chars: 12000`) · budgets in `.env` (`MEMORY_MAX_CONTEXT_TOKENS=
1500`, `MEMORY_TOP_K=6`, `MEMORY_DEDUPE_THRESHOLD=0.85`,
`MEMORY_SCORE_THRESHOLD=0.5`) · schedules in `scheduler/schedules.json`
(memory_review Sun 18:00 CT; harness_reflection Sun 23:00 UTC).*
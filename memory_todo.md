# Memory TODO — Personal Memory / "Dreaming" Gap Analysis

Date: 2026-12-11 · Status: **PLAN READY — all questions decided (Q1–Q13, §5/§5b/§5c); synthesis = Option C; agent keys excluded. Implementation ON HOLD until Chuck green-lights (2026-12-11: "now is not a good time"). Phases in §4.**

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

**Phase-status reconciliation (2026-12-12, TODO 4 — record-only; the
verified detail lives in `docs/memory/IMPLEMENTATION_STATE.md` 2026-12-12
entries for TODO 1–4; work lands on branch `task2/consent-enforcement`,
commits disabled for this run):**

- **M1 (structured record layer) — NOT STARTED.** No `memory_records`
  table, no record-sync write path, no backfill in the tree. Origin-aware
  decay and structured evidence refs wait on M1 by design.
- **M2 (nightly dreamer) — PARTIAL: first slice landed (TODO 1) +
  propose-only bridge (TODO 4).** Landed: standing-consent choke point
  (`memory/consent.py`), read-only dream pass (`memory/dreaming.py` —
  gap / duplication flag-only / staleness / consent-denied findings),
  `memory_dreamer` skill wrapper (NOT scheduled yet), artifact plumbing;
  TODO 4: harness-flavored findings (`propose_only: true` —
  capture-coverage and dedupe-detection gaps) are emitted as OPEN
  `proposals/` records via `memory/proposal_bridge.py` (markdown file +
  best-effort DB row; NEVER applied — guard-tested,
  `tests/test_propose_only_guard.py`). Pending: LLM pattern synthesis
  (Option C), episodic summaries (Q2 Option A), dedupe MERGE execution +
  confidence-decay writes, nightly schedule entry, Step B rebuild.
- **M3 (profile pipeline) — PARTIAL: auto-learn core landed (TODO 3 /
  Q13).** `memory/profile.py`: delta-only auto-learn with provenance,
  stated-overrides-inferred conflict rules, one-command revert, private
  out-of-repo storage; wired as the dreamer's sub-pass. Pending: chuck.md
  seed bootstrap, session-start load, `memory_get_profile` (M4
  pull-forward), backup coverage of the profile dir, repo-cleanliness
  guard test, M4 digest section, CLI revert wrapper.
- **M4 / M5 / M6 — NOT STARTED.**
- **Deferred (per plan, unchanged):** G11 async writeback (Q5), guest
  scopes (M6/Q9), gateway capture (G13/M6).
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
- [ ] **Key scoping (DECIDED 2026-12-11, Chuck — Q12):** LIVE from day
      one for **family keys (chuck, dylan)** — no gated rollout; GPU load
      is *monitored*, not a gate. **Agent/service keys: EXCLUDED from
      mining (confirmed)** — agent traffic carries no user intent, and
      mining it risks recursive self-learning (the system extracting
      "preferences" from its own output); user-attributed agent work is
      already covered via LiteLLM identity threading + session sync, so
      nothing is lost. **Guest keys: deferred to M6** (Q9a).
- [ ] New skill `skills/memory_dreamer/` (pattern: harness_reflection;
      runs as `service`, writes land on target users via the interface,
      which already rejects service-writes-as-user — reuse that path).
      `skill.yml` declares its tier per operation (A: fact/summary writes,
      dedupe merges, decay/expiry; B: inferred-preference writes —
      digest-flagged; C: nothing).
- [ ] Schedule: nightly, window 02:00–05:00 CT (`scheduler/schedules.json`),
      low-priority/configurable concurrency so it never fights ComfyUI
      (Q1). Lookback = since last successful run (durable cursor), not a
      fixed window.
- [ ] **Nightly passes:** (1) mine newly-synced sessions (consent-
      enrolled keys only; medical-tag exclusion) → durable facts +
      **episodic summary** records (type=episodic, `session_id`
      back-link, ~200–500 tok — Q2 Option A; NOT injected by default,
      reachable via `memory_search` only); (2) **pattern synthesis** over
      recent memories+sessions → candidate inferred preferences
      (origin=inferred, low confidence, ≥2 supporting evidence refs —
      Q3 Tier B); (3) store-wide dedupe/merge at `MEMORY_DEDUPE_THRESHOLD`
      (reuse write-time dedupe logic); (4) **decay pass** (Q7): inferred
      items unconfirmed 60d → flagged for digest; 120d → status=expired.
      Stated facts never auto-expire.
- [ ] **Weekly sub-pass (Sun):** contradiction sweep + supersede-chain
      repair (resolve which statement is current; link supersedes_id);
      profile-section draft refresh (feeds M3).
- [ ] **Monthly sub-pass:** quality-eval hook (runs the M5 suite on a
      sample) + backup verification (`backup-memory.sh` dry check).
- [ ] Prompts as **versioned files** in the skill dir (`prompts/
      extract.md`, `dream.md`, `profile.md`) — changes reviewed like code
      (ChatGPT §5 rule; adopted).
- [ ] Hard rules in code: never write a fact matching a tombstone; never
      write from quoted text/tool output as user statements; every write
      carries evidence_refs; empty result is a valid outcome.

**Gate:** throwaway-container run produces only Tier A/B writes; every
write appears in the digest with evidence + revert path; tombstone test
(forgotten fact NOT resurrected across 3 simulated nights); decay unit
tests (59/61/121-day cases); GPU load during the window monitored against
the media-job baseline (observability, not a rollout gate — family keys
live from day one per Chuck).
**Manual:** schedule addition ships with Step B. Est: two sessions.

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
- [ ] `/home/chuck/data/user-model/` (0700): `chuck.md`, `dylan.md`.
      chmod 600 per file. **Outside git — guard test that no profile
      content pattern lands in the repo.**
- [ ] **Itemized-bullet discipline (the ETH-study mitigation):** the
      profile is a set of evidence-backed bullets with stable IDs
      (`pref-comm-1`, `interest-cars-2`...) and scope tags — never
      full-blob rewrites. Sections: identity, communication, decision
      style, interests, goals. User corrections always override inferences
      (explicit statement → stated bullet replaces the inferred one,
      linked, never silently dropped).
- [ ] chuck.md seed: bootstrapped from the ChatGPT example profile +
      evidence from the existing ~50 memories; from then on the dreamer
      updates it automatically (delta-only, weekly sub-pass).
- [ ] dylan.md: same auto-learn path from his usage (Q13 moots Q10's
      approval question — his digest shows him what the system learned).
- [ ] **Revert + visibility:** every bullet carries its evidence refs;
      one-command revert per bullet; full change log in the weekly digest
      (M4) and queryable in chat (`memory_get_profile`, pulled forward
      from M6).
- [ ] Load path: `session-memory` skill loads the profile at session
      start; chat injection gets it as the always-on layer (M5).

**Gate:** backup snapshot/restore covers the dir (M1 work); guard test
proves repo cleanliness; a live chat turn uses profile facts without a
retrieval hit; a wrong inferred bullet is revertible in one command and
the revert appears in the next digest.
**Manual:** none beyond data-dir creation. Est: one session.

### Phase M4 — Transparency digest (G7) — "auto-applied vs didn't"

**Goal:** one weekly view of everything the system learned or changed.

**Work:**
- [ ] Extend the `memory_review` skill (Sun 18:00 CT, private artifact):
      sections — new **stated** facts · new **inferred** (with confidence
      + evidence refs + one-command veto) · superseded/applied changes ·
      **decay-flagged** items (Q7 60d) · proposed-not-applied · auto-
      synced session count · household writes this week.
- [ ] Every item: memory id, evidence ref, revert command
      (`cli/memory-admin.sh delete <id>`).
- [ ] Pointer into the next morning_brief (existing pattern).
- [ ] **Chat access (Q13):** `memory_get_profile` MCP tool ("show me what
      you know about me") + profile/digest queryable in chat — pulled
      forward from M6; the digest/dashboard is the profile's safety net,
      so it must be reachable where the user already talks.

**Gate:** a full digest from a week of dreamer activity contains all
sections with real ids; private-only (never published); revert command
verified on a test item.
**Manual:** none (skill is volume-mounted). Est: half a session.

### Phase M5 — Eval suite + layered injection (G10, G8, G12, Q8)

**Goal:** prove the learning works, then inject more of it, budgeted.

**Work:**
- [ ] `scripts/memory-eval.sh` — frozen multi-turn scenarios against a
      throwaway user (the ChatGPT test table): explicit recall, implicit
      preference learned across ≥3 simulated conversations, preference
      applied in a new chat, contextual scoping (mobile-copy rule NOT
      applied to architecture docs), contradiction handling (latest config
      wins), hypothetical ≠ actual, forgotten-not-resurrected, relevance
      (no irrelevant-interest injection), user isolation, graceful
      failure. Deterministic scorers first, LLM-judge only where needed.
      Run on any dreamer/extraction prompt-or-model change + quarterly.
- [ ] Model A/B for extraction/consolidation (matrix-coder vs a cheaper
      model) using the eval suite as the arbiter — may cut dreamer cost
      (G11 adjacent).
- [ ] Layered `render_context` budget (Q8): chat clients 1500 → ~4000
      tokens — profile ~750 always-on + project summary ~500–1250 when
      relevant + memories with the remainder; per-client budget hint via
      `ChatRequest.memory`. pi/coding sessions stay lean (≤1500).
- [ ] Portal gateway injection (harness_todo P2-3) with the recursion
      guard (dreamer/extraction traffic excluded).

**Gate:** eval suite green on the current config (baseline recorded);
layered injection verified live (profile facts used without retrieval
hit; budget respected; pi lean); portal injection e2e.
**Manual:** Step B for render_context; **litellm restart for portal
injection — Chuck runs it, explicit ask only.** Est: two sessions.

### Phase M6 — Backend capture, guests, projects, tools (G13, Q9, G6, G9)

**Goal:** memory works with zero client software; guests included; the
record layer exposes projects and explainability.

**Work:**
- [ ] LiteLLM callback capture (precedent `homelab_guardrails.py`): chat
      turns for enrolled clients → extraction pipeline, per-user via
      server-validated key. Consent registry (personal keys auto-enrolled
      per standing consent; exclusions: medical-tag sessions, one-command
      revoke, "don't sync" slash command).
- [ ] Guest scopes (Q9 Option A): `guest-<name>` keys map to
      `user_id=guest-<name>` in `MEMORY_USER_KEYS`; guest memories private
      to the guest key; **guest revoke runbook extended** to unwind guest
      memories (delete_user_memories + records rows + episodic summaries).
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
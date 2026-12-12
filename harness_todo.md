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
- [ ] **Artifact baselines (P0a):** preserve Chuck's best past outputs —
      song, comic, infographic, presentation, research brief, video — as the
      quality baseline, with their workflow configs/prompts/seeds where
      applicable. These define "good" for each creative capability.
- [ ] **Task evals (P0b):** 20–50 frozen tasks mined from real failures
      (ingested sessions, skill_jobs friction, kanban friction logs), each
      with a deterministic scorer where possible; LLM-judge only where
      unavoidable. Stochastic media: multiple samples per run, never one
      lucky generation.
- [ ] **Comparison protocol:** any proposed harness change runs the suite
      against current-config vs proposed-config, model fixed, one change at
      a time. Result recorded in the proposal file before accept/dismiss.
- [ ] **Ablation pass (quarterly):** the same suite is what licenses removal
      of a skill/tool/guard — removal proposals need eval evidence + human
      approval (Principle 2). Never remove on "it looks unused".
- [ ] Fold into the proposal template: required `## Eval` section
      (target case, before/after scores) filled by `harness_reflection`
      when a matching case exists.

**Sources:** Self-Harness (arXiv 2606.09498) held-in/held-out validation;
marmelab "Test/Eval Your Harness" (two-sided tests, ablation); ChatGPT
golden-suite + regression-comparison sections.

### P0-2. Preserve and version what works 🔴

- [ ] Production skills/prompts/workflows already in git — keep it; ensure
      any dreamer/proposer output lands as a **candidate branch or
      `proposals/` entry**, never a direct edit (already true for proposals;
      extend explicitly to skill-body edits).
- [ ] Retain successful artifact + workflow-config pairs (with P0-1a) so a
      "successful example" is retrievable as few-shot context per skill.

### P1-1. User model: synthesized profile + steering gate 🔴

**The "knows what I like and steers me" ask.** Today: preference facts exist
in `mcp_memory` (corrections ≥2x → preference memories) but there is no
synthesized profile view, no session-start load of a curated model of Chuck,
and no behavior that pushes back on a wrong-direction ask.

**Do:**
- [ ] **Two-layer profile** (merges my v1 playbook idea with ChatGPT's
      generated-profile idea, keeping the ETH-study safeguard —
      machine-generated context *hurts*, human-written helps ~4%):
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
- [ ] **Session-start load:** extend `session-memory` (or thin
      `user-model` skill) to load the core profile + relevant scoped bullets
      at the first substantive request, with provenance ("per pref-comm-1").
- [ ] **Promotion pipeline:** `harness_reflection` proposes candidate bullets
      from repeated corrections/accepted steers (≥2–3 occurrences, with
      evidence refs); Chuck adds them. Same lifecycle as proposals.
- [ ] **Per-user:** son (and other family users) get their own profile file;
      household vs private scope rules from `memory-conventions` apply
      unchanged. Shared procedural lessons (P1-2) are the thing that *is*
      shared.
- [ ] **Decay:** monthly-org-review flags bullets untouched 90+ days;
      expiry condition per bullet.

### P1-2. Procedural memory: skill-scoped lessons 🔴 (new in v2)

**Gap:** `harness_reflection` writes friction lessons into *personal* memory.
Execution knowledge ("how to make a good comic") is currently either baked
into SKILL.md by hand or lost. It also leaks: your aesthetic preferences
shouldn't ride along on a shared skill lesson.

**Do:**
- [ ] Lesson store: `mcp_knowledge` facts (or a small table) keyed by skill,
      schema: `skill / category / observation / recommendation / scope
      (shared|private) / status (candidate|validated) / evidence (success +
      failure run refs)`.
- [ ] `harness_reflection` split: personal-preference signals → user profile
      pipeline (P1-1); execution signals → skill-scoped lesson candidates.
      A validated shared lesson may become a SKILL.md edit **proposal**
      (P0-2 path: candidate, eval-checked, human-applied).
- [ ] Seed from existing archives: kanban friction logs, media-film handoff
      docs, creative-regression findings.

### P1-3. Context diet: prune context, not capabilities 🔴 (revised in v2)

**v1 said "cut the surface"; the correction is right** — the garage rule: you
don't throw away the torque wrench because it's rarely used; you don't put
every tool on the workbench every time. 173 tools + ~40 injected skill
descriptions is still too much *in-context*, but the fix is disclosure and
scoping, not deletion. (Vercel/Microsoft results are about per-request tool
count, which is exactly what scoping fixes.)

**Do:**
- [ ] **Measure** (needs P2-1): which skills fire, which MCP servers get
      called from which project dir, over 30 days.
- [ ] **Scope MCP servers per context:** a session in `~/homelab` shouldn't
      carry office-admin/roadtrip/media surfaces. LiteLLM per-key/per-model
      tool allowlists or pi project config.
- [ ] **Tighten injected descriptions:** audit the ~40 litellm skill
      descriptions + 73 agent-skill descriptions for overlap; merge families
      (digest-*, review triad) behind router skills so the always-visible
      catalog shrinks while capability count stays flat or grows.
- [ ] **Root context file = ~100-line table of contents** (OpenAI lesson:
      "when everything is important, nothing is"; "graveyard of stale rules").
- [ ] **Deletion only via P0-1 ablation evidence + approval** (Principles
      2 & 4). "Never fired in 60 days" is a *proposal trigger*, not a
      removal warrant.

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

- [ ] **Gateway side (free, immediate):** LiteLLM's prometheus callback
      already exports per-key/per-model token usage — query first-request
      `prompt_tokens` per client as the baseline. No new code.
- [ ] **Client-side breakdown (pi):** small pi extension/hook logging
      first-turn composition to `metrics.jsonl` (rides P2-1): system-prompt
      tokens · tool-definition tokens (count + total) · skill-catalog
      description tokens · injected memory-block tokens · root-context-file
      tokens. One line per session at start.
- [ ] **Chat side:** skill-runner logs total pre-user token estimate per
      request (memory-block instrumentation exists; extend it).
- [ ] **Deliverable — context budget report:** client × component × tokens
      (first turn) table + Grafana panel + weekly refresh (morning-brief
      pointer). Sets evidence-based per-client budgets (pi lean; chat has
      headroom per memory_todo Q8's ~4k memory cap).
- [ ] **Gate:** numbers exist for pi + at least one chat client BEFORE any
      C2 scoping cut is proposed; cuts cite report lines (measure → scope,
      never guess).

**C2 — Dynamic tool scoping: catalog + fetch-on-demand (direction agreed
with Chuck 2026-12-11).** The ChatGPT conversation described a router that
selects and loads relevant skill/tooling per request. The safe form of
that (Anthropic tool-use research, cited in the same conversation) is
*progressive disclosure with on-demand retrieval*, not upfront selection:

- [ ] **Stage 1 — static scoping** (P1-3 bullet 2): per-project/per-key
      allowlists; a `~/homelab` session carries no media/roadtrip/office
      surfaces. Cheap, no classifier risk, do first.
- [ ] **Stage 2 — catalog + fetch:** small always-loaded core set;
      everything else ships as name + one-line description; full
      definitions retrieved on demand. Optional cheap-model pre-classifier
      on the first message *suggests* an initial subset — advisory only.
- [ ] **Misclassification is recoverable by design:** anything omitted can
      still be fetched mid-task; nothing is ever removed (Principle 2). A
      wrong pre-classification costs one fetch round-trip, not a missing
      capability.
- [ ] **Evidence gate:** C1 before/after per client; a scoping change that
      cuts first-turn tokens without raising correction rates (P2-1 KPI)
      is a win; the reverse reverts.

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

- [ ] Write the ladder into the repo (extend `proposals/README.md` or the
      principles file) so every future dreamer/proposer job declares its
      tier per operation in its `skill.yml`.
- [ ] Implement Tier A logging uniformly (every auto write lands in the
      weekly digest with evidence + a one-command revert path).
- [ ] Decide the chat-client extraction privacy posture explicitly (what the
      callback may store, retention, temp-chat exclusion) before P2-3 builds.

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
- [ ] For media/creative jobs: persist workflow config, prompts, model/
      checkpoint ids, seeds, reference images alongside artifacts (already
      partly done in the media job ledger — extend to skill-runner jobs).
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
- [ ] Feed metrics + traces into `harness_reflection` as first-class inputs
      (upgrades weakness mining from "read 4 transcripts" to population
      stats); small Grafana panel; weekly digest pointer already exists.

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
- [ ] Extend the `creative-regression` pattern beyond creative skills:
      task-specific rubric per major skill family (song, comic, infographic,
      presentation, research brief, video), scored by deterministic checks
      first, LLM-judge second, **calibrated against Chuck's real
      accept/reject history** (from P2-1).
- [ ] Bounded auto-revision: max 1–2 cycles inside a skill before handing
      back with known-weak spots flagged. No agent-critic chains of
      unbounded depth.
- [ ] Critical failures (facts, privacy, functional breakage) block delivery
      regardless of score.
- [ ] Note the counter-evidence before doubling down: the one published
      ablation (NLAH arXiv 2603.25723) found a reviewer agent *lowered*
      success 8%, and >4 handoffs "almost always failed" (Microsoft). Our
      QA chain earns its keep only if the golden suite says so — A/B it.
      Cap handoff depth at 4.

### P2-3. Automatic profile injection at the gateway (chat clients) 🟡 (new in v2)

**Gap:** today personalization depends on the agent choosing to call
session-memory / memory tools — inconsistent across clients (Siri,
OpenWebUI, pi, skill-runner). ChatGPT's LiteLLM-hook idea is sound; the
infrastructure precedent already exists in `litellm/homelab_guardrails.py`.

**Do:**
- [ ] LiteLLM callback: for chat-class models/keys, resolve caller identity
      → inject core profile (~750 tok) + top scoped memories + active project
      summary (budget ~4k tokens total, adaptive to query type).
- [ ] Safeguards (all from the ChatGPT list, all correct): server-validated
      identity only; private/household scopes enforced; exclude internal/
      agent/dreamer calls (no recursive memory); dedupe across retries/
      streaming; **memory failures non-blocking**; temp-chat and
      delete-the-derived-data support; work-confidential data kept out.
- [ ] Coding-agent surfaces (pi) stay skill-driven — injected chat memory in
      a coding session is noise. Scope this to chat clients only.
- [ ] `memory_get_profile` / `memory_explain` MCP tools ("why do you think
      this?") so injection is inspectable.

### P2-4. Rot control: expiry + doc-gardener 🟡

- [ ] One-line provenance per guard/skill/hook: exists because <incident>,
      re-check when <model change/date> (registry doc; OpenAI's
      doc-gardener pattern).
- [ ] Monthly gardener agent (reuses reflection plumbing, propose-only):
      scan sessions for harness-caused erratic behavior + stale docs →
      fix-up proposals. Prune-before-plant, with P0-1 evidence.

### P2-5. Rules → scripts, tested both ways 🟡

(From v1; ChatGPT didn't cover — stands.) Only 4–16% of prose security rules
in the wild have a real control (arXiv 2608.23550); our hard rules
(secrets, publish-zone, memory scope, deploy gates) are mostly prose.

- [ ] Audit hard rules → convert the costly ones to executable guards
      (pi pre-tool hooks / git hooks / CI / LiteLLM callbacks).
- [ ] Two-sided tests per guard: must-fire AND must-not-fire cases
      (`rm -rf /tmp/scratch` allowed, `rm -rf /` blocked). Apply to
      loop-police config and existing validators too.
- [ ] "Scripts measure, agents judge": review/verify skills must cite
      script-produced facts, never self-reported success (qa-verify
      formalize).

### P3-1. Failure-mining upgrades in harness_reflection 🟢

(From v1.) Enrich failure records (terminal cause + causal status + exactly
one targeted component); every proposal carries a falsifiable prediction
checked next cycle; maintain a "passing behaviors to preserve" list from the
golden suite; reflection agent greps the session store instead of ingesting
big prompts.

### P3-2. Self-healing error messages 🟢

Sweep `scripts/`, `skills/runner/`, custom validators: error text contains
the fix (OpenAI: "inject remediation instructions into agent context").

### P3-3. Let the agent run the app 🟢

Per-working-copy staging compose (fast-start, mocked externals) so
qa-verify can boot services, drive them, read logs, prove the fix — then
freeze the manual check as a deterministic smoke script.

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
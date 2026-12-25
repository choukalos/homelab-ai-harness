# Proposals — harness change proposals

Durable change proposals for the homelab harness. Created by the weekly
`harness_reflection` run (propose-only) or by humans/pi. Humans drive the
lifecycle; applying is always a human decision.

## Lifecycle

```
open ──> accepted ──> applied
  └────> dismissed   (terminal)
```

**Direct-edit ban (P0-2, extended to skill bodies):** automated loops
(`harness_reflection`, `memory_dreamer`, future gardener) never edit
production surfaces directly — including skill bodies
(`agents-skills/*/SKILL.md`, `skills/*/skill.py`) and prompts. Their
output lands only as a `proposals/` entry here or a candidate branch for
human review. See `docs/harness/PRESERVATION.md`.

Review + transition via the CLI (admin key, talks to skill-runner
`/api/proposals/*`):

```
cli/proposals.sh list [status] [--limit N]
cli/proposals.sh show <slug>
cli/proposals.sh accept <slug>
cli/proposals.sh dismiss <slug>
cli/proposals.sh mark-applied <slug>
```

Remote MCP access is provided by the staged `mcp_harness` server (not a public
Caddy route). A staged Caddy 404 deny for `/api/proposals*` prevents the
existing generic public `/api/*` proxy from exposing the runner routes; applying
or reloading that config is separately gated. Its `harness_proposals_*` tools
use the caller's LiteLLM key:
Chuck's configured lifecycle identity and the admin key can perform explicit
human lifecycle transitions; Dylan and other configured family identities can
list/get/create only. New remote creates always start `open`, and the runner
keeps the Markdown and MySQL records synchronized, including archive moves.
Automated reflection/dreamer loops remain create-only and never transition.

The CLI also supports `create [payload.json]` (JSON on stdin when omitted).
For remote CLI use, set `PROPOSALS_REMOTE=1` and `PROPOSALS_API_KEY`; the
default admin-key path is unchanged. Keys are never printed or committed.

State lives in two places, keyed by **slug** (canonical):

- **Markdown file** in this directory — the human-readable proposal
  (What / Why / Risk / **Eval** / Files touched). The **`## Eval` section is
  required** (P0-1 golden suite, `docs/harness/EVAL_PROTOCOL.md`): target
  case + before/after scores from `python3 evals/golden.py` for any proposal
  touching measurable behavior; reflection-generated proposals carry it
  automatically, human-authored ones must fill it before accept.
- **`proposals` table** in the homelab MySQL DB (see
  `skills/runner/proposals.py`) — the durable index the reflection skill
  reads for dedup ("N open before run").

## Layout

- **Top level: active proposals only.** Filename = `YYYY-MM-DD-tierN-<slug>.md`
  where `YYYY-MM-DD` is the creation date and the slug (for files created
  2026-11-19 onward) starts with the tier prefix, e.g.
  `2026-11-19-tier1-cloudflare-524-read-timeout.md` → slug
  `tier1-cloudflare-524-read-timeout`.
- **`archive/`:** closed proposals (applied/dismissed), kept for history.
- Legacy files (pre-2026-11-19) may have a slug that does not match the
  filename (e.g. `2026-11-08-tier3-recent-activity-slow-run-optimization.md`
  has slug `recent-activity-slow-run-optimization`) — the slug in the file
  metadata + DB row is canonical.

## Tiers

| Tier | Meaning |
|---|---|
| **tier1** | Do this week — small, high value (config edits, doc fixes, host-side restarts) |
| **tier2** | Focused session — multi-file, cross-host, or new-surface work |
| **tier3** | Backlog — real but slower-burn |

Tier is a priority bucket, not a reflection-pipeline tier (the
"Tier 1 propose-only / Tier 2 human applies" language in older footers
refers to the reflection pipeline's own roles).

## Autonomy ladder (P1-4) — distinct from the priority tiers above

The tier1/2/3 buckets above are PRIORITY labels for human scheduling. The
autonomy ladder below is a separate vocabulary: it codifies — per
operation, not per topic — what the dreaming / reflection / profile loops
may do AUTOMATICALLY vs. what needs human approval. Governing line
(harness_todo P1-4): **autonomy is granted by blast radius +
reversibility** — reversible, own-data-scoped, provenance-carrying,
behavior-neutral writes are automatic; anything that changes how the
agent behaves or what it can do, or touches shared/household state or
other users, requires approval.

| Tier | Operations | Autonomy |
|---|---|---|
| **A — automatic** | memory fact writes/supersedes · personal friction lessons · profile bullet auto-learn · confidence decay/expiry on inferred items · lesson candidate drafts (`status=candidate`) · execution traces + telemetry (P2-1) | Auto; ALWAYS logged with evidence refs in the uniform tier log (`skills/runner/memory/tierlog.py`, sink `MEMORY_TIER_LOG`); user-visible in the weekly memory_review digest; reviewable/deletable at the source (every log entry carries a revert path) |
| **B — auto + periodic human review** | contradiction resolution among existing memories · candidate→validated promotion within personal memory · regenerated **draft** sections of the profile / project summaries · inferred-preference synthesis | Auto-applied but flagged in the digest; Chuck can veto/revert; drafts never overwrite an approved section without sign-off |
| **C — approval required** | steering rules + core profile sections · skill-body/prompt/workflow edits · removing/merging skills or tools · shared (household) lessons or anything affecting another user · harness-architecture changes | Propose-only via this directory's lifecycle — what reflection Tier 1 already does |

**Per-job declaration:** every dreamer/proposer job declares its tiers per
operation in its `skill.yml` (`autonomy_tiers:` block — see
`skills/memory_dreamer/skill.yml`, `skills/harness_reflection/skill.yml`,
`skills/memory_review/skill.yml`).

**Earned autonomy:** autonomy is granted per operation type on evidence
and is revocable by incident (e.g. "promotion within personal memory:
N consecutive eval-passing promotions + zero user overrides → Tier B→A,
re-review quarterly"). Nothing about skill-body edits or steering rules
moves tiers until the golden suite (P0-1) has measured them safe AND
Chuck approves the tier change. Negative results (an operation that earned
demotion or failed to earn promotion) are recorded in the §3 registry.

**Human transition path:** C-tier proposals transition only through this
directory's lifecycle (`cli/proposals.sh list/show/accept/dismiss/
mark-applied`, admin key, or Chuck's explicitly invoked `mcp_harness`
lifecycle identity). Automated loops call `proposals.insert(..., status="open")`
and NEVER transition — enforced by the propose-only AST guard
(`skills/runner/memory/tests/test_propose_only_guard.py`).

**Uniform Tier logging (P1-4):** every automatic write lands in one sink
(`MEMORY_TIER_LOG`, default `/home/chuck/data/user-model/tier_log.jsonl`
— text-free JSONL: ids/field keys/evidence refs only, never fact text)
and is rendered in the weekly memory_review digest with evidence + a
one-command revert path. The log is flag-only: never auto-deleted.

**Chat-client extraction privacy posture:**
`docs/harness/EXTRACTION_PRIVACY.md` — cites the §3 standing consent
(personal keys auto-sync, household opt-in); decided BEFORE P2-3 builds
the gateway extraction callback.

## Current state (2026-12-25)

- Applied and archived [`tier2-remote-proposals-crud`](archive/2026-12-22-tier2-remote-proposals-crud.md): remote proposals lifecycle via the internal `mcp_harness` MCP SSE server with per-key roles (chuck lifecycle; family read/create with 403 on transitions). Deployed and verified live 2026-12-25 (MCP container, skill-runner rebuild, LiteLLM config apply, `family-mcp-full` grant); golden comparison baseline = post-change 19/24 with the f01 flip root-caused as keyword variance (3-sample probe). The Caddy deny reload followed via the Caddy 2.11.9 update the same day.
- Applied and archived [`tier2-caddy-security-update`](archive/2026-12-25-tier2-caddy-security-update.md): Caddy edge proxy bumped 2.11.7 → 2.11.9 (security-maintenance bump; no specific advisory recorded) and recreated — which also activated the staged `/api/proposals*` 404 deny. Verified live: container on the 2.11.9 image, clean logs, public routes intact (`/api/proposals*` 404, pipeline upload 401 without key, llm vhost 200 with SSE).

## Previous current state (2026-12-24)

- Closed [`tier1-litellm-matrix-main-alias`](archive/2026-12-21-tier1-litellm-matrix-main-alias.md): accepted and marked **applied** at Chuck's direction. Live verification on 2026-12-24: `matrix-main` completion HTTP 200; `/v1/models` contains exactly six models including `matrix-main`/`matrix-main-fast`; `matrix-coder` and `matrix-coder-fast` are hidden and direct completions return HTTP 403 `Model is blocked`. Host/container config MD5 matches and `litellm-proxy` is healthy.
- Applied and archived [`tier2-thor-motion-qc-skill-handoff`](archive/2026-12-24-tier2-thor-motion-qc-skill-handoff.md):
  Chuck explicitly approved the existing deterministic tests as the evaluation
  exception. The protected `fast-video-continuity` and `media-film` skill/reference
  text was applied. Motion work did not achieve the desired visual outcome but
  improved QC tooling and continuity workflow. Known motion defects get at most
  three bounded attempts; unresolved issues are recorded and the result flows
  through for owner review, not a silent pass or automatic publication.
- Applied [`tier2-dreamer-dedupe-detection-chuck-20261224`](archive/2026-12-24-tier2-dreamer-dedupe-detection-chuck-20261224.md): dreamer duplicate implications are now limited to reflection-eligible provenance, and cross-day open-proposal dedupe reads DB rows plus markdown files without transitioning either. Code commit `c4d5032` was deployed with the skill-only rebuild; `/health`, source hashes, and the deployed dreamer/provenance/cross-day checks passed. The live golden f04/f06 wording variability is recorded in the proposal as inconclusive. The same-evidence 2026-12-22 and 2026-12-23 rows were dismissed as stale duplicates and archived in this closeout; the Thor motion-QC handoff was closed separately in this closeout.

## Previous current state (2026-12-23)

- Updated open proposal [`tier2-filebridge-upload-cutover`](2026-12-23-tier2-filebridge-upload-cutover.md)
  to Chuck's selected **Option B**: retire only the legacy audiobook upload
  intake and use the dedicated Filebridge staged workflow. The generic
  `/media/pipeline/upload` relay remains unchanged. The working-tree
  implementation and isolated tests passed; the separately authorized
  maintenance-window deployment and read-only live verification completed on
  2026-12-23. The proposal remains open pending Chuck's lifecycle decision; no
  lifecycle transition was performed.
- Added open Tier 3 proposal [`tier3-filebridge-standardization`](2026-12-23-tier3-filebridge-standardization.md)
  for standardizing all file handling/moving on Filebridge. It records Chuck's
  report that an earlier attempt broke tooling and requires an inventory,
  phased vertical slices, compatibility tests, and rollback gates. It is a
  planning record only; no broad migration is authorized. The Markdown and
  MySQL rows agree; proposal drift is `0`.

## Previous current state (2026-12-22)

- Dreamer dedupe-detection duplicate cleanup (2026-12-22): per Chuck's
  keep-latest decision, recurrences dated 2026-12-18 through 2026-12-21 were
  dismissed and moved to `archive/`; `tier2-dreamer-dedupe-detection-chuck-20261222`
  remains the sole open copy. File↔DB drift rechecked: `0`.
- Added open proposal
  [`tier2-cloudflared-quiet-window-update`](2026-12-22-tier2-cloudflared-quiet-window-update.md)
  for the deferred Cloudflared upgrade and tunnel/ingress verification. Its
  markdown file and MySQL row agree; no Cloudflare operation was performed.
- Security closeout is recorded in
  [`docs/operations/security-closeout-2026-12-22.md`](../docs/operations/security-closeout-2026-12-22.md):
  the root baseline was refreshed at `2026-12-22T20:56:26Z`, and the portal
  Git and D8 ingestion false-positive repairs have local regression coverage.
- Proposal file↔DB drift is `0` with the existing admin-key environment.
  Security scanner/dashboard edits remain uncommitted pending Chuck's review
  and deployment authorization; unrelated dirty files were left untouched.

## Previous current state (2026-12-21)

> **Earlier 2026-12-22 verification overlay:** the file-side proposal drift
> check passed with 0 findings. A fresh file↔DB comparison could not be run at
> that time because no admin key/runner was available; the statements below
> were prior verification. The fresh check recorded above now confirms file↔DB
> drift `0`. No existing proposal status was transitioned.

- **`tier1-litellm-matrix-main-alias`** — **open (staged, not applied) 2026-12-21** (chuck + matrix): the litellm side of the default-model switch to **matrix-main** (nemo chonk **95B mxfp4**, `openai/nemochonk-95b-mxfp4`, on **Basalt** at matrix:8000 — replaces vLLM qwen38-27b on that port; Basalt is API-key gated: `BASALT_API_KEY` is populated in `.env` by chuck (never via chat/git)). Staged: `config.proposed.yml` (matrix-main + **matrix-main-fast** (thinking-off, fast convention); **matrix-coder/-fast retained as full-block rollback material in the proposed config on the task branch (committed but not applied)** (`model_info.blocked: true`: hidden/403); Chuck selected full blocking on 2026-12-22; hide-only was not selected; the live config still has them deprecated/unblocked. Fallbacks `matrix-main → studio-inkling-mini`, `matrix-copywriter → matrix-main`; a full legacy revert requires an unblocked older backup + qwen38 restore, not a knob-only switch); costs **$3/M in, $15/M out** (Sonnet-4 frontier anchor, 4x the 27B — chuck: align to frontier); `litellm/model-cost-archive.md` (durable cost record — NEW convention: retired/deprecated entries archived verbatim); `.env` `HOMELAB_QWEN_VLLM_MODELS=matrix-main,matrix-main-fast` (reasoning-guard scope — matrix's ask); apply script future-proofed (verify derives exact active/blocked model sets from the config, rejects blocked fallback edges and unexpected DB models, checks direct blocked 403s; `APPLY_PROBE_MODEL` env; in-container PyYAML pre-check); rollback script derives its expected set from the restored backup; switch script refuses blocked aliases, gains a live completion test, and the creative-regression v2 critic migration is staged (registry's standard switch checklist). Audits (2026-12-21): crontabs + systemd timers clean (no model refs); Grafana dashboards work unchanged (one stale panel description fixed); `lib/litellm-keys.sh` fixed a latent consolidation bug (KANBAN_MODEL literal fallback → knob-driven). **Also found**: live vLLM max_model_len shrank 262144→196608 — the live matrix-coder over-declares its window by ~65k (2026-12-12 incident class); the proposed config's deprecated entries are synced to the honest 163840 and the next apply lands it live. **Preconditions pending**: Basalt live on 8000, probe checklist (tool calling / vision / reasoning_effort / json_schema / max_model_len). Then: `APPLY_PROBE_MODEL=matrix-main scripts/litellm-config-apply.sh` → `scripts/switch-default-model.sh matrix-main` → manual runbook. File↔DB agree (`open`).

- **`tier2-harness-default-model-consolidation`** — **accepted + implemented 2026-12-21; matrix-main follow-up staged** (chuck originally asked to keep matrix-coder while implementing): the harness default model is now a **single knob** — `HARNESS_DEFAULT_MODEL` in `.env` (currently `matrix-main`; the remaining last-resort runtime defaults and MCP fallbacks now resolve to matrix-main). Wired: 20 `skills/*/skill.py` MODEL_ALIAS lines + `main.py` + `memory/config.py` fallback chains, 6 compose lines (nested defaults), 2 memory scripts; `DEMO_WORKFLOW_MODEL` (dead var — nothing read it) + 3 redundant `.env` model lines removed; the stale `MEMORY_EXTRACTION_MODEL` pass-through in compose.skill-runner.yml dropped (env_file covers it). New: `tests/test_default_model_drift.py` (standalone drift guard — verified to FAIL on an injected bad pin, green on the clean tree) + `scripts/switch-default-model.sh` (validated switch path: live-proxy + config check, knob rewrite, skill.yml catalog update, drift test, manual-step runbook; verified to REFUSE an unserved alias with zero mutation). Docs: alias-registry default-model section + README_SIRI. **Deploy window PENDING** (batched, explicit ask — may share the window with the nemo chonk / `matrix-main` switch): skill-runner rebuild + recreate, mcp_knowledge/vision/mysql/kanban recreate, presenton recreate; litellm untouched by this follow-up. The drift guard now covers MCP standalone fallbacks and rejects stale matrix-coder pins. File↔DB agree (`accepted`).

## Previous current state (2026-12-17, afternoon)

- **Dreamer dedupe-detection recurrence #5 closed** —
  `tier2-dreamer-dedupe-detection-chuck-20261217` (filed by the FIRST dream
  run under the synthesis re-confirmation fix, 10:00 UTC) — **accepted +
  applied** per chuck. Improvement built + deployed (c21d15b lifecycle,
  15501ff topicality floor, c65e547 synthesis fix; live since 2026-12-16
  21:23 UTC). Caveat recorded in the proposal: today's 4 evidence refs were
  not re-fetched (admin key 403 from session) — **watch item: a 6th
  recurrence after clean dream nights = regression signal, re-open the
  policy review.** Archived, file↔DB agree.

## Previous current state (2026-12-16, evening)

- **Dreamer dedupe-detection series CLOSED** (chuck: "review the dedup
  logic … clean up the stale-twin backlog … remove stale memories the
  changes wouldn't catch"):
  - `tier2-dreamer-dedupe-detection-chuck-20261216` (the dreamer's own
    review request, 4th in the series) — **applied**: review found all 9
    evidence refs are pre-fix `scheduled` accumulation (the lifecycle
    deploy stops regrowth) and NO `policy.py` change was needed; the real
    gap was on the dreamer's own synthesis path. Archived, file↔DB agree.
  - `tier2-dreamer-synthesis-reconfirmation-fix-chuck-20261216` — NEW,
    **applied same session**: `synthesis.py` re-confirmation containment
    now also measures against the deterministic statement form (the
    boilerplate diluted raw-text containment below 0.6 → the pass re-wrote
    identical pattern facts nightly, all stuck at initial confidence
    0.4). Regression test added; suite 79/79. **Deployed 2026-12-16**
    (chuck-approved recreate; `/health` ok, `synthesis.py` md5 host==
    container `0551d9dd…`; in-container prompt loading verified via
    `MEMORY_DREAMER_PROMPTS_DIR`; first run under the fix: dreamer
    synthesis 10:00 UTC 12-17).
  - Stale-twin backlog cleaned: 26 pre-fix duplicates deleted via the
    admin API (chuck 16, dylan 10; keep-latest-per-cluster; audit in
    `workspace/dedupe-analysis-20261216/`). Post-clean duplication pass:
    32 findings → 0.

## Previous current state (2026-12-16)

- **Dedupe follow-up pair — BOTH APPLIED 2026-12-16** (chuck: "lets do 1
  then 2"), implemented + tested + deployed (skill-runner rebuild,
  container code md5-verified; live memory-regression 71/71 +
  Qdrant net-neutral) in the same change as their archive:
  - `tier2-recent-activity-fact-lifecycle-chuck-20261213` (4b root cause,
    FIRST) — skill-side replace semantics in `recent_activity/skill.py`
    (tagged writes + replace-previous-run); `test_skill.py` 19/19.
    Commit `c21d15b`.
  - `tier2-dedupe-wording-arm-floor-chuck-20261213` (4c guard, SECOND) —
    write-time wording-arm Jaccard floor in `interface._dedupe_find`
    (`MEMORY_DEDUPE_WORDING_FLOOR`, default 0.5); `test_dedupe.py` 50/50.
    Commit `15501ff`.
  - File↔DB state agrees (both `applied`, both files in `archive/`).
- ~~**Drift flagged for chuck (NOT transitioned here):**~~ **RESOLVED
  2026-12-16** (chuck: "make sure it is both accepted and deployed and
  archive it"): `tier1-litellm-context-sync` verified deployed — step 3b
  in the apply runbook, live `/model/info` serving synced values (229376 /
  229376 / 105616 — inkling-mini auto-tracked its upstream retune at the
  12-15 apply), `--check` drifted=0, config md5 host==container — then
  `mark-applied` + archived (applied note in the file; the deploy itself
  was 2026-12-15, commit `e566531`).
- **open (2):** `tier2-context-diet-mcp-scoping` (deferred, data gate
  ~2027-01-12) + `tier2-p2-2-skill-gate-adoption` (deferred, baseline
  prerequisite) — the 2026-12-13 "open (4)" list is superseded.
- Also landed 2026-12-16 (todo, not proposal): **Phase 10 security
  false-positive tuning** — observation window closed, suppressors added,
  `OBSERVATION_MODE=0` (commit `52b8ce5`; `security_todo.md` §Phase 10).

## Previous current state (2026-12-13)

- **2026-12-13 harness-plan batch (3 tier2 proposals, all decided by chuck
  after reviewing the audit reports):**
  - `tier2-p2-3-audit-remediation` — **applied 2026-12-13**: work-confidential
    exclusion = option (b) key hygiene, documented in
    `docs/harness/EXTRACTION_PRIVACY.md` §8 (no classifier; option (a)
    marker-filter = documented fallback, revisit on any work-data leak).
    Delete/consent-revoke cascade **deferred** to land WITH the session-sync
    delete path (standing build requirement; spec in §4, updated). Lifecycle
    via `cli/proposals.sh` (accept → applied); file in `archive/`.
  - `tier2-context-diet-mcp-scoping` — **open, DEFERRED (data gate)**: 30-day
    telemetry window from the 2026-12-13 activation; revisit ~2027-01-12 with
    measured data (`context_diet.py report`, pi context-budget metrics).
  - `tier2-p2-2-skill-gate-adoption` — **open, DEFERRED (baseline
    prerequisite)**: needs the first live scored gate-off baseline run
    (`golden.py run --live`), then the song-family A/B; adopt only on a
    flat-or-better first-pass KPI.
  - Drift fix (same change): the three files above had **no DB rows** (the
    worker created files only); rows inserted 2026-12-13 via
    `proposals.insert` (INSERT IGNORE) — file↔DB state now agrees (45 rows).
- **open (4):** the three above minus the applied one (2 deferred +
  `tier1-litellm-context-sync` + `tier2-dreamer-dedupe-detection-chuck-20261212`).
- **Negative-results registry:** `harness_todo.md` retired 2026-12-13 (all
  phases complete); its §3 declined/deferred registry moved to
  `docs/harness/DECLINED_PROPOSALS.md` — prior "harness_todo.md §3"
  references point there.

### History (2026-12-10)

- **open (0):** the 2026-12-06 reflection batch — `memory-fact-truncation-guard`,
  `memory-snapshot-dedupe-key`, `review-doc-write-preflight`,
  `scheduled-job-cooldown-guard` — ALL **applied 2026-12-10** (chuck approved
  all four in the evening session; implemented + tested + deployed same
  evening: memory truncation guard + snapshot event-key dedupe in the
  runner image, review-skill write preflight, scheduler cooldown guard in
  observe-only mode until ~2026-12-17 — see each file's `applied:` note in
  `archive/`). 2026-12-10 housekeeping pass: file↔DB state verified in
  agreement (slug + status, all 40 rows); three archive files aligned to
  their DB rows (tier2-mcp-kanban-mcp-first and tier3-housekeeping: file
  said `implemented`/`accepted`, DB `applied` — files updated;
  tier2-mcp-kanban-phase2-user-spend: slug metadata line added to match
  the DB row).
- **tier1:** **1 open — `tier1-litellm-context-sync` (2026-12-12, draft
  patch staged); previously `tier1-litellm-reasoning-effort-normalize` applied
  2026-12-05 (21:20 UTC, first try): `homelab_guardrails.reasoning_guard`
  is LIVE — rewrites `reasoning_effort` for matrix's vLLM (Qwen4 template):
  matrix-coder medium→high / minimal→low / off→none; matrix-coder-fast
  (thinking-off) any→none. Fixes the 2026-12-05 matrix 400s AND the silent
  router fallback to studio-inkling-mini that served wrong-model answers
  for short prompts (32k-token sessions surfaced the raw 400 when the
  fallback also blew OMLX's ~30k limit). Applied via
  `scripts/litellm-config-apply.sh` (healthy ~26 s; E2E: all effort values
  200 on both model groups, answered BY the requested model; 31 unit
  tests). Rollback:
  `scripts/litellm-config-rollback.sh litellm/backups/config.yml.2026-12-05T212048Z.bak`.
  Follow-up candidates noted in the proposal: studio-inkling-mini
  `model_info` claims 128k but OMLX enforces ~30k (fallback only viable
  for short prompts); matrix-coder-fast has no fallback entry.
  (Prior: `cf524-image-guardrail-live` applied 2026-12-05
  (16:08 UTC, first try): the CF-524 guardrail is LIVE on the litellm-proxy
  — chat completions with >5 images or >15 MB image payload get an actionable
  400 before any model (batch ≤5 or use mcp_vision, which batches at ≤5 on
  Docker-internal); `timeout: 110/180` canonical key. Applied via
  `scripts/litellm-config-apply.sh` (baseline → snapshot → pre-validate →
  atomic swap → **compose force-recreate** — plain restart doesn't re-init
  the DB-backed model state, operator-verified → wait → verify: healthy ~28 s,
  md5 host==container, /v1/models complete, text 200, 6-image request 400).
  Rollback: `scripts/litellm-config-rollback.sh` (backup
  `litellm/backups/config.yml.2026-12-05T160730Z.bak`). 2026-12-05
  housekeeping: the missing 12-04 proposal `cf524-image-cap-and-deadline`
  (referenced from `config.broken`'s header but never committed, no DB row)
  closed as **applied** per chuck — archive file reconstructed + DB row
  inserted (tipcalc precedent, 2026-11-24). Matrix (192.168.4.55) work:
  none required — guardrail + timeout live entirely in the thor proxy; one
  verification item (media-pipeline LLM calls) in the proposal.**
  (Earlier: `extract-frame-param-validation` applied
  2026-12-01: the pipeline `/extract_frame` submit-time validation is live
  on matrix (branch `extract-frame-submit-validation` 814a80e, image
  rebuilt + container recreated after the GPU queue drained); a string in
  `frame` (e.g. `"last"`) is now a clean 400 at submit with the hint to use
  `positions: ["last"]` instead of a mid-flight `ValueError` — 4-case live
  verification passed (bug case → 400 + hint; `frame=5` /
  `positions=["last"]` / `n=3` → jobs done). Follow-up: branch push +
  merge-to-main gate (the running image was built from the branch) — see
  `docs/matrix_extract_frame_closeout_handoff.md`.** (Earlier: pinned-reference-values +
  reference-json-overwrite-guard applied 2026-11-23: market-research-brief
  reference rebuilds now preserve `pinned`/verified market-size + context
  values across runs, and every `references/<market>.json` write goes through
  a validate-then-atomic-rename guard that refuses profile-block payloads
  (20 new stdlib tests; both live datasets pass the guard). Earlier:
  macstudio-omlx-restart applied 2026-11-21: OMLX
  reloaded on the Mac Studio, `/v1/models` + proxy chat completion verified
  200; capability probes run and `litellm/config.yml` flags updated to match,
  staged pending a litellm-proxy restart)
- **tier2:** **0 open — `creative-store-takes-all-kinds` applied 2026-12-04
  (matrix change verified live from thor ~02:07Z): the project store now
  accepts the root `takes.json` + `state.json` for every kind
  (kind-agnostic; per-kind content-prefix rules unchanged — `bogus/x.json`
  for kind `comic` still 400s with the prefix-list error). M1 backfill
  registered: the 104 job IDs (39 units, $0.1188) are now NAS-durable (NAS
  copy md5-verified); contract docs updated (commit `0f285e3`) — see
  `archive/2026-11-30-tier2-creative-store-takes-all-kinds.md`.** (Earlier:
  `film-production-tier-param` applied 2026-12-04
  (commit `12b248d`): media-film F9 production tier — `draft` (ltxv2b,
  ~8–18 s/shot) / `480p` (wan14b 832×480, ~10–12 min/shot) / `720p`
  (wan14b 1280×720, ~55 min/shot, current implicit default) — tier-driven
  P3 I2V, tighter draft QC budgets, P0 `tier` state field + P7
  publish-preflight; skill/docs only (no pipeline change) — see
  `archive/2026-11-30-tier2-film-production-tier-param.md`. Earlier:
  `reflection-kanban-capture` applied 2026-12-04 (implementation already
  committed 2026-12-01: `fc0d964` + `4addd93`): the weekly reflection now
  has a fifth best-effort input (`_collect_kanban`: tasks state/stuck,
  task_events friction logs + qa/deploy/merge, usage spend; heartbeats
  excluded; `kanban:<card_id>` evidence-ref form; caps 20 tasks / 100
  events) — 106/106 skill tests pass — see
  `archive/2026-11-30-tier2-reflection-kanban-capture.md`. Earlier:
  kanban-remote-client-file-intake applied 2026-11-23:
  durable per-project file store `/home/chuck/data/ai-kanban-files` → `/files`
  + `stage_file`/`stage_ref` intake (MCP + REST) + spec-path reachability
  preflight at `move_to_backlog`/`start_task`, so remote clients can author
  specs with client-local file paths; deployed + verified E2E 2026-11-23 —
  see `archive/2026-11-23-tier2-kanban-remote-client-file-intake.md`;
  2026-11-23: kanban-start-task-mysql-returning applied (the `transition()`
  MySQL `.returning()` crash — driver-conditional affectedRows fix +
  driver-realism test, commit 58ba806; deployed with the mcp_kanban rebuild
  2026-11-23 21:43 UTC; live transitions verified in the PWV2 session) and
  tipcalc-ship-docs applied (TipCalc user-facing docs shipped on tipcalc
  task/9; the tipcalc E2E test project was torn down 2026-11-24 — compose
  stack removed, test.choukalos.com reserved for future public-facing tests;
  its proposal file was never committed and was reconstructed from the DB row
  2026-11-24 — see `archive/2026-11-23-tier2-tipcalc-ship-docs.md`))
- **tier3:** (none open — housekeeping complete 2026-11-28: H1 image pins +
  H2 approval gate applied 2026-11-20; H3 `/model/info` restriction
  **dismissed 2026-11-28 by chuck** — not easily supported in v1.104.0 (no
  native per-endpoint key roles; the `custom_auth` route rejected: a broken
  script locks out every key, low-risk benefit not worth it; residual
  accepted: `/model/info` stays key-gated-but-reachable-with-any-key); H4
  Dylan scoping deferred by design → see
  `archive/2026-11-19-tier3-housekeeping.md`)
- **archive:** 7 closed 2026-11-08 proposals (window guard, publish-file
  dedup, checkpoint, etc. — the reflection pipeline's first batch) +
  2026-11-19: litellm-model-config-pass, litellm-health-visibility,
  media-film-tool-names, media-film-production-lessons (all applied) +
  cloudflare-524-read-timeout (dismissed — no CF Enterprise plan) +
  pi-subagents-timeout-handling (dismissed) +
  2026-11-20: recent-activity-slow-run-optimization, memory-dedupe-supersede
  (both applied) + 2026-11-21: macstudio-omlx-restart (applied),
  mcp-sessions-remote-ingest (applied — Phase 1),
  matrix-media-pipeline-improvements (applied — M1–M5 landed on matrix,
  thor client layer `7f2d0d3`), media-queue-mcp-tools (applied —
  `media_kill_job` + `media_queue_status` live), and the mcp-kanban series —
  tier2-mcp-kanban (original), tier2-mcp-kanban-mcp-first,
  tier2-mcp-kanban-phase2-user-spend, tier2-mcp-kanban-improvements
  (all applied + verified live; durable content in the kanban README + ops
  docs) + 2026-11-23: pinned-reference-values,
  reference-json-overwrite-guard (both applied — `skills/market_research_brief/
  reference.py`; verified: 20 stdlib tests pass, both live reference datasets
  pass the write guard, skill.py render path exercised end-to-end) +
  2026-11-23: kanban-remote-client-file-intake (applied — durable file store
  + intake + preflight live on mcp_kanban; E2E round-trip + GC verified) +
  2026-11-28: tier3-housekeeping (terminal — H1+H2 applied, H3 dismissed,
  H4 deferred by design)
  + 2026-11-24 housekeeping: kanban-start-task-mysql-returning (applied —
  the MySQL transition() fix; file moved from repo root + DB row added) and
  tier2-tipcalc-ship-docs (applied — reconstructed from the DB row; the
  original file was never committed)

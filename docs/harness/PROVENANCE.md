# Provenance registry (P2-4 rot control)

> One line per guard/skill/hook: **exists because** &lt;incident/origin&gt;,
> **re-check when** &lt;model change/date&gt;. Pattern: OpenAI's
> doc-gardener (harness_todo.md P2-4). Rot control works two ways:
>
> 1. `python3 evals/provenance.py verify` fails when an inventoried
>    guard/skill/hook has no entry, an entry is malformed (no re-check
>    condition/date), or an entry's path no longer exists on disk.
> 2. The monthly `harness_gardener` skill (P2-4, propose-only) scans this
>    registry for lapsed re-check dates and files fix-up proposals — it
>    never edits this file (prune/refresh is a human decision).
>
> Scope rule: the registry covers **harness-critical surfaces** — gateway
> callbacks, the deploy gate, runner guard modules, harness-side skills,
> hooks, and the eval arbiter. Production content skills (agents-skills/,
> skills/ content jobs) are governed by their own SKILL.md provenance and
> the preservation registry (`evals/preserved.json`); they are not
> re-listed here.
>
> Row format (markdown table, parsed by `evals/provenance.py`):
>
> ```
> | surface | path | exists because | re-check when |
> ```
>
> `re-check when` must carry either a date (`YYYY-MM-DD`) or a named
> condition (model change / upgrade / version / release / activation /
> retire). Paths are repo-relative (backticks optional) or prefixed
> `external:` for surfaces outside the repo (existence check skipped).

| surface | path | exists because | re-check when |
|---|---|---|---|
| gateway image guardrail | `litellm/homelab_guardrails.py` | exists because the proxy must reject image requests for text-only models — apply-time verified (6-image request → 400) per the 2026-12-04 missing-mount incident class; live on litellm-proxy | at the next litellm major upgrade or model-router change (backstop 2027-06-30) |
| gateway profile injection (M5) | `litellm/homelab_memory_inject.py` | exists because M5 (shipped 2026-12): chat clients need server-verified profile/memory injection; identity safeguards proven in M5 | when the memory interface schema changes or M5 is retired (backstop 2027-06-30) |
| gateway capture (M6) | `litellm/homelab_memory_capture.py` | exists because M6 (shipped 2026-12): consent-enrolled personal keys capture friction for weekly reflection — privacy posture in docs/harness/EXTRACTION_PRIVACY.md | when the consent/enrollment model changes (backstop 2027-06-30) |
| gateway telemetry (P2-1, staged inert) | `litellm/homelab_telemetry.py` | exists because P2-1 (2026-12-13): gateway telemetry (counts/durations only, never conversation text) staged inert for first-pass KPI calibration | at Chuck's batched activation + 90 days post-activation (target 2027-03-31) |
| deploy gate (litellm config) | `scripts/litellm-config-apply.sh` | exists because the 2026-12-04/05 incidents: missing-mount ModuleNotFoundError at startup + config hot-reload crashes — snapshot + pre-validate + atomic swap + recreate is the only sanctioned apply path | when a litellm build adds a config watcher or the upgrade path changes (backstop 2027-06-30) |
| rule guards (P2-5) | `scripts/rule_guards.py` | exists because P2-5 (2026-12-13): prose hard rules (secrets, destructive commands) had no executable control — only 4–16% of prose security rules have a real control (arXiv 2608.23550) | when a new hard rule is converted or a guard's false-positive rate demands retuning (backstop 2027-06-30) |
| quality gates (P2-2) | `skills/runner/quality_gates.py` | exists because P2-2 (2026-12-13): per-skill quality gates with bounded revision loops; evaluator stays outside the loop | when gate families are adopted per skill (see the P2-2 adoption proposal) or rubrics misfire (backstop 2027-06-30) |
| context diet measurement (P1-3) | `skills/runner/context_diet.py` | exists because P1-3/P1-3a (2026-12-13): telemetry-scoped context diet — deletions only via ablation evidence | when the catalog/description inventory shape changes (backstop 2027-06-30) |
| execution traces (P2-1) | `skills/runner/execution_traces.py` | exists because P2-1 (2026-12-13): durable job/telemetry trace store feeding reflection + first-pass KPI | when the job record shape changes (backstop 2027-06-30) |
| tier audit log (P1-4) | `skills/runner/memory/tierlog.py` | exists because P1-4 (2026-12-13): uniform text-free Tier A/B audit sink for every automatic write | when the autonomy ladder tiers change (backstop 2027-06-30) |
| lesson store (P1-2) | `skills/runner/memory/lessons.py` | exists because P1-2 (2026-12-13): skill-scoped procedural memory; candidates never validated by the loop | when the lesson schema or validation path changes (backstop 2027-06-30) |
| steering gate (P1-1) | `skills/runner/memory/steering.py` | exists because P1-1 (2026-12-13): challenge-rules gate on profile injection | when the injection surface changes (backstop 2027-06-30) |
| user profile (P1-1) | `skills/runner/memory/profile.py` | exists because P1-1 (2026-12-13): two-layer profile + promotion pipeline; machine drafts, human approves | when the profile schema or approval path changes (backstop 2027-06-30) |
| weekly reflection skill | `skills/harness_reflection/skill.py` | exists because the harness needed a closed improvement loop with propose-only Tier 1 (built 2026-11; P1-1/P1-2/P2-1 deltas 2026-12-13) | when the analysis output classes or proposal guardrails change (backstop 2027-06-30) |
| monthly doc-gardener (P2-4) | `skills/harness_gardener/skill.py` | exists because P2-4 (2026-12-13): rot control — registry staleness + trace failure clusters become fix-up proposals (propose-only, prune-before-plant with P0-1 evidence) | when the registry format or trace summary shape changes (backstop 2027-06-30) |
| weekly memory review | `skills/memory_review/skill.py` | exists because M4 (2026-11): humans need a weekly audit surface for Tier A/B auto-writes + memory quality | when the tier log or memory store shape changes (backstop 2027-06-30) |
| nightly memory dreamer | `skills/memory_dreamer/skill.py` | exists because memory consolidation needs a nightly pass (04:00 CT window, 2026-11); Tier reconciliation 2026-12-13 (P1-4) | when the dreamer cadence or tier mapping changes (backstop 2027-06-30) |
| pi context-budget extension (P1-3a) | `pi-extensions/context-budget.ts` | exists because P1-3a C1 (2026-12-13): first-turn context composition needed measurement | when pi changes first-turn context composition (backstop 2027-06-30) |
| golden suite arbiter (P0-1) | `evals/golden.py` | exists because every harness change needs an objective arbiter before accept/dismiss (P0-1, 2026-12-13) | when the fixture schema or scorers change (backstop 2027-06-30) |
| provenance registry validator (P2-4) | `evals/provenance.py` | exists because P2-4 (2026-12-13): this registry needs an executable control, not prose | when the registry format changes (backstop 2027-06-30) |
| proposal lifecycle CLI | `cli/proposals.sh` | exists because the proposals lifecycle needs human transitions strictly outside the loop (P1-4, 2026-12-12) | when the proposal index schema changes (backstop 2027-06-30) |
| loop-police hook (external) | `external:~/.pi/agent/npm/node_modules/pi-loop-police/extensions/loop-police.ts` | exists because loop-police detections fired in worker sessions (2026-12): in-loop detection + abort of repeating streams; two-sided detection tests run against the shipped code (tests/test_loop_police_two_sided.py) | at the next pi-loop-police version change (backstop 2027-06-30) |

# AI landscape and local-AI brief — Architecture

- Status: reviewed for task 54 implementation
- Date: 2026-12-28
- Spec: kanban task 54 — recurring monthly AI landscape and local-AI brief
- Supersedes: none

## 1. Context & goals

The Homelab harness has monthly market-research wrappers, but they synthesize a
news-oriented brief from a rolling lookback window. That engine does not retain
the exact model IDs, evaluation versions, hardware SKUs, or dated observations
needed for a defensible time series. This task adds a separate deterministic
pipeline rather than distorting the existing market-research reference engine.

The pipeline produces a monthly brief covering:

1. frontier-lab product/model announcements;
2. open-weight LLMs and separate popularity proxies (OpenRouter, Hugging Face,
   GitHub, explicitly mapped workflow usage, and Reddit);
3. open-weight image/video/audio projects and proprietary comparators Suno and
   Google Nano Banana;
4. local-AI hardware and exact-SKU price observations; and
5. model/hardware compatibility and agentic/evaluation metrics with evaluation
   versions and as-of dates.

Goals:

- Retain timestamped Markdown, self-contained HTML, structured JSON, raw
  captures, and snapshot history outside git.
- Make every numeric claim traceable to a source URL, observation/publication
  date, metric definition, methodology, and snapshot ID.
- Keep popularity, evaluations, and compatibility as separate sourced
  dimensions. Never blend them into a composite ranking.
- Generate deltas and charts only from comparable snapshot observations.
- Publish only the approved, sanitized brief after schema, provenance, render,
  and sanitization QA. The scheduler is disabled until the manual cutover.

Non-goals:

- No live Thor changes, Docker operations, Caddy reloads, or host directory
  creation from the executor sandbox.
- No invented historical prices, compatibility requirements, evaluation
  versions, or release dates.
- No direct MCP server access and no LLM-generated factual claims. The brief is
  deterministic data transformation; an LLM client is accepted by the runner
  contract but is not needed for generation.

## 2. Component diagram

```text
                         UNTRUSTED PUBLIC INTERNET
  OpenRouter / Artificial Analysis / Hugging Face / GitHub / Reddit
  NVIDIA / Apple / Micro Center / official lab and repository pages
                              |
                              | bounded HTTPS GET (12 s/source, 4 workers)
                              v
                 +-------------------------------+
                 | ai_landscape_local_ai collector|
                 | source registry + normalizers |
                 +-----------+-------------------+
                             |
                             | untrusted -> trusted validation boundary
                             v
                 +-------------------------------+
                 | snapshot schema + provenance  |
                 | validation + unknown flags    |
                 +-----------+-------------------+
                             |
              +--------------+---------------+
              |                              |
              v                              v
 [INTERNAL / PRIVATE]                 [PUBLIC AFTER QA]
 /home/chuck/data/media/              sanitized derived snapshot
 ai_landscape_local_ai/               + approved HTML brief only
   raw/<snapshot>/                    /home/chuck/data/media/public/
   snapshots/<snapshot>.json          briefs/ai-landscape-local-ai/
   <timestamp>.{md,html,json}         latest.html + YYYY-MM.html
              |                              |
              +--------------+---------------+
                             v
                 existing /files/ static route
                 https://choukalos.com/files/briefs/ai-landscape-local-ai/

 [LAN] skill-runner -> skill.run(params, job) -> artifacts
 [PI]  agents-skills wrapper -> mcp_skills/run_skill via LiteLLM
 [SCHEDULER] disabled entry -> manual cutover -> monthly dispatch
```

Trust boundaries are explicit: public HTTP responses are untrusted until
schema/provenance validation; raw capture bodies and private history never
cross into the public renderer (only allowlisted citation metadata does); the
public drop zone is the only public write surface.

## 3. Data flow

1. Load the versioned watchlist, source registry, hardware baseline, and JSON
   schema from the task branch.
2. Fetch enabled sources concurrently with per-request timeouts, a 600-second
   collection budget, and a byte cap. Save each response as a private raw
   capture with SHA-256 and byte count. HTTP 401/402/403 and decode failures
   become `paywalled`, `blocked`, or `unverifiable` source states; they never
   become numeric observations.
3. Normalize exact, case-sensitive source aliases and exact hardware identities.
   OpenRouter weekly tokens, Hugging Face downloads, GitHub releases, Reddit
   signals, and Artificial Analysis evaluations remain separate arrays with
   their own provenance. Artificial Analysis `initialModels` scores require an
   explicit Intelligence Index version; the capture timestamp, not the model
   release date, is the evaluation as-of. Explicit model-card requirements are
   captured without inferring compatibility from hardware capacity. No
   cross-source aggregate is calculated. Same-valued observations from
   different registered endpoints remain separate provenance rows rather than
   being averaged or silently deduplicated.
4. Merge the seed hardware baseline. An unresolved identity stays unresolved,
   has no numeric requirement or price observation, and is excluded from price
   and compatibility calculations.
5. Validate the snapshot. Build the previous-calendar-month report plus current
   observations, load the prior snapshot for deltas, and load retained valid
   snapshots for exact-SKU charts. Evaluation deltas require the same model,
   metric, unit, source, and evaluation version. Price deltas require the same
   hardware ID and model/part number. Charts never blend incompatible metrics;
   each is grouped by metric/unit/source/version/as-of, and each price chart is
   one exact SKU. Historical source records are retained so old chart/delta
   citations resolve without borrowing current values.
6. Render private timestamped Markdown/HTML/JSON and snapshot history. Build a
   separate allowlisted public snapshot (including only source metadata needed
   by public citations) and render public Markdown/HTML from that projection.
   Scan both the public data and exact public artifacts for host paths,
   capture/history references, credentials, active content, and other private
   material; fail closed on a violation.
7. If `publish=true`, atomically write `latest.html` and the dated HTML copy.
   If any QA check fails, return an error and write nothing to the public drop
   zone. Manual runs default to `publish=false`; the scheduled entry explicitly
   sets `publish=true` after cutover.

## 4. Interfaces/contracts

| Interface | Shape | Auth / trust | Error contract | New/changed |
|-----------|-------|--------------|----------------|-------------|
| `skills/ai_landscape_local_ai/skill.py::run(params, job, litellm_client=None)` | runner params; result dict with artifacts, QA, deltas, optional publish result | skill-runner/LAN; no direct MCP | `{"error": ...}`; QA failure blocks public write | new |
| `skills/ai_landscape_local_ai/pi_wrapper.py::run(params, job=None)` | thin pi delegation wrapper | pi through the existing skill-runner contract | same as runner | new |
| `agents-skills/ai-landscape-local-ai-brief/SKILL.md` | pi skill wrapper | pi/LiteLLM skill hub | instructions only; no factual synthesis | new |
| `scheduler/schedules.json` entry `monthly-ai-landscape-local-ai-brief` | `cron: 0 10 1 * *`, `America/Chicago`, `params: {"publish": true}`, `enabled: false` | scheduler after manual enablement | disabled until cutover; runner duplicate/cooldown guards plus skill lock | new |
| Private artifact directory | timestamped `.md`, `.html`, `.json`, `raw/`, `snapshots/` | private host mount | no public exposure | new |
| Public drop zone | `briefs/ai-landscape-local-ai/latest.html`, `YYYY-MM.html` | existing static `/files/` route | atomic per-file replace; QA failure writes nothing | new |

The existing market-research engine remains unchanged. Its LLM/news synthesis
and 30-day competitor scan are not suitable for exact-SKU time series or
versioned evaluation deltas.

## 5. Data model

The versioned snapshot schema is `skills/ai_landscape_local_ai/snapshot_schema.json`;
the seed hardware document has its own `baseline_schema.json`, which reuses the
same hardware/provenance definitions without pretending the seed is a runtime
snapshot. Its principal objects are:

- `source`: URL, kind, observation/publication dates, methodology, HTTP status,
  accessibility, optional provenance `snapshot_id`, and optional private capture
  digest/relative capture name. Historical citation metadata is allowlisted
  separately; the private capture field never enters the public projection.
- `provenance`: source ID/URL, observation date, publication date (or explicit
  unknown), metric, methodology, and snapshot ID. It is attached to every
  numeric model, usage, compatibility, and price observation. Captured hardware
  memory/VRAM uses the hardware item's source/date/methodology/snapshot fields
  with an explicit `hardware_system_memory_gb` or `hardware_vram_gb` metric.
- `model`: exact model ID, family, license, official URL, month-relative
  new-entrant flag (current first observation or current-month explicit review;
  older flags expire), exact source-specific `catalog_aliases`, and separate `popularity`,
  `evaluations`, and `compatibility` arrays.
- `hardware`: requested name, `resolved`/`unresolved` identity, exact model/part
  number when resolved, configuration, captured memory/VRAM, source/methodology,
  price observations, and `excluded_from_calculations`.
- `usage_signal`: a separately labelled source family and metric. It is never
  merged with OpenRouter tokens or evaluation scores.
- `deltas`: deterministic derived rows. Numeric previous/current/delta values
  are checked for source URL, observation dates, methodology, and current and
  previous snapshot references; non-comparable rows carry `delta: null`.
- `quality`: automated check results, errors, and warnings. It is private and
  is not copied to public derived data. Both report formats also include a
  numeric provenance register so every value has an explicit metric, source
  URL, observation date, methodology, snapshot reference, and citation.

Git contains only the schema, watchlist, seed baseline, source registry, code,
synthetic deterministic fixtures, tests, and documentation. Fixture values are
explicitly labelled as test inputs, not live market observations. Runtime
snapshots and raw captures live under
`/home/chuck/data/media/ai_landscape_local_ai/` and are never committed.

## 6. Tech choices with rationale

| Choice | Why | Alternatives considered | Why rejected |
|--------|-----|-------------------------|--------------|
| Python standard library + JSON | Existing runner skills are standalone Python; no new service or dependency | FastAPI/new database | Would add operational surface without need |
| JSON snapshot + JSON Schema | Deterministic diffing, validation, and chart data | LLM-only Markdown history | Cannot guarantee provenance or comparable deltas |
| Direct bounded HTTPS captures | Public sources are accessible over the existing network | Direct MCP calls | Violates the harness trust rule |
| Allowlisted public projection + fail-closed scan | Prevents private capture/history/host data crossing the boundary | Publishing the full snapshot | Would leak private operational data |
| Inline SVG/HTML tables | Self-contained accessible HTML with chart equivalents | JavaScript chart dependency | No external asset or script is required |
| Existing `/files/` static route | No Caddy or public-route change | New public endpoint | Unnecessary deployment and rollback surface |

## 7. Constraints & trade-offs

- Executor sandbox has no Docker socket, Thor filesystem, or Caddy access. All
  implementation and tests stay in the workspace; host steps are a manual
  cutover runbook only.
- Source timeouts are bounded (12 seconds per source, four workers, 2 MB capture
  cap, 600-second collection budget, and a pre-publication deadline check). A
  source outage degrades to an explicit unknown/blocked observation, not a
  fabricated value or a failed entire brief.
- Exact SKU scope is deliberately narrow. DGX Spark, RTX 5090, RTX 5000, and
  RTX 6000 have resolved official identities in the seed. Halo Strix 128GB,
  Mac Studio M5 128GB, and capacity-only 128GB DDR4/DDR5 kits remain unresolved
  until exact manufacturer/part-number listings are captured.
- Unified memory is not relabelled as discrete VRAM. Compatibility remains
  `unknown` when a model-card requirement was not captured.
- OpenRouter tokens are an API-usage proxy, not users or market share. Reddit,
  Hugging Face, GitHub, and explicitly mapped workflow signals are never
  blended with it.
- The schedule uses a 24-hour skill-level cooldown and an atomic run lock in
  addition to the runner's duplicate/cooldown guards. Manual `force=true` is
  available for an intentional rerun.
- Public output is HTML only. Private JSON/Markdown/history/raw captures are
  retained for audit and monthly comparisons.

## 8. ADRs

### ADR-1 — Separate deterministic snapshot engine

- **Context:** The existing market-research engine produces news/LLM briefs but
  lacks exact-SKU and versioned time-series guarantees.
- **Decision:** Add a new deterministic skill and snapshot store; leave the
  generic engine and its profiles unchanged.
- **Alternatives:** Extend the generic profile with arbitrary time series.
- **Consequences:** More files and a new scheduler entry, but no distortion of
  the existing market-research data model.

### ADR-2 — Private evidence, sanitized public projection

- **Context:** Raw responses can contain unredacted text and operational paths;
  the brief itself is intended for the public blog after cutover.
- **Decision:** Keep captures/history private and publish only an allowlisted,
  scanned HTML brief. Failed QA blocks publication. Synthetic fixtures are
  rejected by the normal public projection and are permitted only for an
  explicitly private dry-run.
- **Alternatives:** Publish the complete snapshot or require a per-run human
  approval after every scheduled run.
- **Consequences:** Public output is smaller and safer; the scheduled entry can
  auto-publish after cutover because automated QA is the approval gate.

### ADR-3 — Unknown is a first-class value

- **Context:** Requested hardware names and public pages do not always identify
  an exact SKU or machine-readable metric.
- **Decision:** Preserve `null`/`unknown`/blocked states and exclude unresolved
  hardware from calculations. Never interpolate or substitute.
- **Alternatives:** Guess the closest product or fill missing bars with zero.
- **Consequences:** Some tables and charts have gaps; those gaps are explicit
  and auditable.

### ADR-4 — Existing static publishing route

- **Context:** The blog already serves the public media drop zone.
- **Decision:** Write only HTML files under the existing `/files/` route.
- **Alternatives:** Add a Caddy route or a new application endpoint.
- **Consequences:** No Caddy reload is needed for this feature.

### ADR-5 — Exact source aliases and stable internal IDs

- **Context:** Public catalogs use different case and slug conventions.
- **Decision:** Match only exact, case-sensitive `catalog_aliases` within the
  capturing source's alias namespace; retain the original `source_model_id`
  and stable internal `model_id`. Never fuzzy or cross-source match.
- **Consequences:** Cross-catalog joins are auditable and ambiguous names stay
  unmapped.

### ADR-6 — Preserve seed observation identity

- **Context:** A live capture must not rewrite a historical seed price as if it
  were observed today.
- **Decision:** Retain the seed snapshot ID and give seed sources distinct IDs;
  add live observations separately and preserve explicit gaps.
- **Consequences:** Price series and deltas remain historical rather than
  relabelled or interpolated.

## 9. Rollout plan

1. Commit the schema, watchlist, seed baseline, collector/normalizers, renderer,
   publisher, fixtures, tests, and documentation on `task/54`.
2. Run standalone schema/manifest/tests and a fixture dry-run with temporary
   artifact directories. Confirm private Markdown/HTML/JSON/raw captures and
   snapshot history are produced and public output is not written by dry-run.
3. Execute `docs/operations/ai-landscape-local-ai-cutover.md` manually on Thor.
   This includes directory permissions, only an explicitly approved targeted
   skill-runner rebuild/recreate if needed, Skill Hub registration, and
   scheduler enablement. The executor does not perform these steps.
4. Verify the first scheduled run's private artifacts and QA result, then check
   the public latest and dated URLs. Watch for blocked/paywalled source flags.
5. Rollback: disable the schedule and restore or remove the prior public brief;
   no Caddy reload is required because publishing uses the existing `/files/`
   static route. Remove the run lock only if a stale-lock recovery is needed.

## 10. Verification checklist

- `python3 skills/ai_landscape_local_ai/test_skill.py`
- `python3 tests/test_skills_yaml.py`
- fixture dry-run with `--dry-run --fixture current --previous-fixture previous`
- inspect private timestamped Markdown, HTML, JSON, raw captures, and snapshot
  history; inspect public sanitization and QA-failure blocking tests
- at manual cutover only: verify scheduler state, public URLs, and rollback
  procedure. Host-level checks are recorded as could-not-verify by the executor.

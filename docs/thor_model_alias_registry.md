# Thor Model Alias Registry

> Phase 4.1 — Define the strategy for model aliasing so clients never reference Matrix ports directly.
> Date: 2026-07-03 (design baseline — the `local/*` aliases below were a DRAFT
> strategy and were never implemented; see the live table below)
> Status: Superseded in practice by the live LiteLLM config.

## Target aliases (2026-12-21 cutover; live state re-verified 2026-12-24)

The live `litellm/config.yml` contains the matrix-main entries and sets
`model_info.blocked: true` on the two legacy aliases. Direct probes to both
`192.168.4.54:4000` and `llm.choukalos.com` confirmed the legacy aliases are
hidden and return 403, while `matrix-main` and `matrix-main-fast` return 200.
Chuck selected full blocking, not hide-only `discoverable: false`. The active
set is six models;
the two legacy entries remain in YAML only as rollback material. This is the
The later closeout marked the proposal applied and archived its file; this
section records the live implementation state.

| alias | backend | purpose | notes |
|---|---|---|---|
| `matrix-main` | `openai/nemochonk-95b-mxfp4` via Basalt (`matrix:8000`) | Main model — chat, skills, extraction LLM | router-level fallback → `studio-inkling-mini`; one-token chat returned 200 on both proxy endpoints on 2026-12-24 |
| `matrix-main-fast` | same Basalt backend | Fast path — thinking OFF | no fallback; one-token chat returned 200 on both proxy endpoints on 2026-12-24; thinking-off behavior was not re-probed in this review |
| `matrix-coder` | legacy `openai/qwen38-27b` via vLLM | Legacy main / full-revert target | blocked live; hidden from `/v1/models` and direct calls returned 403 on both proxy endpoints on 2026-12-24 |
| `matrix-coder-fast` | legacy Qwen3 backend | Legacy fast path | blocked live; direct calls returned 403 on both proxy endpoints on 2026-12-24; revive only through an unblocked config restore |
| `matrix-copywriter` | `ollama/gemma4:31b` (`matrix:11434`, GPU 1) | GPU 1 copywriter (XOR-tenant with the media pipeline) | Added 2026-11-25 (zero-downtime `POST /model/new` + config, commit `1a64ae0`); router-level fallback → `matrix-main` (`router_settings.fallbacks`, 2026-11-26 — per-entry idiom broken, see the ops gotchas below); `timeout: 180` (~46 s on-demand load after the 5-min idle-unload). **Reasoning model** — short max-tokens budgets return empty content (text lands in the `thinking` field); needs a generous output budget (verified 2026-11-26: `max_tokens: 20` → empty content, `max_tokens: 100` → correct reply). Observed 2026-11-25: while a media render holds GPU 1 it serves CPU-offloaded at ~2.5 tok/s (642–714 MB VRAM slice) instead of failing — the fallback is for hard failures only. **Verification complete 2026-11-26: checks 1–6 PASS** (serving; idle-unload at keep_alive expiry; live fallback — 200 from qwen38-27b in 0.5 s, no 5xx; evict-on-media — TTS job start evicted the loaded copywriter, job completed clean; full footprint ~23 GB fits the 24 GB GPU 1 per operator confirmation — ~700 MB for ComfyUI evicted, ComfyUI ranges by pipeline run, evicting or sharing VRAM); **check 7 closed without a live test** (Matrix console; operator acceptance — Thor→Matrix SSH denied, `model-manager` is GPU-host-local). Known behavior: hard XOR with hot ComfyUI (~18 GB resident + 22 GB model > 24 GB — the model cannot load while ComfyUI is hot; the fallback makes it painless); ~10–46 s cold load after idle-unload (clients should tolerate ≥ 60 s); no daemon added (guard + keep_alive + on-demand load only; `gpu1 swap` remains the manual override); entry is model-agnostic in shape (re-pointing at a different Ollama model is a one-line change). |
| `studio-inkling-mini` | OMLX (`macstudio:8000`, key-gated `${OMLX_API_KEY}` since the 2026-11-26 upgrade) | Backup LLM for the `matrix-main` fallback | **Swapped in 2026-11-26** from `studio-gemma4-26b` (user changed the studio model to Inkling + OMLX upgrade now requires an API key); upstream model `Inkling-2-Mini-oQ4e-mtp`, 1048576 max_model_len; capability tags **VERIFIED 2026-11-26** live — tool calling + JSON schema + **vision (VLM)** + **native reasoning** all work. Predecessor `studio-gemma4-26b` (OMLX, tags verified 2026-11-21 — tool calling + JSON schema, no vision, 262144) had superseded `studio-gemma4-4b` (LMStudio) |
| `embeddings` | `ollama/nomic-embed-text` (`matrix:11434`) | KB path (legacy name) | 768-dim; `mode: embedding` (misclassification fixed 2026-11-19) |
| `homelab-embedding-v1` | same nomic backend | **Memory path** (versioned alias) | Added 2026-08-26 (memory Phase 1); migration runbook in `docs/memory/embedding-migration.md` — never silently repoint v1 |

## Default model — single knob (2026-12-21)

The harness's **default model** (the daily model every surface uses when no
override is given) is pinned by ONE env var: `HARNESS_DEFAULT_MODEL` in the
repo `.env` (currently `matrix-main`). Every production default-model
surface resolves:

```
surface-override → HARNESS_DEFAULT_MODEL → "matrix-main" (last resort)
```

Switching the daily model = change that one line + the litellm alias entry,
via `scripts/switch-default-model.sh <alias>` (validates the alias is live
on the proxy AND in the live config, rewrites the knob, updates the
skill.yml catalog fields, runs the drift test, prints the manual steps:
batched recreate window, key scopes, pi `defaultModel`). The drift guard
`tests/test_default_model_drift.py` fails loudly if any pin falls out of the
chain (repo convention: `python3 tests/test_default_model_drift.py`).
Proposal: `proposals/2026-12-21-tier2-harness-default-model-consolidation.md`.

Surface → override var (escape hatches — set only to intentionally diverge):

| Surface | Override var |
|---|---|
| skill-runner `/api/chat` (Siri path) | `SKILL_RUNNER_DEFAULT_MODEL` |
| kanban pipeline | `KANBAN_MODEL` (per-owner: `KANBAN_OWNER_MODELS`) |
| presenton | — (follows the knob) |
| per-skill LLM calls | `<SKILL>_MODEL_ALIAS` (e.g. `SIRI_CHAT_MODEL_ALIAS`) |
| memory extraction | `MEMORY_EXTRACTION_MODEL` |
| mcp vision / knowledge / mysql | `VISION_MODEL` / `LITELLM_MODEL` |

Deliberate exceptions (not "the default"): `MEMORY_INJECT_MODELS`
(consent/enrollment allowlist — coding surfaces stay lean by design),
`HOMELAB_QWEN_VLLM_MODELS` / `HOMELAB_QWEN_THINKING_OFF_MODELS` (the
reasoning-guard's upstream scope — which models need effort
normalization, not a default), creative-stack writer/critic pins
(story-studio / story-doctor), `GOLDEN_EVAL_MODEL` (eval protocol fixes
the model by design), the fast aliases (`matrix-main-fast` — fast path, never the default), key-minting defaults
(`lib/litellm-keys.sh` — the work-type default follows the knob), and the
MCP server code defaults (they also honor the knob; compose sets the env var
in production).

**Standard switch checklist** (every default-model switch — the
`switch-default-model.sh` runbook prints these; the 2026-12-21 matrix-main
switch is the first use, recorded in
`proposals/archive/2026-12-21-tier1-litellm-matrix-main-alias.md`):

1. litellm: the new alias's entry (costs + router fallback) is LIVE on
   the proxy (`scripts/litellm-config-apply.sh` — idle window, explicit
   ask); the old model's entry is marked DEPRECATED and, for this cutover,
   BLOCKED (hidden and direct requests return 403). Its entry is archived in
   `litellm/model-cost-archive.md` (durable cost record). A blocked alias
   cannot be used for a knob-only rollback; restore an unblocked config first.
2. `scripts/switch-default-model.sh <alias>` — knob + skill.yml catalog +
   drift test + live completion test (the new main path must 200 NOW).
3. Batched recreate window (skill-runner rebuild + mcp/presenton
   recreates; litellm only if the entry landed in this window).
4. Key scopes: inspect the live DB and move the memory service key to
   `[matrix-main, homelab-embedding-v1]` (or the new alias plus the embedding
   alias); update any per-key allowlists scoping the old model. Do not assume
   the old DB scope was migrated by a config apply.
5. `.env`: `GOLDEN_EVAL_MODEL=<new>` (the eval pin moves with the
   default); `HOMELAB_QWEN_VLLM_MODELS` if the new upstream rejects
   effort values.
6. **Creative-regression challenge set version bump** (the frozen
   measurement baseline — `agents-skills/creative-regression/references/
   challenges.json`): v2 is staged with both critic challenges on
   `matrix-main`; run a fresh live baseline after the cutover and calibrate
   the reasoning floor before comparing against v1. Do not silently compare
   v2 matrix-main results with v1 matrix-coder results.
7. pi `defaultModel` + docs (this registry, README_SIRI) + commit.

No longer live: `hf-sd3` (removed 2026-11-19 — no consumer),
`matrix-gemma4-moe` and `studio-gemma4-4b` (superseded by the
`studio-gemma4-26b` OMLX upstream), `studio-gemma4-26b` (superseded by
`studio-inkling-mini` 2026-11-26). Deprecated (2026-12-21):
`matrix-coder` / `matrix-coder-fast` are superseded by `matrix-main` /
`matrix-main-fast` (nemo chonk 95B mxfp4 on Basalt, matrix:8000). The
live `litellm/config.yml` retains them only as blocked rollback material;
direct calls return 403 (verified 2026-12-24). Costs + windows are in
`litellm/model-cost-archive.md`.

## Rollback procedures

The two procedures below are deliberately different. A config rollback does
not change `.env`, skill manifests, key scopes, or the Matrix backend.

### Normal rollback — restore the last known-good proxy config

1. Use the exact backup printed by `scripts/litellm-config-apply.sh` (or the
   newest backup only after checking its timestamp):
   ```bash
   scripts/litellm-config-rollback.sh <backup-file>
   ```
   The script derives active/blocked models from that YAML, force-recreates
   LiteLLM, checks host/container MD5, and fails on missing, blocked, or
   unexpected `/v1/models` entries.
2. If the restored config contains `matrix-main` and Basalt is still serving,
   optionally prove the upstream path:
   ```bash
   ROLLBACK_VERIFY_COMPLETION=1 ROLLBACK_PROBE_MODEL=matrix-main \
     scripts/litellm-config-rollback.sh <backup-file>
   ```
   Do not run an upstream probe for a legacy backup until qwen38 is serving.
3. Follow the script's `switch-default-model.sh <alias>` recommendation if
   the current knob is absent from the restored config, then complete the
   batched consumer recreate and key-scope steps. For a matrix-main backup,
   the expected default remains `matrix-main`.

### Full revert — legacy matrix-coder / qwen38

This is required when the blocked-alias config is live (the current state), or
when the operator intentionally wants the pre-matrix-main deployment back. The
latest apply backup is NOT automatically a full legacy revert: inspect it first.

1. On Thor, list backups and select an older config with an unblocked
   `matrix-coder` entry (and, for a true pre-cutover revert, no `matrix-main`
   dependency):
   ```bash
   ls -lt litellm/backups
   python3 - <<'PY'
   import yaml
   p = 'litellm/backups/<chosen-backup>'
   c = yaml.safe_load(open(p))
   print([(m['model_name'], (m.get('model_info') or {}).get('blocked', False))
          for m in c['model_list']])
   PY
   ```
   Restore that inspected backup:
   ```bash
   scripts/litellm-config-rollback.sh <chosen-backup>
   ```
2. On Matrix, from its homelab checkout, run the Basalt rollback (the script
   lives on Matrix, not in this repo):
   ```bash
   scripts/basalt-daily-rollback.sh
   docker update --restart unless-stopped qwen38
   systemctl --user disable basalt-daily.service
   ```
   Re-comment the Matrix `# SWAP-WINDOW` media block and restore the old
   `MEDIA_MATRIX_CODER_IN_USD/OUT_USD` rate lines. Confirm `:8000/v1/models`
   reports `qwen38-27b` before testing Thor.
3. On Thor, after both the unblocked config and qwen38 are live:
   ```bash
   scripts/switch-default-model.sh matrix-coder
   ```
   Then use the backed-up, idempotent `.env` upsert in
   `docs/basalt_daily_swap_runbook.md` step 3. It sets
   `HARNESS_DEFAULT_MODEL=matrix-coder`, `GOLDEN_EVAL_MODEL=matrix-coder`,
   `HOMELAB_QWEN_VLLM_MODELS=matrix-coder,matrix-coder-fast`, and
   `HOMELAB_QWEN_THINKING_OFF_MODELS=matrix-coder-fast`, then runs the drift
   test. Do not paste bare assignments into the current shell: they would not
   persist. Set pi `~/.pi/agent/settings.json` `defaultModel` to `matrix-coder`.
4. Restore the pre-cutover creative-regression challenge set (v1) **and the
   story/story-doctor critic routing** if you want a comparable legacy
   baseline; v2's matrix-main critic results are not a valid legacy comparison.
   Inspect `git diff -- agents-skills/creative-regression agents-skills/story-studio agents-skills/story-doctor agents-skills/creative-studio agents-skills/media-film`
   first, then use `git restore --source=<pre-cutover-sha> --worktree --` on
   those explicit files (the Basalt runbook lists the exact paths). Do not
   blanket-revert unrelated edits. Recreate the skill-runner,
   MCP/kanban/presenton consumers in the explicit batched window and update
   the memory/public key scopes to the legacy aliases plus their embedding
   alias.
5. Verify `/v1/models`, a direct `matrix-coder` completion, the harness
   `/api/chat` default, and one kanban/skill job. If the rollback script
   reports unexpected DB-backed models, stop: reconcile them before declaring
   the full revert complete.



**Per-key reality (2026-08-28; target scope must be reconciled at cutover):** the July per-key allowlist table below was
never implemented. Keys in LiteLLM: master (OPS), public (`llm.choukalos.com`),
service, and the **memory service key scoped to exactly
`[matrix-main, homelab-embedding-v1]`** (target least-privilege scope,
Phase 9; inspect and update the live DB during the switch — the old
over-broad 3-model key was deleted 2026-08-28). MCP access is **per-key via
LiteLLM access groups** (default-deny — the 2026-08-25 `allow_all_keys`
decision was superseded by security Phase 2, live 2026-11-15; current key
inventory in `docs/thor_public_access_model.md`). Identity (key → user)
lives in skill-runner, not LiteLLM (`MEMORY_USER_KEYS`).

---

## Strategy

Clients never reference Matrix ports directly. All model access goes through LiteLLM using aliases of the form:

```
local/<alias-name>
```

This gives us stable names, easy model swapping, per-key scoping, and channel control.

### One Model Rule

**One main model handles almost everything:** Qwen 3.6 27B. The harness, Siri, skills, research, coding, general chat — all use this model by default. `qwen-long` is the same model with a larger context window for when you need more room. Aliases differ only in context window or system prompt, not the underlying model.

Gemma 26B is the sole alternative — for family chat, copywriting, translations.

---

## Alias Table

| alias | category | backend_model | quantization | vllm_profile | max_context | system_prompt_ref | tool_bundle | allowed_channels | intended_users | public_access | status |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `local/qwen-coder` | coding | Lorbus/Qwen3.6-27b-int4-AutoRound | q4 | qwen36 | 128k | coding-default | `{ chat, file-read, code-gen }` | `{ cli, pi, ide }` | `{ chuck, son }` | `false` | `draft` |
| `local/qwen-long` | general | Lorbus/Qwen3.6-27b-int4-AutoRound | q4 | qwen36-long (same profile, more context)_ | 200k | general-default | `{ chat, web-search, kb-read, deep-research }` | `{ cli, llm.ch, pi }` | `{ chuck, son }` | `true` | `draft` |
| `local/gemma-family` | family | gemma4:26b | q4 | gemma4moe | 80k | family-default | `{ chat }` | `{ siri, portal }` | `{ chuck, wife, daughter }` | `false` | `draft` |
| `local/experiment` | experiment | Qwen3-72B (see recommendation below) | q4 | experiment | 80k | none | `{ chat }` | `{ cli }` | `{ chuck }` | `false` | `draft` |
| `local/embed` | embed | nomic-embed-text:latest | q4 | _TBD_ | _TBD_ | none | `{ embeddings }` | `{ cli, automation }` | `{ system }` | `false` | `draft` |

---

## Per-Key LiteLLM Restrictions

| Key | Allowed Aliases |
|---|---|
| `chuck` | All aliases |
| `son` | `local/qwen-coder`, `local/qwen-long`, `local/experiment` |
| `siri` | `local/qwen-coder`, `local/gemma-family` |
| `automation` | `local/qwen-coder`, `local/qwen-long` |
| `experiment` | `local/experiment` |

---

## Rules

- Aliases are defined and managed in the LiteLLM config on Thor.
- Clients never reference Matrix ports directly.
- Adding a new alias requires Chuck to update the LiteLLM config and the Matrix profile.
- Per-key allowlists prevent unauthorized model access.
- Qwen provides strategy and naming. Chuck owns the actual model-to-alias mapping.

### LiteLLM proxy ops gotchas (verified live 2026-11-26)

- **Per-entry `litellm_params.fallbacks` is broken (v1.104.0):** it resolves
  fallbacks via a direct `litellm.acompletion()` call that bypasses the router,
  so a fallback target that is a model-group alias (`matrix-coder`,
  `studio-inkling-mini`) fails with "LLM Provider NOT provided" → the caller
  gets a **500**. Proved live with a dead-upstream test entry (500 in 10 s vs
  router-level 200 in ~0.5 s). Use **router-level** fallbacks
  (`router_settings.fallbacks` in the config file / `POST /fallback`).
- **Model reconciliation clobbers runtime fallback state:** deleting model
  entries (`POST /model/delete`) rebuilds the router from the file config and
  overwrites the DB `router_settings` row — runtime `POST /fallback` state is
  fragile across model add/delete. The config file is the durable source of
  truth; after any model-list surgery, check `GET /fallback`.
- **Mounted config reload:** a changed `litellm/config.yml` is NOT reloaded by
  plain `up -d` — use `up -d --force-recreate litellm` (restart severs active
  proxy sessions).

*(Folded in from `thor_copywriter_litellm_plan.md` — retired 2026-11-28; the
matrix-copywriter verification details above are the durable remainder.)*

---

## 70B-72B Model Recommendation for `experiment` Alias

You have 72GB VRAM on Matrix's LLM card (GPU 0, RTX PRO 5000 — the 24GB
RTX PRO 4000 on GPU 1 runs the media pipeline / copywriter and is not an
LLM card). For a 70-80B class model at INT4 quantization, here are the top candidates:

| Model | Params | VRAM at INT4 (weights) | VRAM with KV headroom (est.) | MMLU | MATH | SWE-bench | License | Notes |
|---|---|---|---|---|---|---|---|---|
| **Qwen3 72B** | 72B | ~36 GB | ~43-50 GB | ~85% | ~84% | — | Apache 2.0 | Best overall pick — top dense model. 128K context. 29 languages. Strong coding + reasoning. |
| **Llama 3.3 70B** | 70B | ~35 GB | ~40-49 GB | 82% | 77% | — | Llama Community | English-first. Mature ecosystem. Widely fine-tuned. |
| **Llama 4 Scout** | 109B (17B active) | ~55 GB | ~65-72 GB | — | — | — | Llama Community | 10M context, multimodal. MoE. **Tight fit** — leaves almost no KV cache room at 128K+ context. |

**Recommendation: Qwen3 72B at INT4.**

- Fits comfortably in 72GB (~36 GB weights + ~7-14 GB KV cache overhead = ~43-50 GB total)
- Leaves ~22-29 GB headroom for long contexts (80K-128K tokens)
- Beats Llama 3.3 on MMLU (+3%), MATH (+7%), and coding
- 29 native languages (Qwen strength)
- Apache 2.0 license
- Same family as your current main model (Qwen 3.6 27B) — consistent behavior, easy to swap

**How to test:** Load Qwen3 72B INT4 on a separate vLLM profile (e.g., `experiment-72b`) and point `local/experiment` to it. When you need heavy reasoning or very long context, switch the alias. When done, free the VRAM.

**Llama 4 Scout** is tempting (10M context!) but at ~55 GB weights it eats most of your 72GB card. With any meaningful context length, you'll be pushing 70+ GB and risk OOM. Only consider it if you can limit context to ~32K tokens.

# Rule guards — hard-rule audit & executable controls (P2-5)

> harness_todo.md P2-5: "Only 4–16% of prose security rules in the wild
> have a real control (arXiv 2608.23550); our hard rules (secrets,
> publish-zone, memory scope, deploy gates) are mostly prose." This doc
> is the audit: every hard rule → its disposition (converted / already
> guarded / deferred / declined) → its two-sided test. Provenance:
> exists because P2-5 (2026-12-13); re-check when a new hard rule is
> converted or a guard's false-positive rate demands retuning (backstop
> 2027-06-30) — listed in docs/harness/PROVENANCE.md.
>
> "Scripts measure, agents judge": review/verify surfaces (qa-verify and
> friends) must cite script-produced facts, never self-reported success
> (formalized in agents-skills/qa-verify/SKILL.md hard rule 4).

## The executable guards

### 1. `scripts/rule_guards.py` — secret-leak + destructive-command guards

Stdlib only, importable, CLI-runnable, no subprocess/network:

- **secret-leak** (`scan-text`): fires on secret-SHAPED VALUES (PEM
  private keys, `sk-`/`AKIA`/`ghp_`/`xox*` tokens, JWTs,
  `api_key|secret|token|password = <16+ char value>`); stays silent on
  env-var NAMES (`$NAME`, `${NAME}`, `os.environ[...]`, bare
  `ALL_CAPS_NAME`), placeholders (`<...>`, changeme, example, ...), and
  prose. Findings are REDACTED — the report never echoes the value.
- **destructive-command** (`check-command`): the two-sided contract from
  the doc itself — `rm -rf /tmp/scratch` allowed, `rm -rf /` blocked.
  Blocks: absolute targets at/under system roots (`/`, `/etc`, `/usr`,
  `/var`, ...), `/home` and `/home/<user>` roots, `~`, glob roots
  (`/home/*`, `/*`), `mkfs.*`, `dd of=/dev/<raw disk>` (safe devices
  exempt), `chmod -R 777 <root>`, fork bombs, redirection onto raw
  disks. Allows: `/tmp` + `/var/tmp` + `/dev/shm` subtrees, relative
  paths, deeper paths under `/home/<user>` (e.g.
  `/home/chuck/homelab/tmp/...`).
- **install-hook** (opt-in): writes `.git/hooks/pre-commit` scanning
  staged files. NEVER installed automatically — hook wiring is a human
  decision (Left for Chuck below).

Two-sided tests: `python3 tests/test_rule_guards.py` (must-fire AND
must-not-fire per guard, redaction, CLI exit codes, hook installer).

### 2. `evals/provenance.py` — provenance-registry validator (P2-4)

Executable control for the rot-control registry: inventory coverage,
row well-formedness (date-or-condition re-check), no dangling paths.
Two-sided: `python3 evals/provenance.py self-test` +
`python3 tests/test_provenance_registry.py` (real registry must pass;
synthetic malformed registries must fail).

### 3. loop-police two-sided test (the in-loop detection hook)

`python3 tests/test_loop_police_two_sided.py` runs MUST-FIRE and
MUST-NOT-FIRE cases against the SHIPPED pi-loop-police detection code
and SHIPPED config (byte-identical copy, sha256-verified; the UI-only
`@earendil-works/pi-tui` import stubbed; TS loaded via the jiti that
ships with the pi installation). Covers semantic + character loops,
distinct-content silence, code-fence exemption, and config-level
detector-enabled checks. Skips gracefully (exit 0) when the toolchain
is absent. Existing validators already two-sided: quality gates
(`skills/runner/tests/test_quality_gates.py` — pass AND fail paths,
P2-2) and the golden suite (`evals/golden.py self-test`).

## Hard-rule audit table

| Hard rule (source) | Disposition 2026-12-13 |
|---|---|
| **No secret values anywhere — env var NAMES only** (AGENTS.md testing conventions (f); shared constraint (f)) | **CONVERTED** → `rule_guards.py scan-text` (guard 1 above). Two-sided: tests/test_rule_guards.py. Activation: run manually, wire into the opt-in pre-commit hook, or add to CI when one exists. |
| **No destructive system-root commands** (harness_todo.md P2-5 example contract) | **CONVERTED** → `rule_guards.py check-command`. Two-sided: tests/test_rule_guards.py. Activation: pi pre-tool-hook wiring is Left-for-Chuck (extension install is a Chuck action; the guard script ships now). |
| **Provenance/rot control** (P2-4; this doc's sibling) | **CONVERTED** → `evals/provenance.py verify` + the monthly `harness_gardener` (propose-only). Two-sided: evals/provenance.py self-test + tests/test_provenance_registry.py. |
| **Deploy gate: litellm config changes** (2026-12-04/05 incidents) | **ALREADY GUARDED** → `scripts/litellm-config-apply.sh` (baseline health + snapshot + pre-validate + atomic swap + recreate + verify; the only sanctioned apply path). No new guard needed — a second path would be the fragmentation antipattern. |
| **Memory scope rules** (household vs personal; consent; tier ladder) | **ALREADY GUARDED** in code → `memory/consent.py` enforcement, `memory/tierlog.py` Tier A/B audit sink, `memory/steering.py` challenge gate, `memory/lessons.py` shared=C/private=B validation. Covered by test_consent_enforcement.py + test_tier_log.py (both sides). |
| **Publish-zone rule** (publish only to the approved drop zone) | **ALREADY GUARDED** → `mcp/servers/filebridge/publish_engine.py` (validation, atomic copy, size cap, idempotent republish, target registry in filebridge.yaml). A new prose-to-script guard would duplicate shipped behavior — declined, recorded in harness_todo.md §3. |
| **Loop-police detections** (in-loop stream/tool-loop protection) | **TESTED** → tests/test_loop_police_two_sided.py against shipped code+config (guard 3 above). Config changes remain the package's own; the repo-side control is the two-sided test + the provenance entry. |
| **Golden fixtures frozen; baselines drift-checked** (P0-1/P0-2) | **ALREADY GUARDED** → `evals/golden.py validate` (fixture schema + frozen rubrics) + `evals/baselines.py verify` (drift) + `evals/preservation.py verify`. |
| **Do NOT commit unless explicitly asked** (process rule) | **NOT CONVERTED (process rule, not a code surface)** — the commit gate is the proposals lifecycle + Chuck's review; a technical control would be a git hook that blocks ALL commits (too coarse for a solo repo). The opt-in pre-commit hook (guard 1) covers the mechanical half (secrets) without blocking commits. |
| **Avoid 04:00 CT dreamer window for recreates** (operational timing) | **NOT CONVERTED (timing rule)** — enforced by scheduler placement (monthly-gardener entry is 16:00 CT on the 1st, far from 04:00) + Chuck's manual recreate discipline. No script can enforce a human's recreate timing. |
| **No litellm restarts/recreates without explicit ask** (standing rule) | **ALREADY GUARDED** by process (explicit-ask rule in AGENTS.md + proposals lifecycle) + the apply script's baseline-health refusal. A technical block would fight the sanctioned path, not protect against it. |

## Activation (Left for Chuck)

1. Manual/CI use: `python3 scripts/rule_guards.py scan-text <files>` /
   `check-command '<cmd>'` (exit 1 = violation).
2. Optional pre-commit hook: `python3 scripts/rule_guards.py install-hook`
   (idempotent; `git commit --no-verify` remains the escape hatch).
3. Optional pi pre-tool-hook wiring for `check-command`: a pi extension
   calling the guard on Bash tool input — extension install is a Chuck
   action (pi-extensions/ has the pattern: context-budget.ts).

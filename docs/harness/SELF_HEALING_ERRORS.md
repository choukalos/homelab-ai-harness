# Self-Healing Error Messages (P3-2) — audit + executable control

> harness_todo.md P3-2: "Sweep `scripts/`, `skills/runner/`, custom
> validators: error text contains the fix (OpenAI: 'inject remediation
> instructions into agent context')."
>
> Status 2026-12-13: **sweep complete, control live, gate staged inert.**
> Scanner: `scripts/self_healing_scan.py` · Tests:
> `tests/test_self_healing_scan.py` (36 checks, standalone `python3`).

## The rule

An error message **self-heals** when the thing that reads it (an agent,
first; a human second) can act on it without reading anything else.
Concretely, every error-emission site in the swept surfaces carries at
least one of:

1. an explicit marker — `fix:` / `run:` / `instead` / `→` / `=>` / remedy;
2. a command or path the reader can act on — backticks, `python3 `,
   `cli/`, `scripts/`, `evals/`, `docker `, `bash `, `git `, `docs/`;
3. a pointer — `see `, `check `, `review `, README, manual;
4. the valid values / remedy inline — e.g. `(known: chuck|dylan|legacy)`,
   `(allowed: letters, digits, -, _)`, `Set MEMORY_ADMIN_API_KEY or ...`.

Exception vocabulary (all recorded below): a message template that cannot
carry a fix gets `# self-heal-ok` **on the same line** — the exemption is
the audit trail, and the fix rides in the call-site text or the surrounding
usage block.

## What was swept (2026-12-13)

Default surfaces: `scripts/`, `cli/`, `evals/`, `skills/runner/`
(custom validators = the `evals/` arbiters; `cli/` included because it is
the most agent-facing surface in the repo).

| surface | error-emission sites | unhinted before sweep | unhinted after |
|---|---|---|---|
| scripts/ | 79 | 63 | 0 |
| cli/ | 22 | 18 | 0 |
| evals/ | 5 | 5 | 0 |
| skills/runner/ | 126 | 126 | 0 |
| **total** | **141** | **212** | **0** |

(212 = the union of first-scan findings across the four surfaces before
any fix landed; the per-surface split is approximate because the scanner
was tuned during the sweep — continuation handling, report-content skips,
and statement-position `raise` matching removed ~70 false positives.)

## Fix patterns applied (representative)

- **Degradation paths keep the embedded exception and add the action**:
  `logger.warning("X failed: %s — fix: check the memory DB is reachable
  (docker logs skill-runner)", exc)` — the `%s` is the diagnostic, the
  `fix:` clause is the remedy. Applied across `skills/runner/main.py`
  (21), `memory/interface.py` (23), `memory/*.py`, `scheduler.py` (13),
  metrics modules, `execution_traces.py`.
- **Validators name the exact re-run command**: `evals/baselines.py`
  capture args → the full `capture --id … --path … --reason …` line;
  `evals/golden.py --only` misses → "list the fixture ids with
  `python3 evals/golden.py validate`"; `evals/pairs.py show` misses →
  `pairs.py verify` to list ids.
- **CLI usage errors point at the usage block**: `cli/run-skill.sh`
  unknown user → `fix: pass one of chuck|dylan|legacy`; no arguments →
  "usage below"; HTTP failure → "check the error response below; for HTTP
  000 verify the runner is up".
- **Operational scripts point at the setup/verify script that fixes the
  precondition**: backup family (24 sites) — missing env/creds/config →
  "fix: set X in .env (env var NAMES only in git)" / "run
  scripts/backup-setup.sh" / "backup-verify.sh lists committed runs".
- **Refusal messages state the input that would be accepted**:
  `write_dreamer_fact refused …: no evidence_refs — fix: include
  evidence_refs in metadata`; tierlog unknown surface/tier → "fix: use a
  known surface/tier" (the known values are already inline).

## Exemption registry (every `# self-heal-ok` use, with reason)

| site | reason |
|---|---|
| `scripts/memory-eval.sh:54` `fail()` | message template (`ERROR: $*`); the fix rides in each fail-call's text — call sites swept |
| `scripts/memory-regression.sh:44` `fail()` | same |
| `scripts/setup-media-nas.sh:30` `fail()` | same |
| `scripts/backup-setup.sh:31` `fail()` | same (`SETUP FAILED: $*`) |
| `scripts/rotate-github-tokens.sh:112` `die()` | same (`ABORT: $*`) |
| `scripts/rotate-cf-tunnel.sh:40` | usage/instruction text inside a multi-line usage block; the fix (pass CF_API_TOKEN via env) is in the block itself |

No third-party passthrough exemptions were needed (no verbatim external
error text was found in the swept surfaces).

## Scanner semantics (what the control enforces)

- **Python sites**: `raise X("…")` (statement position only — the English
  word "raise" inside a message string does not match), `logger.error/
  warning/warn/exception/critical("…")`, `sys.exit("…")`,
  `print("…", file=sys.stderr)` **when the text carries an error word**
  (info-to-stderr is not an error site).
- **Shell sites**: `echo`/`printf` lines carrying an error word
  (`error|failed|invalid|missing|refus|denied|not found|abort|cannot|
  must |required|unsupported|corrupt|timeout|timed`, uppercase
  ERROR/FATAL/FAILED/ABORT case-sensitively) that are either near an
  `exit`/`return 1-9` (within 2 lines) or outright operator-commands.
- **Multi-line messages**: Python implicit string concatenation is
  followed across lines; shell multi-line output blocks count as healed
  when a fix rides on an adjacent echo/printf line (agents read the full
  output, so the error text *as a whole* carries the fix).
- **Skips**: `# self-heal-ok` on the line; `test_*.py`/`tests/` (synthetic
  fixtures); Prometheus `# HELP`/`# TYPE`; markdown report content
  (`##`/table rows/metric lines); nested `$(` echo fragments; messages
  shorter than 8 chars.
- **Modes**: default report (exit 0, the backlog generator); `--gate`
  (exit 1 on any unhinted finding — the CI-style control); `--json`.

## Two-sided test evidence

`python3 tests/test_self_healing_scan.py` → **ALL PASS (36 checks)**:

- MUST-FIRE (8): unhinted `raise`/`logger.error`/`logger.warning`/
  `sys.exit`/stderr-print/f-string-raise in Python; unhinted near-exit
  echo and cannot-continue echo in shell.
- MUST-NOT-FIRE (20): hinted messages (fix:/Set env/see docs/docker/cli
  flag), implicit-concat + multi-fragment continuation hints, prose
  "raise the" inside a message string (statement-position regression),
  info-to-stderr, `logger.debug`, empty message, adjacent-fix-line shell
  block, `# self-heal-ok` marker (and marker-on-wrong-line still fires),
  HELP/TYPE, markdown heading/table, nested-echo fragment, status/info
  echoes, `test_*.py` exemption.
- CLI (4): `--json` exit 0 + shape, single-surface `--json`, `--gate`
  exits 1 on a violating temp tree, `--gate` exits 0 on the shipped tree.
- Sweep claim (2): repo-wide unhealed count is 0; swept-site count > 50
  (currently 141).

## Gate wiring — Left for Chuck

The scanner ships but is **not wired into any automatic gate**:

1. Optional pre-commit: add `python3 scripts/self_healing_scan.py --gate`
   to the opt-in hook installed by `scripts/rule_guards.py install-hook`
   (P2-5; same opt-in path, no auto-install).
2. Optional periodic: a weekly/monthly job could run `--gate` and file a
   proposal on regressions — same propose-only posture as the doc-gardener
   (P2-4); schedule entry would follow the `monthly-harness-gardener`
   pattern (`enabled: false` until Chuck flips it).

Until then the control is: run the scanner by hand (or via the test above)
before declaring an error-message surface done — the qa-verify skill's
"scripts measure, agents judge" rule (P2-5) names it as a measuring stick.

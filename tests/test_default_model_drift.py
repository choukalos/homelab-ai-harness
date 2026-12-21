#!/usr/bin/env python3
"""
test_default_model_drift.py — standalone drift guard for the harness
single-knob default model (tier2-harness-default-model-consolidation,
2026-12-21).

Repo convention: run directly — ``python3 tests/test_default_model_drift.py``
(no pytest, no network). Exit 0 = no drift; exit 1 = drift found (report
printed).

Invariant: every PRODUCTION default-model site resolves

    surface-override -> HARNESS_DEFAULT_MODEL (.env) -> "matrix-coder"

so switching the daily model is one line in .env (plus the litellm alias
entry). A pin that falls out of that chain fails here LOUDLY instead of
silently keeping the old model (the failure mode this guard exists for).

Checks
------
A. Code (wired files): no bare two-arg ``os.environ.get("X_MODEL...",
   "matrix-coder")`` pattern and no ``= "matrix-coder"`` literal default on
   a MODEL-named constant. Allowed: the knob reference itself, embedding
   defaults, and the documented exceptions below.
B. Compose (wired files): no hardcoded ``VAR=matrix-coder`` env line and no
   bare ``${VAR:-matrix-coder}`` fallback — the fallback must be the nested
   ``${VAR:-${HARNESS_DEFAULT_MODEL:-matrix-coder}}`` form (the knob's own
   ``${HARNESS_DEFAULT_MODEL:-matrix-coder}`` line is the one exception).
C. skill.yml: ``model_alias:`` equals the knob value (or ``none``/empty —
   the catalog must never advertise a stale default).
D. .env: no ``*MODEL*`` var diverges from the knob except the documented
   exceptions.

Documented exceptions (NOT "the default" — see the proposal):
- mcp/servers/{knowledge,vision,mysql}/server.py code defaults: compose
  always sets the env var in production; the code default is a
  standalone-execution fallback only (avoids 3 image rebuilds).
- evals/golden.py: the eval protocol fixes the model by design.
- lib/litellm-keys.sh: key minting is a deliberate scoping act.
- .env KANBAN_OWNER_MODELS (intentional per-owner routing),
  MEMORY_INJECT_MODELS (consent/enrollment allowlist, not a default), and
  HOMELAB_QWEN_VLLM_MODELS / HOMELAB_QWEN_THINKING_OFF_MODELS (the
  reasoning-guard's model scope — which upstreams need effort
  normalization, not "the default model").
"""

import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
ENV_FILE = REPO / ".env"

# --- wired surfaces (the ones the invariant covers) -----------------------
WIRed_CODE = [
    REPO / "skills" / "runner" / "main.py",
    REPO / "skills" / "runner" / "memory" / "config.py",
] + sorted((REPO / "skills").glob("*/skill.py"))

WIRed_COMPOSE = [
    REPO / "compose" / "compose.mcp.yml",
    REPO / "compose" / "compose.skill-runner.yml",
    REPO / "compose" / "compose.ai-core.yml",
]

# Documented exceptions — checked A pattern applies, but these files are
# allowed to keep a bare "matrix-coder" model default (see module docstring).
CODE_EXCEPTIONS = {
    REPO / "mcp" / "servers" / "knowledge" / "server.py",
    REPO / "mcp" / "servers" / "vision" / "server.py",
    REPO / "mcp" / "servers" / "mysql" / "server.py",
    REPO / "evals" / "golden.py",
}

# .env *MODEL* vars allowed to differ from the knob.
ENV_EXCEPTIONS = {
    "KANBAN_OWNER_MODELS",      # per-owner routing (strategist/marketing)
    "MEMORY_INJECT_MODELS",     # consent/enrollment allowlist
    "GOLDEN_EVAL_MODEL",        # eval protocol pins the model (if set)
    "MEMORY_EMBED_MODEL",       # embedding alias, not a chat default
    # The reasoning-guard's model scope (litellm/homelab_guardrails.py):
    # which upstreams need reasoning_effort normalization — a scope list,
    # not a default (2026-12-21: set to matrix-main,matrix-main-fast for
    # the Basalt switch; the code default matrix-coder,-fast no longer
    # matches the live models).
    "HOMELAB_QWEN_VLLM_MODELS",
    "HOMELAB_QWEN_THINKING_OFF_MODELS",
}

# Two-arg os.environ.get with a literal "matrix-coder" default (old style).
OLD_ENV_DEFAULT = re.compile(
    r'os\.environ\.get\(\s*"[A-Z_]*MODEL[A-Z_]*"\s*,\s*"matrix-coder"\s*\)'
)
# Literal "matrix-coder" default assigned to a MODEL-named constant.
LITERAL_CONST_DEFAULT = re.compile(
    r'^\s*[A-Z_]*MODEL[A-Z_]*\s*=\s*"matrix-coder"\s*$', re.M
)
# Compose: hardcoded env line `  - VAR=matrix-coder`.
COMPOSE_HARD = re.compile(r"^\s*-\s*[A-Z_]*MODEL[A-Z_]*=matrix-coder\s*$", re.M)
# Compose: bare fallback ${VAR:-matrix-coder} (VAR != the knob itself).
COMPOSE_BARE_FALLBACK = re.compile(r"\$\{([A-Z_]+):-matrix-coder\}")
# skill.yml: top-level model_alias value.
SKILL_YML_ALIAS = re.compile(r"^model_alias:\s*(\S*)\s*$", re.M)


def read_env() -> dict:
    env = {}
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if re.fullmatch(r"[A-Z_][A-Z0-9_]*", key) and key not in env:
            env[key] = value.strip().strip('"').strip("'")
    return env


def main() -> int:
    if not ENV_FILE.is_file():
        print(f"FAIL: {ENV_FILE} not found")
        return 1
    env = read_env()
    knob = env.get("HARNESS_DEFAULT_MODEL")
    if not knob:
        print("FAIL: HARNESS_DEFAULT_MODEL missing from .env — the single "
              "knob (tier2-harness-default-model-consolidation)")
        return 1
    print(f"knob: HARNESS_DEFAULT_MODEL={knob}")

    drift = []

    # --- A. wired code: no bare matrix-coder model default ----------------
    for path in WIRed_CODE:
        if not path.is_file():
            drift.append(f"A: missing wired file {path.relative_to(REPO)}")
            continue
        text = path.read_text()
        for m in OLD_ENV_DEFAULT.finditer(text):
            line_no = text.count("\n", 0, m.start()) + 1
            drift.append(f"A: {path.relative_to(REPO)}:{line_no} bare "
                         f"two-arg default {m.group(0)!r} — must use the "
                         f"HARNESS_DEFAULT_MODEL fallback chain")
        for m in LITERAL_CONST_DEFAULT.finditer(text):
            line_no = text.count("\n", 0, m.start()) + 1
            drift.append(f"A: {path.relative_to(REPO)}:{line_no} literal "
                         f"default {m.group(0).strip()!r}")
    # Sanity: every skill.py that declares its OWN model default must wire
    # it through the knob (a file that lost its MODEL_ALIAS line entirely,
    # or a skill without an LLM call / on the shared engine or memory
    # config path, is fine).
    for path in (REPO / "skills").glob("*/skill.py"):
        text = path.read_text()
        if re.search(r"^MODEL_ALIAS\s*=", text, re.M) and \
                "HARNESS_DEFAULT_MODEL" not in text:
            drift.append(f"A: {path.relative_to(REPO)} declares MODEL_ALIAS "
                         f"but has no HARNESS_DEFAULT_MODEL reference")

    # --- B. wired compose: fallbacks must nest on the knob ----------------
    for path in WIRed_COMPOSE:
        if not path.is_file():
            drift.append(f"B: missing wired file {path.relative_to(REPO)}")
            continue
        text = path.read_text()
        for m in COMPOSE_HARD.finditer(text):
            line_no = text.count("\n", 0, m.start()) + 1
            drift.append(f"B: {path.relative_to(REPO)}:{line_no} hardcoded "
                         f"{m.group(0).strip()!r}")
        for m in COMPOSE_BARE_FALLBACK.finditer(text):
            if m.group(1) == "HARNESS_DEFAULT_MODEL":
                continue  # the knob's own line (incl. nested inner form)
            line_no = text.count("\n", 0, m.start()) + 1
            drift.append(f"B: {path.relative_to(REPO)}:{line_no} bare "
                         f"fallback {m.group(0)!r} — must be "
                         f"${m.group(1)}:-${{HARNESS_DEFAULT_MODEL:-"
                         f"matrix-coder}}")

    # --- C. skill.yml model_alias matches the knob -------------------------
    for path in sorted((REPO / "skills").glob("*/skill.yml")):
        m = SKILL_YML_ALIAS.search(path.read_text())
        if m is None:
            continue  # no model_alias field — nothing to drift
        value = m.group(1)
        if value in ("", "none"):
            continue
        if value != knob:
            drift.append(f"C: {path.relative_to(REPO)} model_alias={value!r} "
                         f"!= knob {knob!r}")

    # --- D. .env: no *MODEL* var diverges from the knob --------------------
    for key, value in env.items():
        if "MODEL" not in key:
            continue
        if key == "HARNESS_DEFAULT_MODEL" or key in ENV_EXCEPTIONS:
            continue
        if value != knob:
            drift.append(f"D: .env {key}={value!r} != knob {knob!r} — set it "
                         f"to the knob or add it to ENV_EXCEPTIONS with a "
                         f"documented reason")

    # --- report -------------------------------------------------------------
    if drift:
        print(f"\nDRIFT: {len(drift)} finding(s) — the default-model knob is "
              f"not the single source of truth:\n")
        for d in drift:
            print(f"  - {d}")
        print("\nFix the pins (fallback chain on HARNESS_DEFAULT_MODEL) or "
              "document the exception in this test's docstring.")
        return 1
    n_code = len(WIRed_CODE)
    n_yml = len(list((REPO / "skills").glob("*/skill.yml")))
    print(f"OK: no drift — {n_code} wired code files, "
          f"{len(WIRed_COMPOSE)} compose files, {n_yml} skill.yml manifests, "
          f".env all resolve through HARNESS_DEFAULT_MODEL={knob}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Standalone drift guard for the harness single-knob default model.

Run directly (repo convention, no pytest on the host):
    python3 tests/test_default_model_drift.py

Invariant for every PRODUCTION default-model site:

    surface-override -> HARNESS_DEFAULT_MODEL (.env) -> "matrix-main"

The final literal is only a last resort. A stale matrix-coder pin, a
hardcoded current-model pin, or a Compose fallback that bypasses the knob
fails loudly instead of silently keeping the old model.

Checks
------
A. Wired Python: no legacy matrix-coder default expression and no two-arg
   os.environ.get(..., "matrix-main") / uppercase MODEL constant default.
   Every skill/MCP model default must reference HARNESS_DEFAULT_MODEL.
B. Wired Compose: no hardcoded matrix-coder/matrix-main model env value and
   no bare ${VAR:-matrix-coder} or ${VAR:-matrix-main} fallback. The knob's
   own nested ${HARNESS_DEFAULT_MODEL:-matrix-main} is the allowed form.
C. skill.yml: every non-empty, non-`none` model_alias equals the knob value.
   Legacy aliases are allowed only when explicitly selected as that knob
   (the full matrix-coder revert); stale legacy/current pins fail.
D. .env: no *MODEL* variable diverges from the knob except the documented
   intentional overrides below.

Documented exceptions (not the default model):
- evals/golden.py: the eval protocol explicitly fixes the model per run;
  GOLDEN_EVAL_MODEL is an intentional pin, not a runtime default.
- lib/litellm-keys.sh: key minting is a deliberate scoping act and follows
  the knob when present.
- .env KANBAN_OWNER_MODELS (per-owner routing), MEMORY_INJECT_MODELS
  (consent/enrollment allowlist), MEMORY_EMBED_MODEL and other embedding
  aliases, GOLDEN_EVAL_MODEL (explicit eval pin), and the reasoning-guard
  scope lists HOMELAB_QWEN_VLLM_MODELS /
  HOMELAB_QWEN_THINKING_OFF_MODELS (upstream behavior scopes, not defaults).

The legacy aliases may still be named in historical fixtures, comments in
non-wired files, and explicit rollback/test configuration. They are not
allowed as wired runtime defaults.
"""

from __future__ import annotations

import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
ENV_FILE = REPO / ".env"

WIRED_CODE = [
    REPO / "skills" / "runner" / "main.py",
    REPO / "skills" / "runner" / "memory" / "config.py",
    REPO / "skills" / "market_research_brief" / "reference.py",
    REPO / "mcp" / "servers" / "knowledge" / "server.py",
    REPO / "mcp" / "servers" / "vision" / "server.py",
    REPO / "mcp" / "servers" / "mysql" / "server.py",
] + sorted((REPO / "skills").glob("*/skill.py"))

WIRED_COMPOSE = [
    REPO / "compose" / "compose.mcp.yml",
    REPO / "compose" / "compose.skill-runner.yml",
    REPO / "compose" / "compose.ai-core.yml",
]

ENV_EXCEPTIONS = {
    "KANBAN_OWNER_MODELS",       # per-owner routing, not the default
    "MEMORY_INJECT_MODELS",      # consent/enrollment allowlist
    "GOLDEN_EVAL_MODEL",         # explicit eval pin
    "MEMORY_EMBED_MODEL",        # embedding alias
    "HOMELAB_QWEN_VLLM_MODELS",  # reasoning-guard upstream scope
    "HOMELAB_QWEN_THINKING_OFF_MODELS",  # thinking-off upstream scope
}

# Default expressions that must never survive in wired runtime code.
LEGACY_DEFAULTS = [
    re.compile(r'os\.environ\.get\(\s*"[A-Z_]*MODEL[A-Z_]*"\s*,\s*"matrix-coder"\s*\)'),
    re.compile(r'\bor\s+"matrix-coder"'),
    re.compile(r'^\s*[a-z_]*model[a-z_]*\s*(?::[^=]+)?=\s*"matrix-coder"\s*$', re.M | re.I),
]
# Hardcoded current-model defaults are also drift: the knob must be present.
CURRENT_TWO_ARG_DEFAULT = re.compile(
    r'os\.environ\.get\(\s*"[A-Z_]*MODEL[A-Z_]*"\s*,\s*"matrix-main"\s*\)'
)
CURRENT_CONSTANT_DEFAULT = re.compile(
    r'^\s*[A-Z_]*MODEL[A-Z_]*\s*=\s*"matrix-main"\s*$', re.M
)
COMPOSE_HARD = re.compile(
    r"^\s*-\s*[A-Z_]*MODEL[A-Z_]*=(?:matrix-coder|matrix-main)\s*$", re.M
)
COMPOSE_BARE_FALLBACK = re.compile(r"\$\{([A-Z_]+):-(?:matrix-coder|matrix-main)\}")
ANY_SKILL_YML_ALIAS = re.compile(r"^\s*model_alias:\s*(\S*)\s*$", re.M)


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


def line_no(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def main() -> int:
    if not ENV_FILE.is_file():
        print(f"FAIL: {ENV_FILE} not found")
        return 1
    env = read_env()
    knob = env.get("HARNESS_DEFAULT_MODEL")
    if not knob:
        print("FAIL: HARNESS_DEFAULT_MODEL missing from .env")
        return 1
    print(f"knob: HARNESS_DEFAULT_MODEL={knob}")

    drift = []

    # A. Wired Python default expressions.
    for path in WIRED_CODE:
        if not path.is_file():
            drift.append(f"A: missing wired file {path.relative_to(REPO)}")
            continue
        text = path.read_text()
        rel = path.relative_to(REPO)
        for pattern in LEGACY_DEFAULTS:
            for match in pattern.finditer(text):
                drift.append(f"A: {rel}:{line_no(text, match.start())} legacy "
                             f"matrix-coder default {match.group(0).strip()!r}")
        for pattern in (CURRENT_TWO_ARG_DEFAULT, CURRENT_CONSTANT_DEFAULT):
            for match in pattern.finditer(text):
                drift.append(f"A: {rel}:{line_no(text, match.start())} hardcoded "
                             f"matrix-main default {match.group(0).strip()!r}; "
                             "use the HARNESS_DEFAULT_MODEL fallback chain")
        if re.search(r"^MODEL_ALIAS\s*=", text, re.M) or path in WIRED_CODE[3:6]:
            if "HARNESS_DEFAULT_MODEL" not in text:
                drift.append(f"A: {rel} declares a model default but has no "
                             "HARNESS_DEFAULT_MODEL reference")

    # B. Wired Compose fallbacks.
    for path in WIRED_COMPOSE:
        if not path.is_file():
            drift.append(f"B: missing wired file {path.relative_to(REPO)}")
            continue
        text = path.read_text()
        rel = path.relative_to(REPO)
        if "matrix-coder" in text:
            drift.append(f"B: {rel} still mentions matrix-coder in a wired Compose file")
        for match in COMPOSE_HARD.finditer(text):
            drift.append(f"B: {rel}:{line_no(text, match.start())} hardcoded "
                         f"model value {match.group(0).strip()!r}")
        for match in COMPOSE_BARE_FALLBACK.finditer(text):
            if match.group(1) == "HARNESS_DEFAULT_MODEL":
                continue
            drift.append(f"B: {rel}:{line_no(text, match.start())} bare fallback "
                         f"{match.group(0)!r}; nest it on HARNESS_DEFAULT_MODEL")

    # C. Catalog manifests: every explicit alias matches the knob. This
    # intentionally permits matrix-coder when knob=matrix-coder (full legacy
    # revert), while rejecting a stale legacy alias during matrix-main use.
    for path in sorted((REPO / "skills").glob("*/skill.yml")):
        text = path.read_text()
        rel = path.relative_to(REPO)
        for match in ANY_SKILL_YML_ALIAS.finditer(text):
            value = match.group(1)
            if value in ("", "none"):
                continue
            if value != knob:
                drift.append(f"C: {rel}:{line_no(text, match.start())} "
                             f"model_alias={value!r} != knob {knob!r}")

    # D. Local environment overrides.
    for key, value in env.items():
        if "MODEL" not in key or key == "HARNESS_DEFAULT_MODEL" or key in ENV_EXCEPTIONS:
            continue
        if value != knob:
            drift.append(f"D: .env {key}={value!r} != knob {knob!r}; set it to "
                         "the knob or document an ENV_EXCEPTIONS reason")

    if drift:
        print(f"\nDRIFT: {len(drift)} finding(s) — the default-model knob is "
              "not the single source of truth:\n")
        for finding in drift:
            print(f"  - {finding}")
        print("\nFix the pins (fallback chain on HARNESS_DEFAULT_MODEL) or "
              "document a deliberate exception in this test's docstring.")
        return 1

    n_yml = len(list((REPO / "skills").glob("*/skill.yml")))
    print(f"OK: no drift — {len(WIRED_CODE)} wired code files, "
          f"{len(WIRED_COMPOSE)} compose files, {n_yml} skill.yml manifests; "
          f"all resolve through HARNESS_DEFAULT_MODEL={knob}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

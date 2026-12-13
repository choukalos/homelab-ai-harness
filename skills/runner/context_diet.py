"""Context diet measurement (harness_todo P1-3 / P1-3a C1).

The P1-3 rule is **measure → scope, never guess**: which skills actually
fire, which MCP surfaces get called, and how heavy the injected context
is — with numbers on the table BEFORE any scoping cut is proposed
(P1-3a C1 gate). This module is the measurement surface:

  1. ``skill_firing_stats`` — population stats over the P2-1 execution-
     trace store (``execution_traces.load_traces``): per-skill job counts
     and outcomes across a window (default 30 days, the P1-3 measurement
     window). "Never fired in 60 days" is a PROPOSAL TRIGGER, never a
     removal warrant (Principle 2; P1-3 bullet 5).
  2. ``mcp_usage_stats`` — tool-call telemetry from the P2-1 telemetry
     sink (``execution_traces.load_telemetry``). The gateway telemetry
     callback is staged INERT (``TELEMETRY_ENABLED`` default false), so
     counts start accumulating at activation — the stats degrade to
     explicit zero-with-note, never an error.
  3. ``description_inventory`` — the injected-description audit (P1-3
     bullet 3): every skill.yml manifest (the mcp_skills ``list_skills``
     catalog) and every agents-skills ``SKILL.md`` frontmatter description
     (the pi startup catalog), with char-based token ESTIMATES and a
     pairwise-overlap report (families to consider merging behind router
     skills — merging itself is a Tier C proposal, never automatic).
  4. ``first_turn_components`` / ``render_report_md`` — the C1 deliverable:
     the client × component × tokens (first turn) context budget report.
     Runtime-measured components (pi's real system prompt / tool
     declarations) come from ``pi-extensions/context-budget.ts`` (one
     line per session in ``~/.pi/metrics.jsonl``) and the chat-side
     per-request estimate in skill-runner ``_chat_direct``; the gateway
     side rides LiteLLM's existing prometheus callback (no new code).
     This module fills every component it CAN measure host-side and
     marks the runtime ones "measured at runtime — see source".

Token numbers are ESTIMATES: ``ceil(chars / 4)`` — a labelled heuristic,
never presented as exact tokenizer output (the real tokenizer numbers
come from the runtime instruments above).

Storage: read-only over the P2-1 trace store (same env names —
``EXECUTION_TRACES_DIR`` / ``MEMORY_PROFILE_DIR``). Pure stdlib + lazy
pyyaml (a runner dependency); host-testable standalone. FAIL-SAFE: every
public function degrades to zeroed counts / empty lists on any error —
measurement must never take a caller down.

CLI:
    python3 skills/runner/context_diet.py report [--days 30]
        [--out docs/harness/CONTEXT_BUDGET.md] [--json]
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import execution_traces  # sibling module (P2-1 trace store)

logger = logging.getLogger("skill_runner.context_diet")

DEFAULT_DAYS = 30           # the P1-3 measurement window
CHARS_PER_TOKEN = 4         # labelled estimate heuristic
# Overlap floor for "merge-candidate description families". Measured
# 2026-12-13: the real catalogs' strongest pair is one-page-arcade-2d ↔
# -3d at Jaccard 0.288; the digest-* family is a pipeline of distinct
# consumers (not redundancy), and the review triad has distinct scopes —
# 0.25 surfaces real candidates without drowning in related-but-distinct
# pairs (0.15–0.20 band). Merging is Tier C propose-only regardless.
OVERLAP_THRESHOLD = 0.25
OVERLAP_MIN_INTERSECTION = 5  # content words shared before a pair counts

# Repo root = parent of the runner dir (dev layout: <repo>/skills/runner).
REPO_ROOT = Path(__file__).resolve().parent.parent.parent

# Frontmatter block of an agents-skills SKILL.md.
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def est_tokens(text: Any) -> int:
    """Char-based token ESTIMATE (ceil(chars/4)). Never exact — labelled."""
    try:
        return max(0, math.ceil(len(str(text or "")) / CHARS_PER_TOKEN))
    except Exception:  # noqa: BLE001
        return 0


def _window_start(days: Any) -> datetime:
    try:
        d = float(days)
    except (TypeError, ValueError):
        d = float(DEFAULT_DAYS)
    return datetime.now(timezone.utc) - timedelta(days=d)


# ── 1. Skill firing stats (P1-3 bullet 1: "which skills fire") ─────
def skill_firing_stats(days: Any = DEFAULT_DAYS,
                       store_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Per-skill job outcomes over the window, from the P2-1 trace store.

    Returns {days, window_start, jobs_total, by_skill: {skill: {total,
    completed, failed, other}}, fired_skills}. METADATA ONLY — trace rows
    never carry conversation text. Degrades to zeros when the store is
    empty/unavailable.
    """
    out: Dict[str, Any] = {
        "days": days if isinstance(days, int) else DEFAULT_DAYS,
        "jobs_total": 0,
        "by_skill": {},
        "fired_skills": [],
    }
    try:
        cutoff = _window_start(days).isoformat()
        rows = execution_traces.load_traces(store_dir)
        by_skill: Dict[str, Dict[str, int]] = {}
        total = 0
        for r in rows:
            if str(r.get("recorded_at") or "") < cutoff:
                continue
            total += 1
            skill = str(r.get("skill") or "?")
            status = str(r.get("status") or "?")
            bucket = by_skill.setdefault(
                skill, {"total": 0, "completed": 0, "failed": 0, "other": 0})
            bucket["total"] += 1
            if status == "completed":
                bucket["completed"] += 1
            elif status in ("failed", "interrupted"):
                bucket["failed"] += 1
            else:
                bucket["other"] += 1
        out["window_start"] = cutoff
        out["jobs_total"] = total
        out["by_skill"] = dict(sorted(by_skill.items()))
        out["fired_skills"] = sorted(by_skill)
    except Exception as exc:  # noqa: BLE001 - measurement never fails a caller
        logger.warning("context_diet: skill_firing_stats failed: %s — fix: "
                       "check the execution-trace store is reachable", exc)
        out["error"] = str(exc)[:200]
    return out


# ── 2. MCP / tool usage stats (P1-3 bullet 1: "which MCP servers get
#       called") ─────────────────────────────────────────────────────
def mcp_usage_stats(days: Any = DEFAULT_DAYS,
                    store_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Tool-call telemetry over the window, from the P2-1 telemetry sink.

    The gateway telemetry callback (``litellm/homelab_telemetry.py``) is
    staged INERT until ``TELEMETRY_ENABLED=true`` + the batched recreate,
    so ``tool_calls`` is 0 with an explicit note until activation —
    counts accumulate from then on. Never raises.
    """
    out: Dict[str, Any] = {
        "days": days if isinstance(days, int) else DEFAULT_DAYS,
        "events_total": 0,
        "tool_calls": 0,
        "by_tool": {},
        "note": ("tool-call telemetry accumulates from gateway telemetry "
                 "activation (TELEMETRY_ENABLED=true + batched recreate); "
                 "staged inert until then"),
    }
    try:
        cutoff = _window_start(days).isoformat()
        rows = execution_traces.load_telemetry(store_dir)
        by_tool: Dict[str, int] = {}
        events = 0
        tools = 0
        for r in rows:
            if str(r.get("ts") or "") < cutoff:
                continue
            events += 1
            if r.get("event") == "tool_call":
                tools += 1
                tool = str(r.get("tool") or "?")
                by_tool[tool] = by_tool.get(tool, 0) + 1
        out["window_start"] = cutoff
        out["events_total"] = events
        out["tool_calls"] = tools
        out["by_tool"] = dict(sorted(by_tool.items()))
    except Exception as exc:  # noqa: BLE001
        logger.warning("context_diet: mcp_usage_stats failed: %s — fix: "
                       "check the execution-trace store is reachable", exc)
        out["error"] = str(exc)[:200]
    return out


# ── 3. Injected-description inventory + overlap audit ───────────────
def _parse_frontmatter(text: str) -> Dict[str, str]:
    """Minimal ``key: value`` frontmatter parse (name/description only)."""
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}
    out: Dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        key = key.strip().lower()
        if key in ("name", "description"):
            out[key] = val.strip().strip("'\"")
    return out


def description_inventory(repo_root: Optional[Path] = None) -> Dict[str, Any]:
    """Audit the two injected-description catalogs (P1-3 bullet 3).

    - ``runner_catalog``: ``skills/*/skill.yml`` manifests — the source
      behind the mcp_skills ``list_skills`` gateway catalog.
    - ``pi_catalog``: ``agents-skills/*/SKILL.md`` frontmatter — the
      name+description block pi loads at startup (progressive disclosure:
      body loads on demand).

    Each entry: {name, description, est_tokens}. Plus totals and a
    pairwise-overlap report (word-set Jaccard ≥ OVERLAP_THRESHOLD) — the
    merge-candidate families. Merging families behind router skills is a
    Tier C proposal (proposals/ lifecycle), never automatic (P0-2
    direct-edit ban; Principle 2 — no capability removal without ablation
    evidence + approval). Never raises.
    """
    root = Path(repo_root) if repo_root else REPO_ROOT
    out: Dict[str, Any] = {
        "runner_catalog": [], "pi_catalog": [],
        "runner_total_tokens": 0, "pi_total_tokens": 0,
        "catalog_duplicates": [], "overlaps": [],
    }
    try:
        runner_dir = root / "skills"
        if runner_dir.is_dir():
            for d in sorted(runner_dir.iterdir()):
                yml = d / "skill.yml"
                if not d.is_dir() or not yml.is_file():
                    continue
                try:
                    import yaml  # lazy: runner dependency
                    data = yaml.safe_load(yml.read_text(
                        encoding="utf-8", errors="replace")) or {}
                except Exception:  # noqa: BLE001 - bad manifest, skip row
                    continue
                if not isinstance(data, dict):
                    continue
                desc = str(data.get("description") or "")
                out["runner_catalog"].append({
                    "name": d.name,
                    "description": desc[:300],
                    "est_tokens": est_tokens(d.name) + est_tokens(desc),
                })
        pi_dir = root / "agents-skills"
        if pi_dir.is_dir():
            for d in sorted(pi_dir.iterdir()):
                md = d / "SKILL.md"
                if not d.is_dir() or not md.is_file():
                    continue
                try:
                    fm = _parse_frontmatter(md.read_text(
                        encoding="utf-8", errors="replace")[:4000])
                except Exception:  # noqa: BLE001
                    continue
                desc = fm.get("description", "")
                out["pi_catalog"].append({
                    "name": fm.get("name") or d.name,
                    "description": desc[:300],
                    "est_tokens": est_tokens(fm.get("name") or d.name)
                    + est_tokens(desc),
                })
        out["runner_total_tokens"] = sum(
            e["est_tokens"] for e in out["runner_catalog"])
        out["pi_total_tokens"] = sum(
            e["est_tokens"] for e in out["pi_catalog"])
        # Cross-catalog duplicates: the SAME skill exposed in both catalogs
        # (dash vs underscore naming). Informational — not an overlap
        # merge candidate.
        runner_norm = {_norm_name(e["name"]) for e in out["runner_catalog"]}
        pi_norm = {_norm_name(e["name"]) for e in out["pi_catalog"]}
        out["catalog_duplicates"] = sorted(runner_norm & pi_norm)
        out["overlaps"] = _overlap_pairs(out["pi_catalog"]
                                         + out["runner_catalog"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("context_diet: description_inventory failed: %s — "
                       "fix: check the skills catalog is readable", exc)
        out["error"] = str(exc)[:200]
    return out


_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "of", "to", "for", "in", "on", "with",
    "is", "are", "as", "by", "from", "at", "this", "that", "it", "its",
    "no", "not", "only", "per", "via", "into", "one", "two", "all",
})


def _norm_name(name: str) -> str:
    return str(name or "").replace("-", "_").lower()


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", str(text or "").lower())
            if len(w) > 2 and w not in _STOPWORDS}


def _overlap_pairs(entries: List[Dict[str, Any]],
                   limit: int = 15) -> List[Dict[str, Any]]:
    """Pairwise description-overlap candidates (Jaccard floor)."""
    pairs: List[Tuple[float, str, str]] = []
    word_sets = [(e["name"], _words(e.get("description", "")))
                 for e in entries]
    for i in range(len(word_sets)):
        name_a, set_a = word_sets[i]
        if not set_a:
            continue
        for j in range(i + 1, len(word_sets)):
            name_b, set_b = word_sets[j]
            if not set_b:
                continue
            # Same skill in both catalogs (dash vs underscore) is a
            # catalog duplicate (reported separately), not an overlap.
            if _norm_name(name_a) == _norm_name(name_b):
                continue
            inter = len(set_a & set_b)
            if inter < OVERLAP_MIN_INTERSECTION:
                continue
            union = len(set_a | set_b)
            jac = inter / union if union else 0.0
            if jac >= OVERLAP_THRESHOLD:
                pairs.append((round(jac, 3), name_a, name_b))
    pairs.sort(key=lambda p: -p[0])
    return [{"jaccard": j, "a": a, "b": b} for j, a, b in pairs[:limit]]


def never_fired(inventory_names: List[str],
                fired_skills: List[str]) -> List[str]:
    """Inventory skills with zero jobs in the window (PROPOSAL TRIGGER
    only — never a removal warrant: Principle 2 / P1-3 bullet 5)."""
    fired = set(fired_skills)
    return [n for n in sorted(inventory_names) if n not in fired]


# ── 4. First-turn context budget report (P1-3a C1 deliverable) ──────
def first_turn_components(days: Any = DEFAULT_DAYS,
                          store_dir: Optional[Path] = None,
                          repo_root: Optional[Path] = None) -> Dict[str, Any]:
    """Client × component × tokens (first turn) — everything measurable
    host-side; runtime-measured components are marked as such.

    Chat-side system prompt: the fixed prompt in skill-runner
    ``_chat_direct`` (measured here from the source constant shape);
    memory block: the M5 lean default budget (1500 tokens). Pi-side:
    the root context file (AGENTS.md) is measured here; the live
    system-prompt / tool-declaration / skill-catalog weights come from
    ``pi-extensions/context-budget.ts`` (metrics.jsonl). Gateway side:
    LiteLLM prometheus first-request ``prompt_tokens`` (no new code).
    """
    root = Path(repo_root) if repo_root else REPO_ROOT
    inv = description_inventory(root)
    agents_md = root / "AGENTS.md"
    agents_tokens = 0
    try:
        if agents_md.is_file():
            agents_tokens = est_tokens(agents_md.read_text(
                encoding="utf-8", errors="replace"))
    except Exception:  # noqa: BLE001
        pass
    # The fixed chat system prompt (skills/runner/main.py _chat_direct).
    chat_system_prompt = (
        "You are a helpful AI assistant optimised for voice and mobile "
        "delivery. Give SHORT, DIRECT answers. Use plain language suitable "
        "for spoken playback."
    )
    return {
        "days": days,
        "pi": {
            "root_context_file_agents_md_tokens": agents_tokens,
            "skill_catalog_name_desc_tokens": inv["pi_total_tokens"],
            "skill_catalog_count": len(inv["pi_catalog"]),
            "system_prompt_tokens": "measured at runtime — "
                                    "pi-extensions/context-budget.ts",
            "tool_definition_tokens": "measured at runtime — "
                                      "pi-extensions/context-budget.ts",
        },
        "chat": {
            "system_prompt_tokens": est_tokens(chat_system_prompt),
            "memory_block_default_budget_tokens": 1500,
            "per_request_estimate": "logged by skill-runner _chat_direct "
                                    "(est_pre_user_tokens, metadata only)",
        },
        "gateway": {
            "first_request_prompt_tokens": (
                "LiteLLM prometheus callback (already live): query "
                "first-request prompt_tokens per client as the baseline — "
                "no new code (P1-3a C1)"),
        },
        "inventory": inv,
    }


def render_report_md(components: Dict[str, Any],
                     firing: Dict[str, Any],
                     mcp: Dict[str, Any]) -> str:
    """Render the context budget report (markdown, committed artifact)."""
    inv = components.get("inventory", {})
    pi = components.get("pi", {})
    chat = components.get("chat", {})
    lines: List[str] = [
        "# Context Budget Report (P1-3a C1)",
        "",
        "_Generated by `python3 skills/runner/context_diet.py report` — "
        f"window {components.get('days', DEFAULT_DAYS)} days. Token figures "
        "are ESTIMATES (ceil(chars/4)) except where marked runtime-measured. "
        "Regenerate after scoping changes for the C1 before/after gate._",
        "",
        "## First-turn composition (client × component × tokens)",
        "",
        "| Client | Component | Tokens (est.) | Source |",
        "|---|---|---|---|",
        f"| pi | root context file (AGENTS.md) | "
        f"{pi.get('root_context_file_agents_md_tokens', 0)} | measured host-side |",
        f"| pi | skill catalog (name+description × "
        f"{pi.get('skill_catalog_count', 0)}) | "
        f"{pi.get('skill_catalog_name_desc_tokens', 0)} | measured host-side |",
        f"| pi | system prompt | {pi.get('system_prompt_tokens', 'n/a')} | "
        "runtime — `pi-extensions/context-budget.ts` → ~/.pi/metrics.jsonl |",
        f"| pi | tool definitions | "
        f"{pi.get('tool_definition_tokens', 'n/a')} | "
        "runtime — `pi-extensions/context-budget.ts` → ~/.pi/metrics.jsonl |",
        f"| chat | system prompt | "
        f"{chat.get('system_prompt_tokens', 0)} | measured host-side "
        "(_chat_direct constant) |",
        f"| chat | memory block | "
        f"{chat.get('memory_block_default_budget_tokens', 0)} (default "
        "budget) | M5 lean default; per-request actuals in skill-runner logs "
        "(`est_pre_user_tokens`) |",
        "| gateway | first-request prompt_tokens | — | LiteLLM prometheus "
        "callback (no new code); per-key/per-model baseline query |",
        "",
        "## Skill firing (measurement window)",
        "",
        f"- jobs in window: **{firing.get('jobs_total', 0)}** "
        f"(window start {firing.get('window_start', '?')})",
        f"- skills fired: {firing.get('fired_skills') or '_none yet_'}",
        "",
        "| skill | total | completed | failed | other |",
        "|---|---|---|---|---|",
    ]
    by_skill = firing.get("by_skill", {})
    if by_skill:
        for skill, b in by_skill.items():
            lines.append(f"| {skill} | {b.get('total', 0)} | "
                         f"{b.get('completed', 0)} | {b.get('failed', 0)} | "
                         f"{b.get('other', 0)} |")
    else:
        lines.append("| _no jobs in window yet_ | 0 | 0 | 0 | 0 |")
    lines += [
        "",
        "_\"Never fired in the window\" is a PROPOSAL TRIGGER, never a "
        "removal warrant (Principle 2 — removal needs ablation evidence + "
        "approval; P1-3 bullet 5)._",
        "",
        "## MCP / tool usage (gateway telemetry)",
        "",
        f"- events in window: {mcp.get('events_total', 0)}; tool calls: "
        f"{mcp.get('tool_calls', 0)}",
        f"- note: {mcp.get('note', '')}",
        "",
        "## Injected-description inventory (P1-3 bullet 3 audit)",
        "",
        f"- runner catalog (mcp_skills `list_skills` source): "
        f"{len(inv.get('runner_catalog', []))} skills, "
        f"~{inv.get('runner_total_tokens', 0)} tokens",
        f"- pi catalog (agents-skills SKILL.md frontmatter): "
        f"{len(inv.get('pi_catalog', []))} skills, "
        f"~{inv.get('pi_total_tokens', 0)} tokens",
        f"- cross-catalog duplicates (same skill in both catalogs, "
        f"informational): {len(inv.get('catalog_duplicates', []))} "
        f"({', '.join(inv.get('catalog_duplicates', [])[:8])}"
        f"{' …' if len(inv.get('catalog_duplicates', [])) > 8 else ''})",
        "",
        "### Overlap candidates (Jaccard ≥ "
        f"{OVERLAP_THRESHOLD}) — merge families only via proposals/",
        "",
    ]
    overlaps = inv.get("overlaps", [])
    if overlaps:
        for o in overlaps:
            lines.append(f"- `{o['a']}` ↔ `{o['b']}` "
                         f"(jaccard {o['jaccard']})")
    else:
        lines.append("- none above threshold")
    lines += [
        "",
        "## C1 gate status (P1-3a)",
        "",
        "- Numbers exist for the inventory + host-measurable components. "
        "Runtime numbers (pi system prompt / tool declarations; chat "
        "per-request actuals; gateway first-request baseline) land with "
        "the context-budget extension's first sessions and the next "
        "litellm recreate — **no C2 scoping cut may be proposed before "
        "those numbers exist** (measure → scope, never guess).",
        "- Grafana panel: deferred to P3-3 (staged compose scope); data "
        "surfaces (/api/traces/summary, /metrics) are ready.",
        "- Weekly refresh: re-run `python3 skills/runner/context_diet.py "
        "report --out docs/harness/CONTEXT_BUDGET.md` (scheduler-able; "
        "the weekly harness_reflection/memory_review digest cadence "
        "already exists).",
        "",
    ]
    return "\n".join(lines)


def build_report(days: Any = DEFAULT_DAYS,
                 store_dir: Optional[Path] = None,
                 repo_root: Optional[Path] = None) -> Dict[str, Any]:
    """Everything the report needs (also the --json shape)."""
    return {
        "components": first_turn_components(days, store_dir, repo_root),
        "firing": skill_firing_stats(days, store_dir),
        "mcp": mcp_usage_stats(days, store_dir),
    }


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Context diet measurement (P1-3/P1-3a C1)")
    parser.add_argument("command", choices=["report"])
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--out", default=None,
                        help="write the markdown report here "
                             "(default: docs/harness/CONTEXT_BUDGET.md)")
    parser.add_argument("--json", action="store_true",
                        help="print JSON instead of writing markdown")
    args = parser.parse_args(argv)

    report = build_report(args.days)
    if args.json:
        print(json.dumps(report, indent=2, default=str))
        return 0
    out = Path(args.out) if args.out else REPO_ROOT / "docs" / "harness" / "CONTEXT_BUDGET.md"
    md = render_report_md(report["components"], report["firing"],
                          report["mcp"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(f"context diet report written: {out} "
          f"(jobs in window: {report['firing'].get('jobs_total', 0)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
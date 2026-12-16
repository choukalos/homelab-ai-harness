"""M2 dreamer WRITE passes — memory_todo.md §4 Phase M2 (Option C + Q2/Q7).

The M2 completion of the dreaming loop. The read-only gap-analysis pass
lives in ``dreaming.py`` (findings artifacts); this module executes the
WRITE side within the P1-4 autonomy ladder:

  Tier A (automatic, always logged with evidence + revert path):
    - episodic summary records (Q2 Option A: type=episodic, session_id
      back-link, ~200-500 tok, NOT injected by default — reachable via
      memory_search only; the injection path filters ``inject: false``);
    - dedupe MERGE execution (keep the newer/more important memory,
      delete the stale twin through interface.delete_memory — which
      writes the tombstone — and mark the record status=superseded
      linked to the keeper via supersedes_id; NEVER a silent drop).
      HARNESS-IMPLICATION GATE (TODO 3, 2026-12-12): findings whose
      signal carries a harness_implication (supersede_stem /
      snapshot_restatement — the write-time dedupe guard in policy.py
      missed the pair) are SKIPPED by default
      (merge_harness_findings=False, MEMORY_DREAMER_MERGE_HARNESS):
      the detection-logic review is a harness-behavior change and stays
      PROPOSE-ONLY via proposals/ (human transitions, cli/proposals.sh)
      — auto-merging would silently paper over the gap. Pure
      token_overlap duplicates (statistical, not a policy mismatch)
      still merge.
    - confidence-decay writes (Q7): inferred records unconfirmed 60d
      -> flagged for the digest; 120d -> status=expired. Stated facts
      NEVER auto-expire (the decay pass only touches origin=inferred).
  Tier B (auto-written, digest-flagged — inferred-preference writes):
    - Option C hybrid pattern synthesis: DETERMINISTIC candidate
      generation (repeated-observation clustering over the admitted
      corpus) feeds the LLM only for NAMING/SCOPING (``namer`` callable,
      injected — this module never opens a socket). Every candidate
      carries >= 2 machine-checked evidence refs and a min-observation
      floor (one-off requests never become preferences). Confidence
      lifecycle: inferred starts 0.3-0.5 (default 0.4), rises on
      re-confirmation (capped 0.9), Q7 decay 60d flag / 120d expire.
  Weekly sub-pass (Sunday): contradiction sweep (flag-only) +
    supersede-chain repair (resolve which statement is current; link
    supersedes_id + status=superseded — never silently dropped).

Hard rules (code-enforced HERE, not just in prompts — memory_todo M2):
  - never write a fact whose text matches a tombstone (the write goes
    through ``interface.write_dreamer_fact``, which re-checks
    ``records.is_tombstoned`` — fail-closed);
  - never write assistant/quoted text as user statements (quoted-text
    rejection + assistant-source rejection in the write path and in
    candidate validation);
  - every write carries evidence_refs (>=2 for inferred candidates) and
    a scope tag;
  - hypotheticals never become facts (rejected);
  - empty result is a valid outcome (every pass returns a result dict);
  - family keys only: writes are refused for any user outside
    ``MEMORY_DREAMER_FAMILY_KEYS`` (default chuck,dylan — agent/service
    keys excluded, guest keys deferred to M6).

Pure stdlib on top of the interface + records layers: unit-testable
with fakes (no mem0, no Qdrant, no MySQL, no network), same pattern as
the rest of the package. The LLM namer is INJECTED (the skill wires the
runner's LiteLLM client or a deterministic fallback).
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import consent as _consent
from . import records as _records

logger = logging.getLogger("memory.synthesis")

# ── Versioned prompt files (skills/memory_dreamer/prompts/) ──────────
# Changes are reviewed like code (ChatGPT §5 rule, adopted). The module
# resolves the directory at call time so tests + env changes take effect
# without a reimport; a missing/unreadable file falls back to the
# embedded default (the pass must never die on a missing prompt file).
DEFAULT_PROMPTS_DIR = Path(
    os.environ.get(
        "MEMORY_DREAMER_PROMPTS_DIR",
        str(Path(__file__).resolve().parents[2] / "memory_dreamer" / "prompts"),
    )
)
PROMPT_FILES = ("extract.md", "dream.md", "profile.md")
PROMPT_VERSION_RE = re.compile(r"prompt-version:\s*(\S+)")

_EMBEDDED_PROMPTS: Dict[str, str] = {
    "extract.md": """\
<!-- prompt-version: 1 -->
# Extraction prompt (versioned — changes reviewed like code)

Extract DURABLE facts about the user from the evidence listed below.

Rules (code-enforced elsewhere — the prompt states them for the model):
- Only facts the USER stated or clearly demonstrated. NEVER infer from
  assistant messages, quoted text, docs, or tool output.
- One fact per bullet; neutral third person ("User prefers ...").
- Never store hypotheticals ("would", "if", "might") as facts.
- Every fact lists its evidence memory ids.
""",
    "dream.md": """\
<!-- prompt-version: 1 -->
# Dream synthesis prompt (versioned — changes reviewed like code)

You are naming a RECURRING PATTERN already detected deterministically
from the user's own memories. The candidate evidence (>= 2 memory ids)
is pre-computed and machine-checked — you only NAME and SCOPE it.

Output JSON: {"name": "<short slug>", "statement": "<one neutral
third-person sentence>", "scope_tag": "global|domain|project|task"}.

Hard rules:
- The statement must be supported by EVERY listed evidence item.
- Never quote the user verbatim; never use assistant voice.
- Never introduce a fact that is not in the evidence.
- If the evidence does not support a pattern, output {"name": null}.
""",
    "profile.md": """\
<!-- prompt-version: 1 -->
# Profile section prompt (versioned — changes reviewed like code)

Delta-only profile updates: emit ONLY changed/added bullets with stable
field keys and evidence memory ids. User corrections (stated) always
override inferences; prior values are linked, never silently dropped.
""",
}


def load_prompt(name: str, prompts_dir: Optional[Path] = None) -> Tuple[str, str]:
    """Load one versioned prompt file. Returns ``(text, version)``.

    Resolution order: ``prompts_dir`` argument -> ``MEMORY_DREAMER_PROMPTS_DIR``
    -> the skill-dir default. Missing/unreadable -> the embedded default
    (non-fatal). The version is the ``prompt-version:`` marker (or the
    embedded default's marker).
    """
    name = str(name or "")
    if name not in PROMPT_FILES:
        raise ValueError(f"unknown prompt {name!r} (known: {PROMPT_FILES}) "
                         "— fix: pass one of the known prompts")
    base = Path(prompts_dir) if prompts_dir else DEFAULT_PROMPTS_DIR
    try:
        text = (base / name).read_text()
        if text.strip():
            m = PROMPT_VERSION_RE.search(text)
            return text, (m.group(1) if m else "0")
    except OSError:
        pass
    text = _EMBEDDED_PROMPTS[name]
    m = PROMPT_VERSION_RE.search(text)
    return text, (m.group(1) if m else "0")


# ── Config ────────────────────────────────────────────────────────────
FAMILY_KEYS_DEFAULT = "chuck,dylan"


@dataclass
class SynthConfig:
    """Knobs for the M2 write passes (env-driven defaults)."""

    synthesis_enabled: bool = True
    episodic_enabled: bool = True
    # Min-observation floor: a candidate needs at least this many
    # DISTINCT evidence memories (>=2 — a one-off request never becomes
    # a preference; the plan's "min 2-3 observations").
    min_observations: int = 2
    # Confidence lifecycle (Q7 + Option C): inferred starts in 0.3-0.5,
    # rises on re-confirmation (step), capped at 0.9.
    initial_confidence: float = 0.4
    confidence_step: float = 0.1
    confidence_cap: float = 0.9
    # Q7 decay (inferred only — stated facts never auto-expire):
    # unconfirmed 60d -> flagged for digest; 120d -> status=expired.
    decay_flag_days: int = 60
    decay_expire_days: int = 120
    # Dedupe MERGE execution (Tier A) — bounded per run.
    merge_enabled: bool = True
    max_merges_per_run: int = 10
    # Harness-implication gate (write-time dedupe gap, TODO 3 / tier-2
    # proposal review 2026-12-12): duplication findings whose signal
    # carries a harness_implication (supersede_stem /
    # snapshot_restatement) mean the WRITE-TIME dedupe detection
    # (policy.py) missed a pair — reviewing/tightening that detection
    # logic is a harness-behavior change and is PROPOSE-ONLY via the
    # proposals/ lifecycle (human transitions via cli/proposals.sh).
    # The Tier A merge executor therefore never deletes on those
    # findings by default; pure statistical token_overlap duplicates
    # (no policy mismatch — not a harness gap) still merge.
    merge_harness_findings: bool = False
    # Writes only for these keys (family keys per Chuck 2026-12-11;
    # agent/service excluded, guests deferred to M6).
    family_keys: Tuple[str, ...] = ("chuck", "dylan")
    # Bounded output (the artifact is signal, not noise).
    max_writes_per_run: int = 10

    @classmethod
    def from_env(cls) -> "SynthConfig":
        def _b(name: str, default: bool) -> bool:
            raw = os.environ.get(name)
            if raw is None or not raw.strip():
                return default
            return raw.strip().lower() in ("1", "true", "yes", "on")

        def _i(name: str, default: int) -> int:
            try:
                return int(os.environ.get(name, "").strip() or default)
            except ValueError:
                return default

        def _f(name: str, default: float) -> float:
            try:
                return float(os.environ.get(name, "").strip() or default)
            except ValueError:
                return default

        raw_keys = (os.environ.get("MEMORY_DREAMER_FAMILY_KEYS") or "").strip()
        keys = tuple(
            k.strip().lower() for k in (raw_keys or FAMILY_KEYS_DEFAULT).split(",")
            if k.strip()
        ) or ("chuck", "dylan")
        return cls(
            synthesis_enabled=_b("MEMORY_DREAMER_SYNTHESIS_ENABLED", True),
            episodic_enabled=_b("MEMORY_DREAMER_EPISODIC_ENABLED", True),
            min_observations=max(2, _i("MEMORY_DREAMER_MIN_OBSERVATIONS", 2)),
            initial_confidence=_f("MEMORY_DREAMER_INIT_CONFIDENCE", 0.4),
            confidence_step=_f("MEMORY_DREAMER_CONFIDENCE_STEP", 0.1),
            confidence_cap=_f("MEMORY_DREAMER_CONFIDENCE_CAP", 0.9),
            decay_flag_days=_i("MEMORY_DREAMER_DECAY_FLAG_DAYS", 60),
            decay_expire_days=_i("MEMORY_DREAMER_DECAY_EXPIRE_DAYS", 120),
            merge_enabled=_b("MEMORY_DREAMER_MERGE_ENABLED", True),
            max_merges_per_run=_i("MEMORY_DREAMER_MAX_MERGES", 10),
            merge_harness_findings=_b(
                "MEMORY_DREAMER_MERGE_HARNESS", False),
            family_keys=keys,
            max_writes_per_run=_i("MEMORY_DREAMER_MAX_WRITES", 10),
        )


# ── Hard-rule helpers (code-enforced, not prompt-only) ────────────────
_QUOTED_TEXT_RE = re.compile(
    r'''^\s*["“”'].*["“”']\s*$'''             # wholly quoted text
    r'''|^(?:the\s+)?(?:user|they|he|she)\s+(?:said|asked|wrote|quoted)\b'''
    r'''|^(?:assistant|ai|bot|system|tool)\s*:\s*'''
    r'''|["“”']\s*[,;—-]?\s*(?:he|she|they|the\s+user)\s+(?:said|added|wrote|quoted)\b'''
    r'''|\b(?:he|she|they|the\s+user)\s+(?:said|quoted),?\s*["“”']''',
    re.IGNORECASE,
)
_HYPOTHETICAL_RE = re.compile(
    r"(?i)\b(what\s+if|suppose|would\s+(?:happen|be|it)|if\s+i\s(?!am)|"
    r"might\s+want\s+to\s+try| hypothetical)\b"
)
_ASSISTANT_SOURCE_TAGS = ("assistant", "ai", "bot", "system", "tool",
                          "harness", "harness_reflection_assistant")


def looks_quoted(text: str) -> bool:
    """True when the text is quoted/attributed speech, not a user statement.

    Heuristic (conservative): wholly-quoted text, attribution prefixes
    ("the user said ...", "assistant: ..."), or quote-then-attribution
    shapes. False positives are SAFE (a rejected candidate is re-derived
    next run); false negatives are caught by the evidence check.
    """
    t = (text or "").strip()
    if not t:
        return False
    return bool(_QUOTED_TEXT_RE.search(t))


def looks_hypothetical(text: str) -> bool:
    return bool(_HYPOTHETICAL_RE.search(text or ""))


def is_assistant_source(metadata: Optional[Dict]) -> bool:
    """True when a record's provenance marks it assistant/tool-derived.

    Never synthesized from (memory_todo M2 hard rule: never infer from
    assistant messages, quoted text, docs, or tool output).
    """
    meta = metadata or {}
    src = str(meta.get("source") or "").strip().lower()
    if src in _ASSISTANT_SOURCE_TAGS:
        return True
    role = str(meta.get("role") or "").strip().lower()
    return role in ("assistant", "system", "tool", "function")


def is_family_key(user_id: str, cfg: Optional[SynthConfig] = None) -> bool:
    """True when the user is a family key allowed for dreamer writes."""
    cfg = cfg or SynthConfig.from_env()
    return str(user_id or "").strip().lower() in set(cfg.family_keys)


def _token_set(text: str) -> set:
    return {t for t in re.split(r"[^a-z0-9]+", (text or "").lower()) if len(t) > 2}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def _parse_ts(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        ts = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


# ── Deterministic candidate generation (Option C, stage 1) ───────────
def generate_candidates(memories: List[dict],
                        cfg: SynthConfig) -> List[Dict[str, Any]]:
    """Deterministic repeated-observation candidates from admitted memories.

    Clustering: greedy token-overlap clusters (jaccard >= 0.34 — looser
    than the dedupe threshold on purpose: a PATTERN is rephrased, a
    duplicate is near-identical) over user-attributed, non-medical,
    non-episodic memories. A cluster becomes a candidate only when it
    holds >= ``cfg.min_observations`` DISTINCT memory ids (the
    min-observation floor — one-off requests never become preferences)
    and every member passes the hard rules (not quoted, not
    hypothetical, not assistant/tool-derived).

    Returns [{"key", "evidence": [ids], "texts": [...], "scope"}] sorted
    by evidence count desc. Pure — no store access.
    """
    members: List[Tuple[dict, set]] = []
    for m in memories or []:
        text = str(m.get("text") or "").strip()
        meta = m.get("metadata") or {}
        if not text or len(_token_set(text)) < 3:
            continue
        if is_assistant_source(meta):
            continue
        src = str(meta.get("source") or "").strip().lower()
        # Dreamer-written facts (synthesis/episodic) are never re-mined
        # as pattern evidence — re-confirmation handles them instead.
        if meta.get("dreamer") is True or src in (
                "dreamer_synthesis", "dreamer_episodic"):
            continue
        if looks_quoted(text) or looks_hypothetical(text):
            continue
        tag = _consent.scope_tag(m.get("source"), meta)
        if tag in (_consent.SCOPE_MEDICAL,):
            continue
        if str(meta.get("kind") or "") == "episodic" or tag == "episodic":
            continue
        members.append((m, _token_set(text)))
    members.sort(key=lambda mt: -len(mt[1]))

    clusters: List[Tuple[List[dict], set]] = []
    for m, toks in members:
        placed = False
        for cluster, centroid in clusters:
            if _jaccard(toks, centroid) >= 0.34:
                cluster.append(m)
                # Grow the centroid toward the cluster mean (deterministic:
                # union of tokens — stable regardless of insertion order).
                centroid |= toks
                placed = True
                break
        if not placed:
            clusters.append(([m], set(toks)))

    out: List[Dict[str, Any]] = []
    for cluster, _centroid in clusters:
        ids = [str(m.get("id") or "") for m in cluster]
        ids = [i for i in dict.fromkeys(ids) if i]
        if len(ids) < max(2, int(cfg.min_observations)):
            continue  # min-observation floor
        scope = "global"
        scopes = {str((m.get("metadata") or {}).get("scope")
                      or m.get("source") or "private") for m in cluster}
        if scopes and "household" in scopes:
            scope = "domain"
        out.append({
            "key": "|".join(sorted(ids))[:120],
            "evidence": ids,
            "texts": [str(m.get("text") or "") for m in cluster],
            "scope": scope,
        })
    out.sort(key=lambda c: -len(c["evidence"]))
    return out[: max(1, int(cfg.max_writes_per_run))]


def build_candidate_statement(texts: List[str]) -> str:
    """Deterministic fallback statement (used when no LLM namer is wired).

    Not an LLM claim — a neutral aggregate: count + shared content tokens.
    """
    sets = [_token_set(t) for t in texts if t.strip()]
    if not sets:
        return ""
    shared: set = set(sets[0])
    for s in sets[1:]:
        shared &= s
    if not shared:
        shared = set().union(*sets)
    words = sorted(shared)[:8]
    return (
        f"User shows a recurring pattern around: {', '.join(words)} "
        f"(observed {len(sets)}x)"
    )


# ── The synthesis pass (Tier B writes) ────────────────────────────────
def run_synthesis(user_id: str, memories: List[dict],
                  namer: Optional[Callable] = None,
                  writer: Optional[Callable] = None,
                  cfg: Optional[SynthConfig] = None,
                  now: Optional[datetime] = None) -> Dict[str, Any]:
    """Option C hybrid pattern synthesis for one user.

    ``namer(candidate, prompt_text, version) -> dict|None`` — the LLM
    naming/scoping hook (injected; None = deterministic fallback
    statement). ``writer(text, metadata) -> list[str]`` — the memory
    write hook (defaults to ``interface.write_dreamer_fact``, which
    re-enforces the hard rules: tombstone check, quoted/assistant
    rejection, evidence refs, family-key check).

    Re-confirmation: a candidate that matches an EXISTING inferred
    record (jaccard >= 0.5 against a stored inferred statement) bumps
    that record's confidence (step, capped 0.9) instead of writing a
    duplicate. Returns {"written", "reconfirmed", "rejected", "errors"}.
    """
    cfg = cfg or SynthConfig.from_env()
    now = now or datetime.now(timezone.utc)
    user_id = str(user_id or "").strip().lower()
    result: Dict[str, Any] = {
        "user_id": user_id, "written": [], "reconfirmed": [],
        "rejected": [], "errors": [],
    }
    if not is_family_key(user_id, cfg):
        result["rejected"].append({"reason": "not a family key — dreamer writes refused"})
        return result
    if not cfg.synthesis_enabled:
        return result

    if writer is None:
        from . import interface as _interface  # lazy: keeps this importable
        writer = _interface.write_dreamer_fact
    prompt_text, prompt_version = load_prompt("dream.md")

    # Existing dreamer-synthesized inferences in the corpus (the record
    # layer carries no fact TEXT — re-confirmation matches the corpus
    # memories carrying the dreamer provenance, which is also where the
    # memory_id lives for the confidence bump).
    existing: List[Dict[str, Any]] = []
    for m in memories or []:
        meta = m.get("metadata") or {}
        src = str(meta.get("source") or "").lower()
        if src == "dreamer_synthesis" or meta.get("dreamer") is True:
            existing.append(m)

    candidates = generate_candidates(memories, cfg)
    prompt_text = f"{prompt_text}\n\n[prompt-version: {prompt_version}]"

    written = 0
    for cand in candidates:
        if written >= cfg.max_writes_per_run:
            result["rejected"].append({"reason": "max writes per run reached",
                                       "evidence": cand["evidence"]})
            break

        # Re-confirmation of an existing synthesized inference (confidence
        # rise toward the 0.9 cap — Q7 lifecycle). Match by CONTAINMENT:
        # the existing fact's tokens are (mostly) contained in the new
        # candidate cluster — a symmetric jaccard would under-match a
        # short stored fact against a longer multi-observation cluster.
        cand_toks = _token_set(" ".join(cand["texts"]))
        # Re-confirmation must ALSO match the deterministic statement
        # form: a stored fact carries the statement boilerplate ("User
        # shows a recurring pattern around: ... (observed Nx)"), which
        # never appears in the raw cluster texts — measuring containment
        # against raw texts alone diluted it below the 0.6 floor and the
        # pass re-wrote the SAME pattern fact every night (observed live
        # 2026-12-16: four identical copies, all at the initial 0.4
        # confidence — re-confirmation had never fired; proposal
        # tier2-dreamer-synthesis-reconfirmation-fix-chuck-20261216).
        # build_candidate_statement is computed from the same cluster, so
        # the boilerplate cancels and the comparison is apples-to-apples.
        det_toks = _token_set(build_candidate_statement(cand["texts"]))
        matched = None
        for rec in existing:
            rtoks = _token_set(str(rec.get("text") or ""))
            if not rtoks:
                continue
            containment = len(rtoks & cand_toks) / float(len(rtoks))
            if containment < 0.6 and det_toks:
                containment = max(
                    containment, len(rtoks & det_toks) / float(len(rtoks)))
            if containment >= 0.6:
                matched = rec
                break
        if matched is not None:
            meta = matched.get("metadata") or {}
            try:
                cur_conf = float(meta.get("confidence"))
            except (TypeError, ValueError):
                cur_conf = cfg.initial_confidence
            new_conf = min(cfg.confidence_cap,
                           cur_conf + cfg.confidence_step)
            ok = False
            try:
                ok = _records.bump_confidence(
                    str(matched.get("id") or ""), new_conf,
                    cap=cfg.confidence_cap)
            except Exception as exc:  # noqa: BLE001
                result["errors"].append(f"bump_confidence failed: {exc}")
            result["reconfirmed"].append({
                "memory_id": matched.get("id"),
                "confidence": round(new_conf, 3), "written": bool(ok),
                "evidence": cand["evidence"],
            })
            continue

        # Stage 2: LLM naming/scoping (injected) with deterministic fallback.
        named: Dict[str, Any] = {}
        if namer is not None:
            try:
                named = namer(cand, prompt_text, prompt_version) or {}
            except Exception as exc:  # noqa: BLE001 - degrade to fallback
                result["errors"].append(f"namer failed (fallback used): {exc}")
        statement = str(named.get("statement") or "").strip()
        name = str(named.get("name") or "").strip()
        scope_tag = str(named.get("scope_tag") or cand["scope"]).strip() or "global"
        if scope_tag not in ("global", "domain", "project", "task"):
            scope_tag = "global"
        if not statement:
            statement = build_candidate_statement(cand["texts"])
        if not statement:
            result["rejected"].append({"reason": "empty statement",
                                       "evidence": cand["evidence"]})
            continue

        # Hard rules (code-enforced — the namer's output is NOT trusted).
        if looks_quoted(statement):
            result["rejected"].append({"reason": "quoted-text rejection",
                                       "evidence": cand["evidence"]})
            continue
        if looks_hypothetical(statement):
            result["rejected"].append({"reason": "hypothetical rejection",
                                       "evidence": cand["evidence"]})
            continue
        if len(cand["evidence"]) < max(2, int(cfg.min_observations)):
            result["rejected"].append({"reason": "min-observation floor",
                                       "evidence": cand["evidence"]})
            continue

        # Confidence lifecycle (Option C): inferred STARTS in 0.3-0.5
        # (clamped here regardless of the knob — the plan's floor),
        # rises on re-confirmation (bump_confidence), capped 0.9.
        confidence = max(0.3, min(0.5, cfg.initial_confidence))
        metadata = {
            "source": "dreamer_synthesis",
            "origin": "inferred",
            "tier": "B",
            "confidence": round(confidence, 3),
            "evidence_refs": [f"memory:{i}" for i in cand["evidence"]],
            "scope_tag": scope_tag,
            "dreamer": True,
            "pattern_name": name or None,
            "prompt_version": prompt_version,
        }
        try:
            ids = writer(user_id, statement, metadata) or []
        except Exception as exc:  # noqa: BLE001 - one failure never stops the pass
            result["errors"].append(f"write failed: {exc}")
            continue
        if ids:
            written += 1
            result["written"].append({
                "memory_ids": [str(i) for i in ids],
                "statement": statement,
                "name": name or None,
                "confidence": round(confidence, 3),
                "tier": "B",
                "evidence": [f"memory:{i}" for i in cand["evidence"]],
                "scope_tag": scope_tag,
                "revert": f"interface.delete_memory({ids[0]})",
            })
        else:
            result["rejected"].append({"reason": "writer refused (hard rule)",
                                       "evidence": cand["evidence"]})
    return result


# ── Episodic summaries (Q2 Option A) ─────────────────────────────────
_EPISODE_MAX_CHARS = 1600  # ~400 tokens — the plan's 200-500 tok band


def run_episodic(user_id: str, memories: List[dict],
                 writer: Optional[Callable] = None,
                 cfg: Optional[SynthConfig] = None,
                 now: Optional[datetime] = None) -> Dict[str, Any]:
    """Episodic summary records (Q2 Option A).

    Groups the admitted corpus by session (``metadata.session_id``,
    falling back to ``turn_id``, then the created-date day) and writes
    ONE summary record per group with >= 3 memories, deterministic
    (no LLM), ~200-500 tok, ``type=episodic`` + ``session_id`` back-link
    + ``inject: false`` (NOT injected by default; reachable via
    memory_search only — the injection path filters it). Idempotent: a
    session that already has an episodic record (corpus or record
    layer) is skipped. Returns {"written", "skipped", "errors"}.
    """
    cfg = cfg or SynthConfig.from_env()
    user_id = str(user_id or "").strip().lower()
    result: Dict[str, Any] = {"user_id": user_id, "written": [],
                              "skipped": [], "errors": []}
    if not is_family_key(user_id, cfg):
        result["skipped"].append({"reason": "not a family key"})
        return result
    if not cfg.episodic_enabled:
        return result
    if writer is None:
        from . import interface as _interface
        writer = _interface.write_dreamer_fact

    groups: Dict[str, List[dict]] = {}
    for m in memories or []:
        meta = m.get("metadata") or {}
        sid = str(meta.get("session_id") or meta.get("turn_id") or "").strip()
        if not sid:
            ts = _parse_ts(m.get("created_at"))
            sid = f"day:{ts.date().isoformat()}" if ts else ""
        if not sid:
            continue
        groups.setdefault(sid, []).append(m)

    # Idempotency: sessions that already have an episodic record.
    done: set = set()
    try:
        for m in memories or []:
            meta = m.get("metadata") or {}
            if str(meta.get("kind") or "") == "episodic" or \
                    str(meta.get("source") or "") == "dreamer_episodic":
                done.add(str(meta.get("session_id") or ""))
        for rec in _records.fetch_records(user_id, status="active",
                                          rtype="episodic") or []:
            refs = rec.get("evidence_refs") or []
            for r in refs:
                rs = str(r)
                if rs.startswith("session:"):
                    done.add(rs[len("session:"):])
    except Exception as exc:  # noqa: BLE001
        result["errors"].append(f"episodic idempotency check failed: {exc}")

    written = 0
    for sid, group in sorted(groups.items()):
        if sid in done:
            result["skipped"].append({"session_id": sid, "reason": "already summarized"})
            continue
        if len(group) < 3:
            result["skipped"].append({"session_id": sid, "reason": "too few memories"})
            continue
        group = sorted(group, key=lambda m: str(m.get("created_at") or ""))
        lines = []
        for m in group[:12]:
            text = re.sub(r"\s+", " ", str(m.get("text") or "")).strip()
            if text:
                lines.append(f"- {text[:160]}")
        summary = (
            f"Session summary ({sid}): {len(group)} memory event(s) — "
            + " ".join(lines)
        )[:_EPISODE_MAX_CHARS]
        metadata = {
            "source": "dreamer_episodic",
            "kind": "episodic",
            "session_id": sid,
            "inject": False,
            "importance": "normal",
            # Evidence refs resolve to the real memories; the session:
            # ref doubles as the record-layer idempotency key.
            "evidence_refs": ([f"memory:{m.get('id')}" for m in group
                               if m.get("id")] + [f"session:{sid}"]),
        }
        try:
            ids = writer(user_id, summary, metadata) or []
        except Exception as exc:  # noqa: BLE001
            result["errors"].append(f"episodic write failed for {sid}: {exc}")
            continue
        if ids:
            written += 1
            result["written"].append({
                "session_id": sid, "memory_ids": [str(i) for i in ids],
                "evidence": metadata["evidence_refs"],
                "revert": f"interface.delete_memory({ids[0]})",
            })
        else:
            result["skipped"].append({"session_id": sid, "reason": "writer refused"})
    return result


# ── Dedupe MERGE execution (Tier A) ───────────────────────────────────
def run_merge(report: Any, user_id: str, memories: List[dict],
              deleter: Optional[Callable] = None,
              cfg: Optional[SynthConfig] = None,
              sim_floor: float = 0.85) -> Dict[str, Any]:
    """Execute merges for duplication findings (Tier A, bounded).

    Input: a ``dreaming.DreamReport`` (or anything with ``.findings``).
    For each duplication finding above ``sim_floor`` with 2 evidence
    ids: keep the newer / more important memory, delete the stale twin
    THROUGH ``interface.delete_memory`` (which writes the tombstone +
    record status=deleted), then mark the loser's record
    ``status=superseded`` linked to the keeper (``supersedes_id``) —
    never a silent drop. Tombstoned or already-merged ids are skipped.
    Bounded at ``cfg.max_merges_per_run``; one id merges at most once.

    Harness-implication gate (TODO 3 / tier-2 proposal, 2026-12-12):
    findings whose signal carries a ``harness_implication`` (the
    write-time dedupe GUARD in policy.py missed the pair) are SKIPPED
    by default (``merge_harness_findings=False``) — the underlying gap
    is a harness-behavior review and stays propose-only via
    proposals/ (tier-2-dreamer-dedupe-detection); auto-merging would
    silently paper over the detection gap. Set
    ``MEMORY_DREAMER_MERGE_HARNESS=true`` (human decision) to allow.
    """
    cfg = cfg or SynthConfig.from_env()
    user_id = str(user_id or "").strip().lower()
    result: Dict[str, Any] = {"user_id": user_id, "merged": [],
                              "skipped": [], "errors": []}
    if not is_family_key(user_id, cfg):
        result["skipped"].append({"reason": "not a family key"})
        return result
    if not cfg.merge_enabled:
        return result
    if deleter is None:
        from . import interface as _interface
        deleter = _interface.delete_memory

    by_id = {str(m.get("id") or ""): m for m in memories or [] if m.get("id")}
    touched: set = set()
    findings = list(getattr(report, "findings", []) or [])
    for f in findings:
        if len(result["merged"]) >= cfg.max_merges_per_run:
            result["skipped"].append({"reason": "max merges per run reached"})
            break
        if str(f.get("type") or "") != "duplication":
            continue
        if str(f.get("signal") or "") == "truncation_summary":
            continue
        if f.get("harness_implication") and not cfg.merge_harness_findings:
            result["skipped"].append({
                "reason": "harness-implication finding — write-time dedupe "
                          "gap review is propose-only (proposals/ lifecycle; "
                          "cli/proposals.sh); set "
                          "MEMORY_DREAMER_MERGE_HARNESS=true to override",
                "evidence": f.get("evidence"),
                "signal": f.get("signal"),
            })
            continue
        sim = float(f.get("similarity") or 0.0)
        if sim < sim_floor:
            result["skipped"].append({"reason": f"similarity {sim} < {sim_floor}",
                                      "evidence": f.get("evidence")})
            continue
        ev = [str(e) for e in (f.get("evidence") or []) if str(e)]
        if len(ev) != 2 or any(e not in by_id for e in ev):
            result["skipped"].append({"reason": "evidence does not resolve to "
                                                "stored memories", "evidence": ev})
            continue
        if any(e in touched for e in ev):
            result["skipped"].append({"reason": "memory already merged this run",
                                      "evidence": ev})
            continue
        ma, mb = by_id[ev[0]], by_id[ev[1]]

        # Tombstone respect: a forgotten fact is never re-used as merge
        # evidence (and never resurrected by a merge).
        try:
            if _records.is_tombstoned(str(ma.get("text") or "")) or \
                    _records.is_tombstoned(str(mb.get("text") or "")):
                result["skipped"].append({"reason": "tombstoned text — merge refused",
                                          "evidence": ev})
                continue
        except Exception as exc:  # noqa: BLE001
            result["errors"].append(f"tombstone check failed: {exc}")
            continue

        # Keeper choice: importance first, then recency (deterministic).
        imp_rank = {"high": 2, "normal": 1, "low": 0}
        ka = imp_rank.get(str((ma.get("metadata") or {}).get("importance")
                              or "normal").lower(), 1)
        kb = imp_rank.get(str((mb.get("metadata") or {}).get("importance")
                              or "normal").lower(), 1)
        if ka != kb:
            keeper, loser = (ma, mb) if ka > kb else (mb, ma)
        else:
            ta = _parse_ts(ma.get("updated_at")) or _parse_ts(ma.get("created_at")) \
                or datetime.min.replace(tzinfo=timezone.utc)
            tb = _parse_ts(mb.get("updated_at")) or _parse_ts(mb.get("created_at")) \
                or datetime.min.replace(tzinfo=timezone.utc)
            keeper, loser = (ma, mb) if tb <= ta else (mb, ma)
        keeper_id, loser_id = str(keeper.get("id")), str(loser.get("id"))
        try:
            ok = deleter(loser_id, text=str(loser.get("text") or ""))
        except Exception as exc:  # noqa: BLE001
            result["errors"].append(f"delete failed for {loser_id}: {exc}")
            continue
        if not ok:
            result["skipped"].append({"reason": f"delete refused for {loser_id}",
                                      "evidence": ev})
            continue
        linked = False
        try:
            linked = _records.mark_superseded(loser_id, keeper_id)
        except Exception as exc:  # noqa: BLE001
            result["errors"].append(f"mark_superseded failed: {exc}")
        touched.update(ev)
        result["merged"].append({
            "kept": keeper_id, "removed": loser_id,
            "similarity": sim, "signal": f.get("signal"),
            "supersede_link": linked,
            "revert": "restore from backup-memory.sh snapshot (merge is logged)",
        })
    return result


# ── Confidence-decay writes (Q7, Tier A) ──────────────────────────────
def run_decay(user_id: str, cfg: Optional[SynthConfig] = None,
              now: Optional[datetime] = None) -> Dict[str, Any]:
    """Q7 decay pass over the record layer — INFERRED records only.

    Unconfirmed (``last_confirmed``/``created_at``) for:
      - >= ``decay_flag_days`` (60) -> flagged for the digest (record
        untouched — the flag is a digest/review signal);
      - >= ``decay_expire_days`` (120) -> ``status=expired`` +
        ``expires_at`` (a record-layer status write; the vector point is
        left in place — expiry is reversible via the record layer, and
        stated facts NEVER auto-expire because this pass filters
        ``origin='inferred'`` in SQL).

    Returns {"flagged", "expired", "errors"}.
    """
    cfg = cfg or SynthConfig.from_env()
    now = now or datetime.now(timezone.utc)
    user_id = str(user_id or "").strip().lower()
    result: Dict[str, Any] = {"user_id": user_id, "flagged": [],
                              "expired": [], "errors": []}
    if not is_family_key(user_id, cfg):
        return result
    try:
        recs = _records.fetch_records(user_id, status="active",
                                      origin="inferred") or []
    except Exception as exc:  # noqa: BLE001
        result["errors"].append(f"fetch_records failed: {exc}")
        return result

    flag_cutoff = cfg.decay_flag_days
    expire_cutoff = cfg.decay_expire_days
    for rec in recs:
        ts = (_parse_ts(rec.get("last_confirmed"))
              or _parse_ts(rec.get("created_at"))
              or _parse_ts(rec.get("first_observed")))
        if ts is None:
            continue
        age = (now - ts).days
        if age >= expire_cutoff:
            try:
                ok = _records.expire_record(str(rec.get("memory_id") or ""), now)
            except Exception as exc:  # noqa: BLE001
                result["errors"].append(f"expire failed: {exc}")
                continue
            result["expired"].append({
                "memory_id": rec.get("memory_id"), "age_days": age,
                "written": bool(ok),
                "revert": "records.mark_active(memory_id) — expiry is a status write",
            })
        elif age >= flag_cutoff:
            result["flagged"].append({
                "memory_id": rec.get("memory_id"), "age_days": age,
                "note": f"unconfirmed {age}d >= {flag_cutoff}d — digest flag "
                        "(no record mutation; review or re-confirm)",
            })
    return result


# ── Weekly sub-pass (Sun): contradiction sweep + supersede repair ─────
_CONTRADICTION_RE = re.compile(
    r"(?i)\b(never|no longer|doesn'?t|don'?t|not anymore|stopped|now prefers)\b"
)


def run_weekly(user_id: str, memories: List[dict],
               now: Optional[datetime] = None,
               cfg: Optional[SynthConfig] = None) -> Dict[str, Any]:
    """Contradiction sweep + supersede-chain repair (weekly, Sun).

    Supersede repair: for every pair where ``policy.is_supersede(new,
    old)`` and ``new`` is the newer record, link the chain in the record
    layer (``supersedes_id`` + ``status=superseded`` on the older) —
    resolve which statement is CURRENT, never silently drop.

    Contradiction sweep: pairs sharing an event key whose texts carry
    contradiction markers are FLAGGED for review (flag-only — resolving
    a true contradiction is a human/digest decision, not a silent
    auto-merge).

    Returns {"repairs", "contradiction_flags", "errors"}.
    """
    from . import policy as _policy  # lazy: keeps module import light

    cfg = cfg or SynthConfig.from_env()
    now = now or datetime.now(timezone.utc)
    user_id = str(user_id or "").strip().lower()
    result: Dict[str, Any] = {"user_id": user_id, "repairs": [],
                              "contradiction_flags": [], "errors": []}
    if not is_family_key(user_id, cfg):
        return result

    mems = [m for m in memories or []
            if m.get("id") and str(m.get("text") or "").strip()]
    n = len(mems)
    for i in range(n):
        for j in range(i + 1, n):
            mi, mj = mems[i], mems[j]
            ti = str(mi.get("text") or "")
            tj = str(mj.get("text") or "")
            try:
                # Both directions can match (same-stem lessons supersede
                # each other symmetrically) — pick the direction whose
                # superseding text is actually NEWER (an older text
                # carrying supersede wording is not a chain).
                fwd = _policy.is_supersede(ti, tj)
                bwd = _policy.is_supersede(tj, ti)
                new = old = None
                if fwd and not bwd:
                    new, old = mi, mj
                elif bwd and not fwd:
                    new, old = mj, mi
                elif fwd and bwd:
                    tn = _parse_ts(mi.get("updated_at")) or \
                        _parse_ts(mi.get("created_at"))
                    to = _parse_ts(mj.get("updated_at")) or \
                        _parse_ts(mj.get("created_at"))
                    if tn is not None and to is not None:
                        if tn >= to:
                            new, old = mi, mj
                        else:
                            new, old = mj, mi
            except Exception as exc:  # noqa: BLE001
                result["errors"].append(f"is_supersede failed: {exc}")
                continue
            if new is not None:
                tn = _parse_ts(new.get("updated_at")) or _parse_ts(new.get("created_at"))
                to = _parse_ts(old.get("updated_at")) or _parse_ts(old.get("created_at"))
                if tn is not None and to is not None and tn < to:
                    continue
                try:
                    ok = _records.mark_superseded(str(old.get("id")),
                                                  str(new.get("id")))
                except Exception as exc:  # noqa: BLE001
                    result["errors"].append(f"mark_superseded failed: {exc}")
                    continue
                result["repairs"].append({
                    "superseded": str(old.get("id")), "current": str(new.get("id")),
                    "linked": bool(ok),
                    "revert": "records.mark_active(superseded_id)",
                })
                continue
            # Contradiction flag (event-key match + contradiction markers).
            try:
                ki = _policy.event_key(ti)
                kj = _policy.event_key(tj)
            except Exception:  # noqa: BLE001
                ki = kj = None
            if ki is not None and ki == kj and ki[:2] != ("", ""):
                if (_CONTRADICTION_RE.search(ti) and _CONTRADICTION_RE.search(tj)):
                    result["contradiction_flags"].append({
                        "evidence": [str(mi.get("id")), str(mj.get("id"))],
                        "note": "same event key + contradiction markers — "
                                "review which statement is current (flag-only)",
                    })
    return result


# ── Orchestrator ───────────────────────────────────────────────────────
def run_m2_write_pass(user_id: str, memories: List[dict],
                      report: Any = None, namer: Optional[Callable] = None,
                      writer: Optional[Callable] = None,
                      deleter: Optional[Callable] = None,
                      cfg: Optional[SynthConfig] = None,
                      now: Optional[datetime] = None,
                      weekly: Optional[bool] = None) -> Dict[str, Any]:
    """One M2 write pass for one user: synthesis + episodic + merge +
    decay (+ weekly sub-pass on Sundays or when ``weekly=True``).

    Consent gate: personal standing consent (the same choke point as the
    read pass) — refused => empty result (valid outcome). Family-key
    gate: any user outside ``MEMORY_DREAMER_FAMILY_KEYS`` is refused.
    Every sub-pass is independently non-fatal.
    """
    cfg = cfg or SynthConfig.from_env()
    now = now or datetime.now(timezone.utc)
    user_id = str(user_id or "").strip().lower()
    out: Dict[str, Any] = {
        "user_id": user_id, "synthesis": {}, "episodic": {}, "merge": {},
        "decay": {}, "weekly": {}, "errors": [],
    }
    if not is_family_key(user_id, cfg):
        out["errors"].append(
            f"user '{user_id}' is not a family key — dreamer writes refused "
            "(agent/service keys excluded; guests deferred to M6)")
        return out
    decision = _consent.check(_consent.SCOPE_PERSONAL, user_id)
    if not decision.allowed:
        out["errors"].append(f"consent denied: {decision.reason}")
        return out

    if cfg.synthesis_enabled:
        out["synthesis"] = run_synthesis(user_id, memories, namer=namer,
                                         writer=writer, cfg=cfg, now=now)
    if cfg.episodic_enabled:
        out["episodic"] = run_episodic(user_id, memories, writer=writer,
                                       cfg=cfg, now=now)
    if report is not None:
        out["merge"] = run_merge(report, user_id, memories, deleter=deleter,
                                 cfg=cfg)
    out["decay"] = run_decay(user_id, cfg=cfg, now=now)
    if weekly is None:
        weekly = now.weekday() == 6  # Sunday
    if weekly:
        out["weekly"] = run_weekly(user_id, memories, now=now, cfg=cfg)

    # Collect sub-pass errors into the top level (digest visibility).
    for key in ("synthesis", "episodic", "merge", "decay", "weekly"):
        for e in (out[key].get("errors") or []):
            out["errors"].append(f"{key}: {e}")
    return out


def render_write_digest(user_id: str, result: Dict[str, Any],
                        now: Optional[datetime] = None) -> str:
    """Markdown digest of one M2 write pass (the autonomy-ladder log:
    every write with evidence + revert path — M2 gate requirement)."""
    now = now or datetime.now(timezone.utc)
    lines = [
        f"# Memory dreamer write pass — {user_id}",
        "",
        f"- generated: {now.isoformat()}",
        f"- synthesis written: {len(result.get('synthesis', {}).get('written') or [])}",
        f"- reconfirmed: {len(result.get('synthesis', {}).get('reconfirmed') or [])}",
        f"- episodic summaries: {len(result.get('episodic', {}).get('written') or [])}",
        f"- merges executed: {len(result.get('merge', {}).get('merged') or [])}",
        f"- decay flagged: {len(result.get('decay', {}).get('flagged') or [])}",
        f"- decay expired: {len(result.get('decay', {}).get('expired') or [])}",
        f"- weekly repairs: {len(result.get('weekly', {}).get('repairs') or [])}",
        "",
    ]

    def _section(title: str, items: List[dict], fmt: Callable[[dict], str]):
        if not items:
            return
        lines.extend([f"## {title}", ""])
        for it in items:
            lines.append(f"- {fmt(it)}")
        lines.append("")

    _section("Inferred-preference writes (Tier B — digest-flagged)",
             result.get("synthesis", {}).get("written") or [],
             lambda w: (f"**{w.get('name') or w.get('statement', '')[:60]}** "
                        f"(conf {w.get('confidence')}, scope {w.get('scope_tag')}) "
                        f"— evidence: {', '.join(f'`{e}`' for e in w.get('evidence', []))} "
                        f"— revert: {w.get('revert')}"))
    _section("Reconfirmed inferences (confidence rise, cap 0.9)",
             result.get("synthesis", {}).get("reconfirmed") or [],
             lambda r: (f"`{r.get('memory_id')}` -> conf {r.get('confidence')} "
                        f"— evidence: {', '.join(f'`{e}`' for e in r.get('evidence', []))}"))
    _section("Episodic summaries (Q2 Option A — not injected by default)",
             result.get("episodic", {}).get("written") or [],
             lambda w: (f"session `{w.get('session_id')}` -> "
                        f"{', '.join(f'`{i}`' for i in w.get('memory_ids', []))} "
                        f"— revert: {w.get('revert')}"))
    _section("Dedupe merges executed (Tier A)",
             result.get("merge", {}).get("merged") or [],
             lambda m: (f"kept `{m.get('kept')}`, removed `{m.get('removed')}` "
                        f"(sim {m.get('similarity')}, {m.get('signal')}) "
                        f"— {m.get('revert')}"))
    _section("Decay flags (Q7: 60d unconfirmed — review)",
             result.get("decay", {}).get("flagged") or [],
             lambda f: f"`{f.get('memory_id')}` — {f.get('note')}")
    _section("Decay expiries (Q7: 120d unconfirmed — status=expired)",
             result.get("decay", {}).get("expired") or [],
             lambda e: f"`{e.get('memory_id')}` ({e.get('age_days')}d) — {e.get('revert')}")
    _section("Supersede-chain repairs (weekly)",
             result.get("weekly", {}).get("repairs") or [],
             lambda r: (f"`{r.get('superseded')}` superseded by "
                        f"`{r.get('current')}` — {r.get('revert')}"))
    _section("Contradiction flags (weekly — flag-only, human review)",
             result.get("weekly", {}).get("contradiction_flags") or [],
             lambda c: f"{', '.join(f'`{e}`' for e in c.get('evidence', []))} — {c.get('note')}")
    if result.get("errors"):
        lines += ["## Errors", ""]
        for e in result["errors"]:
            lines.append(f"- {e}")
        lines.append("")
    lines += [
        "---",
        "_Tier A/B writes only (autonomy ladder P1-4). Harness/behavior "
        "implications are NEVER applied here — they go through the "
        "proposals/ lifecycle (propose-only)._",
    ]
    return "\n".join(lines) + "\n"
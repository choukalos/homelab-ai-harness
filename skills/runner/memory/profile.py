"""Profile auto-learning with provenance (memory_todo.md M3 / Q13 / TODO 3).

Q13 (Chuck, 2026-12-11) — DECIDED: the profile AUTO-LEARNS from usage.
There is NO draft/approve gate ("the review flow defeats the purpose");
the digest/dashboard is the safety net, not a gate. Mitigations kept
(memory_todo Q13 + harness_todo P1-1):

  - itemized evidence-backed bullets with stable field keys — never
    full-blob rewrites (delta-only updates);
  - user corrections (explicit statements, ``source=direct_user``)
    always OVERRIDE inferences — a stated bullet replaces the inferred
    one, LINKED via ``supersedes``, the prior value is never silently
    dropped (it lives in the change log);
  - one-command revert per bullet (``revert_field``) restoring the
    prior value from the append-only change log;
  - every bullet carries provenance: originating memory record id(s),
    timestamp, deciding rule, and the consent scope it derives from;
  - derivations route through the standing-consent choke point
    (``memory.consent`` — TODO 2): personal derivations require
    personal enrollment; household derivations require the satisfied
    household rule; medical records are NEVER learned (fail-closed).

Storage (memory_todo M3): ``MEMORY_PROFILE_DIR`` (default
``/home/chuck/data/user-model``) — OUTSIDE the repo (git must never
hold personal profiles), dir mode 0700, per-user files mode 0600.
The JSON file is the source of truth (bullets + append-only change
log); a rendered ``<user>.md`` markdown view is written next to it for
human/chat consumption (the M3 ``chuck.md`` shape).

The auto-learn pass is DETERMINISTIC (no LLM in this slice — same
approach as the dreamer's flag-only consolidation; the M2 LLM
pattern-synthesis pass, Option C, is a later phase that feeds naming /
scoping / confidence on top of these same bullets).

Pure stdlib on top of the interface: unit-testable with a fake client,
same pattern as the rest of the package.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import consent as _consent
from . import tierlog as _tierlog

logger = logging.getLogger("memory.profile")

DEFAULT_PROFILE_DIR = Path(
    os.environ.get(
        "MEMORY_PROFILE_DIR",
        "/home/chuck/data/user-model",
    )
)

PROFILE_VERSION = 1

# Change-log ops.
OP_CREATE = "create"
OP_UPDATE = "update"
OP_REVERT = "revert"
OP_SKIP_DENIED = "skip_denied"

# Change-log retention (the digest/changelog is the Q13 safety net; an
# unbounded log would grow without limit on an add-only store).
MAX_HISTORY = 200
# Evidence refs kept per bullet (deduped, newest first).
MAX_EVIDENCE = 10

# Section vocabulary (memory_todo M3): identity, communication,
# decision style, interests, goals. Metadata ``profile_section`` wins;
# otherwise a light keyword heuristic; otherwise "general".
SECTIONS = ("identity", "communication", "decision_style", "interests",
            "goals", "general")
_SECTION_KEYWORDS = {
    "identity": ("name", "works", "job", "lives", "family", "birthday"),
    "communication": ("communicat", "reply", "tone", "brief", "verbose",
                      "email", "message", "text me"),
    "decision_style": ("decide", "decision", "prefer data", "risk",
                       "careful", "gut"),
    "interests": ("like", "enjoy", "hobby", "favorite", "favourite",
                  "interested", "love"),
    "goals": ("goal", "want to", "plan to", "learning", "future"),
}


@dataclass
class ProfileConfig:
    """Knobs for the profile auto-learn pass (env-driven defaults)."""

    enabled: bool = True
    profile_dir: Path = DEFAULT_PROFILE_DIR

    @classmethod
    def from_env(cls) -> "ProfileConfig":
        raw_dir = (os.environ.get("MEMORY_PROFILE_DIR") or "").strip()
        return cls(
            enabled=(os.environ.get("MEMORY_PROFILE_ENABLED", "true")
                     .strip().lower() in ("1", "true", "yes", "on")),
            profile_dir=Path(raw_dir) if raw_dir else DEFAULT_PROFILE_DIR,
        )


# ── Field-key / section derivation (deterministic) ──────────────────
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def field_key(text: str, metadata: Optional[Dict] = None) -> str:
    """Stable field key for a derived bullet.

    ``metadata["profile_field"]`` (explicit) wins; otherwise a slug of
    the first content words of the normalized text (stable across
    re-reads of the SAME record; a reworded fact lands as a new field —
    acceptable for the deterministic slice, the LLM synthesis pass is
    where field identity gets refined).
    """
    meta = metadata or {}
    explicit = str(meta.get("profile_field") or "").strip()
    if explicit:
        return _SLUG_RE.sub("-", explicit.lower()).strip("-")[:64]
    words = [w for w in re.split(r"[^a-zA-Z0-9]+", (text or "").lower())
             if len(w) > 2]
    slug = "-".join(words[:6])[:64]
    return slug or "field"


def section_for(text: str, field: str,
                metadata: Optional[Dict] = None) -> str:
    """Light keyword heuristic for the M3 section vocabulary."""
    meta = metadata or {}
    explicit = str(meta.get("profile_section") or "").strip().lower()
    if explicit in SECTIONS:
        return explicit
    hay = f"{field} {text}".lower()
    for section in SECTIONS:
        if section == "general":
            continue
        if any(kw in hay for kw in _SECTION_KEYWORDS[section]):
            return section
    return "general"


def origin_for(metadata: Optional[Dict]) -> str:
    """stated (explicit user statement) vs inferred (everything else).

    Q13 rule: stated ALWAYS overrides inferred on conflict. mem0 keeps
    the write-path provenance key ``source`` in metadata
    (interface.learn_from_turn); ``direct_user`` = an explicit statement
    (the ``remember`` command / remember_direct).
    """
    src = str((metadata or {}).get("source") or "").strip().lower()
    return "stated" if src == "direct_user" else "inferred"


# ── Profile document (JSON source of truth) ─────────────────────────
def _empty_profile(user_id: str) -> Dict[str, Any]:
    return {
        "user_id": user_id,
        "version": PROFILE_VERSION,
        "updated_at": None,
        "bullets": {},   # field key -> bullet dict (layer 2, itemized)
        "core": {},      # section -> {status, text, ...} (layer 1, synthesized)
        "history": [],   # append-only change log (newest last)
    }


def profile_paths(user_id: str,
                  profile_dir: Optional[Path] = None) -> Dict[str, Path]:
    base = Path(profile_dir) if profile_dir else DEFAULT_PROFILE_DIR
    uid = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(user_id).strip().lower())
    return {"json": base / f"{uid}.json", "md": base / f"{uid}.md"}


def load_profile(user_id: str,
                 profile_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Load the profile document; missing/corrupt -> empty (non-fatal)."""
    p = profile_paths(user_id, profile_dir)["json"]
    try:
        data = json.loads(p.read_text())
        if isinstance(data, dict) and isinstance(data.get("bullets"), dict):
            data.setdefault("history", [])
            data.setdefault("core", {})
            return data
    except FileNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001 - corrupt profile is non-fatal
        logger.warning("profile load failed for %s (%s) — starting empty — "
                       "fix: check the profile store is reachable",
                       user_id, exc)
    return _empty_profile(user_id)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".profile-")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_profile(profile: Dict[str, Any],
                 profile_dir: Optional[Path] = None) -> Dict[str, str]:
    """Persist JSON (source of truth) + rendered markdown view. 0600."""
    user_id = str(profile.get("user_id") or "")
    paths = profile_paths(user_id, profile_dir)
    out: Dict[str, str] = {}
    try:
        _atomic_write(paths["json"],
                      json.dumps(profile, indent=2, sort_keys=False))
        out["json"] = str(paths["json"])
    except Exception as exc:  # noqa: BLE001 - persistence failure is recorded
        logger.warning("profile save failed for %s: %s — fix: check the "
                       "profile store is writable", user_id, exc)
        profile.setdefault("_errors", []).append(f"save failed: {exc}")
        return out
    try:
        _atomic_write(paths["md"], render_markdown(profile))
        out["md"] = str(paths["md"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("profile markdown render failed for %s: %s — fix: "
                       "check the profile data shape", user_id, exc)
    return out


def render_markdown(profile: Dict[str, Any]) -> str:
    """Human/chat-readable view of the profile (the M3 ``chuck.md``)."""
    user_id = profile.get("user_id", "?")
    lines = [
        f"# Profile — {user_id}",
        "",
        f"_Auto-learned from personal memory (Q13 — no approval gate). "
        f"Updated: {profile.get('updated_at') or 'never'}._",
        "",
    ]
    bullets = profile.get("bullets") or {}
    # Layer 1 — the synthesized core profile (P1-1): machine drafts,
    # Chuck approves; approved sections are frozen against re-drafting.
    core = profile.get("core") or {}
    if core:
        lines += ["## Core profile", ""]
        for section in CORE_SECTIONS:
            sec = core.get(section)
            if not isinstance(sec, dict) or not str(sec.get("text") or "").strip():
                continue
            status = "approved" if sec.get("status") == "approved" \
                else "draft — unapproved"
            lines += [f"### {section.replace('_', ' ').title()} ({status})",
                      "", str(sec["text"]).strip(), ""]
        lines += ["_Core sections are machine-drafted from the bullets "
                  "below (Tier B); approved sections are never "
                  "auto-overwritten. Approve: "
                  "`cli/memory-profile.sh approve-core <user> <section>`._",
                  ""]
    # Layer 2 — itemized bullets (Q13 auto-learn + human adds).
    by_section: Dict[str, List[tuple]] = {}
    steer_items: List[tuple] = []
    for key, b in bullets.items():
        if str(b.get("kind") or "") == "steer":
            steer_items.append((key, b))  # rendered in their own section
            continue
        by_section.setdefault(str(b.get("section") or "general"), [])
        by_section[str(b.get("section") or "general")].append((key, b))
    for section in SECTIONS:
        items = by_section.pop(section, None)
        if not items:
            continue
        lines += [f"## {section.replace('_', ' ').title()}", ""]
        for key, b in sorted(items):
            ev = ", ".join(str(e) for e in (b.get("evidence") or [])[:3])
            scope = b.get("scope") or "personal"
            origin = b.get("origin") or "inferred"
            kind = b.get("kind") or "preference"
            domain = b.get("domain") or "general"
            # Keep the default render shape ("(origin, scope)"); kind /
            # non-general domain append only when they carry information.
            extra = ""
            if kind != "preference":
                extra += f", {kind}"
            if domain != "general":
                extra += f", scope:{domain}"
            lines.append(
                f"- **{key}** ({origin}{extra}, {scope})"
                f"{f' — evidence: {ev}' if ev else ''}: {b.get('text', '')}"
            )
        lines.append("")
    for section, items in sorted(by_section.items()):
        lines += [f"## {section}", ""]
        for key, b in sorted(items):
            lines.append(f"- **{key}**: {b.get('text', '')}")
        lines.append("")
    # Steering rules (P1-1, Tier C — human-added only).
    if steer_items:
        from . import steering as _steering  # lazy: sibling module
        lines += ["## Steering", ""]
        for key, b in sorted(steer_items):
            dom = b.get("domain") or "general"
            scope = "" if dom == "general" else f" [scope: {dom}]"
            lines.append(f"- **{key}**{scope}: {b.get('text', '')}")
        lines += ["", f"_Policy: {_steering.STEERING_DIRECTIVE}_", ""]
    lines += [
        "---",
        "_Every bullet carries provenance (source memory ids, timestamp, "
        "deciding rule, scope) in the JSON store; one-command revert per "
        "bullet via `memory.profile.revert_field(user, field)`._",
    ]
    return "\n".join(lines) + "\n"


def render_injectable(profile: Dict[str, Any], token_budget: int,
                      query: Optional[str] = None) -> str:
    """Compact, budgeted profile block for the M5 layered injection.

    Unlike ``render_markdown`` (human view — headings, evidence refs,
    footer), this is the system-prompt layer: section-grouped one-line
    bullets, no provenance chrome, capped at ``token_budget`` (rough
    ~4 chars/token estimate). Deterministic ordering: the STEERING
    block first (P1-1 — challenge rules lead), then SECTIONS order,
    then any extra sections alphabetically; bullets sorted by field key
    within a section. Steer-kind bullets render ONLY in the steering
    block (never double-listed). Lines that do not fit the budget are
    DROPPED (never truncated mid-bullet — a half bullet reads like an
    instruction); the caller (interface._profile_layer) is responsible
    for the always-on wrapper. ``query`` filters the steering block to
    the rules the gate FIRES for that request (scope discipline at
    render time); without a query all rules are listed (session-start
    load). Returns "" when the profile is empty or nothing fits.
    """
    bullets = profile.get("bullets") or {}
    if not bullets or token_budget <= 0:
        return ""
    from . import steering as _steering  # lazy: sibling module (stdlib-only)
    out: List[str] = []
    used = 0
    # Steering block first: the challenge directive + the rules.
    steer_block = _steering.render_steering_block(
        profile, token_budget, query=query)
    if steer_block:
        out.extend(steer_block.splitlines())
        used = sum(max(1, len(ln) // 4) for ln in out)
        if used >= token_budget:
            return "\n".join(out)
    by_section: Dict[str, List[tuple]] = {}
    for key, b in bullets.items():
        if _steering.is_steer_bullet(b):
            continue  # steer rules live ONLY in the steering block
        by_section.setdefault(str(b.get("section") or "general"), []).append(
            (str(key), b if isinstance(b, dict) else {})
        )
    ordered_sections = [s for s in SECTIONS if s in by_section]
    ordered_sections += sorted(s for s in by_section if s not in SECTIONS)

    for section in ordered_sections:
        header = f"[{section.replace('_', ' ')}]"
        sec_lines: List[str] = []
        sec_used = used + (len(header) + 1) // 4
        if sec_used > token_budget:
            break  # budget exhausted — later sections drop entirely
        items = sorted(by_section[section])
        for key, b in items:
            text = str(b.get("text") or "").strip()
            if not text:
                continue
            line = f"- {key}: {text}"
            cand = sec_used + (len(line) + 1) // 4
            if cand > token_budget:
                continue  # try shorter bullets later in the section
            sec_lines.append(line)
            sec_used = cand
        if not sec_lines:
            continue  # nothing fit in this section — skip its header too
        out.append(header)
        out += sec_lines
        used = sec_used
    if not out:
        return ""
    # Final whole-text cap: per-line rounding can drift a token or two;
    # drop trailing lines until the ESTIMATE the caller measures fits.
    text = "\n".join(out)
    while out and max(1, len(text) // 4) > token_budget:
        out.pop()
        text = "\n".join(out)
    # Drop section headers left without bullets by the trailing drop.
    cleaned: List[str] = []
    for i, line in enumerate(out):
        if line.startswith("["):
            if i + 1 < len(out) and out[i + 1].startswith("- "):
                cleaned.append(line)
        else:
            cleaned.append(line)
    return "\n".join(cleaned)


# ── The auto-learn core (deterministic; delta-only) ─────────────────
def _now_iso(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


# ── Two-layer profile (P1-1) ────────────────────────────────────────
# Layer 1 — CORE profile (``core`` key): synthesized sections (identity,
# communication, decision_style, interests, goals). Machine DRAFTS the
# sections from bullet evidence (Tier B on the P1-4 ladder: auto-applied
# to DRAFT sections, flagged in the digest); Chuck edits/approves. An
# APPROVED section is never auto-overwritten without sign-off (§3
# registry: the decline is about auto-APPLICATION to approved sections,
# not draft generation).
# Layer 2 — ITEMIZED bullets (``bullets`` key, Q13 auto-learn): stable
# field keys, scope tags, kinds (preference/pitfall/steer), domains,
# evidence refs, one-command revert. The working layer.
CORE_SECTIONS = ("identity", "communication", "decision_style",
                 "interests", "goals")
MAX_CORE_BULLETS_PER_SECTION = 6
CORE_RENDER_TOKEN_BUDGET = 900  # ~500-1000 tokens per the P1-1 doc

# Change-log ops for the core layer.
OP_CORE_DRAFT = "core_draft"
OP_CORE_APPROVE = "core_approve"
# Rule label for human-added bullets (promotion pipeline: "Chuck adds
# them" — cli/memory-profile.sh add / POST /api/memory/profile/bullet).
RULE_HUMAN_ADD = "human_add"
RULE_HUMAN_UPDATE = "human_update"

# Decay flagging (P1-1): bullets untouched this long are FLAGGED for
# review — never deleted (flag-only, like memory.synthesis.run_decay and
# dreaming._pass_staleness). Env-tunable; surfaced by the weekly
# memory_review digest.
DEFAULT_DECAY_DAYS = int(os.environ.get("MEMORY_PROFILE_DECAY_DAYS", "90"))


def kind_for(metadata: Optional[Dict] = None) -> str:
    """Bullet kind for an auto-learned bullet: preference | pitfall.

    ``metadata["profile_kind"]`` wins when it names an auto-learnable
    kind; anything else (including "steer") falls back to
    "preference". Steering rules are TIER C (harness_todo P1-4):
    adding/editing them requires approval, so the auto-learn pass can
    NEVER produce kind=steer — steer bullets are human-added only
    (``add_bullet`` / cli/memory-profile.sh add).
    """
    meta = metadata or {}
    k = str(meta.get("profile_kind") or "").strip().lower()
    if k in ("preference", "pitfall"):
        return k
    return "preference"


def domain_for(text: str, metadata: Optional[Dict] = None) -> str:
    """Domain tag for scope discipline (P1-1): mobile-app localization
    != architecture docs != anything at all.

    ``metadata["profile_domain"]`` wins (slugified); otherwise
    "general" (the deterministic slice does not infer domains — the
    human/promotion path sets them explicitly).
    """
    meta = metadata or {}
    d = str(meta.get("profile_domain") or "").strip()
    if d:
        slug = _SLUG_RE.sub("-", d.lower()).strip("-")[:64]
        return slug or "general"
    return "general"


def _log(profile: Dict[str, Any], entry: Dict[str, Any]) -> None:
    profile["history"].append(entry)
    if len(profile["history"]) > MAX_HISTORY:
        del profile["history"][: len(profile["history"]) - MAX_HISTORY]


def _merge_evidence(old: List[str], new_ids: List[str]) -> List[str]:
    out: List[str] = []
    for mid in list(new_ids) + list(old or []):
        mid = str(mid)
        if mid and mid not in out:
            out.append(mid)
        if len(out) >= MAX_EVIDENCE:
            break
    return out


def _tier_log(user_id: str, operation: str, evidence: List[str],
              revert: str, scope: str = "",
              tier: str = _tierlog.TIER_A,
              now: Optional[datetime] = None) -> None:
    """P1-4 uniform tier log (best-effort; never breaks the profile pass).

    Entries are TEXT-FREE: field keys + evidence ids/refs only. The
    weekly memory_review digest renders them with the revert path.
    Household-scope derivations are logged Tier C (shared-state audit);
    personal derivations Tier A (automatic, reversible, own-data).
    """
    try:
        _tierlog.record(
            user_id, _tierlog.SURFACE_PROFILE, operation, tier=tier,
            evidence=evidence, revert=revert,
            source="profile_auto_learn", scope=scope, now=now,
        )
    except Exception as exc:  # noqa: BLE001 - audit log never breaks writes
        logger.warning("profile: tier log record failed (non-fatal): %s — "
                       "fix: non-fatal; check the tierlog table", exc)


def auto_learn(user_id: str, memories: List[Dict],
               profile_dir: Optional[Path] = None,
               now: Optional[datetime] = None,
               persist: bool = True) -> Dict[str, Any]:
    """Derive/update profile bullets from consent-admitted memories.

    ``memories`` mirrors ``interface.list_memories`` records
    (``id``/``text``/``source``/``metadata``). Consent routing (Q13 +
    TODO 2 choke point):

      - personal scope: the CALLER must hold personal standing consent
        (enrollment); otherwise the whole pass is denied — no writes;
      - a record tagged ``medical`` (metadata tag or text net) is never
        learned (fail-closed, memory_todo Q2/Q12);
      - a ``household``-scope record is learned ONLY when the household
        standing rule is satisfied; the denial is recorded in the change
        log (skip_denied) and no bullet is written;
      - the derived bullet's ``scope`` is the record's normalized scope
        tag (consent.scope_tag) — provenance for where it derives from.

    Conflict resolution (Q13, decided): stated (explicit user statement)
    overrides inferred — the prior value is linked (``supersedes``) and
    preserved in the change log, never silently dropped. stated-vs-
    stated and inferred-vs-inferred: newer text wins, prior value kept
    in the change log. Identical text is a NO-OP (delta-only).

    Returns a result dict: {created, updated, unchanged, skipped,
    denied, errors}. Persists JSON + markdown unless ``persist=False``.
    """
    user_id = str(user_id or "").strip().lower()
    ts = _now_iso(now)
    result: Dict[str, Any] = {
        "user_id": user_id, "created": [], "updated": [],
        "unchanged": [], "skipped": [], "denied": [], "errors": [],
    }

    # 1. Standing-consent gate for the personal scope (the profile IS
    #    personal data): fail-closed, no writes without it.
    personal = _consent.check(_consent.SCOPE_PERSONAL, user_id)
    if not personal.allowed:
        result["denied"].append(_consent.denied_result(personal))
        logger.info("profile auto-learn denied for %s: %s",
                    user_id, personal.reason)
        return result

    profile = load_profile(user_id, profile_dir)
    household_ok: Optional[bool] = None  # lazily checked once

    for m in memories or []:
        meta = m.get("metadata") or {}
        text = str(m.get("text") or "").strip()
        mem_id = str(m.get("id") or "")
        if not text:
            result["skipped"].append({"id": mem_id, "reason": "empty text"})
            continue

        # 2. Scope tagging + consent routing per record.
        tag = _consent.scope_tag(m.get("source"), meta)
        if tag == _consent.SCOPE_MEDICAL or _consent.is_medical_text(text):
            # Medical: NO standing rule exists — never learned (Q2/Q12).
            result["skipped"].append({
                "id": mem_id, "scope": tag,
                "reason": "medical scope has no standing consent rule; "
                          "excluded from profile learning (fail-closed)",
            })
            _log(profile, {"at": ts, "op": OP_SKIP_DENIED, "field": None,
                           "memory_id": mem_id, "scope": "medical",
                           "reason": "medical exclusion (fail-closed)"})
            continue
        if tag == _consent.SCOPE_HOUSEHOLD:
            if household_ok is None:
                household_ok = _consent.check(
                    _consent.SCOPE_HOUSEHOLD, user_id).allowed
            if not household_ok:
                decision = _consent.check(_consent.SCOPE_HOUSEHOLD, user_id)
                result["skipped"].append({
                    "id": mem_id, "scope": tag, "reason": decision.reason,
                })
                _log(profile, {"at": ts, "op": OP_SKIP_DENIED, "field": None,
                               "memory_id": mem_id, "scope": tag,
                               "reason": decision.reason})
                continue

        # 3. Derive the bullet.
        fkey = field_key(text, meta)
        section = section_for(text, fkey, meta)
        origin = origin_for(meta)
        existing = (profile.get("bullets") or {}).get(fkey)
        # Kind (P1-1): metadata wins; else a human-set kind on the
        # existing bullet survives (auto-learn never downgrades a steer
        # rule to preference); else preference. NEVER auto-steer (Tier C).
        meta_kind = str(meta.get("profile_kind") or "").strip().lower()
        if meta_kind in ("preference", "pitfall"):
            kind = meta_kind
        elif existing is not None and str(existing.get("kind") or "") in (
                "preference", "pitfall", "steer"):
            kind = str(existing["kind"])
        else:
            kind = "preference"
        # Domain (scope discipline): metadata wins; else keep the
        # existing tag; else general.
        meta_domain = str(meta.get("profile_domain") or "").strip()
        if meta_domain:
            domain = domain_for(text, meta)
        elif existing is not None and str(existing.get("domain") or "").strip():
            domain = str(existing["domain"])
        else:
            domain = "general"
        bullet = {
            "field": fkey,
            "section": section,
            "text": text,
            "scope": tag,
            "kind": kind,
            "domain": domain,
            "origin": origin,
            "evidence": [mem_id] if mem_id else [],
            "rule": None,          # set below (deciding rule)
            "supersedes": None,
            "created_at": ts,
            "updated_at": ts,
        }

        if existing is None:
            bullet["rule"] = f"new:{origin}"
            profile["bullets"][fkey] = bullet
            _log(profile, {"at": ts, "op": OP_CREATE, "field": fkey,
                           "memory_id": mem_id, "scope": tag,
                           "after": dict(bullet)})
            result["created"].append(fkey)
            _tier_log(user_id, "bullet_create",
                      [f"memory:{mem_id}"] if mem_id else [],
                      f"cli/memory-profile.sh revert {user_id} {fkey}",
                      scope=tag,
                      tier=(_tierlog.TIER_C
                            if tag == _consent.SCOPE_HOUSEHOLD
                            else _tierlog.TIER_A),
                      now=now)
            continue

        # Conflict / update path (delta-only).
        if str(existing.get("text") or "") == text:
            # Identical restatement: merge evidence, no text change.
            existing["evidence"] = _merge_evidence(
                existing.get("evidence") or [], [mem_id])
            existing["updated_at"] = ts
            result["unchanged"].append(fkey)
            continue

        old_origin = str(existing.get("origin") or "inferred")
        if origin == "stated" and old_origin == "inferred":
            rule = "stated_override_inferred"   # Q13: corrections win
        elif origin == old_origin:
            rule = f"update:{origin}"           # newer wins
        else:
            rule = "keep_stated"                # inferred cannot override stated
            # An inference may NOT replace a stated bullet — merge
            # evidence only, keep the stated text (Q13 override rule,
            # applied in reverse: the stated value stands).
            prior = dict(existing)
            existing["evidence"] = _merge_evidence(
                existing.get("evidence") or [], [mem_id])
            existing["updated_at"] = ts
            result["unchanged"].append(fkey)
            _log(profile, {"at": ts, "op": OP_UPDATE, "field": fkey,
                           "memory_id": mem_id, "scope": tag,
                           "rule": rule,
                           "before": prior, "after": dict(existing)})
            continue

        prior = dict(existing)
        bullet["rule"] = rule
        bullet["supersedes"] = fkey
        bullet["created_at"] = existing.get("created_at") or ts
        bullet["evidence"] = _merge_evidence(
            existing.get("evidence") or [], [mem_id])
        profile["bullets"][fkey] = bullet
        _log(profile, {"at": ts, "op": OP_UPDATE, "field": fkey,
                       "memory_id": mem_id, "scope": tag, "rule": rule,
                       "before": prior, "after": dict(bullet)})
        result["updated"].append(fkey)
        _tier_log(user_id, "bullet_update",
                  [f"memory:{mem_id}"] if mem_id else [],
                  f"cli/memory-profile.sh revert {user_id} {fkey}",
                  scope=tag,
                  tier=(_tierlog.TIER_C
                        if tag == _consent.SCOPE_HOUSEHOLD
                        else _tierlog.TIER_A),
                  now=now)

    profile["updated_at"] = ts
    if persist:
        paths = save_profile(profile, profile_dir)
        if not paths:
            result["errors"].append("profile persistence failed")
    return result


# ── Rollback (Q13 mitigation: one-command revert per bullet) ────────
def revert_field(user_id: str, field: str,
                 profile_dir: Optional[Path] = None,
                 now: Optional[datetime] = None,
                 persist: bool = True) -> Dict[str, Any]:
    """Revert one auto-learned bullet to its prior value.

    Walks the change log backwards for the most recent ``create`` /
    ``update`` of ``field``:

      - last op was ``update`` with a ``before`` snapshot -> restore it;
      - last op was ``create`` -> the bullet did not exist before: it is
        REMOVED (restoring "no bullet" is the prior state);
      - nothing to revert -> {reverted: False}.

    The revert itself is appended to the change log (``op=revert``) so
    reverts are auditable and themselves reversible in principle.
    """
    user_id = str(user_id or "").strip().lower()
    field = str(field or "").strip()
    ts = _now_iso(now)

    # Personal-scope consent gate for the WRITE (revert mutates the
    # profile — Q13 auto-learn applies, so does the choke point). Checked
    # FIRST: an unenrolled principal is denied even before reading state.
    personal = _consent.check(_consent.SCOPE_PERSONAL, user_id)
    if not personal.allowed:
        return {"user_id": user_id, "field": field, "reverted": False,
                "reason": f"consent denied: {personal.reason}"}

    profile = load_profile(user_id, profile_dir)
    bullets = profile.get("bullets") or {}
    if field not in bullets:
        return {"user_id": user_id, "field": field, "reverted": False,
                "reason": "no such bullet"}

    prior_op = None
    for entry in reversed(profile.get("history") or []):
        if entry.get("field") == field and entry.get("op") in (OP_CREATE,
                                                               OP_UPDATE):
            prior_op = entry
            break
    if prior_op is None:
        return {"user_id": user_id, "field": field, "reverted": False,
                "reason": "no change-log entry to revert"}

    current = dict(bullets[field])
    if prior_op["op"] == OP_CREATE:
        del bullets[field]           # prior state: bullet did not exist
        restored = None
    else:
        restored = dict(prior_op.get("before") or {})
        bullets[field] = restored
    _log(profile, {"at": ts, "op": OP_REVERT, "field": field,
                   "memory_id": None, "scope": current.get("scope"),
                   "rule": "rollback", "before": current,
                   "after": restored})
    profile["updated_at"] = ts
    if persist:
        paths = save_profile(profile, profile_dir)
        if not paths:
            return {"user_id": user_id, "field": field, "reverted": True,
                    "errors": ["profile persistence failed"]}
    return {"user_id": user_id, "field": field, "reverted": True,
            "restored": restored}


# ── Human-added bullets (P1-1 promotion pipeline: "Chuck adds them") ──
def add_bullet(user_id: str, field: str, text: str,
               kind: str = "preference", scope: str = "personal",
               domain: str = "general", triggers: Optional[List[str]] = None,
               evidence: Optional[List[str]] = None,
               now: Optional[datetime] = None,
               persist: bool = True,
               profile_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Explicitly add or update ONE bullet — the HUMAN path (Tier C).

    The promotion pipeline (harness_reflection) is propose-only; this is
    where Chuck's approval lands: candidate bullets from the reflection
    digest are added with this call (``cli/memory-profile.sh add`` /
    ``POST /api/memory/profile/bullet``). Steering rules (kind="steer")
    can ONLY enter the profile through here — the auto-learn pass never
    produces them (P1-4 ladder: steering rules are Tier C).

    Consent: the same choke point as auto-learn (personal enrollment);
    household scope requires the satisfied household rule; medical scope
    is rejected (fail-closed). Every mutation is logged
    (rule=human_add/human_update) and revertible via ``revert_field``.
    """
    user_id = str(user_id or "").strip().lower()
    ts = _now_iso(now)
    field = _SLUG_RE.sub("-", str(field or "").strip().lower()).strip("-")[:64]
    text = str(text or "").strip()
    kind = str(kind or "preference").strip().lower()
    scope = str(scope or "personal").strip().lower()
    domain_raw = str(domain or "").strip().lower()
    domain = (_SLUG_RE.sub("-", domain_raw).strip("-")[:64] or "general") \
        if domain_raw else "general"

    result: Dict[str, Any] = {"user_id": user_id, "field": field,
                              "added": False, "created": False,
                              "updated": False, "errors": []}
    # --- validation (deterministic; never trust the caller) ---
    if not field:
        result["errors"].append("field is required")
    if len(text) < 10:
        result["errors"].append("text must be at least 10 characters")
    if kind not in ("preference", "pitfall", "steer"):
        result["errors"].append(f"kind must be one of preference/pitfall/"
                                f"steer (got {kind!r})")
    if scope not in ("personal", "household"):
        result["errors"].append("scope must be personal or household "
                                "(medical is never profile-learned)")
    if result["errors"]:
        return result

    # --- consent gate (same choke point as auto-learn) ---
    personal = _consent.check(_consent.SCOPE_PERSONAL, user_id)
    if not personal.allowed:
        return {"user_id": user_id, "field": field, "added": False,
                "reason": f"consent denied: {personal.reason}"}
    if scope == "household":
        hh = _consent.check(_consent.SCOPE_HOUSEHOLD, user_id)
        if not hh.allowed:
            return {"user_id": user_id, "field": field, "added": False,
                    "reason": f"household consent denied: {hh.reason}"}

    profile = load_profile(user_id, profile_dir)
    bullets = profile.setdefault("bullets", {})
    existing = bullets.get(field)
    section = "steering" if kind == "steer" else section_for(text, field)
    trig_list = [str(t).strip().lower() for t in (triggers or [])
                 if str(t).strip()]
    bullet = {
        "field": field,
        "section": section,
        "text": text,
        "scope": scope,
        "kind": kind,
        "domain": domain,
        "origin": "stated",  # added by the human = a stated preference
        "evidence": [str(e) for e in (evidence or []) if str(e).strip()],
        "rule": None,
        "supersedes": None,
        "created_at": ts,
        "updated_at": ts,
    }
    if trig_list:
        bullet["triggers"] = trig_list
    if existing is not None:
        prior = dict(existing)
        bullet["created_at"] = existing.get("created_at") or ts
        bullet["supersedes"] = field
        rule = RULE_HUMAN_UPDATE
        op = OP_UPDATE
        result["updated"] = True
    else:
        prior = None
        rule = RULE_HUMAN_ADD
        op = OP_CREATE
        result["created"] = True
    bullet["rule"] = rule
    bullets[field] = bullet
    _log(profile, {"at": ts, "op": op, "field": field,
                   "memory_id": None, "scope": scope, "rule": rule,
                   "before": prior, "after": dict(bullet)})
    profile["updated_at"] = ts
    result["added"] = True
    if persist:
        paths = save_profile(profile, profile_dir)
        if not paths:
            result["errors"].append("profile persistence failed")
    return result


# ── Layer 1: the synthesized CORE profile (P1-1) ─────────────────
def _parse_iso(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def draft_core_sections(profile: Dict[str, Any],
                        now: Optional[datetime] = None) -> Dict[str, Any]:
    """Regenerate DRAFT core sections from bullet evidence (Tier B).

    Deterministic synthesis: each core section is drafted from up to
    ``MAX_CORE_BULLETS_PER_SECTION`` bullets of that section (stated
    first, then inferred; bullets sorted by field key for stability).

    APPROVED sections are NEVER auto-overwritten (P1-1 + harness_todo
    §3 registry: machine drafts, Chuck approves; the decline is about
    auto-APPLICATION to approved sections, not draft generation). Draft
    changes are logged (op=core_draft) so the weekly digest flags them
    (Tier B: auto-applied but flagged; Chuck can veto/revert).

    Mutates the given profile dict in place; the CALLER persists.
    Returns {drafted, unchanged, approved_skipped}.
    """
    ts = _now_iso(now)
    result: Dict[str, Any] = {"drafted": [], "unchanged": [],
                              "approved_skipped": []}
    bullets = profile.get("bullets") or {}
    core = profile.setdefault("core", {})
    for section in CORE_SECTIONS:
        items = [(str(k), b) for k, b in bullets.items()
                 if isinstance(b, dict)
                 and str(b.get("section") or "") == section]
        if not items:
            continue
        # Stated first (Q13), then inferred; stable field-key order.
        items.sort(key=lambda kv: (0 if str(kv[1].get("origin")) == "stated"
                                   else 1, kv[0]))
        items = items[:MAX_CORE_BULLETS_PER_SECTION]
        text = "\n".join(
            f"- {b.get('field')}: {str(b.get('text') or '').strip()}"
            for _, b in items if str(b.get("text") or "").strip()
        )
        if not text.strip("- "):
            continue
        existing = core.get(section)
        if isinstance(existing, dict) and existing.get("status") == "approved":
            result["approved_skipped"].append(section)  # never auto-overwritten
            continue
        if (isinstance(existing, dict)
                and existing.get("status") == "draft"
                and str(existing.get("text") or "") == text):
            result["unchanged"].append(section)
            continue
        prior = dict(existing) if isinstance(existing, dict) else None
        core[section] = {
            "status": "draft",
            "text": text,
            "bullets": [k for k, _ in items],
            "updated_at": ts,
            "approved_at": (existing or {}).get("approved_at"),
        }
        _log(profile, {"at": ts, "op": OP_CORE_DRAFT, "field": f"core:{section}",
                       "memory_id": None, "scope": "personal",
                       "rule": "core_draft_from_bullets",
                       "before": prior, "after": dict(core[section])})
        result["drafted"].append(section)
        _tier_log(str(profile.get("user_id") or ""), "core_draft",
                  [f"profile-bullet:{k}" for k, _ in items],
                  f"approve: cli/memory-profile.sh approve-core "
                  f"{profile.get('user_id')} {section} (draft is replaced "
                  f"on next re-draft; approved sections are never "
                  f"auto-overwritten)",
                  scope="personal", tier=_tierlog.TIER_B, now=now)
    return result


def approve_core_section(user_id: str, section: str,
                         now: Optional[datetime] = None,
                         persist: bool = True,
                         profile_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Mark ONE core section approved (Chuck's sign-off, P1-1).

    An approved section is frozen against machine re-drafting until a
    human reverts/edits it. Consent-gated like every profile write.
    """
    user_id = str(user_id or "").strip().lower()
    section = str(section or "").strip().lower()
    ts = _now_iso(now)
    result: Dict[str, Any] = {"user_id": user_id, "section": section,
                              "approved": False}
    if section not in CORE_SECTIONS:
        result["reason"] = (f"unknown section {section!r} (known: "
                            f"{', '.join(CORE_SECTIONS)})")
        return result
    personal = _consent.check(_consent.SCOPE_PERSONAL, user_id)
    if not personal.allowed:
        return {"user_id": user_id, "section": section, "approved": False,
                "reason": f"consent denied: {personal.reason}"}
    profile = load_profile(user_id, profile_dir)
    core = profile.setdefault("core", {})
    existing = core.get(section)
    if not isinstance(existing, dict) or not str(existing.get("text") or "").strip():
        result["reason"] = f"no core section '{section}' to approve yet"
        return result
    prior = dict(existing)
    core[section] = dict(existing, status="approved", approved_at=ts)
    _log(profile, {"at": ts, "op": OP_CORE_APPROVE, "field": f"core:{section}",
                   "memory_id": None, "scope": "personal",
                   "rule": "human_approval", "before": prior,
                   "after": dict(core[section])})
    profile["updated_at"] = ts
    result["approved"] = True
    if persist:
        paths = save_profile(profile, profile_dir)
        if not paths:
            result["errors"] = ["profile persistence failed"]
    return result


def render_core(profile: Dict[str, Any],
                token_budget: int = CORE_RENDER_TOKEN_BUDGET) -> str:
    """The core-profile block for the session-start load (P1-1).

    Approved sections render as-is; draft sections are explicitly
    marked "(draft — unapproved)" so consumers (and Chuck) can tell the
    two apart. Budget-aware: whole sections drop when they do not fit
    (~500-1000 tokens typical per the P1-1 doc). Returns "" when there
    is no core content.
    """
    core = (profile or {}).get("core") or {}
    if not core or token_budget <= 0:
        return ""
    out: List[str] = []
    used = 0
    for section in CORE_SECTIONS:
        sec = core.get(section)
        if not isinstance(sec, dict):
            continue
        text = str(sec.get("text") or "").strip()
        if not text:
            continue
        status = "approved" if sec.get("status") == "approved" \
            else "draft — unapproved"
        header = f"## {section.replace('_', ' ').title()} ({status})"
        sec_lines = [header] + [f"{ln}" for ln in text.splitlines() if ln.strip()]
        sec_used = used + sum(max(1, len(ln) // 4) for ln in sec_lines)
        if sec_used > token_budget:
            break  # later sections drop entirely
        out += sec_lines
        used = sec_used
    return "\n".join(out)


# ── Decay flagging (P1-1): flag-only, never delete ────────────────
def run_decay(user_id: str, days: Optional[int] = None,
              now: Optional[datetime] = None,
              profile_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Flag-only staleness pass over the profile bullets (P1-1 decay).

    FLAG, never delete (same posture as memory.synthesis.run_decay and
    dreaming._pass_staleness): bullets untouched for >= ``days`` (default
    90, ``MEMORY_PROFILE_DECAY_DAYS``) are flagged for review, as are
    bullets past their per-bullet expiry condition (bullet
    ``expires_at``). Surfaced by the weekly memory_review digest; the
    human decides — refresh by restating the fact (auto-learn merges the
    evidence) or revert with one command.

    READ-ONLY: this pass mutates and persists NOTHING. The caller
    resolves the user (memory_review requires a known personal user).
    """
    user_id = str(user_id or "").strip().lower()
    try:
        days = int(days) if days is not None else DEFAULT_DECAY_DAYS
    except (TypeError, ValueError):
        days = DEFAULT_DECAY_DAYS
    days = max(1, days)
    ref = (now or datetime.now(timezone.utc))
    profile = load_profile(user_id, profile_dir)
    bullets = profile.get("bullets") or {}
    flagged: List[Dict[str, Any]] = []
    for key in sorted(bullets):
        b = bullets[key]
        if not isinstance(b, dict):
            continue
        reasons: List[str] = []
        touched = _parse_iso(b.get("updated_at")) or _parse_iso(b.get("created_at"))
        age_days = None
        if touched is not None:
            age_days = (ref - touched).days
            if age_days >= days:
                reasons.append(f"untouched {age_days}d (>= {days}d)")
        else:
            reasons.append("no timestamp — cannot prove freshness")
        expires = _parse_iso(b.get("expires_at"))
        if expires is not None and ref > expires:
            reasons.append("expiry condition passed "
                           f"(expires_at {b.get('expires_at')})")
        if not reasons:
            continue
        flagged.append({
            "field": str(key),
            "section": str(b.get("section") or "general"),
            "text": str(b.get("text") or ""),
            "kind": str(b.get("kind") or "preference"),
            "age_days": age_days,
            "reasons": reasons,
            "expires_at": b.get("expires_at"),
        })
    return {
        "user_id": user_id,
        "days": days,
        "checked": len(bullets),
        "flagged": flagged,
        "note": "flag-only — nothing deleted or mutated; review and "
                "refresh (restate the fact) or revert one command",
    }


# ── The pass (mirrors run_dream_pass; consent-gated read) ───────────
def run_profile_pass(user_id: str, lister=None,
                     profile_dir: Optional[Path] = None,
                     now: Optional[datetime] = None,
                     persist: bool = True) -> Dict[str, Any]:
    """One profile auto-learn pass for one user.

    Reads the user's memories through the SAME interface the review
    digest and dreamer use (``interface.list_memories`` — consent-
    enforced by TODO 2) and derives profile bullets (Q13 auto-learn,
    delta-only). Returns the auto_learn result dict.
    """
    cfg = ProfileConfig.from_env()
    if not cfg.enabled:
        return {"user_id": user_id, "errors": [], "skipped": [],
                "disabled": True}
    user_id = str(user_id or "").strip().lower()
    if lister is None:
        from . import interface as _interface  # lazy import
        lister = _interface.list_memories
    try:
        memories = lister(user_id, 200) or []
    except Exception as exc:  # noqa: BLE001 - degrade, record, keep going
        logger.warning("profile pass: list_memories failed for %s: %s — "
                       "fix: check the memory DB is reachable",
                       user_id, exc)
        return {"user_id": user_id, "errors": [f"list_memories failed: {exc}"],
                "created": [], "updated": [], "unchanged": [],
                "skipped": [], "denied": []}
    result = auto_learn(user_id, memories,
                        profile_dir=profile_dir or cfg.profile_dir,
                        now=now, persist=persist)
    # Layer 1 core drafting (P1-1, Tier B): regenerate the DRAFT core
    # sections from the bullets just learned. APPROVED sections are
    # never auto-overwritten (draft_core_sections enforces it); draft
    # changes are logged so the weekly digest flags them.
    if persist and result.get("user_id") and not result.get("denied"):
        try:
            doc = load_profile(user_id, profile_dir or cfg.profile_dir)
            core_res = draft_core_sections(doc, now=now)
            if core_res["drafted"]:
                doc["updated_at"] = _now_iso(now)
                save_profile(doc, profile_dir or cfg.profile_dir)
            result["core"] = core_res
        except Exception as exc:  # noqa: BLE001 - core drafting is best-effort
            logger.warning("profile pass: core drafting failed for %s: %s — "
                           "fix: check the LLM gateway is reachable",
                           user_id, exc)
            result["core"] = {"errors": [str(exc)]}
    return result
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
        "bullets": {},   # field key -> bullet dict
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
            return data
    except FileNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001 - corrupt profile is non-fatal
        logger.warning("profile load failed for %s (%s) — starting empty",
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
        logger.warning("profile save failed for %s: %s", user_id, exc)
        profile.setdefault("_errors", []).append(f"save failed: {exc}")
        return out
    try:
        _atomic_write(paths["md"], render_markdown(profile))
        out["md"] = str(paths["md"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("profile markdown render failed for %s: %s",
                       user_id, exc)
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
    by_section: Dict[str, List[tuple]] = {}
    for key, b in bullets.items():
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
            lines.append(
                f"- **{key}** ({origin}, {scope})"
                f"{f' — evidence: {ev}' if ev else ''}: {b.get('text', '')}"
            )
        lines.append("")
    for section, items in sorted(by_section.items()):
        lines += [f"## {section}", ""]
        for key, b in sorted(items):
            lines.append(f"- **{key}**: {b.get('text', '')}")
        lines.append("")
    lines += [
        "---",
        "_Every bullet carries provenance (source memory ids, timestamp, "
        "deciding rule, scope) in the JSON store; one-command revert per "
        "bullet via `memory.profile.revert_field(user, field)`._",
    ]
    return "\n".join(lines) + "\n"


def render_injectable(profile: Dict[str, Any], token_budget: int) -> str:
    """Compact, budgeted profile block for the M5 layered injection.

    Unlike ``render_markdown`` (human view — headings, evidence refs,
    footer), this is the system-prompt layer: section-grouped one-line
    bullets, no provenance chrome, capped at ``token_budget`` (rough
    ~4 chars/token estimate). Deterministic ordering: SECTIONS order
    first, then any extra sections alphabetically; bullets sorted by
    field key within a section. Lines that do not fit the budget are
    DROPPED (never truncated mid-bullet — a half bullet reads like an
    instruction); the caller (interface._profile_layer) is responsible
    for the always-on wrapper. Returns "" when the profile is empty or
    nothing fits.
    """
    bullets = profile.get("bullets") or {}
    if not bullets or token_budget <= 0:
        return ""
    by_section: Dict[str, List[tuple]] = {}
    for key, b in bullets.items():
        by_section.setdefault(str(b.get("section") or "general"), []).append(
            (str(key), b if isinstance(b, dict) else {})
        )
    ordered_sections = [s for s in SECTIONS if s in by_section]
    ordered_sections += sorted(s for s in by_section if s not in SECTIONS)

    out: List[str] = []
    used = 0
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
        bullet = {
            "field": fkey,
            "section": section,
            "text": text,
            "scope": tag,
            "origin": origin,
            "evidence": [mem_id] if mem_id else [],
            "rule": None,          # set below (deciding rule)
            "supersedes": None,
            "created_at": ts,
            "updated_at": ts,
        }
        existing = (profile.get("bullets") or {}).get(fkey)

        if existing is None:
            bullet["rule"] = f"new:{origin}"
            profile["bullets"][fkey] = bullet
            _log(profile, {"at": ts, "op": OP_CREATE, "field": fkey,
                           "memory_id": mem_id, "scope": tag,
                           "after": dict(bullet)})
            result["created"].append(fkey)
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
        logger.warning("profile pass: list_memories failed for %s: %s",
                       user_id, exc)
        return {"user_id": user_id, "errors": [f"list_memories failed: {exc}"],
                "created": [], "updated": [], "unchanged": [],
                "skipped": [], "denied": []}
    return auto_learn(user_id, memories,
                      profile_dir=profile_dir or cfg.profile_dir,
                      now=now, persist=persist)
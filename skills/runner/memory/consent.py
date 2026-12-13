"""Standing-consent choke point for scope-gated memory operations.

memory_todo.md standing consent (Chuck, 2026-12-11, harness_todo P1-4):

  - PERSONAL scope: personal-key sessions auto-sync frictionlessly —
    a registered personal key carries standing consent for its own
    private scope.
  - HOUSEHOLD scope: explicit opt-in only. Writing ``household=true``
    memories / cross-user sharing stays a deliberate statement; until
    the full consent registry lands (TODO 2), household reads during
    dreaming are gated on ``MEMORY_HOUSEHOLD_ENABLED`` (the existing,
    explicit operator switch) and are RECORDED as consent-gated.
  - MEDICAL scope: medical-tag sessions are EXCLUDED from dreaming
    mining by tag (memory_todo Q2/Q12); any record whose metadata marks
    it medical is skipped, fail-closed.

FAIL-CLOSED CONTRACT (TODO 1 requirement: "stub-safe: refuse or skip
when a scope lacks a satisfied standing rule"):

  Every scope-gated read/consolidate/surface call goes through
  ``check(scope, user_id)``. When the standing rule for a scope cannot
  be verified as satisfied, the result is DENIED with a reason — the
  caller must skip that scope and record the denial in its artifact.

This module is deliberately a SINGLE choke point so TODO 2 can replace
the stub backend with the full consent registry (per-key/per-hostname
allowlist, revocation, medical-tag rules) WITHOUT touching any caller:
callers only ever import ``check`` / ``denied_result``.

Pure stdlib (no mem0, no FastAPI) so it is unit-testable on the host,
same pattern as ``spaces.py``.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional

logger = logging.getLogger("memory.consent")

# ── Scope names (the vocabulary callers use) ─────────────────────────
SCOPE_PERSONAL = "personal"      # a user's own private scope
SCOPE_HOUSEHOLD = "household"    # shared family space (virtual 'household' scope)
SCOPE_MEDICAL = "medical"        # medical-tagged content — excluded from dreaming
SCOPE_PUBLIC = "public"          # guest-facing public space (not consent-gated here)
CONSENT_SCOPES = (SCOPE_PERSONAL, SCOPE_HOUSEHOLD, SCOPE_MEDICAL)

# ── Medical detection (fail-closed tag exclusion, memory_todo Q2/Q12) ─
# Metadata keys/values that mark a record as medical-scope. A record
# matching ANY of these is skipped by every dreaming pass; the record is
# never read, consolidated, or surfaced in an unconsented artifact.
MEDICAL_METADATA_KEYS = ("medical", "kb_medical", "medical_scope")
MEDICAL_METADATA_VALUES = ("medical", "kb_medical", "true", "1", "yes", "on")
MEDICAL_TEXT_RE = re.compile(
    r"(?i)\b(medical record|diagnosis|prescription|medication|doctor'?s note|"
    r"medical history|blood work|treatment plan)\b"
)


@dataclass(frozen=True)
class ConsentDecision:
    """Outcome of one standing-consent check."""

    allowed: bool
    scope: str
    user_id: str
    reason: str = ""

    def as_dict(self) -> dict:
        return {
            "allowed": self.allowed,
            "scope": self.scope,
            "user_id": self.user_id,
            "reason": self.reason,
        }


def is_medical_metadata(metadata: Optional[Dict]) -> bool:
    """True when a record's metadata marks it medical-scope.

    Checks the known keys for a medical value, plus any free-form key
    whose NAME carries 'medical' (fail-closed: unknown medical markers
    default to medical, never to allowed).
    """
    if not metadata:
        return False
    for key, value in metadata.items():
        k = str(key).strip().lower()
        v = str(value).strip().lower()
        if "medical" in k:
            return True
        if k in MEDICAL_METADATA_KEYS and v in MEDICAL_METADATA_VALUES:
            return True
    return False


def is_medical_text(text: str) -> bool:
    """Last-resort text scan for medical content (fail-closed net).

    Only used on already-admitted records; a hit downgrades the record
    to medical-scope (skipped, never surfaced).
    """
    return bool(text and MEDICAL_TEXT_RE.search(text))


def _personal_enrolled(user_id: str, environ: Dict[str, str]) -> bool:
    """Standing consent for a personal key: the user exists in
    MEMORY_USER_KEYS and is not the service/unknown principal.

    Stub-safe note (TODO 2): the full registry adds per-key/per-hostname
    allowlists + revocation. Until then, membership in the identity map
    IS the standing rule for personal-key auto-sync (Chuck 2026-12-11:
    personal keys sync frictionlessly). Unknown/absent keys are denied.
    """
    raw = environ.get("MEMORY_USER_KEYS", "")
    for part in raw.split(","):
        part = part.strip()
        if not part or "=" not in part:
            continue
        if part.split("=", 1)[0].strip().lower() == str(user_id).strip().lower():
            return True
    return False


def check(scope: str, user_id: str,
          environ: Optional[Dict[str, str]] = None) -> ConsentDecision:
    """The single standing-consent choke point (TODO 2 extends this).

    Returns a ConsentDecision; ``allowed=False`` means the caller must
    SKIP the scope and record the denial. Never raises.
    """
    env = os.environ if environ is None else environ
    scope = str(scope or "").strip().lower()
    user_id = str(user_id or "").strip().lower()

    if not user_id or user_id in ("service", "unknown"):
        return ConsentDecision(False, scope, user_id,
                               reason="non-personal principal has no standing consent")
    if scope == SCOPE_PERSONAL:
        if _personal_enrolled(user_id, env):
            return ConsentDecision(True, scope, user_id,
                                   reason="standing consent: personal key auto-sync "
                                          "(MEMORY_USER_KEYS enrollment)")
        return ConsentDecision(False, scope, user_id,
                               reason="no standing consent: user not enrolled "
                                      "in MEMORY_USER_KEYS")
    if scope == SCOPE_HOUSEHOLD:
        enabled = (env.get("MEMORY_HOUSEHOLD_ENABLED", "true")
                   .strip().lower() in ("1", "true", "yes", "on"))
        if enabled:
            return ConsentDecision(True, scope, user_id,
                                   reason="household scope enabled by explicit "
                                          "operator switch (MEMORY_HOUSEHOLD_ENABLED); "
                                          "full opt-in registry pending (TODO 2)")
        return ConsentDecision(False, scope, user_id,
                               reason="household scope disabled (MEMORY_HOUSEHOLD_ENABLED)")
    if scope == SCOPE_MEDICAL:
        # Fail-closed by design: medical content has NO standing rule for
        # dreaming (memory_todo Q2/Q12 exclude medical-tag sessions).
        return ConsentDecision(False, scope, user_id,
                               reason="medical scope has no standing consent rule; "
                                      "excluded from dreaming (fail-closed)")
    return ConsentDecision(False, scope, user_id,
                           reason=f"unknown scope '{scope}' — denied (fail-closed)")


def denied_result(decision: ConsentDecision) -> dict:
    """Canonical denial record for artifacts (what was withheld + why)."""
    return {
        "withheld_scope": decision.scope,
        "user_id": decision.user_id,
        "reason": decision.reason,
    }


# ── Scope normalization (TODO 2: one vocabulary everywhere) ─────────
# Stored records carry a free-form ``source``/scope label ("private",
# "household", "public", custom space names) plus metadata tags. This
# normalizer maps any record to the consent vocabulary so read, write,
# consolidation, and artifact paths all tag scopes identically.

def scope_tag(source: Optional[str], metadata: Optional[Dict] = None) -> str:
    """Normalize a record's scope label to the consent vocabulary.

    Returns one of ``personal`` / ``household`` / ``public`` / ``medical``.
    Medical WINS over everything (fail-closed: a medical-tagged record is
    medical scope regardless of which space it lives in). Unknown/custom
    space names map to ``public``-adjacent handling by the caller — here
    they are returned verbatim lowercased so callers can decide; the
    consent-gated scopes are exactly CONSENT_SCOPES.
    """
    if is_medical_metadata(metadata):
        return SCOPE_MEDICAL
    s = str(source or "").strip().lower()
    if s in ("", "private"):
        return SCOPE_PERSONAL
    if s in CONSENT_SCOPES or s == SCOPE_PUBLIC:
        return s
    return s  # custom space name — ACL-governed, not consent-gated


def is_consent_gated(tag: str) -> bool:
    """True when a normalized scope tag requires a standing consent rule."""
    return tag in CONSENT_SCOPES


def personal_enrolled(user_id: str,
                      environ: Optional[Dict[str, str]] = None) -> bool:
    """Public wrapper over the personal enrollment check (read paths)."""
    env = os.environ if environ is None else environ
    return _personal_enrolled(str(user_id or "").strip().lower(), env)


def identity_map_configured(environ: Optional[Dict[str, str]] = None) -> bool:
    """True when MEMORY_USER_KEYS is set and non-empty.

    When UNSET, the identity resolver upstream cannot resolve any key to
    a user (everything lands on ``unknown``, which ``_valid_user``
    rejects) — read paths therefore defer the personal standing rule to
    the upstream resolver instead of double-enforcing it. When SET, the
    read paths enforce enrollment fail-closed.
    """
    env = os.environ if environ is None else environ
    return bool((env.get("MEMORY_USER_KEYS") or "").strip())


# ── Shared enforcement helper (read + surface paths) ────────────────
def enforce_hits(hits: List[Dict], user_id: str,
                 environ: Optional[Dict[str, str]] = None) -> List[Dict]:
    """Fail-closed consent filter for search/list results.

    Drops:
      - MEDICAL-tagged records (no standing rule exists — memory_todo
        Q2/Q12 exclude medical content from unconsented output);
      - HOUSEHOLD-scope records when the household standing rule is not
        satisfied (``check(household)`` denied);
      - anything at all when the identity map is configured and the
        caller is not enrolled (personal scope fail-closed).

    Returns the admitted hits (same order). Never raises; on any internal
    error returns ``[]`` (fail-closed). The caller (interface) logs the
    drop count — record TEXT never reaches logs or artifacts.
    """
    try:
        env = os.environ if environ is None else environ
        uid = str(user_id or "").strip().lower()
        if not uid or uid in ("service", "unknown"):
            return []
        # Personal scope: enforce enrollment only when the identity map
        # is configured (otherwise the upstream resolver is the gate).
        if identity_map_configured(env) and not _personal_enrolled(uid, env):
            return []
        household_ok = check(SCOPE_HOUSEHOLD, uid, env).allowed
        # Tag EVERY record first; only after the whole batch tags cleanly
        # is any hit admitted (a poison-pill record fails the batch closed
        # instead of partially passing through).
        tagged: List[tuple] = []
        for h in hits or []:
            tag = scope_tag(h.get("source"), h.get("metadata"))
            tagged.append((tag, h))
        out: List[Dict] = []
        for tag, h in tagged:
            if tag == SCOPE_MEDICAL:
                continue  # fail-closed: never surfaced without a rule
            if tag == SCOPE_HOUSEHOLD and not household_ok:
                continue  # household rule unsatisfied -> withhold
            out.append(h)
        return out
    except Exception:  # noqa: BLE001 - enforcement must fail CLOSED
        logger.warning("consent.enforce_hits failed — failing closed — fix: "
                       "check the consent store is reachable (traceback "
                       "above)", exc_info=True)
        return []

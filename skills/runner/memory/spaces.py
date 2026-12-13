"""Memory spaces: named shared scopes with read/write ACLs + fact audiences.

Guest-access plan (2026-12-10-guest-access.md) Phase 3 + rev 2 items 4-6.
Generalizes the hardcoded single ``household`` scope to N named shared
spaces with per-space read/write ACLs, adds the ``public`` space for the
guest experience, and adds fact-level ``audience`` tagging so
guest-only content (intro script, MOTD, example prompts) is server-side
scoped to guest keys.

Config surface (all env-driven, pure stdlib, unit-testable here):

``MEMORY_SPACES_JSON`` (rev 2 item 4 — JSON env blob)::

    {"household": {"write": ["chuck", "dylan", "family"],
                   "read":  ["chuck", "dylan", "family"]},
     "public":    {"write": ["chuck", "dylan"], "read": ["*"]}}

ACL entries match the caller's resolved ``user_id``:
  - ``"*"``      — every caller (guests included).
  - ``"family"`` — built-in group: any mapped caller who is NOT a guest
                   (the safe way to express "the family" without naming
                   everyone; also the default's household ACL).
  - ``<group>``  — a group from ``MEMORY_USER_GROUPS``
                   (``family=chuck,dylan;staff=alice`` — semicolon-
                   separated groups, comma-separated members).
  - ``<user_id>``— exact match.

``MEMORY_GUEST_USER_IDS`` (comma-separated, default ``coworker``) —
user_ids that resolve to the guest audience.

``MEMORY_AUDIENCE_ADMIN_USERS`` (comma-separated, default ``chuck``) —
rev 2 item 6: the chuck key resolves to ALL audiences (family + guest +
all) so Chuck can preview exactly what the guest sees. All other keys:
the audience filter applies as designed.

Fallback: when ``MEMORY_SPACES_JSON`` is unset or malformed, defaults
keep today's family behavior (household readable/writable by the whole
family, guest EXCLUDED) and open ``public`` for family write / everyone
read.

This module is pure stdlib (no mem0, no FastAPI) so it is unit-testable
on the host.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from typing import Dict, Mapping, Optional

logger = logging.getLogger("memory.spaces")

# ── Audience constants (Phase 3 design item 6) ───────────────────────
AUDIENCE_FAMILY = "family"   # default for untagged facts
AUDIENCE_GUEST = "guest"     # guest-only content (intro script, MOTD, tips)
AUDIENCE_ALL = "all"         # public content every audience sees
AUDIENCES = (AUDIENCE_FAMILY, AUDIENCE_GUEST, AUDIENCE_ALL)
DEFAULT_AUDIENCE = AUDIENCE_FAMILY

# Built-in group: any mapped non-guest caller.
GROUP_FAMILY = "family"

# Defaults (MEMORY_SPACES_JSON unset/malformed): household keeps today's
# semantics (family rw, guest excluded via the built-in group); public is
# new (family write, everyone read — guests read, never write).
DEFAULT_GUEST_USER_IDS = ("coworker",)
DEFAULT_ADMIN_USER_IDS = ("chuck",)


class SpacesConfigError(ValueError):
    """Raised when MEMORY_SPACES_JSON is malformed."""


@dataclass(frozen=True)
class SpaceSpec:
    """One named shared space: backing scope + read/write ACLs."""

    name: str
    read: tuple
    write: tuple


def parse_spaces(raw: str) -> Dict[str, SpaceSpec]:
    """Parse the ``MEMORY_SPACES_JSON`` blob (rev 2 item 4).

    Format: ``{"<space>": {"write": [...], "read": [...]}, ...}`` where
    each ACL is a list of non-empty strings (user ids, group names, or
    ``*``). Missing ``write``/``read`` keys default to empty (deny).
    Raises ``SpacesConfigError`` on anything malformed — callers decide
    the fallback (``load_spaces`` logs and falls back to defaults).
    """
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as e:
        raise SpacesConfigError(f"MEMORY_SPACES_JSON is not valid JSON: {e} "
                                "— fix: fix the JSON in MEMORY_SPACES_JSON "
                                "(the error above names the parse issue)") from e
    if not isinstance(data, dict) or not data:
        raise SpacesConfigError(
            "MEMORY_SPACES_JSON must be a non-empty JSON object")
    spaces: Dict[str, SpaceSpec] = {}
    for name, spec in data.items():
        name = str(name).strip()
        if not name or not isinstance(spec, dict):
            raise SpacesConfigError(
                f"space {name!r}: expected an object with read/write lists")
        acl: Dict[str, tuple] = {}
        for key in ("read", "write"):
            entries = spec.get(key, [])
            if not isinstance(entries, list) or any(
                    not isinstance(e, str) or not e.strip() for e in entries):
                raise SpacesConfigError(
                    f"space {name!r}: {key} must be a list of non-empty strings")
            acl[key] = tuple(str(e).strip() for e in entries)
        spaces[name] = SpaceSpec(name=name, read=acl["read"], write=acl["write"])
    return spaces


def default_spaces(household_enabled: bool = True) -> Dict[str, SpaceSpec]:
    """Safe fallback spaces when MEMORY_SPACES_JSON is unset/malformed."""
    spaces = {
        "public": SpaceSpec(name="public",
                            read=("*",), write=(GROUP_FAMILY,)),
    }
    if household_enabled:
        spaces["household"] = SpaceSpec(
            name="household",
            read=(GROUP_FAMILY,), write=(GROUP_FAMILY,))
    return spaces


def load_spaces(environ: Optional[Mapping[str, str]] = None,
                household_enabled: bool = True) -> Dict[str, SpaceSpec]:
    """Read MEMORY_SPACES_JSON from the environment; fall back to defaults.

    Malformed JSON is LOGGED loudly and falls back to ``default_spaces``
    (memory must never take the caller down — but a broken spaces config
    must not silently widen access either: the defaults exclude guests
    from household).
    """
    env = os.environ if environ is None else environ
    raw = (env.get("MEMORY_SPACES_JSON") or "").strip()
    if raw:
        try:
            spaces = parse_spaces(raw)
            logger.debug("Memory spaces loaded from MEMORY_SPACES_JSON: %s",
                         sorted(spaces))
            return spaces
        except SpacesConfigError as e:
            logger.warning(
                "MEMORY_SPACES_JSON invalid (%s) — falling back to default "
                "spaces (household family-only, public read-all). Fix the "
                "env blob.", e)
    return default_spaces(household_enabled=household_enabled)


# ── Identity sets (guest / admin / groups) ───────────────────────────
def _env_set(env: Mapping[str, str], name: str, defaults: tuple) -> frozenset:
    raw = (env.get(name) or "").strip()
    if not raw:
        return frozenset(defaults)
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


def guest_user_ids(environ: Optional[Mapping[str, str]] = None) -> frozenset:
    """user_ids that resolve to the guest audience (MEMORY_GUEST_USER_IDS)."""
    env = os.environ if environ is None else environ
    return _env_set(env, "MEMORY_GUEST_USER_IDS", DEFAULT_GUEST_USER_IDS)


def admin_user_ids(environ: Optional[Mapping[str, str]] = None) -> frozenset:
    """user_ids resolving to ALL audiences (rev 2 item 6)."""
    env = os.environ if environ is None else environ
    return _env_set(env, "MEMORY_AUDIENCE_ADMIN_USERS", DEFAULT_ADMIN_USER_IDS)


def user_groups(environ: Optional[Mapping[str, str]] = None) -> Dict[str, frozenset]:
    """Named groups (MEMORY_USER_GROUPS: ``g1=a,b;g2=c``)."""
    env = os.environ if environ is None else environ
    raw = (env.get("MEMORY_USER_GROUPS") or "").strip()
    groups: Dict[str, frozenset] = {}
    for part in raw.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        gname, members = part.split("=", 1)
        gname = gname.strip()
        if gname:
            groups[gname] = frozenset(
                m.strip() for m in members.split(",") if m.strip())
    return groups


# ── ACL matching ─────────────────────────────────────────────────────
def _entry_matches(entry: str, user_id: str, is_guest: bool,
                   groups: Mapping[str, frozenset]) -> bool:
    if entry == "*":
        return True
    if entry == GROUP_FAMILY:
        return not is_guest
    if entry == user_id:
        return True
    return user_id in groups.get(entry, frozenset())


def _acl_matches(acl: tuple, user_id: str, is_guest: bool,
                 groups: Mapping[str, frozenset]) -> bool:
    return any(_entry_matches(e, user_id, is_guest, groups) for e in acl)


def can_read(spec: SpaceSpec, user_id: str,
             environ: Optional[Mapping[str, str]] = None) -> bool:
    env = os.environ if environ is None else environ
    return _acl_matches(spec.read, user_id, user_id in guest_user_ids(env),
                        user_groups(env))


def can_write(spec: SpaceSpec, user_id: str,
              environ: Optional[Mapping[str, str]] = None) -> bool:
    env = os.environ if environ is None else environ
    return _acl_matches(spec.write, user_id, user_id in guest_user_ids(env),
                        user_groups(env))


# ── Space resolution ─────────────────────────────────────────────────
@dataclass(frozen=True)
class ResolvedSpaces:
    """What one caller may see/write: private scope + readable/writable
    shared spaces + the audience/admin flags."""

    user_id: str
    private: str                # always the caller's own scope
    readable: tuple             # shared space NAMES (private excluded)
    writable: tuple             # shared space NAMES (private excluded)
    is_guest: bool
    is_admin: bool


def resolve_spaces(user_id: str,
                   spaces: Optional[Dict[str, SpaceSpec]] = None,
                   environ: Optional[Mapping[str, str]] = None) -> ResolvedSpaces:
    """Resolve a caller's private + shared space scope.

    ``private`` is always the caller's own user_id scope (per-key private
    isolation — Phase 3 item 5). ``readable``/``writable`` are the shared
    spaces whose ACLs match the caller. Guests get their private scope +
    whatever shared spaces list them (e.g. ``public`` read ``*``) — never
    household under the defaults.
    """
    env = os.environ if environ is None else environ
    if spaces is None:
        spaces = load_spaces(env)
    is_guest = user_id in guest_user_ids(env)
    is_admin = user_id in admin_user_ids(env)
    groups = user_groups(env)
    readable = tuple(name for name, spec in spaces.items()
                     if _acl_matches(spec.read, user_id, is_guest, groups))
    writable = tuple(name for name, spec in spaces.items()
                     if _acl_matches(spec.write, user_id, is_guest, groups))
    return ResolvedSpaces(user_id=user_id, private=user_id,
                          readable=readable, writable=writable,
                          is_guest=is_guest, is_admin=is_admin)


def space_scope_uid(space_name: str, household_user_id: str = "household") -> str:
    """Backing mem0 scope (user_id filter) for a space name.

    Migration (Phase 3): the household space keeps the existing
    ``household_user_id`` namespace (no data move); every other space is
    backed by a scope named after the space itself (``public`` ->
    ``user_id="public"``).
    """
    if space_name == "household":
        return household_user_id
    return space_name


# ── Audience rules (Phase 3 design item 6, rev 2 items 5-6) ──────────
def fact_audience(metadata: Optional[Mapping]) -> str:
    """The audience of a stored fact (default: family).

    Reads the free-form ``audience`` metadata key (mem0 strips identity
    keys but free-form keys survive); anything unrecognizable is treated
    as the default so an untagged/legacy fact behaves like family.
    """
    if not metadata:
        return DEFAULT_AUDIENCE
    aud = str(metadata.get("audience") or "").strip().lower()
    return aud if aud in AUDIENCES else DEFAULT_AUDIENCE


def visible_audiences(user_id: str,
                      environ: Optional[Mapping[str, str]] = None) -> frozenset:
    """Which fact audiences a caller's search results may include.

    - admin (rev 2 item 6: the chuck key): ALL audiences — Chuck previews
      exactly what the guest sees, including ``audience: guest`` facts.
    - guest: guest + all.
    - everyone else: family + all.

    NOTE: the filter applies to SHARED-space hits; a caller's own private
    scope is always fully visible to itself (own notes are never hidden
    from their author).
    """
    env = os.environ if environ is None else environ
    if user_id in admin_user_ids(env):
        return frozenset(AUDIENCES)
    if user_id in guest_user_ids(env):
        return frozenset({AUDIENCE_GUEST, AUDIENCE_ALL})
    return frozenset({AUDIENCE_FAMILY, AUDIENCE_ALL})


# ── Retention facts (rev 2 item 5) ───────────────────────────────────
# Public-space facts documenting the guest memory retention cycle. Pushed
# via admin.seed_space (Chuck-gated) during Phase 3b seeding so the
# retention policy is discoverable from the same read path the guest
# uses.
GUEST_RETENTION_FACTS = (
    "Guest private memory: kept while the key lives, wiped when the key "
    "is deleted, and preserved across extensions (re-minting under the "
    "same user_id keeps the memory).",
)
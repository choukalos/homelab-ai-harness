#!/usr/bin/env python3
"""Unit tests for Phase 3 memory spaces (guest-access plan 2026-12-10).

Covers (TODO 3 verify list):
  - MEMORY_SPACES_JSON parsing: valid rev-2 example, invalid/empty JSON,
    malformed shapes (pure spaces.py).
  - resolve_spaces: family vs guest vs admin scope resolution, group
    expansion, guest/admin env overrides.
  - Audience rules: chuck admin sees ALL audiences (rev 2 item 6);
    guest sees guest+all; family sees family+all; untagged = family.
  - Scoped search/write (fake mem0): guest reads private + public only
    (NEVER household — asserted on both results AND queried scopes);
    guest writes are refused outside private; family writes household/
    public per ACL; audience lands in fact metadata.
  - list_memories scoping + audience filtering.
  - Public-space admin seeding (admin.seed_space) incl. audience default.
  - Guest wipe on key deletion (admin.wipe_key_memories) + the retention
    fact (rev 2 item 5).

Run with plain python3 (no pytest, no mem0):
    python3 skills/runner/memory/tests/test_spaces.py
Or: python3 -m pytest skills/runner/memory/tests/test_spaces.py -q
"""
from __future__ import annotations

import os
import sys
# P1-4 hermeticity: keep the uniform tier log out of the production sink
# (memory.tierlog reads MEMORY_TIER_LOG at call time; the host must never
# accumulate test entries in /home/chuck/data/user-model/tier_log.jsonl).
import tempfile as _tierlog_tmp  # noqa: E402
os.environ.setdefault(
    "MEMORY_TIER_LOG",
    os.path.join(_tierlog_tmp.mkdtemp(prefix="tierlog-test-"),
                 "tier_log.jsonl"))

from concurrent.futures import ThreadPoolExecutor

# Ensure the runner root is importable (memory is a package under it).
HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import admin, interface, spaces  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []

REV2_EXAMPLE = (
    '{"household": {"write": ["chuck", "dylan", "family"],'
    ' "read": ["chuck", "dylan", "family"]},'
    ' "public": {"write": ["chuck", "dylan"], "read": ["*"]}}'
)

_ENV_KEYS = (
    "MEMORY_ENABLED", "MEMORY_SPACES_JSON", "MEMORY_GUEST_USER_IDS",
    "MEMORY_AUDIENCE_ADMIN_USERS", "MEMORY_USER_GROUPS",
    "MEMORY_HOUSEHOLD_ENABLED", "MEMORY_TIMEOUT_MS",
    # TODO 2 consent enforcement: these suites must be hermetic w.r.t. the
    # ambient environment. A sourced .env (scripts/memory-regression.sh)
    # sets MEMORY_GUEST_USER_IDS=guest-gordon — that makes "coworker" a
    # non-guest in spaces; and a real MEMORY_USER_KEYS map would
    # (correctly!) withhold everything from the unenrolled test users via
    # consent.enforce_hits. Pin both deterministically for the whole suite.
)

# Deterministic identity map for every block in this suite: the users
# under test (chuck/dylan/coworker) are ALL enrolled, so TODO 2's
# fail-closed personal enrollment check passes exactly as the pre-
# consent behavior these tests assert.
_TEST_USER_KEYS = "chuck=KEY_C,dylan=KEY_D,coworker=KEY_W"

# Base env applied to EVERY _Env block: a hermetic identity map (TODO 2
# enforce_hits enrollment) and the default guest set (coworker IS the
# default guest; a sourced .env may override it to guest-gordon).
_BASE_ENV = {
    "MEMORY_USER_KEYS": _TEST_USER_KEYS,
    "MEMORY_GUEST_USER_IDS": None,  # fall back to spaces.DEFAULT_GUEST_USER_IDS
    # The .env sets MEMORY_AUDIENCE_ADMIN_USERS=chuck; test_audience_rules
    # asserts the DEFAULT admin set (chuck included by default too, so
    # that block is unaffected) — pin the default so resolve_spaces in
    # other blocks sees the stock defaults.
    "MEMORY_AUDIENCE_ADMIN_USERS": None,
    "MEMORY_USER_GROUPS": None,
}


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    print(f"  {'PASS' if cond else 'FAIL'}: {name}" + (f" — {detail}" if detail else ""))
    if cond:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(name)


class _Env:
    """Set env vars for a test block, restore afterwards."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.saved = {}

    def __enter__(self):
        merged = {**_BASE_ENV, **self.kwargs}
        for k, v in merged.items():
            if k not in self.saved:
                self.saved[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return False


# ── Fakes (same pattern as test_unit.py) ─────────────────────────────
class _FakeMem0:
    def __init__(self, data):
        self._data = data          # user_id -> list of point dicts
        self.deleted = []
        self.queried = []          # user_ids searched/listed (scope audit)
        self._n = 0

    def search(self, query, filters=None, top_k=10):
        uid = (filters or {}).get("user_id")
        self.queried.append(uid)
        return [dict(p) for p in self._data.get(uid, [])]

    def get_all(self, filters=None, top_k=20):
        uid = (filters or {}).get("user_id")
        self.queried.append(uid)
        return [dict(p) for p in self._data.get(uid, [])]

    def add(self, messages, user_id=None, metadata=None, infer=True, prompt=None):
        self._n += 1
        text = messages[0]["content"] if messages else ""
        point = {"id": f"pt{self._n}", "memory": text, "score": 0.9,
                 "metadata": dict(metadata or {})}
        self._data.setdefault(user_id, []).append(point)
        return [{"id": point["id"]}]

    def delete_all(self, user_id=None):
        self.deleted.append(user_id)
        self._data.pop(user_id, None)


class _FakeClient:
    def __init__(self, data):
        self._mem = _FakeMem0(data)
        self._pool = ThreadPoolExecutor(max_workers=4)

    def _ensure_client(self):
        return self._mem

    def _with_timeout(self, fn, timeout_s=None):
        return fn()

    def reset(self):
        pass


def _seed_data():
    """Store layout shared by the scoping tests."""
    return {
        # Guest's own private note (untagged -> family audience; private
        # scope is exempt from the audience filter — own notes stay visible).
        "coworker": [{"id": "g1", "memory": "guest note: likes trains",
                      "score": 0.9, "metadata": {}}],
        # Household (family) — must NEVER reach a guest.
        "household": [{"id": "h1", "memory": "server rack in basement",
                       "score": 0.9, "metadata": {}}],
        # Public space: one fact per audience.
        "public": [
            {"id": "p_all", "memory": "MOTD: welcome to the homelab",
             "score": 0.9, "metadata": {"audience": "all", "space": "public"}},
            {"id": "p_guest", "memory": "Guest intro script: hello",
             "score": 0.9, "metadata": {"audience": "guest", "space": "public"}},
            {"id": "p_fam", "memory": "Family tip: wifi password location",
             "score": 0.9, "metadata": {"audience": "family", "space": "public"}},
        ],
        "chuck": [{"id": "c1", "memory": "chuck private fact",
                   "score": 0.9, "metadata": {}}],
        "dylan": [],
    }


def _install(data):
    interface._reset_singleton()
    fake = _FakeClient(data)
    interface._client = fake
    return fake


# ── 1. Parsing (pure) ────────────────────────────────────────────────
def test_parsing():
    print("spaces: MEMORY_SPACES_JSON parsing:")
    # Valid rev-2 example.
    sp = spaces.parse_spaces(REV2_EXAMPLE)
    check("rev2 example parses 2 spaces", sorted(sp) == ["household", "public"])
    check("household write acl", sp["household"].write == ("chuck", "dylan", "family"))
    check("public read wildcard", sp["public"].read == ("*",))
    check("public write denies via omission", sp["public"].write == ("chuck", "dylan"))
    # Invalid / empty.
    for bad, label in (("", "empty"), ("not json", "malformed"),
                       ("[]", "non-object"), ("{}", "empty object"),
                       ('{"a": 5}', "non-object space"),
                       ('{"a": {"write": "chuck"}}', "write not a list"),
                       ('{"a": {"read": [""]}}', "empty entry"),
                       ('{"a": {"read": [1]}}', "non-string entry")):
        try:
            spaces.parse_spaces(bad)
            check(f"parse refuses {label}", False)
        except spaces.SpacesConfigError:
            check(f"parse refuses {label}", True)
    # Missing read/write keys -> empty ACL (deny).
    sp2 = spaces.parse_spaces('{"solo": {}}')
    check("missing acl keys default to deny",
          sp2["solo"].read == () and sp2["solo"].write == ())


def test_load_spaces():
    print("spaces: load_spaces fallback:")
    with _Env(MEMORY_SPACES_JSON=None, MEMORY_HOUSEHOLD_ENABLED="true"):
        d = spaces.load_spaces()
        check("default: household family-rw",
              d["household"].read == ("family",) and d["household"].write == ("family",))
        check("default: public read-all / family-write",
              d["public"].read == ("*",) and d["public"].write == ("family",))
    with _Env(MEMORY_SPACES_JSON=None, MEMORY_HOUSEHOLD_ENABLED="false"):
        d = spaces.load_spaces(household_enabled=False)
        check("household disabled drops the space", "household" not in d)
    with _Env(MEMORY_SPACES_JSON="{broken"):
        d = spaces.load_spaces()
        check("malformed env falls back to defaults (no raise)",
              "household" in d and "public" in d)
    with _Env(MEMORY_SPACES_JSON=REV2_EXAMPLE):
        d = spaces.load_spaces()
        check("valid env loads", d["household"].write == ("chuck", "dylan", "family"))


# ── 2. Resolution + audience rules (pure) ────────────────────────────
def test_resolve_spaces():
    print("spaces: resolve_spaces:")
    # Hermetic: a sourced .env may set MEMORY_SPACES_JSON / guest / admin /
    # group vars that change the answer — pin defaults for the whole block.
    with _Env(MEMORY_SPACES_JSON=None):
        d = spaces.default_spaces()
        chuck = spaces.resolve_spaces("chuck", d)
        check("chuck reads household+public",
              set(chuck.readable) == {"household", "public"})
        check("chuck writes household+public (default)",
              set(chuck.writable) == {"household", "public"})
        check("chuck is admin", chuck.is_admin and not chuck.is_guest)
        dylan = spaces.resolve_spaces("dylan", d)
        check("dylan reads household+public", set(dylan.readable) == {"household", "public"})
        check("dylan not guest/admin", not dylan.is_guest and not dylan.is_admin)
        guest = spaces.resolve_spaces("coworker", d)
        check("guest reads public only", guest.readable == ("public",),
              f"readable={guest.readable}")
        check("guest writes nothing shared", guest.writable == ())
        check("guest is guest, not admin", guest.is_guest and not guest.is_admin)
        check("private scope always own", guest.private == "coworker")
        # Env overrides.
        with _Env(MEMORY_GUEST_USER_IDS="visitor", MEMORY_AUDIENCE_ADMIN_USERS="root,chuck"):
            g = spaces.resolve_spaces("visitor", d)
            check("custom guest id honored", g.is_guest)
            a = spaces.resolve_spaces("root", d)
            check("custom admin id honored", a.is_admin)
        # Groups (MEMORY_USER_GROUPS).
        with _Env(MEMORY_USER_GROUPS="staff=chuck,alice"):
            sp = spaces.parse_spaces(
                '{"staffspace": {"read": ["staff"], "write": ["staff"]}}')
            sp.update(d)
            r = spaces.resolve_spaces("alice", sp)
            check("group member reads group space", "staffspace" in r.readable)
            r2 = spaces.resolve_spaces("dylan", sp)
            check("non-member denied", "staffspace" not in r2.readable)


def test_audience_rules():
    print("spaces: audience rules (rev 2 item 6):")
    with _Env(MEMORY_GUEST_USER_IDS=None, MEMORY_AUDIENCE_ADMIN_USERS=None):
        check("chuck sees ALL audiences",
              spaces.visible_audiences("chuck") ==
              frozenset(spaces.AUDIENCES))
        check("guest sees guest+all",
              spaces.visible_audiences("coworker") ==
              frozenset({"guest", "all"}))
        check("family sees family+all",
              spaces.visible_audiences("dylan") ==
              frozenset({"family", "all"}))
    check("untagged fact = family", spaces.fact_audience({}) == "family")
    check("None metadata = family", spaces.fact_audience(None) == "family")
    check("guest audience read", spaces.fact_audience({"audience": "guest"}) == "guest")
    check("invalid audience -> family default",
          spaces.fact_audience({"audience": "banana"}) == "family")


# ── 3. Scoped search (fake mem0) ─────────────────────────────────────
def test_scoped_search():
    print("interface: scoped search + audience filter:")
    with _Env(MEMORY_ENABLED="true", MEMORY_SPACES_JSON=None):
        fake = _install(_seed_data())
        try:
            # Guest: private + public(all/guest) — never household, never
            # family-audience public facts.
            fake._mem.queried.clear()
            hits = interface.search_memory("coworker", "anything")
            ids = {h["id"] for h in hits}
            check("guest sees own private note", "g1" in ids)
            check("guest sees audience=all public fact", "p_all" in ids)
            check("guest sees audience=guest public fact", "p_guest" in ids)
            check("guest does NOT see household fact", "h1" not in ids)
            check("guest does NOT see family-audience public fact", "p_fam" not in ids)
            check("guest search never QUERIES household scope",
                  "household" not in fake._mem.queried, f"queried={fake._mem.queried}")

            # Family (dylan): private + household + public(all) — no guest facts.
            fake._mem.queried.clear()
            hits = interface.search_memory("dylan", "anything")
            ids = {h["id"] for h in hits}
            check("family sees household fact", "h1" in ids)
            check("family sees audience=all public fact", "p_all" in ids)
            check("family does NOT see guest-audience fact", "p_guest" not in ids)
            check("family search queries household scope",
                  "household" in fake._mem.queried)

            # Admin (chuck): ALL audiences incl. guest facts.
            hits = interface.search_memory("chuck", "anything")
            ids = {h["id"] for h in hits}
            check("chuck sees own private", "c1" in ids)
            check("chuck sees audience=guest fact (preview)", "p_guest" in ids)
            check("chuck sees household", "h1" in ids)
        finally:
            interface._reset_singleton()


def test_scoped_list():
    print("interface: list_memories scoping + audience filter:")
    with _Env(MEMORY_ENABLED="true", MEMORY_SPACES_JSON=None):
        fake = _install(_seed_data())
        try:
            ids = {h["id"] for h in interface.list_memories("coworker")}
            check("guest list: private + audience-all/guest public",
                  ids == {"g1", "p_all", "p_guest"}, f"ids={ids}")
            check("guest list excludes household + family-audience",
                  "h1" not in ids and "p_fam" not in ids)
            ids = {h["id"] for h in interface.list_memories("dylan")}
            check("family list: household + public(all), no guest fact",
                  "h1" in ids and "p_all" in ids and "p_guest" not in ids,
                  f"ids={ids}")
        finally:
            interface._reset_singleton()


# ── 4. Scoped writes ─────────────────────────────────────────────────
def _write(user, **kw):
    msgs = [{"role": "user",
             "content": kw.pop("content", "the guest key expires in 14 days")}]
    return interface.learn_from_turn(user, msgs, source="direct_user",
                                     infer=False, **kw)


def test_scoped_writes():
    print("interface: scoped writes (ACL-enforced):")
    with _Env(MEMORY_ENABLED="true", MEMORY_SPACES_JSON=None):
        data = _seed_data()
        fake = _install(data)
        try:
            # Guest refused on shared spaces — nothing lands anywhere.
            check("guest write to household refused",
                  _write("coworker", household=True) == [])
            check("guest write to public refused",
                  _write("coworker", space="public") == [])
            check("refused writes landed nowhere",
                  len(data.get("household", [])) == 1
                  and len(data.get("public", [])) == 3
                  and len(data.get("coworker", [])) == 1,
                  f"household={len(data.get('household', []))} "
                  f"public={len(data.get('public', []))} "
                  f"coworker={len(data.get('coworker', []))}")
            # Guest private write works + audience tag lands.
            ids = _write("coworker", audience="guest", content="guest tip note")
            check("guest private write succeeds", len(ids) == 1)
            pt = data["coworker"][-1]
            check("audience tagged in metadata",
                  pt["metadata"].get("audience") == "guest", f"{pt['metadata']}")
            # Invalid audience refuses the write (no mis-tagging).
            check("invalid audience refused", _write("coworker", audience="x") == [])
            # Family writes household (legacy spelling) + public.
            ids = _write("dylan", household=True, content="family fact: new router")
            check("family household write succeeds", len(ids) == 1)
            hh = data["household"][-1]
            check("household write provenance",
                  hh["metadata"].get("written_by") == "dylan"
                  and hh["metadata"].get("space") == "household",
                  f"{hh['metadata']}")
            ids = _write("dylan", space="public", audience="all",
                         content="public tip: search_news works")
            check("family public write succeeds (default ACL)", len(ids) == 1)
            check("public write audience=all",
                  data["public"][-1]["metadata"].get("audience") == "all")
            # Unknown space refused.
            check("unknown space refused", _write("dylan", space="nope") == [])
        finally:
            interface._reset_singleton()


# ── 5. Seeding + wipe ────────────────────────────────────────────────
def test_seeding():
    print("admin: public-space seeding (Phase 3b path):")
    with _Env(MEMORY_ENABLED="true", MEMORY_SPACES_JSON=None):
        data = _seed_data()
        fake = _install(data)
        try:
            n = admin.seed_space("public", [
                "Welcome to the Choukalos Homelab!",
                {"text": "Models: matrix-coder, matrix-coder-fast",
                 "kind": "models"},
            ], seeded="2026-12-10")
            check("seed stores every fact", n == 2, f"n={n}")
            pts = data["public"][-2:]
            check("seed audience defaults to all",
                  all(p["metadata"].get("audience") == "all" for p in pts))
            check("seed provenance metadata",
                  all(p["metadata"].get("space") == "public"
                      and p["metadata"].get("seeded") == "2026-12-10"
                      and p["metadata"].get("source") == "admin_seed"
                      for p in pts))
            check("seed kind preserved", pts[1]["metadata"].get("kind") == "models")
            check("seed invalid audience refused",
                  admin.seed_space("public", ["x"], audience="banana") == 0)
            check("seed empty space refused", admin.seed_space("", ["x"]) == 0)
            # Seeded public facts are visible to the guest read path.
            hits = interface.search_memory("coworker", "anything")
            check("seeded fact visible in guest search",
                  any(h["text"] == "Welcome to the Choukalos Homelab!" for h in hits))
        finally:
            interface._reset_singleton()


def test_guest_wipe():
    print("admin: guest wipe on key deletion (rev 2 item 5):")
    with _Env(MEMORY_ENABLED="true", MEMORY_SPACES_JSON=None):
        data = _seed_data()
        fake = _install(data)
        try:
            n = admin.wipe_key_memories("coworker")
            check("wipe removes the guest private points", n == 1, f"n={n}")
            check("guest scope gone", "coworker" not in data)
            check("household untouched during wipe",
                  len(data.get("household", [])) == 1)
            check("public untouched during wipe",
                  len(data.get("public", [])) == 3)
            check("delete_all called for guest scope",
                  fake._mem.deleted == ["coworker"])
        finally:
            interface._reset_singleton()
    # Retention fact documents the cycle (rev 2 item 5).
    joined = " ".join(spaces.GUEST_RETENTION_FACTS).lower()
    check("retention fact mentions wipe-on-deletion",
          "wiped" in joined and "delet" in joined)
    check("retention fact mentions preservation across extensions",
          "preserved" in joined and "extension" in joined)


def main():
    test_parsing()
    test_load_spaces()
    test_resolve_spaces()
    test_audience_rules()
    test_scoped_search()
    test_scoped_list()
    test_scoped_writes()
    test_seeding()
    test_guest_wipe()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()
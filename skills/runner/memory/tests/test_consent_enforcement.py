#!/usr/bin/env python3
"""Unit tests for TODO 2 — consent-scope enforcement + standing rules.

Proves every read/consolidate/surface path routes through the standing
consent check and fails CLOSED:

  - scope_tag normalization (medical wins; private -> personal; custom
    spaces returned verbatim — ACL-governed, not consent-gated);
  - enforce_hits: medical records NEVER survive (tag or metadata shape),
    household records require the satisfied household rule, personal
    scope is enrollment-checked when the identity map is configured
    (deferred to the upstream resolver when the map is unset),
    service/unknown callers get nothing, internal errors fail closed;
  - end-to-end through interface.search_memory / list_memories /
    render_context (fake mem0 client): a medical-scoped record cannot
    appear in an unscoped or personal-only result; household records
    never leak when the household rule is unsatisfied;
  - write path: learn_from_turn stamps a normalized ``scope`` metadata
    key on every stored record;
  - dreaming routing: a consent-denied dream pass records the withheld
    scope + reason in the persisted artifact (the deny path).

Run with plain python3 (no pytest, no mem0, no live services):
    python3 skills/runner/memory/tests/test_consent_enforcement.py
Or: python3 -m pytest skills/runner/memory/tests/test_consent_enforcement.py -q
"""
from __future__ import annotations

import json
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

import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import consent, dreaming, interface  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    print(f"  {'PASS' if cond else 'FAIL'}: {name}" + (f" — {detail}" if detail else ""))
    if cond:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(name)


# ── Env hygiene (same pattern as test_dreaming / test_spaces) ────────
ENV_KEYS = (
    "MEMORY_ENABLED", "MEMORY_RETRIEVAL_ENABLED", "MEMORY_WRITEBACK_ENABLED",
    "MEMORY_USER_KEYS", "MEMORY_HOUSEHOLD_ENABLED", "MEMORY_SPACES_JSON",
    "MEMORY_SCORE_THRESHOLD", "MEMORY_TOP_K", "MEMORY_TIMEOUT_MS",
    "MEMORY_MULTIQUERY_ENABLED",
)

_TEST_KEYS = "chuck=KEY_C,dylan=KEY_D,coworker=KEY_W"


class _Env:
    """Set env vars for a test block, restore afterwards."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.saved = {}

    def __enter__(self):
        for k, v in self.kwargs.items():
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


def _base_env(household: str = "true", keys: str = _TEST_KEYS) -> dict:
    return {
        "MEMORY_ENABLED": "true",
        "MEMORY_RETRIEVAL_ENABLED": "true",
        "MEMORY_WRITEBACK_ENABLED": "true",
        "MEMORY_USER_KEYS": keys,
        "MEMORY_HOUSEHOLD_ENABLED": household,
        "MEMORY_SPACES_JSON": None,       # default spaces
        "MEMORY_SCORE_THRESHOLD": "0.0",  # keep ALL fake hits (isolation of the consent filter)
        "MEMORY_MULTIQUERY_ENABLED": "false",
    }


# ── Fakes (same pattern as test_spaces / test_unit) ──────────────────
class _FakeMem0:
    def __init__(self, data):
        self._data = data          # scope-uid -> list of point dicts
        self.added = []            # (user_id, metadata, text) per add

    def search(self, query, filters=None, top_k=10):
        uid = (filters or {}).get("user_id")
        return [dict(p) for p in self._data.get(uid, [])][:top_k]

    def get_all(self, filters=None, top_k=20):
        uid = (filters or {}).get("user_id")
        return [dict(p) for p in self._data.get(uid, [])][:top_k]

    def add(self, messages, user_id=None, metadata=None, infer=True, prompt=None):
        text = messages[0]["content"] if messages else ""
        self.added.append((user_id, dict(metadata or {}), text))
        return [{"id": f"new{len(self.added)}"}]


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


def _install(data):
    interface._reset_singleton()
    fake = _FakeClient(data)
    interface._client = fake
    return fake


def _corpus():
    """Records spanning every scope, all above the (zeroed) threshold."""
    return {
        "chuck": [
            {"id": "c_priv", "memory": "chuck likes oat milk",
             "score": 0.9, "metadata": {"scope": "personal"}},
            {"id": "c_med_tag", "memory": "chuck routine checkup summary",
             "score": 0.9, "metadata": {"kb_medical": "true"}},
            {"id": "c_med_key", "memory": "follow-up item from clinic visit",
             "score": 0.9, "metadata": {"medical_scope": "yes"}},
        ],
        "household": [
            {"id": "h_rack", "memory": "server rack in the basement",
             "score": 0.9, "metadata": {}},
        ],
        "public": [
            {"id": "p_motd", "memory": "MOTD: welcome to the homelab",
             "score": 0.9, "metadata": {"space": "public", "audience": "all"}},
        ],
    }


# ── 1. scope_tag normalization ────────────────────────────────────────
def test_scope_tag():
    print("consent: scope_tag normalization:")
    check("private -> personal", consent.scope_tag("private") == consent.SCOPE_PERSONAL)
    check("empty source -> personal", consent.scope_tag("") == consent.SCOPE_PERSONAL)
    check("None source -> personal", consent.scope_tag(None) == consent.SCOPE_PERSONAL)
    check("household passes through",
          consent.scope_tag("household") == consent.SCOPE_HOUSEHOLD)
    check("public passes through",
          consent.scope_tag("public") == consent.SCOPE_PUBLIC)
    check("custom space verbatim (ACL-governed)",
          consent.scope_tag("staffspace") == "staffspace")
    check("medical metadata wins",
          consent.scope_tag("private", {"kb_medical": "true"}) == consent.SCOPE_MEDICAL)
    check("medical free-form key wins",
          consent.scope_tag("household", {"medical_followup": "x"}) == consent.SCOPE_MEDICAL)
    check("consent-gated set is exactly personal/household/medical",
          consent.is_consent_gated("personal") and consent.is_consent_gated("household")
          and consent.is_consent_gated("medical")
          and not consent.is_consent_gated("public")
          and not consent.is_consent_gated("staffspace"))


# ── 2. enforce_hits (the shared read/surface filter) ─────────────────
def test_enforce_hits():
    print("consent: enforce_hits fail-closed filtering:")
    env = _base_env()
    hits = [
        {"id": "a", "source": "private", "metadata": {}},
        {"id": "b", "source": "household", "metadata": {}},
        {"id": "c", "source": "private", "metadata": {"kb_medical": "true"}},
        {"id": "d", "source": "public", "metadata": {"space": "public"}},
    ]
    out = {h["id"] for h in consent.enforce_hits(hits, "chuck", env)}
    check("personal + household(rule ok) + public admitted",
          out == {"a", "b", "d"}, f"out={out}")
    check("medical-tagged record dropped", "c" not in out)

    # Household rule unsatisfied -> household withheld, rest unaffected.
    env_off = _base_env(household="false")
    out = {h["id"] for h in consent.enforce_hits(hits, "chuck", env_off)}
    check("household withheld when rule unsatisfied", out == {"a", "d"}, f"out={out}")

    # Unenrolled caller with the map configured -> nothing at all.
    out = consent.enforce_hits(hits, "rando", env)
    check("unenrolled caller gets nothing (fail-closed)", out == [], f"out={out}")

    # service / unknown principals -> nothing.
    check("service gets nothing",
          consent.enforce_hits(hits, "service", env) == [])
    check("unknown gets nothing",
          consent.enforce_hits(hits, "unknown", env) == [])
    check("empty user gets nothing",
          consent.enforce_hits(hits, "", env) == [])

    # Map UNSET: personal enrollment defers to the upstream resolver
    # (everything would land on `unknown`, which never reaches here).
    env_unset = _base_env(keys="")
    out = {h["id"] for h in consent.enforce_hits(hits, "memory_test", env_unset)}
    check("map unset: personal rule deferred upstream (medical still dropped)",
          out == {"a", "b", "d"}, f"out={out}")

    # Medical via the free-form-key net, whatever the source label.
    med = [{"id": "m1", "source": "household",
            "metadata": {"clinic_visit_notes": "x"}}]
    # NOTE: medical detection keys on 'medical' in the metadata KEY (or
    # the known medical keys) — "clinic_visit_notes" carries no medical
    # marker, so it is NOT medical-tagged (household rule applies).
    check("household free-form non-medical key admitted when rule ok",
          {h["id"] for h in consent.enforce_hits(med, "chuck", env)} == {"m1"})
    med2 = [{"id": "m2", "source": "household",
             "metadata": {"medical_followup": "x"}}]
    check("household free-form MEDICAL key dropped",
          consent.enforce_hits(med2, "chuck", env) == [])

    # Fail-closed on internal error: a poison-pill record whose scope
    # tagging raises must not blow up the caller AND must not fail open
    # (the rest of the batch is withheld too — consent never degrades to
    # partial pass-through on surprises).
    class _ExplodingMeta(dict):
        def __bool__(self):
            raise RuntimeError("boom")

    poisoned = [
        {"id": "x", "source": "private", "metadata": _ExplodingMeta()},
        {"id": "y", "source": "private", "metadata": {}},
    ]
    try:
        out = consent.enforce_hits(poisoned, "chuck", env)
        check("internal error -> [] (fail-closed, no partial pass-through)",
              out == [], f"out={out}")
    except Exception as e:  # must never raise
        check("internal error -> [] (fail-closed, no partial pass-through)",
              False, f"raised {e}")


# ── 3. End-to-end read/surface paths (fake client) ──────────────────
def test_search_surface():
    print("interface: search/list/render honor consent (medical never leaks):")
    with _Env(**_base_env()):
        fake = _install(_corpus())
        try:
            hits = interface.search_memory("chuck", "anything")
            ids = {h["id"] for h in hits}
            check("search: personal + household + public admitted",
                  {"c_priv", "h_rack", "p_motd"} <= ids, f"ids={ids}")
            check("search: medical tag NOT in unscoped result",
                  "c_med_tag" not in ids and "c_med_key" not in ids, f"ids={ids}")
            check("search: no medical text anywhere in results",
                  not any("checkup" in h["text"] or "clinic" in h["text"]
                          for h in hits))

            listed = interface.list_memories("chuck", limit=50)
            lids = {h["id"] for h in listed}
            check("list: medical NOT in personal-only listing",
                  "c_med_tag" not in lids and "c_med_key" not in lids, f"lids={lids}")

            block = interface.render_context("chuck", "anything")
            check("render_context: no medical text in the injected block",
                  "checkup" not in block and "clinic" not in block)
            check("render_context: personal fact present",
                  "oat milk" in block)

            # Household rule unsatisfied -> household withheld from BOTH
            # search and list; personal + public unaffected.
            with _Env(MEMORY_HOUSEHOLD_ENABLED="false"):
                hits2 = interface.search_memory("chuck", "anything")
                ids2 = {h["id"] for h in hits2}
                check("household withheld from search when rule unsatisfied",
                      "h_rack" not in ids2 and "c_priv" in ids2, f"ids={ids2}")
                lids2 = {h["id"] for h in interface.list_memories("chuck", limit=50)}
                check("household withheld from list when rule unsatisfied",
                      "h_rack" not in lids2 and "c_priv" in lids2, f"lids={lids2}")
                block2 = interface.render_context("chuck", "anything")
                check("household text absent from rendered block",
                      "server rack" not in block2)
        finally:
            interface._reset_singleton()


def test_unenrolled_and_service():
    print("interface: fail-closed for unenrolled/service callers:")
    with _Env(**_base_env()):
        fake = _install(_corpus())
        try:
            check("unenrolled user search -> []",
                  interface.search_memory("rando", "anything") == [])
            check("unenrolled user list -> []",
                  interface.list_memories("rando", limit=50) == [])
            check("unenrolled user render -> ''",
                  interface.render_context("rando", "anything") == "")
            check("service search -> []",
                  interface.search_memory("service", "anything") == [])
        finally:
            interface._reset_singleton()
    # Map UNSET (upstream resolver gates identity): a resolved user's
    # personal facts flow; medical is STILL dropped fail-closed. The fake
    # store has no "memory_test" scope, so assert on the public-space hit
    # surviving + the medical records still being withheld.
    with _Env(**_base_env(keys="")):
        data = _corpus()
        data["memory_test"] = [
            {"id": "t_priv", "memory": "memory_test tea preference",
             "score": 0.9, "metadata": {}},
            {"id": "t_med", "memory": "memory_test clinic note",
             "score": 0.9, "metadata": {"kb_medical": "true"}},
        ]
        fake = _install(data)
        try:
            hits = interface.search_memory("memory_test", "anything")
            ids = {h["id"] for h in hits}
            check("map unset: personal admitted (resolver is the gate)",
                  "t_priv" in ids, f"ids={ids}")
            check("map unset: medical STILL withheld (fail-closed)",
                  "t_med" not in ids, f"ids={ids}")
        finally:
            interface._reset_singleton()


# ── 4. Write path: normalized scope tag on stored records ───────────
def test_write_path_tags():
    print("interface: write path stamps normalized scope metadata:")
    with _Env(**_base_env()):
        data = _corpus()
        fake = _install(data)
        try:
            msgs = [{"role": "user", "content": "I prefer window seats."}]
            ids = interface.learn_from_turn("chuck", msgs, source="direct_user",
                                            infer=False)
            check("write stored", len(ids) == 1)
            meta = fake._mem.added[-1][1]
            check("private write tagged scope=personal",
                  meta.get("scope") == "personal", f"scope={meta.get('scope')}")
            check("provenance untouched (source)", meta.get("source") == "direct_user")

            ids = interface.learn_from_turn("chuck", msgs, household=True,
                                            infer=False)
            meta = fake._mem.added[-1][1]
            check("household write tagged scope=household",
                  meta.get("scope") == "household", f"scope={meta.get('scope')}")

            ids = interface.learn_from_turn("chuck", msgs, space="public",
                                            audience="all", infer=False)
            meta = fake._mem.added[-1][1]
            check("public write tagged scope=public",
                  meta.get("scope") == "public", f"scope={meta.get('scope')}")
        finally:
            interface._reset_singleton()


# ── 5. Consolidation (dreaming) deny path through the choke point ───
def _mem(id_, text, source="private", metadata=None, days_old=0):
    now = datetime.now(timezone.utc)
    ts = (now - timedelta(days=days_old)).isoformat()
    return {"id": id_, "text": text, "source": source,
            "created_at": ts, "updated_at": ts,
            "metadata": metadata or {}}


def test_dreaming_deny_path():
    print("dreaming: consent-denied pass records withheld scope + reason:")
    with _Env(**_base_env(household="false")):
        memories = [
            _mem("d1", "chuck likes hiking at Smith Rock"),
            _mem("d2", "chuck likes baldy central"),
            _mem("d3", "server rack in the basement", source="household"),
            _mem("d4", "annual physical summary", metadata={"kb_medical": "true"}),
        ]

        def _lister(user_id, limit=50):
            return memories[:limit]

        with tempfile.TemporaryDirectory() as tmp:
            now = datetime.now(timezone.utc)
            rep = dreaming.run_dream_pass(
                "chuck", lister=_lister,
                cfg=dreaming.DreamConfig(),
                artifact_dir=Path(tmp), now=now, persist=True)
            withheld_scopes = {w["withheld_scope"] for w in rep.withheld}
            check("household scope withheld (rule unsatisfied)",
                  "household" in withheld_scopes, f"{withheld_scopes}")
            check("medical scope withheld (no standing rule)",
                  "medical" in withheld_scopes, f"{withheld_scopes}")
            reasons = {w["withheld_scope"]: w["reason"] for w in rep.withheld}
            check("medical denial carries a reason",
                  bool(reasons.get("medical", "").strip()), reasons.get("medical"))
            check("household denial carries a reason",
                  bool(reasons.get("household", "").strip()),
                  reasons.get("household"))
            joined = json.dumps(rep.to_dict())
            check("household TEXT never in findings",
                  "server rack" not in joined)
            check("medical TEXT never in findings",
                  "physical summary" not in joined)
            # The persisted artifact records the same on disk.
            jsons = list(Path(tmp).rglob("dream_*.json"))
            check("artifact persisted", len(jsons) == 1, f"{jsons}")
            if jsons:
                on_disk = json.loads(jsons[0].read_text())
                disk_scopes = {w["withheld_scope"] for w in on_disk["withheld"]}
                check("persisted artifact records withheld scopes",
                      {"household", "medical"} <= disk_scopes, f"{disk_scopes}")
                check("persisted artifact: no consent-gated record text",
                      "server rack" not in json.dumps(on_disk)
                      and "physical summary" not in json.dumps(on_disk))


def test_dreaming_happy_path_scope_tags():
    print("dreaming: admitted records keep scope on findings:")
    with _Env(**_base_env()):
        memories = [
            _mem("e1", "chuck prefers window seats on flights"),
            _mem("e2", "chuck prefers aisle seats sometimes"),
            _mem("e3", "server rack in the basement", source="household"),
        ]

        def _lister(user_id, limit=50):
            return memories[:limit]

        rep = dreaming.run_dream_pass(
            "chuck", lister=_lister, cfg=dreaming.DreamConfig(),
            artifact_dir=Path(tempfile.mkdtemp()), persist=False)
        check("household admitted when rule satisfied",
              rep.corpus_size == 3, f"corpus={rep.corpus_size}")
        check("household text withheld from findings",
              "server rack" not in json.dumps(rep.to_dict()))


def main():
    # Guard against ambient-env leakage between blocks.
    saved = {k: os.environ.get(k) for k in ENV_KEYS}
    try:
        test_scope_tag()
        test_enforce_hits()
        test_search_surface()
        test_unenrolled_and_service()
        test_write_path_tags()
        test_dreaming_deny_path()
        test_dreaming_happy_path_scope_tags()
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()
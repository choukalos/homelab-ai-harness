#!/usr/bin/env python3
"""Unit tests for TODO 3 — profile auto-learning with provenance (Q13).

Covers the TODO 3 checklist:
  - learning a NEW field (bullet created with provenance: source memory
    id, timestamp, deciding rule, scope);
  - UPDATING a conflicting field per the decided Q13 rule (stated
    overrides inferred; prior value linked + kept in the change log,
    never silently dropped; identical restatement is a no-op);
  - SCOPE-DENIED suppression (medical never learned — fail-closed;
    household learned only when the standing rule is satisfied; an
    unenrolled user gets NO profile write at all);
  - ROLLBACK (revert_field restores the prior value; reverting a
    created bullet removes it; consent still gates the revert);
  - persistence shape (JSON source of truth + markdown view, 0600,
    dir 0700, outside the repo by default);
  - the run_profile_pass wiring (fake lister; disabled flag).

Run with plain python3 (no pytest, no mem0, no live services):
    python3 skills/runner/memory/tests/test_profile.py
Or: python3 -m pytest skills/runner/memory/tests/test_profile.py -q
"""
from __future__ import annotations

import json
import os
import stat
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
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import profile  # noqa: E402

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


ENV_KEYS = (
    "MEMORY_USER_KEYS", "MEMORY_HOUSEHOLD_ENABLED",
    "MEMORY_PROFILE_ENABLED", "MEMORY_PROFILE_DIR",
)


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


def _base_env(household: str = "true", keys: str = "chuck=KEY_C,dylan=KEY_D"):
    return {
        "MEMORY_USER_KEYS": keys,
        "MEMORY_HOUSEHOLD_ENABLED": household,
        "MEMORY_PROFILE_ENABLED": "true",
        "MEMORY_PROFILE_DIR": None,  # every test passes an explicit tmp dir
    }


def _mem(id_, text, source="private", metadata=None, days_old=0, now=None):
    now = now or datetime.now(timezone.utc)
    ts = (now - timedelta(days=days_old)).isoformat()
    return {"id": id_, "text": text, "source": source,
            "created_at": ts, "updated_at": ts,
            "metadata": metadata or {}}


# ── 1. Learning a new field (provenance) ─────────────────────────────
def test_new_field():
    print("profile: learning a new field:")
    with tempfile.TemporaryDirectory() as tmp, _Env(**_base_env()):
        now = datetime(2026, 12, 12, 12, 0, 0, tzinfo=timezone.utc)
        res = profile.auto_learn(
            "chuck",
            [_mem("m1", "I like hiking at Smith Rock",
                  metadata={"source": "chat"})],
            profile_dir=Path(tmp), now=now)
        check("one bullet created", res["created"] == ["like-hiking-smith-rock"],
              f"created={res['created']}")
        check("no denials/skips", not res["denied"] and not res["skipped"])
        doc = profile.load_profile("chuck", Path(tmp))
        b = doc["bullets"]["like-hiking-smith-rock"]
        # Provenance: source memory id, timestamp, deciding rule, scope.
        check("provenance: evidence carries the source memory id",
              b["evidence"] == ["m1"], f"evidence={b['evidence']}")
        check("provenance: timestamp recorded", b["updated_at"] == now.isoformat(),
              b["updated_at"])
        check("provenance: deciding rule recorded",
              b["rule"] == "new:inferred", b["rule"])
        check("provenance: scope recorded (personal)",
              b["scope"] == "personal", b["scope"])
        check("provenance: origin inferred (chat source)",
              b["origin"] == "inferred", b["origin"])
        check("change log has the create entry",
              any(h["op"] == "create" and h["field"] == b["field"]
                  and h["memory_id"] == "m1" for h in doc["history"]))
        # Persistence shape: JSON + markdown, modes.
        jp = profile.profile_paths("chuck", Path(tmp))["json"]
        mp = profile.profile_paths("chuck", Path(tmp))["md"]
        check("json persisted", jp.exists() and mp.exists())
        check("json mode 0600",
              stat.S_IMODE(jp.stat().st_mode) == 0o600,
              oct(stat.S_IMODE(jp.stat().st_mode)))
        check("md mode 0600",
              stat.S_IMODE(mp.stat().st_mode) == 0o600)
        check("dir mode 0700",
              stat.S_IMODE(jp.parent.stat().st_mode) == 0o700)
        md = mp.read_text()
        check("markdown view renders the bullet",
              "like-hiking-smith-rock" in md and "Smith Rock" in md)
        check("markdown carries scope + origin",
              "(inferred, personal)" in md, md[:200])


# ── 2. Conflicting updates (the decided Q13 rule) ────────────────────
def test_conflicting_update():
    print("profile: conflicting updates resolve per Q13:")
    with tempfile.TemporaryDirectory() as tmp, _Env(**_base_env()):
        t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
        t1 = t0 + timedelta(days=1)
        t2 = t0 + timedelta(days=2)
        fkey = "coffee-milk"

        # (a) inferred first, then a STATED correction overrides it.
        profile.auto_learn(
            "chuck",
            [_mem("m1", "coffee milk preference oat",
                  metadata={"source": "chat", "profile_field": fkey})],
            profile_dir=Path(tmp), now=t0)
        res = profile.auto_learn(
            "chuck",
            [_mem("m2", "coffee milk switched to flat whites",
                  metadata={"source": "direct_user", "profile_field": fkey})],
            profile_dir=Path(tmp), now=t1)
        check("stated update lands", res["updated"] == [fkey],
              f"updated={res['updated']}")
        doc = profile.load_profile("chuck", Path(tmp))
        b = doc["bullets"][fkey]
        check("stated text now current", "flat whites" in b["text"])
        check("deciding rule = stated_override_inferred",
              b["rule"] == "stated_override_inferred", b["rule"])
        check("origin upgraded to stated", b["origin"] == "stated")
        check("prior value LINKED (supersedes) — never silently dropped",
              b["supersedes"] == fkey)
        upd = [h for h in doc["history"] if h["op"] == "update"]
        check("change log keeps the prior value",
              upd and "oat" in json.dumps(upd[-1]["before"]),
              json.dumps(upd[-1])[:200] if upd else "no update entry")
        check("evidence merged across both records",
              set(b["evidence"]) == {"m1", "m2"}, f"evidence={b['evidence']}")

        # (b) an INFERENCE may NOT override a stated bullet.
        res2 = profile.auto_learn(
            "chuck",
            [_mem("m3", "coffee milk probably almond now",
                  metadata={"source": "chat", "profile_field": fkey})],
            profile_dir=Path(tmp), now=t2)
        check("inference cannot override stated (no update)",
              res2["updated"] == [] and res2["unchanged"] == [fkey],
              f"updated={res2['updated']} unchanged={res2['unchanged']}")
        doc = profile.load_profile("chuck", Path(tmp))
        check("stated text stands", "flat whites" in doc["bullets"][fkey]["text"])
        check("inference evidence still merged",
              "m3" in doc["bullets"][fkey]["evidence"])

        # (c) identical restatement = NO-OP (delta-only).
        res3 = profile.auto_learn(
            "chuck",
            [_mem("m4", "coffee milk switched to flat whites",
                  metadata={"source": "direct_user", "profile_field": fkey})],
            profile_dir=Path(tmp), now=t2 + timedelta(hours=1))
        check("identical text is a no-op",
              res3["updated"] == [] and res3["created"] == []
              and res3["unchanged"] == [fkey],
              f"r={res3}")
        doc = profile.load_profile("chuck", Path(tmp))
        check("no-op merges evidence only",
              "m4" in doc["bullets"][fkey]["evidence"])

        # (d) stated-vs-stated: newer wins, prior kept in the log.
        res4 = profile.auto_learn(
            "chuck",
            [_mem("m5", "coffee milk now barista oat drinks",
                  metadata={"source": "direct_user", "profile_field": fkey})],
            profile_dir=Path(tmp), now=t2 + timedelta(days=1))
        check("stated-vs-stated: newer wins", res4["updated"] == [fkey])
        doc = profile.load_profile("chuck", Path(tmp))
        check("newer stated text current",
              "barista oat" in doc["bullets"][fkey]["text"])
        check("rule = update:stated",
              doc["bullets"][fkey]["rule"] == "update:stated")


# ── 3. Scope-denied suppression (TODO 2 choke point) ─────────────────
def test_scope_denied():
    print("profile: scope-denied derivations produce NO profile write:")
    with tempfile.TemporaryDirectory() as tmp:
        # (a) medical record — never learned, even for an enrolled user.
        with _Env(**_base_env()):
            res = profile.auto_learn(
                "chuck",
                [_mem("med1", "annual physical and blood work summary",
                      metadata={"kb_medical": "true"}),
                 _mem("med2", "discussion of my diagnosis and treatment plan",
                      source="private")],
                profile_dir=Path(tmp))
            check("medical record skipped", any(
                s.get("id") == "med1" and s.get("scope") == "medical"
                for s in res["skipped"]), f"skipped={res['skipped']}")
            check("medical TEXT-net record skipped too", any(
                s.get("id") == "med2" for s in res["skipped"]),
                f"skipped={res['skipped']}")
            check("NO bullet created from medical content",
              not res["created"] and not res["updated"])
            jp = profile.profile_paths("chuck", Path(tmp))["json"]
            if jp.exists():
                doc = json.loads(jp.read_text())
                blob = json.dumps(doc).lower()
                check("no medical text in the persisted profile",
                      "physical" not in blob and "diagnosis" not in blob)
                check("denials recorded in the change log",
                      any(h["op"] == "skip_denied" for h in doc["history"]))
            else:
                check("no profile file written for an all-denied corpus",
                      True)

        # (b) household record: learned only when the rule is satisfied.
        with _Env(**_base_env(household="false")):
            res = profile.auto_learn(
                "chuck",
                [_mem("h1", "server rack in the basement",
                      source="household")],
                profile_dir=Path(tmp))
            check("household skipped when rule unsatisfied",
                  any(s.get("id") == "h1" for s in res["skipped"])
                  and not res["created"],
                  f"skipped={res['skipped']} created={res['created']}")
        with _Env(**_base_env(household="true")):
            res = profile.auto_learn(
                "chuck",
                [_mem("h2", "family movie night fridays",
                      source="household")],
                profile_dir=Path(tmp))
            check("household learned when rule satisfied",
                  res["created"] and not res["skipped"],
                  f"created={res['created']}")
            doc = profile.load_profile("chuck", Path(tmp))
            b = next(iter(doc["bullets"].values()))
            check("household bullet carries its scope",
                  b["scope"] == "household", b["scope"])

        # (c) unenrolled user: the WHOLE pass is denied — no writes at all.
        with _Env(**_base_env()):
            res = profile.auto_learn(
                "rando",
                [_mem("r1", "rando likes trains")],
                profile_dir=Path(tmp))
            check("unenrolled user denied", len(res["denied"]) == 1,
                  f"denied={res['denied']}")
            check("denial carries a reason",
                  bool(res["denied"][0].get("reason")))
            check("no bullets for the denied user",
                  not res["created"] and not res["updated"])
            jp = profile.profile_paths("rando", Path(tmp))["json"]
            check("no profile file for the denied user", not jp.exists())

        # (d) service principal: denied (no standing consent).
        with _Env(**_base_env()):
            res = profile.auto_learn("service", [_mem("s1", "x fact")],
                                     profile_dir=Path(tmp))
            check("service principal denied", len(res["denied"]) == 1)


# ── 4. Rollback / undo ───────────────────────────────────────────────
def test_rollback():
    print("profile: rollback restores prior state:")
    with tempfile.TemporaryDirectory() as tmp, _Env(**_base_env()):
        t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
        fkey = "comm-tone"
        profile.auto_learn(
            "chuck",
            [_mem("c1", "comm tone prefers brief replies",
                  metadata={"source": "chat", "profile_field": fkey})],
            profile_dir=Path(tmp), now=t0)
        profile.auto_learn(
            "chuck",
            [_mem("c2", "comm tone prefers detailed replies with sources",
                  metadata={"source": "direct_user", "profile_field": fkey})],
            profile_dir=Path(tmp), now=t0 + timedelta(days=1))
        doc = profile.load_profile("chuck", Path(tmp))
        check("current text is the update",
              "detailed" in doc["bullets"][fkey]["text"])

        # Revert the UPDATE -> the original inferred bullet is restored.
        res = profile.revert_field("chuck", fkey, profile_dir=Path(tmp))
        check("revert succeeded", res["reverted"] is True, f"{res}")
        doc = profile.load_profile("chuck", Path(tmp))
        b = doc["bullets"][fkey]
        check("prior value restored", "brief replies" in b["text"], b["text"])
        check("restored bullet is the inferred original",
              b["origin"] == "inferred" and b["rule"] == "new:inferred",
              f"{b.get('origin')}/{b.get('rule')}")
        check("revert recorded in the change log",
              any(h["op"] == "revert" and h["field"] == fkey
                  for h in doc["history"]))

        # Revert a CREATED bullet -> it is removed (prior state = absent).
        profile.auto_learn(
            "chuck", [_mem("n1", "goal learn italian by summer")],
            profile_dir=Path(tmp), now=t0 + timedelta(days=2))
        nkey = "goal-learn-italian-summer"
        check("new bullet exists", nkey in profile.load_profile(
            "chuck", Path(tmp))["bullets"])
        res2 = profile.revert_field("chuck", nkey, profile_dir=Path(tmp))
        check("revert of a created bullet succeeded", res2["reverted"] is True)
        check("created bullet removed (prior state = absent)",
              nkey not in profile.load_profile("chuck", Path(tmp))["bullets"])

        # Unknown field / no history -> clean no-op.
        res3 = profile.revert_field("chuck", "no-such-field",
                                    profile_dir=Path(tmp))
        check("unknown field: no-op", res3["reverted"] is False)

        # Consent still gates the revert (unenrolled user cannot revert).
        res4 = profile.revert_field("rando", fkey, profile_dir=Path(tmp))
        check("revert consent-gated (unenrolled denied)",
              res4["reverted"] is False and "consent denied" in res4["reason"],
              f"{res4}")


# ── 5. run_profile_pass wiring ───────────────────────────────────────
def test_run_pass():
    print("profile: run_profile_pass wiring:")
    with tempfile.TemporaryDirectory() as tmp:
        memories = [
            _mem("p1", "interest board games with the family",
                 metadata={"source": "chat"}),
            _mem("p2", "private clinical trial notes",
                 metadata={"kb_medical": "true"}),
        ]

        def _lister(user_id, limit=200):
            assert user_id == "chuck"
            return memories[:limit]

        with _Env(**_base_env()):
            res = profile.run_profile_pass(
                "chuck", lister=_lister, profile_dir=Path(tmp))
            check("pass learned the personal bullet",
                  len(res["created"]) == 1, f"created={res['created']}")
            check("pass skipped the medical record",
                  any(s.get("id") == "p2" for s in res["skipped"]))
            doc = profile.load_profile("chuck", Path(tmp))
            check("persisted profile has exactly one bullet",
                  len(doc["bullets"]) == 1)

        # Disabled flag -> clean no-op.
        with _Env(**{**_base_env(), "MEMORY_PROFILE_ENABLED": "false"}):
            res = profile.run_profile_pass(
                "chuck", lister=_lister, profile_dir=Path(tmp))
            check("disabled flag -> no-op", res.get("disabled") is True)

        # Lister failure degrades gracefully (records the error).
        def _boom(user_id, limit=200):
            raise RuntimeError("store down")

        with _Env(**_base_env()):
            res = profile.run_profile_pass(
                "chuck", lister=_boom, profile_dir=Path(tmp))
            check("lister failure recorded, no raise",
                  res["errors"] and not res["created"])

        # Default lister path (lazy interface import) is exercised by the
        # injected-lister tests above; the real lister is consent-enforced
        # by TODO 2 (test_consent_enforcement covers that contract).


def test_field_key_and_section():
    print("profile: field key + section derivation:")
    check("explicit profile_field wins",
          profile.field_key("anything", {"profile_field": "Comm Tone"})
          == "comm-tone")
    check("slug is stable for the same text",
          profile.field_key("I like hiking at Smith Rock")
          == profile.field_key("i like hiking at smith rock"))
    check("section heuristic: interests",
          profile.section_for("I like hiking", "like-hiking") == "interests")
    check("section heuristic: goals",
          profile.section_for("I want to learn italian", "goal-learn")
          == "goals")
    check("explicit section wins",
          profile.section_for("x", "y", {"profile_section": "identity"})
          == "identity")
    check("unknown -> general",
          profile.section_for("qwerty", "qwerty") == "general")


def main():
    saved = {k: os.environ.get(k) for k in ENV_KEYS}
    try:
        test_new_field()
        test_conflicting_update()
        test_scope_denied()
        test_rollback()
        test_run_pass()
        test_field_key_and_section()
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
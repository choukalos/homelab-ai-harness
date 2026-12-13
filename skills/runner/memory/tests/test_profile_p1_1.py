#!/usr/bin/env python3
"""Unit tests for the P1-1 two-layer profile + decay flagging.

Covers the P1-1 checklist items that live in memory/profile.py:
  - TWO-LAYER profile: layer 1 = synthesized core sections (machine
    drafts, Chuck approves; approved sections NEVER auto-overwritten),
    layer 2 = itemized bullets (the existing Q13 auto-learn store,
    extended with kind + domain tags);
  - bullet kinds: preference/pitfall auto-learnable; steer is TIER C —
    the auto-learn pass can NEVER produce it, only add_bullet (the
    human/promotion path) can;
  - add_bullet: the human add path (promotion pipeline "Chuck adds
    them") — consent-gated, logged, revertible;
  - 90-day decay flagging: FLAG, never delete (untouched bullets and
    bullets past their per-bullet expiry condition);
  - per-user files: chuck and dylan (son/household context) get their
    own profile files (the household vs private scope rules from
    memory-conventions apply unchanged);
  - run_profile_pass now also drafts the core sections (Tier B).

Run with plain python3 (no pytest, no mem0, no live services):
    python3 skills/runner/memory/tests/test_profile_p1_1.py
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


def _mem(id_, text, source="private", metadata=None):
    return {"id": id_, "text": text, "source": source,
            "created_at": "2026-12-13T00:00:00+00:00",
            "updated_at": "2026-12-13T00:00:00+00:00",
            "metadata": metadata or {}}


# ── 1. Bullet kinds + domain tags (layer 2) ──────────────────────────
def test_kinds_and_domains():
    print("profile P1-1: bullet kinds + domain tags:")
    with tempfile.TemporaryDirectory() as tmp, _Env(**_base_env()):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        res = profile.auto_learn(
            "chuck",
            [
                _mem("m1", "prefers brief replies in chat",
                     metadata={"source": "chat"}),
                _mem("m2", "the docker compose file must stay versioned",
                     metadata={"source": "chat", "profile_kind": "pitfall",
                               "profile_domain": "homelab-infra"}),
                # Tier C guard: even an explicit steer request in
                # metadata must NOT auto-learn as a steering rule.
                _mem("m3", "always challenge big-bang rewrites",
                     metadata={"source": "chat", "profile_kind": "steer"}),
            ],
            profile_dir=Path(tmp), now=now)
        doc = profile.load_profile("chuck", Path(tmp))
        kinds = {k: v.get("kind") for k, v in doc["bullets"].items()}
        non_pitfall = [v for v in doc["bullets"].values()
                       if v.get("kind") != "pitfall"]
        check("default kind is preference (non-pitfall bullets)",
              all(v.get("kind") == "preference" for v in non_pitfall)
              and len(non_pitfall) == 2, str(kinds))
        pitfall = [v for v in doc["bullets"].values()
                   if v.get("kind") == "pitfall"]
        check("metadata profile_kind=pitfall honored", len(pitfall) == 1)
        check("pitfall carries its domain",
              pitfall and pitfall[0].get("domain") == "homelab-infra")
        steer_auto = [v for v in doc["bullets"].values()
                      if v.get("kind") == "steer"]
        check("auto-learn NEVER produces kind=steer (Tier C)",
              not steer_auto)
        m3 = [v for v in doc["bullets"].values()
              if "challenge" in str(v.get("text", ""))]
        check("the steer-ish memory landed as preference",
              m3 and m3[0].get("kind") == "preference")


def test_kind_domain_survive_updates():
    print("profile P1-1: kind/domain survive auto-learn updates:")
    with tempfile.TemporaryDirectory() as tmp, _Env(**_base_env()):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        profile.auto_learn(
            "chuck",
            [_mem("m1", "deploy windows avoid weekend nights",
                  metadata={"source": "chat", "profile_kind": "pitfall",
                            "profile_domain": "deployments"})],
            profile_dir=Path(tmp), now=now)
        res = profile.auto_learn(
            "chuck",
            [_mem("m2", "deploy windows avoid weekend nights and holidays",
                  metadata={"source": "chat"})],  # no kind/domain metadata
            profile_dir=Path(tmp), now=now + timedelta(days=1))
        doc = profile.load_profile("chuck", Path(tmp))
        b = list(doc["bullets"].values())[0]
        check("update keeps the human/pipeline kind",
              b.get("kind") == "pitfall", str(b.get("kind")))
        check("update keeps the domain",
              b.get("domain") == "deployments", str(b.get("domain")))


# ── 2. add_bullet (the human promotion path) ─────────────────────────
def test_add_bullet():
    print("profile P1-1: add_bullet (human path):")
    with tempfile.TemporaryDirectory() as tmp, _Env(**_base_env()):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        res = profile.add_bullet(
            "chuck", "steer-1",
            "if a request contradicts docs/org/goals.md, surface a "
            "one-paragraph heads-up with a better path, then defer",
            kind="steer", domain="goal-conflicts",
            triggers=["big-bang rewrite"],
            evidence=["session:abc123"],
            profile_dir=Path(tmp), now=now)
        check("steer rule added", res.get("added") and res.get("created"),
              str(res))
        doc = profile.load_profile("chuck", Path(tmp))
        b = doc["bullets"]["steer-1"]
        check("steer kind recorded", b["kind"] == "steer")
        check("origin stated (human-added)", b["origin"] == "stated")
        check("domain + triggers recorded",
              b["domain"] == "goal-conflicts"
              and b["triggers"] == ["big-bang rewrite"])
        check("evidence recorded", b["evidence"] == ["session:abc123"])
        check("change log rule=human_add",
              any(h["op"] == "create" and h["rule"] == "human_add"
                  for h in doc["history"]))
        # The gate now sees it.
        from memory import steering
        fired = steering.evaluate("let's do a big-bang rewrite of the runner",
                                  doc)
        check("added steer rule fires through the gate",
              len(fired["fired"]) == 1)
        # Update path (human_update, prior kept in the log).
        res2 = profile.add_bullet(
            "chuck", "steer-1",
            "if a request contradicts docs/org/goals.md or a known "
            "pitfall, heads-up + better path, then defer to Chuck",
            kind="steer", domain="goal-conflicts",
            profile_dir=Path(tmp), now=now + timedelta(days=1))
        check("update path works", res2.get("added") and res2.get("updated"),
              str(res2))
        doc2 = profile.load_profile("chuck", Path(tmp))
        check("update logged as human_update with prior value",
              any(h["op"] == "update" and h["rule"] == "human_update"
                  and (h.get("before") or {}).get("text") for h in doc2["history"]))
        # Revert works on human-added bullets (one command).
        rev = profile.revert_field("chuck", "steer-1", profile_dir=Path(tmp),
                                   now=now + timedelta(days=2))
        check("human-added bullet is revertible", rev.get("reverted"))
        doc3 = profile.load_profile("chuck", Path(tmp))
        check("revert restored the prior steer text",
              "one-paragraph heads-up" in str(
                  (doc3["bullets"].get("steer-1") or {}).get("text", "")))


def test_add_bullet_guards():
    print("profile P1-1: add_bullet guards:")
    with tempfile.TemporaryDirectory() as tmp, _Env(**_base_env()):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        r = profile.add_bullet("chuck", "", "x" * 20, profile_dir=Path(tmp))
        check("empty field rejected", r.get("errors"))
        r = profile.add_bullet("chuck", "f1", "short", profile_dir=Path(tmp))
        check("short text rejected", r.get("errors"))
        r = profile.add_bullet("chuck", "f1", "y" * 20, kind="whatever",
                               profile_dir=Path(tmp))
        check("bad kind rejected", r.get("errors"))
        r = profile.add_bullet("chuck", "f1", "z" * 20, scope="medical",
                               profile_dir=Path(tmp))
        check("medical scope rejected (fail-closed)", r.get("errors"))
        # Unenrolled user: consent denies even the read-modify-write.
        r = profile.add_bullet("guest-x", "f1", "w" * 20,
                               profile_dir=Path(tmp))
        check("unenrolled principal denied", "consent denied" in r.get("reason", ""),
              str(r))
        doc = profile.load_profile("chuck", Path(tmp))
        check("no bullets written by rejected adds",
              not (doc.get("bullets") or {}))


# ── 3. Layer 1: core profile drafting + approval ─────────────────────
def test_core_layer():
    print("profile P1-1: core layer (draft/approve/freeze):")
    with tempfile.TemporaryDirectory() as tmp, _Env(**_base_env()):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        profile.auto_learn(
            "chuck",
            [_mem("m1", "Chuck works in tech and lives in the Portland area",
                  metadata={"source": "direct_user",
                            "profile_section": "identity"}),
             _mem("m2", "prefers brief, direct answers",
                  metadata={"source": "direct_user",
                            "profile_section": "communication"}),
             _mem("m3", "enjoys homelab and board games",
                  metadata={"source": "chat",
                            "profile_section": "interests"})],
            profile_dir=Path(tmp), now=now)
        doc = profile.load_profile("chuck", Path(tmp))
        core_res = profile.draft_core_sections(doc, now=now)
        profile.save_profile(doc, Path(tmp))  # persist for the approval step
        check("drafted the sections that have bullets",
              set(core_res["drafted"]) == {"identity", "communication",
                                           "interests"}, str(core_res))
        check("core status is draft",
              all(doc["core"][s]["status"] == "draft"
                  for s in core_res["drafted"]))
        check("stated bullets lead the draft",
              str(doc["core"]["identity"]["text"]).startswith("- ")
              and "Chuck works" in doc["core"]["identity"]["text"])
        check("core draft logged (Tier B flag surface)",
              any(h["op"] == "core_draft" for h in doc["history"]))
        # Re-draft with no changes -> unchanged (no log spam).
        core_res2 = profile.draft_core_sections(doc, now=now)
        check("re-draft with no changes is a no-op",
              not core_res2["drafted"]
              and set(core_res2["unchanged"]) == set(core_res["drafted"]))
        # Approve identity; it must NEVER be auto-overwritten again.
        ap = profile.approve_core_section("chuck", "identity",
                                          profile_dir=Path(tmp), now=now)
        check("approve works", ap.get("approved"), str(ap))
        doc = profile.load_profile("chuck", Path(tmp))
        check("approved status recorded",
              doc["core"]["identity"]["status"] == "approved"
              and doc["core"]["identity"].get("approved_at"))
        check("approval logged",
              any(h["op"] == "core_approve" and h["field"] == "core:identity"
                  for h in doc["history"]))
        frozen = doc["core"]["identity"]["text"]
        # A new identity bullet arrives; the approved section must not move.
        profile.auto_learn(
            "chuck",
            [_mem("m4", "Chuck maintains the homelab rack in the garage",
                  metadata={"source": "chat",
                            "profile_section": "identity"})],
            profile_dir=Path(tmp), now=now + timedelta(days=7))
        doc2 = profile.load_profile("chuck", Path(tmp))
        core_res3 = profile.draft_core_sections(doc2,
                                                now=now + timedelta(days=7))
        check("approved section skipped on re-draft",
              "identity" in core_res3["approved_skipped"])
        check("approved text untouched",
              doc2["core"]["identity"]["text"] == frozen)
        # render_core marks drafts vs approved.
        rendered = profile.render_core(doc2)
        check("render_core shows approved marker",
              "(approved)" in rendered)
        check("render_core marks drafts unapproved",
              "draft — unapproved" in rendered)
        # Unknown section rejected.
        bad = profile.approve_core_section("chuck", "nonsense",
                                           profile_dir=Path(tmp))
        check("unknown section rejected", not bad.get("approved")
              and bad.get("reason"))


def test_core_via_run_pass():
    print("profile P1-1: run_profile_pass drafts the core (Tier B):")
    with tempfile.TemporaryDirectory() as tmp, _Env(**_base_env()):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        memories = [_mem("m1", "Chuck prefers concise summaries",
                         metadata={"source": "direct_user",
                                   "profile_section": "communication"})]
        res = profile.run_profile_pass(
            "chuck", lister=lambda u, n: memories,
            profile_dir=Path(tmp), now=now)
        check("pass reports the core result",
              "communication" in (res.get("core") or {}).get("drafted", []),
              str(res.get("core")))
        doc = profile.load_profile("chuck", Path(tmp))
        check("core persisted by the pass",
              doc["core"].get("communication", {}).get("status") == "draft")
        md = profile.profile_paths("chuck", Path(tmp))["md"].read_text()
        check("markdown view shows the core profile",
              "## Core profile" in md and "draft — unapproved" in md)


# ── 4. Decay flagging (90d, flag-only) ───────────────────────────────
def test_decay_flagging():
    print("profile P1-1: 90-day decay flagging (flag, never delete):")
    with tempfile.TemporaryDirectory() as tmp, _Env(**_base_env()):
        base = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        profile.auto_learn(
            "chuck",
            [_mem("m1", "likes hiking at Smith Rock",
                  metadata={"source": "chat"}),
             _mem("m2", "old stale preference nobody touched",
                  metadata={"source": "chat"})],
            profile_dir=Path(tmp), now=base)
        doc = profile.load_profile("chuck", Path(tmp))
        # Age one bullet 30 days BEYOND the other (distinct ages); the
        # fresh bullet keeps the base timestamp.
        stale_field = [k for k, v in doc["bullets"].items()
                       if "stale" in str(v.get("text"))][0]
        fresh_field = [k for k, v in doc["bullets"].items()
                       if k != stale_field][0]
        doc["bullets"][stale_field]["updated_at"] = (
            base - timedelta(days=30)).isoformat()
        doc["bullets"][stale_field]["created_at"] = (
            base - timedelta(days=30)).isoformat()
        profile.save_profile(doc, Path(tmp))
        # base + 59d: stale bullet is 89d old -> NOTHING flagged.
        res89 = profile.run_decay("chuck", profile_dir=Path(tmp),
                                  now=base + timedelta(days=59))
        check("89 days untouched: no flags", not res89["flagged"],
              str(res89["flagged"]))
        # base + 61d: stale bullet is 91d old -> flagged; the 61d-old
        # fresh bullet is not.
        res91 = profile.run_decay("chuck", profile_dir=Path(tmp),
                                  now=base + timedelta(days=61))
        flagged_fields = {f["field"] for f in res91["flagged"]}
        check("91 days untouched: bullet flagged", stale_field in flagged_fields)
        check("61-day-old bullet NOT flagged", fresh_field not in flagged_fields)
        check("flag carries age + reason",
              all(f.get("age_days") is not None and f.get("reasons")
                  for f in res91["flagged"]))
        check("default window is 90 days", profile.DEFAULT_DECAY_DAYS == 90)
        # FLAG-ONLY: nothing deleted or mutated.
        doc_after = profile.load_profile("chuck", Path(tmp))
        check("flag-only: bullets still present",
              stale_field in doc_after["bullets"]
              and fresh_field in doc_after["bullets"])
        check("flag-only: no change-log entries written",
              len(doc_after["history"]) == len(doc["history"]))
        # Per-bullet expiry condition: the fresh bullet expires at
        # base+60d; one day later it is flagged by expiry alone (age
        # 62 < 90, so "untouched" cannot explain the flag).
        doc_after["bullets"][fresh_field]["expires_at"] = (
            (base + timedelta(days=60)).isoformat())
        profile.save_profile(doc_after, Path(tmp))
        res_exp = profile.run_decay("chuck", profile_dir=Path(tmp),
                                    now=base + timedelta(days=61))
        fresh_flag = [f for f in res_exp["flagged"]
                      if f["field"] == fresh_field]
        check("expiry condition passed -> flagged",
              len(fresh_flag) == 1)
        check("expiry reason recorded (not age)",
              fresh_flag and any("expiry" in r for r in fresh_flag[0]["reasons"])
              and not any("untouched" in r for r in fresh_flag[0]["reasons"]))
        # Custom window honored.
        res30 = profile.run_decay("chuck", days=30, profile_dir=Path(tmp),
                                  now=base + timedelta(days=31))
        check("custom window (30d) flags more",
              len(res30["flagged"]) >= 2)


# ── 5. Per-user files (chuck + dylan) ────────────────────────────────
def test_per_user_files():
    print("profile P1-1: per-user profile files (chuck + dylan):")
    with tempfile.TemporaryDirectory() as tmp, _Env(**_base_env()):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        profile.auto_learn(
            "chuck",
            [_mem("c1", "Chuck likes board games",
                  metadata={"source": "chat"})],
            profile_dir=Path(tmp), now=now)
        # The son (dylan) gets his OWN file — same mechanism, his own
        # consent scope; household vs private rules apply unchanged.
        profile.auto_learn(
            "dylan",
            [_mem("d1", "Dylan is 12 and likes dinosaurs",
                  source="household",
                  metadata={"source": "chat"})],
            profile_dir=Path(tmp), now=now)
        chuck_json = profile.profile_paths("chuck", Path(tmp))["json"]
        dylan_json = profile.profile_paths("dylan", Path(tmp))["json"]
        check("chuck file exists", chuck_json.exists())
        check("dylan file exists (per-user)", dylan_json.exists())
        check("files are distinct", chuck_json != dylan_json)
        chuck = profile.load_profile("chuck", Path(tmp))
        dylan = profile.load_profile("dylan", Path(tmp))
        check("chuck profile has only his bullets",
              list(chuck["bullets"]) == ["chuck-likes-board-games"]
              or "c1" not in json.dumps(chuck))
        check("dylan profile has only his bullets",
              len(dylan["bullets"]) == 1)
        check("dylan bullet scoped household",
              list(dylan["bullets"].values())[0]["scope"] == "household",
              str(list(dylan["bullets"].values())[0].get("scope")))


def main():
    test_kinds_and_domains()
    test_kind_domain_survive_updates()
    test_add_bullet()
    test_add_bullet_guards()
    test_core_layer()
    test_core_via_run_pass()
    test_decay_flagging()
    test_per_user_files()
    print()
    if FAILURES:
        print(f"RESULT: {FAIL} FAILED — {FAILURES}")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()

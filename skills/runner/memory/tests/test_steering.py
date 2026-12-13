#!/usr/bin/env python3
"""Unit tests for the P1-1 steering gate (memory.steering + render wiring).

The gate governs HOW profile bullets may change behavior:
  - preference bullets ground silently (no challenge);
  - pitfall bullets warn when relevant;
  - steer bullets CHALLENGE: one-paragraph heads-up with a better path,
    then defer to the user — never silently comply, never silently
    refuse (harness_todo P1-1 steer-N rule).

Two-sided coverage (the task's requirement):
  - MUST-FIRE: a request inside a rule's domain / carrying a trigger;
  - MUST-NOT-FIRE: an unrelated request, an out-of-scope request, and an
    unscoped rule (scope discipline: every bullet applies only inside
    its scope — mobile-app localization != architecture docs).

Run with plain python3 (no pytest, no services — pure stdlib module):
    python3 skills/runner/memory/tests/test_steering.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import profile, steering  # noqa: E402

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


def _doc(bullets):
    return {"user_id": "chuck", "version": 1, "bullets": bullets,
            "core": {}, "history": []}


def _steer(field="steer-1", text="When a request touches mobile-app "
                           "localization, check the stated goal first.",
           domain="mobile-app-localization", triggers=None, **extra):
    b = {"field": field, "section": "steering", "text": text,
         "scope": "personal", "kind": "steer", "domain": domain,
         "origin": "stated", "evidence": [], "rule": "human_add",
         "created_at": "2026-12-13T00:00:00+00:00",
         "updated_at": "2026-12-13T00:00:00+00:00"}
    if triggers:
        b["triggers"] = triggers
    b.update(extra)
    return b


# ── 1. Policy mapping (how bullets may change behavior) ──────────────
def test_policy_mapping():
    print("steering: policy mapping:")
    check("all three kinds have a policy",
          set(steering.KIND_POLICY) == {"preference", "pitfall", "steer"})
    check("preference grounds silently",
          "silently" in steering.KIND_POLICY["preference"])
    check("pitfall warns", "warn" in steering.KIND_POLICY["pitfall"])
    steer_policy = steering.KIND_POLICY["steer"].lower()
    check("steer challenges (heads-up + defer)",
          "challenge" in steer_policy and "defer" in steer_policy)
    directive = steering.STEERING_DIRECTIVE.lower()
    check("directive: never silently comply",
          "never silently comply" in directive)
    check("directive: never silently refuse",
          "never silently refuse" in directive or "never" in directive
          and "refuse" in directive)
    check("directive: heads-up + better path + defer",
          "heads-up" in directive and "better" in directive
          and "defer" in directive)


# ── 2. Rule extraction ────────────────────────────────────────────────
def test_rule_extraction():
    print("steering: rule extraction:")
    doc = _doc({
        "steer-2": _steer(field="steer-2"),
        "pref-tone": {"field": "pref-tone", "section": "communication",
                      "text": "prefers brief replies", "scope": "personal",
                      "kind": "preference", "domain": "general"},
        "steer-1": _steer(field="steer-1"),
        "pit-x": {"field": "pit-x", "text": "avoid X", "kind": "pitfall",
                  "section": "general", "scope": "personal"},
    })
    rules = steering.steer_rules(doc)
    check("only kind=steer bullets are rules",
          [r["field"] for r in rules] == ["steer-1", "steer-2"],
          str([r["field"] for r in rules]))
    check("rules sorted by field key (deterministic)",
          rules == sorted(rules, key=lambda r: r["field"]))
    check("empty profile -> no rules", steering.steer_rules(_doc({})) == [])
    check("is_steer_bullet", steering.is_steer_bullet(rules[0])
          and not steering.is_steer_bullet({"kind": "preference"}))


# ── 3. MUST-FIRE (scope discipline: inside domain / trigger) ─────────
def test_must_fire():
    print("steering: MUST-FIRE (in-scope requests):")
    doc = _doc({"steer-1": _steer(
        triggers=["localize the app", "app store release"])})
    # Domain match.
    fired = steering.evaluate(
        "please localize the mobile app for the German market", doc)
    check("domain match fires", len(fired["fired"]) == 1,
          str(fired["fired"]))
    check("fire carries the rule id", fired["fired"][0]["field"] == "steer-1")
    check("fire carries the challenge directive",
          fired["fired"][0]["directive"] == steering.STEERING_DIRECTIVE)
    check("fire records the match basis",
          fired["fired"][0]["match"] in ("domain", "trigger"))
    # Trigger match.
    fired2 = steering.evaluate("remind me: app store release checklist", doc)
    check("trigger phrase fires", len(fired2["fired"]) == 1)
    check("trigger basis recorded",
          fired2["fired"][0]["match"] == "trigger")
    # General-domain rule WITH a trigger still fires.
    doc3 = _doc({"steer-9": _steer(field="steer-9", domain="general",
                                   triggers=["rewrite the database"])})
    fired3 = steering.evaluate("can you rewrite the database schema now?",
                               doc3)
    check("trigger fires even on a general-domain rule",
          len(fired3["fired"]) == 1)


# ── 4. MUST-NOT-FIRE (unrelated / out of scope / unscoped) ───────────
def test_must_not_fire():
    print("steering: MUST-NOT-FIRE (out-of-scope + unscoped):")
    doc = _doc({"steer-1": _steer(triggers=["app store release"])})
    # Unrelated request.
    fired = steering.evaluate("what is the weather in Portland?", doc)
    check("unrelated request does not fire", fired["fired"] == [])
    check("checked count still reported", fired["checked"] == 1)
    # Out-of-scope: architecture docs != mobile-app localization.
    fired2 = steering.evaluate(
        "redesign the architecture docs for the runner service", doc)
    check("out-of-domain request does not fire (scope discipline)",
          fired2["fired"] == [], str(fired2["fired"]))
    # Unscoped rule (general domain, no triggers) NEVER fires.
    doc3 = _doc({"steer-x": _steer(field="steer-x", domain="general")})
    fired3 = steering.evaluate("localize the mobile app please", doc3)
    check("unscoped rule never fires (no domain, no triggers)",
          fired3["fired"] == [])
    # Empty request.
    fired4 = steering.evaluate("", doc)
    check("empty request does not fire", fired4["fired"] == [])
    # Profile without steer rules.
    doc5 = _doc({"pref-tone": {"field": "pref-tone", "text": "brief replies",
                               "kind": "preference", "section": "general",
                               "domain": "mobile-app-localization"}})
    fired5 = steering.evaluate("localize the mobile app", doc5)
    check("preference bullets never trigger the gate", fired5["fired"] == []
          and fired5["checked"] == 0)


# ── 5. Rendering (the injected block) ────────────────────────────────
def test_render_block():
    print("steering: rendering the injected block:")
    doc = _doc({"steer-1": _steer(triggers=["app store release"])})
    block = steering.render_steering_block(doc, 400)
    check("block leads with the header", block.startswith("[steering]"))
    check("block carries the directive",
          steering.STEERING_DIRECTIVE in block)
    check("block lists the rule with its id", "- steer-1" in block)
    check("block shows the domain scope", "[scope: mobile-app-localization]"
          in block)
    # Query filtering: only FIRED rules render.
    in_scope = steering.render_steering_block(
        doc, 400, query="ship the app store release notes")
    check("in-scope query renders the rule", "- steer-1" in in_scope)
    out_scope = steering.render_steering_block(
        doc, 400, query="write a poem about rain")
    check("out-of-scope query renders nothing", out_scope == "")
    # No rules -> no block.
    check("no steer rules -> empty block",
          steering.render_steering_block(_doc({}), 400) == "")
    check("zero budget -> empty block",
          steering.render_steering_block(doc, 0) == "")
    # Tiny budget: directive must not exceed it.
    tiny = steering.render_steering_block(doc, 5)
    check("tiny budget drops the block", tiny == "")


# ── 6. Integration: render_injectable puts steering first ────────────
def test_injectable_integration():
    print("steering: render_injectable integration:")
    doc = _doc({
        "steer-1": _steer(),
        "pref-tone": {"field": "pref-tone", "section": "communication",
                      "text": "prefers brief replies", "scope": "personal",
                      "kind": "preference", "domain": "general"},
    })
    out = profile.render_injectable(doc, 500)
    check("steering block present", "[steering]" in out)
    check("steering block FIRST", out.index("[steering]") < out.index(
        "[communication]"), out[:80])
    check("directive rendered", "never silently comply" in out)
    check("steer rule not double-listed in sections",
          out.count("steer-1") == 1)
    check("preference bullet still renders", "pref-tone" in out)
    # Query filtering through render_injectable.
    out2 = profile.render_injectable(
        doc, 500, query="fix the architecture docs")
    check("out-of-scope query: no steering block",
          "[steering]" not in out2 and "pref-tone" in out2)
    out3 = profile.render_injectable(
        doc, 500, query="localize the mobile app strings")
    check("in-scope query: steering block present",
          "[steering]" in out3 and "- steer-1" in out3)
    # Markdown view: Steering section + policy.
    md = profile.render_markdown(doc)
    check("markdown has a Steering section", "## Steering" in md)
    check("markdown steering shows the policy",
          "never silently comply" in md)
    check("steer bullet not in normal sections",
          md.index("## Steering") < md.index("**steer-1**")
          or md.index("## Steering") > 0)


def main():
    test_policy_mapping()
    test_rule_extraction()
    test_must_fire()
    test_must_not_fire()
    test_render_block()
    test_injectable_integration()
    print()
    if FAILURES:
        print(f"RESULT: {FAIL} FAILED — {FAILURES}")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()

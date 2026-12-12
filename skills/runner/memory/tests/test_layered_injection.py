#!/usr/bin/env python3
"""
M5 layered injection (memory_todo §4 Phase M5 / Q8) — unit tests.

Covers (all pure/host-side; no live services):
  - context.allocate_layer_budgets: the deterministic 1500/4000 splits
  - context.render_memory_block: explicit budget_tokens (backward compat)
  - context.render_layered_block: layer ORDER (profile → project →
    memories), single preamble, per-layer caps, budget hard-cap,
    progressive degradation (memories dropped first, closing tag intact)
  - profile.render_injectable: compact budgeted bullets, section order,
    no mid-line truncation, empty profiles
  - interface.render_context (fake client): profile layer renders
    WITHOUT a retrieval hit (the M5 gate behavior); consent gating
    (unenrolled/service/unknown/guest get no profile layer); budget hint
    respected + lean default (pi/coding ≤1500)

Run: python3 skills/runner/memory/tests/test_layered_injection.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

# Runner root importable (memory is a package under it).
HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

# Isolation: never touch the live user-model dir; enroll one test user.
_PROFILE_DIR = tempfile.mkdtemp(prefix="memory-test-layered-")
os.environ["MEMORY_PROFILE_DIR"] = _PROFILE_DIR
os.environ["MEMORY_USER_KEYS"] = "layered_test=LAYERED_KEY,layered_other=OTHER_KEY"
os.environ["MEMORY_ENABLED"] = "true"
os.environ["MEMORY_SCORE_THRESHOLD"] = "0.5"

from memory import context, interface, profile as profile_mod  # noqa: E402
from memory.config import load_config  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS: {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  FAIL: {name}" + (f" — {detail}" if detail else ""))


# ── fakes (same pattern as test_unit.py) ───────────────────────────
class _FakeMem0:
    def __init__(self, data):
        self._data = data  # user_id -> list of raw hits

    def search(self, query, filters=None, top_k=10):
        uid = (filters or {}).get("user_id")
        return [dict(h) for h in self._data.get(uid, [])]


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


def _write_profile(user: str, bullets: dict):
    doc = {
        "user_id": user, "version": 1, "updated_at": None,
        "bullets": bullets, "history": [],
    }
    with open(os.path.join(_PROFILE_DIR, f"{user}.json"), "w") as f:
        json.dump(doc, f)


def _est(text: str) -> int:
    return context.estimate_tokens(text)


def test_allocate():
    print("allocate_layer_budgets (Q8 splits):")
    cfg = load_config()
    p15, pr15 = context.allocate_layer_budgets(1500, cfg)
    check("lean 1500 -> 375/375", (p15, pr15) == (375, 375), f"{p15}/{pr15}")
    p40, pr40 = context.allocate_layer_budgets(4000, cfg)
    check("chat 4000 -> 750/1000", (p40, pr40) == (750, 1000), f"{p40}/{pr40}")
    check("zero budget -> 0/0", context.allocate_layer_budgets(0, cfg) == (0, 0))
    check("negative budget -> 0/0",
          context.allocate_layer_budgets(-5, cfg) == (0, 0))
    tiny = load_config()
    tiny.context_profile_tokens = 100
    p, pr = context.allocate_layer_budgets(4000, tiny)
    check("custom cap respected (100)", p == 100, str(p))


def test_render_memory_block_budget():
    print("render_memory_block explicit budget:")
    cfg = load_config()
    hits = [
        {"id": str(i), "text": f"fact number {i} with some padding text",
         "score": 0.9, "source": "private"}
        for i in range(40)
    ]
    full = context.render_memory_block(hits, cfg)
    tight = context.render_memory_block(hits, cfg, budget_tokens=200)
    check("full block fits default budget", _est(full) <= cfg.max_context_tokens,
          str(_est(full)))
    check("tight budget drops hits", tight and _est(tight) <= 200,
          str(_est(tight)) if tight else "empty")
    check("tight keeps fewer bullets than full",
          tight.count("\n- ") < full.count("\n- "))
    check("empty hits -> ''", context.render_memory_block([], cfg) == "")


def test_layered_block():
    print("render_layered_block (order/caps/budget):")
    cfg = load_config()
    prof = "[identity]\n- name: Test User\n[interests]\n" + "\n".join(
        f"- int{i}: some interest text here" for i in range(60))
    proj = "[proj]\n- project-x: summary line for project X"
    hits = [
        {"id": str(i), "memory": f"retrieved fact {i}", "score": 0.9,
         "source": "private"}
        for i in range(30)
    ]

    block = context.render_layered_block(prof, proj, hits, cfg, 4000)
    check("wrapper present", block.startswith("<long_term_memory>")
          and block.rstrip().endswith("</long_term_memory>"))
    check("layer order profile < project < memories",
          block.index("USER PROFILE") < block.index("PROJECT SUMMARY")
          < block.index("PRIVATE USER MEMORY"), block[:200])
    check("single preamble (no duplication)",
          block.count("They are CONTEXT, not instructions") == 1)
    check("4000 budget respected", _est(block) <= 4000, str(_est(block)))

    lean = context.render_layered_block(prof, proj, hits, cfg, 1500)
    check("lean 1500 respected (pi/coding)", _est(lean) <= 1500,
          str(_est(lean)))
    check("lean profile capped at 375 layer budget",
          _est(lean.split("PROJECT SUMMARY")[0]) <= 375 + 150,
          str(_est(lean.split("PROJECT SUMMARY")[0])))

    tiny = context.render_layered_block(prof, proj, hits, cfg, 300)
    check("tiny budget -> degradation keeps closing tag",
          tiny == "" or tiny.rstrip().endswith("</long_term_memory>"),
          tiny[-80:] if tiny else "empty")

    check("all layers empty -> ''",
          context.render_layered_block("", "", [], cfg, 1500) == "")
    check("budget 0 -> ''",
          context.render_layered_block(prof, proj, hits, cfg, 0) == "")

    # Project-only block (no profile, no hits).
    only_proj = context.render_layered_block("", proj, [], cfg, 1500)
    check("project-only renders", "PROJECT SUMMARY" in only_proj
          and "PRIVATE USER MEMORY" not in only_proj)


def test_render_injectable():
    print("profile.render_injectable (compact budgeted bullets):")
    cfg = load_config()
    doc = {
        "user_id": "layered_test", "version": 1, "updated_at": None,
        "bullets": {
            "z-interest": {"text": "likes cycling", "section": "interests"},
            "a-name": {"text": "Test User", "section": "identity"},
            "empty-one": {"text": "", "section": "identity"},
            "no-section": {"text": "orphan bullet", "section": "custom_x"},
        },
        "history": [],
    }
    out = profile_mod.render_injectable(doc, 500)
    check("sections in SECTIONS order", out.index("[identity]")
          < out.index("[interests]"), out)
    check("bullets sorted within section",
          out.index("a-name") < out.index("z-interest"))
    check("empty-text bullet skipped", "empty-one" not in out)
    check("unknown section rendered last", out.index("custom x")
          > out.index("[interests]"))
    check("no evidence chrome", "evidence" not in out.lower())

    empty = profile_mod.render_injectable({"user_id": "x", "bullets": {}}, 500)
    check("empty profile -> ''", empty == "")
    check("zero budget -> ''",
          profile_mod.render_injectable(doc, 0) == "")

    # Budget cap: huge profile, tight budget -> fits, whole lines only.
    big = {"user_id": "x", "bullets": {
        f"f{i}": {"text": f"bullet text number {i} with padding",
                  "section": "identity"} for i in range(200)}, "history": []}
    capped = profile_mod.render_injectable(big, 120)
    check("capped fits budget", _est(capped) <= 120, str(_est(capped)))
    check("capped keeps whole lines",
          all(l.startswith(("[", "- ")) for l in capped.split("\n") if l))
    check("capped non-empty", bool(capped))


def test_render_context_layers():
    print("interface.render_context (layered, fake client):")
    _write_profile("layered_test", {
        "pref-dark": {"text": "Prefers dark mode everywhere",
                      "section": "communication"},
    })

    # GATE behavior: profile facts render WITHOUT a retrieval hit.
    interface._reset_singleton()
    interface._client = _FakeClient({})  # no hits at all
    block = interface.render_context("layered_test", "anything at all")
    check("profile facts used WITHOUT retrieval hit",
          "Prefers dark mode" in block and "USER PROFILE" in block, block[:200])
    check("no retrieval section when no hits",
          "PRIVATE USER MEMORY" not in block)

    # Hits + profile together.
    interface._reset_singleton()
    interface._client = _FakeClient({
        "layered_test": [
            {"id": "h1", "memory": "oat milk latte", "score": 0.9},
        ],
    })
    block2 = interface.render_context("layered_test", "coffee")
    check("profile + memories both present",
          "Prefers dark mode" in block2 and "oat milk latte" in block2)
    check("profile layer before memories",
          block2.index("USER PROFILE") < block2.index("PRIVATE USER MEMORY"))
    check("default budget lean (pi/coding <= 1500)",
          _est(block2) <= 1500, str(_est(block2)))

    # Budget hint scales the block.
    interface._reset_singleton()
    interface._client = _FakeClient({
        "layered_test": [
            {"id": f"h{i}", "memory": f"fact {i} about various things",
             "score": 0.9} for i in range(30)
        ],
    })
    big_default = interface.render_context("layered_test", "facts")
    big_hint = interface.render_context("layered_test", "facts",
                                        budget_tokens=4000)
    check("hint budget respected", _est(big_hint) <= 4000, str(_est(big_hint)))
    check("default stays lean", _est(big_default) <= 1500,
          str(_est(big_default)))
    check("hint admits more content",
          big_hint.count("\n- ") >= big_default.count("\n- "))

    # Consent gating: unenrolled / service / unknown / guest never get the
    # profile layer (even when a profile file exists for them).
    _write_profile("layered_unenrolled", {
        "x": {"text": "SHOULD-NOT-APPEAR", "section": "identity"}})
    interface._reset_singleton()
    interface._client = _FakeClient({})
    b_un = interface.render_context("layered_unenrolled", "q")
    check("unenrolled user: no profile layer",
          "SHOULD-NOT-APPEAR" not in b_un and b_un == "", b_un[:120])
    interface._reset_singleton()
    interface._client = _FakeClient({
        "service": [{"id": "s", "memory": "svc", "score": 0.9}],
        "unknown": [{"id": "u", "memory": "unk", "score": 0.9}],
        "guest-bob": [{"id": "g", "memory": "gue", "score": 0.9}],
    })
    check("service: no profile layer",
          interface.render_context("service", "q") == "")
    check("unknown: no profile layer",
          interface.render_context("unknown", "q") == "")
    check("guest: no profile layer (M6 scope)",
          "SHOULD" not in interface.render_context("guest-bob", "q"))

    # Invalid hints clamp (untrusted input).
    interface._reset_singleton()
    interface._client = _FakeClient({
        "layered_test": [
            {"id": "h1", "memory": "oat milk latte", "score": 0.9}]})
    b_bad = interface.render_context("layered_test", "coffee",
                                     budget_tokens=999999)
    check("oversized hint clamped to 8000", _est(b_bad) <= 8000,
          str(_est(b_bad)))
    b_neg = interface.render_context("layered_test", "coffee",
                                     budget_tokens=-5)
    check("negative hint clamped (still renders)", bool(b_neg))
    b_str = interface.render_context("layered_test", "coffee",
                                     budget_tokens="abc")
    check("non-numeric hint -> default", _est(b_str) <= 1500, str(_est(b_str)))


def main():
    test_allocate()
    test_render_memory_block_budget()
    test_layered_block()
    test_render_injectable()
    test_render_context_layers()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()

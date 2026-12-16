#!/usr/bin/env python3
"""recent_activity skill tests — mem0 fact lifecycle, NO live services.

Covers (proposal tier2-recent-activity-fact-lifecycle-chuck-20261213):
  - every mem0 write is tagged (agent_id=recent_activity, source=scheduled)
  - prior-run tagged facts are REPLACED after a successful write
    (old tagged ids deleted, new ids kept)
  - untagged facts and other agents' facts are never touched
  - a failed or EMPTY write deletes nothing (no data loss)
  - lookup/delete failures are non-fatal (the write still succeeds)

Run with plain python3 (no pytest):
    python3 skills/recent_activity/test_skill.py
"""
from __future__ import annotations

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import skill  # noqa: E402  (skills/recent_activity/skill.py)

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


# ---------------------------------------------------------------------------
# Fake in-process memory interface (no mem0, no Qdrant, no MySQL)
# ---------------------------------------------------------------------------
class FakeInterface:
    """Stand-in for memory.interface: list_memories / learn_from_turn /
    delete_memory over an in-memory fact list.

    Fact dict: {"id", "text", "metadata": {...}, "created_at", ...}
    """

    def __init__(self, facts):
        self.facts = facts            # list of fact dicts (mutated in place)
        self.deleted = []             # deleted ids, in call order
        self.learn_calls = []         # learn_from_turn kwargs per call
        self.list_fail = False
        self.delete_fail = False
        self.learn_raises = False
        self.learn_returns = None     # None -> default behavior (store 1 fact)

    def list_memories(self, user_id, limit=20):
        if self.list_fail:
            raise RuntimeError("mem0 down")
        return [dict(f) for f in self.facts]

    def learn_from_turn(self, user, messages, source=None, importance=None,
                        agent_id=None, prompt=None, **kwargs):
        self.learn_calls.append(
            {"user": user, "source": source, "agent_id": agent_id,
             "importance": importance})
        if self.learn_raises:
            raise RuntimeError("writeback down")
        if self.learn_returns is not None:
            return list(self.learn_returns)
        # Default: extraction stores one tagged fact.
        nid = f"new{len(self.learn_calls)}"
        self.facts.append({
            "id": nid, "text": "extracted fact",
            "metadata": {"agent": agent_id, "source": source},
        })
        return [nid]

    def delete_memory(self, memory_id, text=None):
        self.deleted.append(str(memory_id))  # record the ATTEMPT
        if self.delete_fail:
            raise RuntimeError("delete down")
        self.facts = [f for f in self.facts if str(f.get("id")) != str(memory_id)]
        return True


def _install(fake):
    """Inject the fake as `memory.interface` for the skill's lazy import."""
    mod = types.ModuleType("memory")
    mod.interface = fake  # type: ignore[attr-defined]
    sys.modules["memory"] = mod
    return fake


def _tagged(fid, text="old tagged fact"):
    return {"id": fid, "text": text,
            "metadata": {"agent": "recent_activity", "source": "scheduled"}}


def main():
    # ── 1. tagging: writes carry the lifecycle marker ────────────────
    print("tagging: mem0 writes carry agent_id=recent_activity:")
    fake = _install(FakeInterface([]))
    ok = skill._write_memory("chuck", "2026-12-16", "- shipped thing")
    check("write returns True", ok is True)
    call = fake.learn_calls[0]
    check("agent_id tag set", call["agent_id"] == skill.ACTIVITY_TAG,
          str(call))
    check("source=scheduled preserved", call["source"] == "scheduled")
    check("no prior facts -> nothing deleted", fake.deleted == [],
          str(fake.deleted))

    # ── 2. replace semantics: prior tagged facts deleted, new kept ───
    print("replace: prior-run tagged facts are replaced after the write:")
    facts = [
        _tagged("old1", "shipped feature A"),
        _tagged("old2", "infra change B"),
        {"id": "untagged", "text": "user prefers oat milk",
         "metadata": {"source": "chat"}},
        {"id": "other_agent", "text": "lesson from reflection",
         "metadata": {"agent": "harness_reflection",
                      "source": "harness_reflection"}},
    ]
    fake = _install(FakeInterface(facts))
    ok = skill._write_memory("chuck", "2026-12-16", "- shipped thing")
    check("write returns True", ok is True)
    check("both prior tagged facts deleted",
          sorted(fake.deleted) == ["old1", "old2"], str(fake.deleted))
    remaining_ids = {str(f["id"]) for f in fake.facts}
    check("new fact kept", "new1" in remaining_ids, str(remaining_ids))
    check("untagged fact untouched", "untagged" in remaining_ids)
    check("other agents' facts untouched", "other_agent" in remaining_ids)

    # ── 3. failed / empty write deletes NOTHING ──────────────────────
    print("safety: a failed or empty write never deletes prior facts:")
    fake = _install(FakeInterface([_tagged("old1")]))
    fake.learn_raises = True
    ok = skill._write_memory("chuck", "2026-12-16", "- x")
    check("write failure -> False, non-fatal", ok is False)
    check("write failure -> nothing deleted", fake.deleted == [],
          str(fake.deleted))

    fake = _install(FakeInterface([_tagged("old1")]))
    fake.learn_returns = []  # extraction stored 0 facts
    ok = skill._write_memory("chuck", "2026-12-16", "- x")
    check("empty write -> True but no replacement",
          ok is True and fake.deleted == [], str(fake.deleted))
    check("empty write -> prior fact still present",
          any(str(f["id"]) == "old1" for f in fake.facts))

    # ── 4. degradation: lookup/delete failures are non-fatal ─────────
    print("degradation: interface failures never fail the write:")
    fake = _install(FakeInterface([_tagged("old1")]))
    fake.list_fail = True
    ok = skill._write_memory("chuck", "2026-12-16", "- x")
    check("lookup failure -> write still succeeds", ok is True)
    check("lookup failure -> no deletes attempted", fake.deleted == [])

    fake = _install(FakeInterface([_tagged("old1"), _tagged("old2")]))
    fake.delete_fail = True
    ok = skill._write_memory("chuck", "2026-12-16", "- x")
    check("delete failure -> write still succeeds", ok is True)
    check("delete failure -> both deletes attempted (per-fact best effort)",
          sorted(fake.deleted) == ["old1", "old2"], str(fake.deleted))

    # ── 5. tag filter: only the skill's OWN facts are replaced ───────
    print("tag filter: agent+source markers both required:")
    mixed = [
        _tagged("mine"),
        {"id": "same_agent_other_source", "text": "x",
         "metadata": {"agent": "recent_activity", "source": "chat"}},
        {"id": "same_source_other_agent", "text": "x",
         "metadata": {"agent": "something_else", "source": "scheduled"}},
    ]
    fake = _install(FakeInterface(mixed))
    removed = skill._replace_prior_facts("chuck", ["newX"])
    check("only agent+source-tagged fact replaced",
          fake.deleted == ["mine"], str(fake.deleted))
    check("removed count", removed == 1, str(removed))

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()
#!/usr/bin/env python3
"""Write-path truncation guard + event-key snapshot dedupe — NO live
services, NO mem0 required.

Covers (proposals 2026-12-06-memory-fact-truncation-guard.md and
2026-12-06-memory-snapshot-dedupe-key.md, both applied 2026-12-10):
  - policy: looks_truncated / trim_at_boundary (boundary trim, marker,
    idempotence, short-fact exemption)
  - policy: event_key (lesson-stem body dates, component/action extract,
    no-key texts) + snapshot_is_restatement (restatement vs new detail)
  - config: MEMORY_EXTRACTION_MAX_TOKENS env parsing (default 4000)
  - interface.learn_from_turn (source="harness_reflection", infer=False):
    (a) nightly restatement below the similarity threshold but with a
        matching event key and no new detail -> suppressed, existing id
        returned, NO insert and NO text update
    (b) restatement WITH new detail (new sha) -> plain insert
    (c) key-search failure -> degrades to plain insert
  - interface truncation guard: a stored fact whose text ends mid-clause
    is trimmed at a boundary, marked [truncated], refreshed in place

Run with plain python3 (no pytest, no mem0):
    python3 skills/runner/memory/tests/test_truncation_snapshot_key.py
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
from datetime import datetime, timedelta, timezone

# Ensure the runner root is importable (memory is a package under it).
HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import (  # noqa: E402
    policy,
    interface,
    config as memconfig,
)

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


# ── policy: truncation guard ──────────────────────────────────────────

CUT_FACT = (
    "Creative-studio direction for the next run: the visual identity is "
    "locked, palette stays warm, Required fixes: action sequences need"
)
FULL_FACT = CUT_FACT + " more motion before the next pass."


def test_policy_truncation():
    print("policy: looks_truncated / trim_at_boundary:")
    check("cut mid-clause flagged", policy.looks_truncated(CUT_FACT))
    check("complete long fact not flagged", not policy.looks_truncated(FULL_FACT))
    check("short fact exempt", not policy.looks_truncated("User prefers dark mode"))
    trimmed = policy.trim_at_boundary(CUT_FACT)
    check("marker appended", trimmed.endswith("[truncated]"), trimmed)
    check(
        "trimmed at a clause boundary (colon)",
        trimmed == "Creative-studio direction for the next run: the visual "
                   "identity is locked, palette stays warm, Required "
                   "fixes: [truncated]",
        trimmed,
    )
    check("idempotent", policy.trim_at_boundary(trimmed) == trimmed)
    sentence = (
        "First sentence ends here. Second sentence continues with plenty "
        "of words and then the extraction cut mid-phrase and just stop"
    )
    t2 = policy.trim_at_boundary(sentence)
    check("sentence boundary preferred over clause",
          t2 == "First sentence ends here. [truncated]", t2)
    no_boundary = "word " * 30 + "abcde"
    t3 = policy.trim_at_boundary(no_boundary.rstrip())
    check("no boundary -> text + marker only", t3.endswith("[truncated]") and t3.startswith("word"))


# ── policy: event-key snapshot dedupe ─────────────────────────────────

OLD_FACT = (
    "Lesson (2026-12-01): /extract_frame submit-time validation shipped, "
    "deployed and closed for the media pipeline"
)
RESTATE_SAME_DAY = "Lesson (2026-12-05): the /extract_frame submit-time validation work shipped and is deployed"
RESTATE_SHORTER = "Lesson (2026-12-06): /extract_frame validation shipped and deployed"


def test_policy_event_key():
    print("policy: event_key / snapshot_is_restatement:")
    k = policy.event_key(OLD_FACT)
    check("component from path token", k is not None and k[0] == "/extract_frame", str(k))
    check("action verb extracted", k is not None and k[1] == "shipped", str(k))
    check("lesson-prefix date is NOT the event date", k is not None and k[2] == (), str(k))
    body_dated = policy.event_key("shipped the /foo fix on 2026-11-30")
    check("body date captured", body_dated is not None and body_dated[2] == ("2026-11-30",), str(body_dated))
    check("no event signal -> None", policy.event_key("User prefers dark mode") is None)

    check("restatement (same day, longer wording) suppressed",
          policy.snapshot_is_restatement(RESTATE_SAME_DAY, OLD_FACT))
    check("restatement (shorter reword) suppressed",
          policy.snapshot_is_restatement(RESTATE_SHORTER, OLD_FACT))
    check("different action -> NOT suppressed",
          not policy.snapshot_is_restatement(
              "Lesson (2026-12-06): /extract_frame validation ROLLED BACK "
              "after regressions", OLD_FACT))
    check("new sha -> NOT suppressed",
          not policy.snapshot_is_restatement(
              "Lesson (2026-12-06): /extract_frame validation shipped "
              "commit 9a8b7c6d", OLD_FACT))
    check("new body date -> NOT suppressed",
          not policy.snapshot_is_restatement(
              "shipped the /foo fix 2026-12-05", "shipped the /foo fix 2026-12-01"))
    check("unrelated component -> NOT suppressed",
          not policy.snapshot_is_restatement(
              "Lesson (2026-12-06): /other/thing deployed", OLD_FACT))
    check("no key -> NOT suppressed",
          not policy.snapshot_is_restatement("User prefers dark mode", OLD_FACT))


# ── config: extraction max tokens ─────────────────────────────────────


def test_config_max_tokens():
    print("config: MEMORY_EXTRACTION_MAX_TOKENS:")
    saved = os.environ.get("MEMORY_EXTRACTION_MAX_TOKENS")
    try:
        os.environ.pop("MEMORY_EXTRACTION_MAX_TOKENS", None)
        cfg = memconfig.load_config()
        check("default 4000", cfg.extraction_max_tokens == 4000,
              str(cfg.extraction_max_tokens))
        os.environ["MEMORY_EXTRACTION_MAX_TOKENS"] = "6000"
        cfg = memconfig.load_config()
        check("env override", cfg.extraction_max_tokens == 6000,
              str(cfg.extraction_max_tokens))
    finally:
        if saved is None:
            os.environ.pop("MEMORY_EXTRACTION_MAX_TOKENS", None)
        else:
            os.environ["MEMORY_EXTRACTION_MAX_TOKENS"] = saved


# ── interface: write-path integration ─────────────────────────────────


class _FakeScored:
    def __init__(self, id_, score, payload):
        self.id = id_
        self.score = score
        self.payload = payload


class _FakeVectorStore:
    def __init__(self, mem0):
        self._m = mem0

    def search(self, query, vectors, top_k=5, filters=None):
        if self._m.search_fail:
            raise RuntimeError("qdrant down")
        uid = (filters or {}).get("user_id")
        self._m.search_calls.append((query, uid))
        out = []
        for h in self._m._data.get(uid, []):
            out.append(_FakeScored(
                h["id"], h["score"],
                {"data": h["memory"], "created_at": h.get("created_at"),
                 "updated_at": h.get("updated_at")},
            ))
        return out[:top_k]


class _FakeEmbedder:
    def embed(self, text, memory_action=None):
        return [0.0] * 8


class _FakeMem0:
    def __init__(self, data, add_results=None):
        self._data = data
        self.added = []
        self.updated = []
        self.search_calls = []
        self.search_fail = False
        self.add_results = add_results  # list returned per add() call
        self.embedding_model = _FakeEmbedder()
        self.vector_store = _FakeVectorStore(self)

    def search(self, query, filters=None, top_k=10):
        uid = (filters or {}).get("user_id")
        return [dict(h) for h in self._data.get(uid, [])]

    def add(self, messages, user_id=None, metadata=None, infer=True, prompt=None):
        self.added.append((user_id, dict(metadata or {}), infer, prompt))
        if self.add_results is not None:
            return {"results": self.add_results.pop(0)}
        return {"results": [{"id": f"new{len(self.added)}"}]}

    def update(self, memory_id, text):
        self.updated.append((memory_id, text))
        for pts in self._data.values():
            for p in pts:
                if p["id"] == memory_id:
                    p["memory"] = text


class _FakeClient:
    def __init__(self, data, add_results=None):
        self._mem = _FakeMem0(data, add_results)
        self._pool = ThreadPoolExecutor(max_workers=4)

    def _ensure_client(self):
        return self._mem

    def _with_timeout(self, fn, timeout_s=None):
        return fn()

    def reset(self):
        pass


ENV_KEYS = (
    "MEMORY_ENABLED", "MEMORY_SCORE_THRESHOLD", "MEMORY_DEDUPE_THRESHOLD",
    "MEMORY_HOUSEHOLD_ENABLED", "MEMORY_TIMEOUT_MS",
)


def _env_guard():
    return {k: os.environ.get(k) for k in ENV_KEYS}


def _env_restore(saved):
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    interface._reset_singleton()


def test_snapshot_key_suppression():
    print("interface: event-key snapshot suppression (harness_reflection):")
    saved = _env_guard()
    now = datetime.now(timezone.utc)
    old_ts = (now - timedelta(days=7)).isoformat()
    try:
        os.environ["MEMORY_ENABLED"] = "true"
        os.environ["MEMORY_SCORE_THRESHOLD"] = "0.5"
        # Similarity gate set high so the text-dedupe MISSES — the event
        # key is the only thing that can catch this restatement.
        os.environ["MEMORY_DEDUPE_THRESHOLD"] = "0.99"
        os.environ["MEMORY_HOUSEHOLD_ENABLED"] = "false"
        os.environ["MEMORY_TIMEOUT_MS"] = "1500"
        interface._reset_singleton()

        # (a) restatement with no new detail -> suppressed
        fake = _FakeClient({
            "chuck": [
                {"id": "evt1", "memory": OLD_FACT, "score": 0.6,
                 "created_at": old_ts, "updated_at": old_ts,
                 "metadata": {"source": "harness_reflection"}},
            ],
        })
        interface._client = fake
        ids = interface.learn_from_turn(
            "chuck",
            [{"role": "user", "content": RESTATE_SAME_DAY}],
            source="harness_reflection",
            agent_id="harness_reflection",
            infer=False,
        )
        check("(a) existing id returned", ids == ["evt1"], str(ids))
        check("(a) no insert", fake._mem.added == [], str(fake._mem.added))
        check("(a) NO text update (restatement adds nothing)",
              fake._mem.updated == [], str(fake._mem.updated))

        # (b) restatement WITH new detail (new sha) -> insert
        fake2 = _FakeClient({
            "chuck": [
                {"id": "evt1", "memory": OLD_FACT, "score": 0.6,
                 "created_at": old_ts, "updated_at": old_ts},
            ],
        })
        interface._client = fake2
        with_sha = ("Lesson (2026-12-06): /extract_frame submit-time "
                    "validation shipped, deployed, follow-up commit 9a8b7c6d")
        ids2 = interface.learn_from_turn(
            "chuck",
            [{"role": "user", "content": with_sha}],
            source="harness_reflection",
            agent_id="harness_reflection",
            infer=False,
        )
        check("(b) new detail -> insert (new id, not evt1)",
              ids2 and ids2[0] != "evt1", str(ids2))
        check("(b) insert happened", len(fake2._mem.added) == 1)

        # (c) key-search failure -> degrade to plain insert
        fake3 = _FakeClient({
            "chuck": [
                {"id": "evt1", "memory": OLD_FACT, "score": 0.6,
                 "created_at": old_ts, "updated_at": old_ts},
            ],
        })
        fake3._mem.search_fail = True
        interface._client = fake3
        ids3 = interface.learn_from_turn(
            "chuck",
            [{"role": "user", "content": RESTATE_SHORTER}],
            source="harness_reflection",
            agent_id="harness_reflection",
            infer=False,
        )
        check("(c) search failure degrades to insert",
              ids3 and ids3[0] != "evt1" and len(fake3._mem.added) == 1,
              str(ids3))

        # (d) non-reflection source unaffected
        fake4 = _FakeClient({"chuck": []})
        interface._client = fake4
        interface.learn_from_turn(
            "chuck",
            [{"role": "user", "content": RESTATE_SHORTER}],
            source="pi_chat",
        )
        check("(d) pi_chat insert untouched", len(fake4._mem.added) == 1)
    finally:
        _env_restore(saved)


def test_truncation_guard_write_path():
    print("interface: truncation guard on stored facts:")
    saved = _env_guard()
    try:
        os.environ["MEMORY_ENABLED"] = "true"
        os.environ["MEMORY_SCORE_THRESHOLD"] = "0.5"
        os.environ["MEMORY_DEDUPE_THRESHOLD"] = "0.85"
        os.environ["MEMORY_HOUSEHOLD_ENABLED"] = "false"
        os.environ["MEMORY_TIMEOUT_MS"] = "1500"
        interface._reset_singleton()

        cut = {"id": "cut1", "memory": CUT_FACT}
        clean = {"id": "ok1", "memory": FULL_FACT}
        fake = _FakeClient({"chuck": []}, add_results=[[cut, clean]])
        interface._client = fake
        ids = interface.learn_from_turn(
            "chuck",
            [{"role": "user", "content": "remember the creative-studio direction"}],
            source="pi_chat",
            run_id="run42",
        )
        check("both ids returned", sorted(ids) == ["cut1", "ok1"], str(ids))
        check("exactly one in-place trim (the cut fact)",
              len(fake._mem.updated) == 1, str(fake._mem.updated))
        mid, text = fake._mem.updated[0]
        check("trimmed fact id", mid == "cut1", mid)
        check("trimmed at boundary + marker",
              text.endswith("[truncated]") and "action sequences need" not in text,
              text)
    finally:
        _env_restore(saved)


def main():
    test_policy_truncation()
    test_policy_event_key()
    test_config_max_tokens()
    test_snapshot_key_suppression()
    test_truncation_guard_write_path()
    print()
    if FAIL:
        print(f"RESULT: {FAIL} FAILURE(S): {FAILURES}")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()
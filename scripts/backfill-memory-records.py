#!/usr/bin/env python3
"""Backfill the M1 ``memory_records`` table from the existing fact corpus.

memory_todo.md §4 Phase M1: existing facts (~63 across chuck/dylan/
service/household at plan time) get a structured record each, classified
from their existing mem0 metadata (``source``, ``importance``, ``agent``
tags) — default origin=stated; harness_reflection lessons → type=lesson;
supersede-statement pairs → ``supersedes_id`` link (the newer dated
lesson points at the older one it replaces).

READ-ONLY against mem0/Qdrant (list only); the only writes are UPSERTs
into ``memory_records`` (idempotent — safe to re-run; classification and
timestamps refresh, lifecycle fields are first-write-wins).

Runs wherever the mem0 stack + pymysql are available — i.e. INSIDE the
skill-runner container (the host lacks both):

    docker exec -i skill-runner python3 - \
        < scripts/backfill-memory-records.py [-- --users chuck,dylan]

The read side enumerates Qdrant points PER SCOPE (``user_id`` filter),
so records reconcile 1:1 with the vector index (the M1 gate) and the
service scope — which the interface's user validation rejects — is
covered too. The write side is ``memory.records.upsert_record``.

Usage:
    python3 scripts/backfill-memory-records.py            # all scopes
    python3 scripts/backfill-memory-records.py --users chuck,dylan
    python3 scripts/backfill-memory-records.py --dry-run  # classify only

Exit: 0 = ok (even in degraded/empty mode — counts are reported),
1 = fatal (bad args / import failure / DB down without --dry-run).
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

# Import the memory package from the repo tree (host) or the container's
# read-only skills mount (/app/skills/runner).
_HERE = Path(__file__).resolve().parent
for _cand in (_HERE.parent / "skills" / "runner", Path("/app/skills/runner")):
    if (_cand / "memory").is_dir():
        sys.path.insert(0, str(_cand))
        break

from memory import interface, policy, records  # noqa: E402

# Scopes the backfill covers. Family keys first (chuck, dylan — the
# standing family-key rule), then the household shared scope and the
# service/agent scope (they hold stored facts too; the family-key rule
# governs WRITES of new facts, not indexing existing ones). Guests are
# deferred to M6 per the plan. Extra scopes via --users.
DEFAULT_USERS = ["chuck", "dylan", "household", "service"]

# Lesson date for supersede-chain linking: "Lesson (YYYY-MM-DD): ..."
import re  # noqa: E402

_LESSON_DATE_RE = re.compile(r"^\s*Lesson\s*\((\d{4}-\d{2}-\d{2})\)", re.I)


def _lesson_stem_key(text: str) -> str:
    """Normalized stem used to group supersede-statement pairs."""
    return records._policy._normalize_stem(policy.lesson_stem(text or ""))


def _lesson_date(text: str) -> str:
    m = _LESSON_DATE_RE.match((text or "").strip())
    return m.group(1) if m else ""


def collect(scope_uid: str) -> list:
    """Enumerate one scope's Qdrant points directly (per-scope 1:1).

    Uses the mem0 client behind the interface singleton — NOT
    ``interface.list_memories`` (the merged view would double-count
    shared-scope hits across users and rejects the service scope).
    """
    try:
        client = interface._get_client()
        raw = client._with_timeout(
            lambda: client._ensure_client().get_all(
                filters={"user_id": scope_uid}, top_k=5000),
            timeout_s=client.cfg.admin_timeout_s,
        )
        out = []
        for item in interface._as_list(raw):
            mid = item.get("id")
            if not mid:
                continue
            out.append({
                "id": str(mid),
                "text": str(item.get("memory") or item.get("text") or ""),
                "metadata": item.get("metadata") or {},
                "created_at": item.get("created_at"),
                "updated_at": item.get("updated_at"),
            })
        return out
    except Exception as exc:  # noqa: BLE001 - report, keep going
        print(f"  WARNING: get_all failed for {scope_uid}: {exc}",
              file=sys.stderr)
        return []


def supersede_links(memories: list) -> dict:
    """Map memory_id -> supersedes_id for supersede-statement pairs.

    Groups by normalized lesson stem; within a group, each entry's
    supersede target is the PREVIOUS (older-dated) entry — the chain
    head gets no link. Non-lesson texts never link.
    """
    groups = defaultdict(list)
    for m in memories:
        text = str(m.get("text") or "")
        if not policy.lesson_date(text):
            continue
        groups[_lesson_stem_key(text)].append(m)
    links: dict = {}
    for _stem, group in groups.items():
        if len(group) < 2:
            continue
        # Sort by lesson date (empty dates first = oldest assumption);
        # stable order for equal dates by id.
        group.sort(key=lambda m: (_lesson_date(str(m.get("text") or "")),
                                  str(m.get("id") or "")))
        for older, newer in zip(group, group[1:]):
            oid, nid = str(older.get("id") or ""), str(newer.get("id") or "")
            if oid and nid and oid != nid:
                links[nid] = oid
    return links


def backfill_user(scope_uid: str, dry_run: bool = False) -> dict:
    memories = collect(scope_uid)
    links = supersede_links(memories)
    stats = {"seen": len(memories), "upserted": 0, "linked": 0,
             "by_type": defaultdict(int)}
    seen_ids = set()
    for m in memories:
        mid = str(m.get("id") or "")
        if not mid or mid in seen_ids:
            continue
        seen_ids.add(mid)
        text = str(m.get("text") or "")
        meta = m.get("metadata") or {}
        cls = records.classify(text, meta, infer=False)
        stats["by_type"][cls["type"]] += 1
        if dry_run:
            continue
        ok = records.upsert_record({
            "memory_id": mid,
            "user_id": scope_uid,
            "text": text,
            "metadata": meta,
            "infer": False,
            "supersedes_id": links.get(mid),
            "created_at": m.get("created_at"),
            "updated_at": m.get("updated_at"),
        })
        if ok:
            stats["upserted"] += 1
            if mid in links:
                stats["linked"] += 1
    return stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--users", default=",".join(DEFAULT_USERS),
                    help="comma-separated user ids (default: %(default)s)")
    ap.add_argument("--dry-run", action="store_true",
                    help="classify + report; write nothing")
    args = ap.parse_args()
    users = [u.strip() for u in args.users.split(",") if u.strip()]
    if not users:
        print("ERROR: no users given — fix: pass --users chuck[,dylan] "
              "(comma-separated usernames)", file=sys.stderr)
        return 1

    if not args.dry_run and not records.init_db():
        print("ERROR: memory_records index unavailable (MySQL down?) — "
              "nothing written; memory writes are unaffected.",
              file=sys.stderr)
        return 1
    if args.dry_run:
        print("(dry-run: no DB writes)")

    total = {"seen": 0, "upserted": 0, "linked": 0}
    for scope_uid in users:
        stats = backfill_user(scope_uid, dry_run=args.dry_run)
        print(f"  {scope_uid}: seen={stats['seen']} "
              f"upserted={stats['upserted']} linked={stats['linked']} "
              f"types={dict(stats['by_type'])}")
        for k in total:
            total[k] += stats[k]
    print(f"TOTAL: seen={total['seen']} upserted={total['upserted']} "
          f"linked={total['linked']}")
    if not args.dry_run:
        print(f"record_counts(): {records.record_counts()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
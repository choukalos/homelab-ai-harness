#!/usr/bin/env python3
"""
memory_review skill — unit tests for the pure functions (no live services).

Covers:
  - _in_window: fresh / stale / undated / updated_at-refresh / naive-UTC
  - render_digest: sections, per-fact ID + provenance, importance flag,
    written_by, correction footer, empty-window note
  - profile changes section (M3/Q13): render + _profile_entries window
    filter against a temp profile dir
  - M4 transparency (Phase M4/G7): _classify_records bucketing + Q7
    decay-flag boundaries, _open_proposals scan (open-only, read-only),
    render_digest transparency sections, _write_pointer

Run: python3 skills/memory_review/test_skill.py
"""

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "skills", "runner"))
import skill  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(name, cond, detail=""):
    global PASS, FAIL
    print(f"  {'PASS' if cond else 'FAIL'}: {name}"
          + (f" — {detail}" if detail else ""))
    if cond:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(name)


def main():
    now = datetime(2026, 10, 21, 18, 0, tzinfo=timezone.utc)
    fresh = (now - timedelta(hours=2)).isoformat()
    stale = (now - timedelta(days=30)).isoformat()

    # ── _in_window ────────────────────────────────────────────────
    check("fresh fact in window",
          skill._in_window({"created_at": fresh}, 7, now))
    check("stale fact out of window",
          not skill._in_window({"created_at": stale}, 7, now))
    check("undated fact kept", skill._in_window({}, 7, now))
    check("updated_at refreshes window",
          skill._in_window({"created_at": stale, "updated_at": fresh}, 7, now))
    check("naive timestamp assumed UTC",
          skill._in_window({"created_at": fresh[:-6]}, 7, now))

    # ── render_digest ─────────────────────────────────────────────
    hits = [
        {"id": "11111111-aaaa-bbbb-cccc", "text": "private fact",
         "source": "private", "created_at": fresh,
         "metadata": {"source": "chat"}},
        {"id": "22222222-dddd-eeee-ffff", "text": "household fact",
         "source": "household", "created_at": fresh,
         "metadata": {"source": "pi_chat", "written_by": "chuck",
                      "importance": "high"}},
    ]
    md = skill.render_digest("chuck", hits, 7, now)
    check("header has user + window", "# Memory Review — chuck" in md)
    check("private section", "## Private (1)" in md)
    check("household section", "## Household (family-shared) (1)" in md)
    check("fact id shown", "id: 11111111" in md)
    check("provenance shown", "[2026-10-21 · chat]" in md)
    check("importance flag", "importance=high" in md)
    check("written_by shown", "written by chuck" in md)
    check("correction footer", "How to correct or delete" in md)
    empty_md = skill.render_digest("chuck", [], 7, now)
    check("empty window note", "Nothing new or updated" in empty_md)

    # ── render_digest: profile changes section (M3/Q13) ────────────
    pentries = [
        {"at": (now - timedelta(hours=5)).isoformat(), "op": "create",
         "field": "likes-homelab", "scope": "personal",
         "after": {"text": "enjoys self-hosting", "origin": "inferred",
                   "scope": "personal"}},
        {"at": (now - timedelta(hours=3)).isoformat(), "op": "update",
         "field": "likes-homelab", "scope": "personal",
         "before": {"text": "enjoys self-hosting", "origin": "inferred"},
         "after": {"text": "enjoys homelab + home networking", "origin": "inferred"}},
        {"at": (now - timedelta(hours=1)).isoformat(), "op": "revert",
         "field": "likes-homelab", "scope": "personal",
         "before": {"text": "WRONG inferred bullet", "origin": "inferred"},
         "after": {"text": "enjoys self-hosting", "origin": "inferred"}},
    ]
    # (skip_denied entries are filtered by _profile_entries upstream —
    # only create/update/revert mutations reach the renderer.)
    pm = skill._profile_section_lines("chuck", pentries)
    pm_txt = "\n".join(pm)
    check("profile section header w/ count",
          "## Profile changes (3)" in pm_txt)
    check("profile bullet field key shown", "**likes-homelab**" in pm_txt)
    check("profile op labels shown", "op=create" in pm_txt
          and "op=update" in pm_txt and "op=revert" in pm_txt)
    check("profile revert marked", "REVERTED" in pm_txt)
    check("profile prior value shown on revert",
          "prior value restored" in pm_txt)
    check("profile revert command footer",
          "cli/memory-profile.sh revert chuck <field>" in pm_txt)
    empty_profile = skill._profile_section_lines("chuck", [])
    check("profile empty-window note",
          "none — the profile is unchanged" in "\n".join(empty_profile))
    full_md = skill.render_digest("chuck", hits, 7, now, pentries)
    check("digest integrates profile section",
          "## Profile changes (3)" in full_md
          and full_md.index("## Profile changes") > full_md.index("## Private"))
    no_profile_md = skill.render_digest("chuck", hits, 7, now)
    check("profile section optional (None -> absent)",
          "## Profile changes" not in no_profile_md)

    # ── _profile_entries: window filter against a temp profile dir ──
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["MEMORY_PROFILE_DIR"] = tmp
        try:
            doc = {
                "user_id": "chuck", "version": 1,
                "updated_at": None, "bullets": {},
                "history": [
                    {"at": (now - timedelta(days=30)).isoformat(),
                     "op": "create", "field": "old-field"},
                    {"at": (now - timedelta(hours=6)).isoformat(),
                     "op": "create", "field": "new-field"},
                    {"at": (now - timedelta(hours=4)).isoformat(),
                     "op": "skip_denied", "field": None},
                    {"op": "update", "field": "undated-field"},
                ],
            }
            pdir = Path(tmp)
            (pdir / "chuck.json").write_text(json.dumps(doc))
            entries = skill._profile_entries("chuck", 7, now)
            check("_profile_entries: window filter keeps only fresh",
                  [e["field"] for e in entries] == ["new-field"],
                  str(entries))
            check("_profile_entries: missing user -> []",
                  skill._profile_entries("nobody", 7, now) == [])
            # P1-1: core-layer ops (core_draft/core_approve) are part of
            # the profile change surface (Tier B flagging + sign-offs).
            doc2 = json.loads((pdir / "chuck.json").read_text())
            doc2["history"] += [
                {"at": (now - timedelta(hours=2)).isoformat(),
                 "op": "core_draft", "field": "core:communication",
                 "before": None, "after": {"status": "draft"}},
                {"at": (now - timedelta(hours=1)).isoformat(),
                 "op": "core_approve", "field": "core:identity",
                 "before": {"status": "draft"},
                 "after": {"status": "approved"}},
            ]
            (pdir / "chuck.json").write_text(json.dumps(doc2))
            entries2 = skill._profile_entries("chuck", 7, now)
            check("_profile_entries: core ops included",
                  [e["field"] for e in entries2 if e["op"].startswith("core")]
                  == ["core:communication", "core:identity"], str(entries2))
            core_lines = skill._profile_section_lines("chuck", entries2)
            core_txt = "\n".join(core_lines)
            check("core draft rendered as Tier B flag",
                  "core:communication" in core_txt
                  and "re-drafted" in core_txt)
            check("core approval rendered as sign-off",
                  "core:identity" in core_txt
                  and "APPROVED" in core_txt)
        finally:
            os.environ.pop("MEMORY_PROFILE_DIR", None)

    # ── P1-1: profile decay flags (90d, flag-only) ────────────────
    with tempfile.TemporaryDirectory() as tmp:
        pdir = Path(tmp)
        stale_ts = (now - timedelta(days=91)).isoformat()
        doc = {
            "user_id": "chuck", "version": 1, "updated_at": None,
            "bullets": {
                "old-preference": {
                    "field": "old-preference", "section": "general",
                    "text": "a preference nobody touched in 91 days",
                    "kind": "preference", "scope": "personal",
                    "created_at": stale_ts, "updated_at": stale_ts,
                },
                "fresh-preference": {
                    "field": "fresh-preference", "section": "general",
                    "text": "a fresh preference",
                    "kind": "preference", "scope": "personal",
                    "created_at": fresh, "updated_at": fresh,
                },
            },
            "core": {}, "history": [],
        }
        (pdir / "chuck.json").write_text(json.dumps(doc))
        decay = skill._profile_decay_result("chuck", now,
                                            profile_dir=pdir)
        flagged = decay.get("flagged") or []
        check("decay: 91d bullet flagged",
              any(f["field"] == "old-preference" for f in flagged),
              str(flagged))
        check("decay: fresh bullet not flagged",
              not any(f["field"] == "fresh-preference" for f in flagged))
        check("decay: default window 90d", decay.get("days") == 90)
        check("decay: flag-only note",
              "flag-only" in str(decay.get("note", "")))
        dl = skill._profile_decay_lines("chuck", decay)
        dl_txt = "\n".join(dl)
        check("decay section header + count",
              "## Profile decay flags (1)" in dl_txt)
        check("decay section shows field + age + reason",
              "old-preference" in dl_txt and "91d" in dl_txt
              and "untouched" in dl_txt)
        check("decay section: nothing-deleted footer",
              "nothing was deleted" in dl_txt)
        empty_dl = skill._profile_decay_lines(
            "chuck", skill._profile_decay_result("nobody", now,
                                                 profile_dir=pdir))
        check("decay: no flags -> none note",
              "_none" in "\n".join(empty_dl))
        full_md = skill.render_digest("chuck", hits, 7, now, None, None,
                                      decay)
        check("digest integrates the decay section",
              "## Profile decay flags (1)" in full_md
              and full_md.index("## Profile decay flags")
              > full_md.index("## Household"))

    # ── M4: _classify_records bucketing (pure, no MySQL) ──────────
    def _rec(mid, **kw):
        base = {"memory_id": mid, "status": "active", "origin": "stated",
                "first_observed": fresh, "last_confirmed": fresh,
                "created_at": fresh, "updated_at": fresh}
        base.update(kw)
        return base

    recs = [
        _rec("s1-aaaa", origin="stated"),                       # stated in window
        _rec("i1-bbbb", origin="inferred"),                     # inferred in window
        _rec("i2-cccc", origin="inferred",                      # Q7 decay-flag
             first_observed=(now - timedelta(days=61)).isoformat(),
             last_confirmed=(now - timedelta(days=61)).isoformat(),
             created_at=(now - timedelta(days=61)).isoformat(),
             updated_at=(now - timedelta(days=61)).isoformat()),
        _rec("i3-dddd", origin="inferred",                      # 59d: NOT flagged
             last_confirmed=(now - timedelta(days=59)).isoformat()),
        _rec("x1-eeee", status="superseded",                    # superseded link
             supersedes_id="keeper-ffff"),
        _rec("e1-gggg", status="expired"),                      # Q7 expired
        _rec("d1-hhhh", status="deleted"),                      # not digest material
        _rec("s2-iiii", origin="stated",                        # old, out of window
             first_observed=(now - timedelta(days=30)).isoformat(),
             last_confirmed=(now - timedelta(days=30)).isoformat(),
             created_at=(now - timedelta(days=30)).isoformat(),
             updated_at=(now - timedelta(days=30)).isoformat()),
    ]
    buckets = skill._classify_records(recs, 7, now)
    check("_classify: stated in window",
          [r["memory_id"] for r in buckets["stated"]] == ["s1-aaaa"])
    check("_classify: inferred in window",
          [r["memory_id"] for r in buckets["inferred"]] == ["i1-bbbb", "i3-dddd"])
    check("_classify: Q7 decay-flag at 61d only",
          [r["memory_id"] for r in buckets["decay_flagged"]] == ["i2-cccc"]
          and buckets["decay_flagged"][0]["_age_days"] == 61,
          str([r["memory_id"] for r in buckets["decay_flagged"]]))
    check("_classify: superseded kept with keeper link",
          [r["memory_id"] for r in buckets["superseded"]] == ["x1-eeee"]
          and buckets["superseded"][0]["supersedes_id"] == "keeper-ffff")
    check("_classify: expired bucket",
          [r["memory_id"] for r in buckets["expired"]] == ["e1-gggg"])
    check("_classify: deleted excluded everywhere",
          all("d1-hhhh" not in [r["memory_id"] for r in v] for v in buckets.values()))
    check("_classify: stale stated out of window",
          "s2-iiii" not in [r["memory_id"] for r in buckets["stated"]])
    check("_classify: empty input -> empty buckets",
          all(v == [] for v in skill._classify_records([], 7, now).values()))

    # ── M4: _open_proposals (read-only scan of the lifecycle dir) ──
    with tempfile.TemporaryDirectory() as tmp:
        pdir = Path(tmp)
        (pdir / "2026-12-12-open-one.md").write_text(
            "# dreamer: review write-time dedupe gap\n\n"
            "- slug: tier2-dreamer-dedupe-detection-chuck-20261212\n"
            "- date: 2026-12-12\n- status: open\n"
            "- target user: chuck\n- scope: private\n")
        (pdir / "2026-12-05-accepted.md").write_text(
            "# old accepted\n\n- slug: old-accepted\n- status: accepted\n")
        (pdir / "2026-12-01-dismissed.md").write_text(
            "# dismissed\n\n- slug: dis-1\n- status: dismissed\n")
        (pdir / "2026-12-10-nostatus.md").write_text("# no status field\n")
        (pdir / "README.md").write_text(
            "# Proposals — harness change proposals\n\nSome readme text.\n")
        props = skill._open_proposals(pdir)
        check("_open_proposals: open listed, non-proposals skipped",
              sorted(p["slug"] for p in props)
              == ["tier2-dreamer-dedupe-detection-chuck-20261212"],
              str([p["slug"] for p in props]))
        open_one = next(p for p in props if p["slug"].startswith("tier2"))
        check("_open_proposals: title + target parsed",
              open_one["title"] == "dreamer: review write-time dedupe gap"
              and open_one["target_user"] == "chuck"
              and open_one["date"] == "2026-12-12", str(open_one))
        check("_open_proposals: missing dir -> []",
              skill._open_proposals(Path(tmp) / "nope") == [])

    # ── M4: render_digest transparency sections ───────────────────
    tdata = {
        "records_available": True,
        "buckets": {
            "stated": [_rec("s1-aaaa", origin="stated")],
            "inferred": [_rec("i1-bbbb", origin="inferred", confidence=0.4,
                              evidence_refs=["mem-aaa", "mem-bbb"])],
            "superseded": [_rec("x1-eeee", status="superseded",
                                supersedes_id="keeper-ffff")],
            "decay_flagged": [{**_rec("i2-cccc", origin="inferred"),
                               "_age_days": 61}],
            "expired": [_rec("e1-gggg", status="expired")],
        },
        "proposals": [{"slug": "tier2-x", "title": "review dedupe gap",
                       "date": "2026-12-12", "target_user": "chuck",
                       "file": "2026-12-12-tier2-x.md"}],
        "sessions_synced": 4,
        "household_writes": 2,
        "errors": [],
        "text_of": {"s1-aaaa": "Prefers dark mode",
                    "i1-bbbb": "Inferred: works late",
                    "i2-cccc": "Inferred: old habit"},
    }
    t_md = skill.render_digest("chuck", hits, 7, now, None, tdata)
    for needle in (
        "## Transparency — auto-applied vs proposed",
        "### New stated facts (1)",
        "### New inferred facts (Q7 confidence lifecycle) (1)",
        "### Superseded / applied changes (1)",
        "### Decay-flagged (Q7 ≥60d unconfirmed, inferred) (1)",
        "### Expired (Q7 ≥120d) (1)",
        "### Proposed — NOT applied (1)",
        "### Session sync",
        "### Household writes this week",
    ):
        check(f"transparency section: {needle}", needle in t_md)
    check("transparency: stated item carries id + fact text + veto",
          "`s1-aaaa` Prefers dark mode" in t_md
          and "cli/memory-admin.sh delete s1-aaaa" in t_md)
    check("transparency: inferred shows confidence + evidence refs",
          "conf 0.4" in t_md and "`mem-aaa`" in t_md)
    check("transparency: superseded shows keeper link",
          "superseded by `keeper-ffff`" in t_md)
    check("transparency: decay-flagged shows age + veto",
          "unconfirmed 61d" in t_md
          and "cli/memory-admin.sh delete i2-cccc" in t_md)
    check("transparency: proposals routed via cli/proposals.sh only",
          "`tier2-x`" in t_md and "cli/proposals.sh list" in t_md
          and "never applies proposals" in t_md)
    check("transparency: session count + household count",
          "auto-synced sessions this window: 4" in t_md
          and "2 household (family-shared) write(s)" in t_md)
    check("transparency optional (None -> absent)",
          "## Transparency" not in skill.render_digest("chuck", hits, 7, now))
    degraded = skill.render_digest(
        "chuck", hits, 7, now, None,
        {"records_available": False, "buckets": {}, "proposals": [],
         "sessions_synced": None, "household_writes": 0,
         "errors": ["record layer: MySQL down"]})
    check("transparency: degraded record layer noted, sessions unavailable",
          "Record layer unavailable" in degraded
          and "session index unavailable" in degraded
          and "_degraded: record layer: MySQL down_" in degraded)

    # ── P1-4: Tier A/B auto-write log section (uniform tier sink) ──
    tl_lines = ["## Tier A/B auto-write log (1 in window) — P1-4", "",
                "- **[A]** memory · fact_write (2026-10-21) — evidence: "
                "memory:m1 — revert: `digest review`"]
    tl_md = skill.render_digest("chuck", hits, 7, now, None, None, None,
                                tl_lines)
    check("digest integrates the tier-log section",
          "## Tier A/B auto-write log (1 in window)" in tl_md
          and tl_md.index("## Tier A/B auto-write log")
          < tl_md.index("## How to correct or delete"))
    check("tier-log section optional (None -> absent)",
          "## Tier A/B auto-write log"
          not in skill.render_digest("chuck", hits, 7, now))

    # Real-sink integration: record via memory.tierlog, render via skill.
    import memory as memory_pkg
    from memory import tierlog as real_tierlog
    with tempfile.TemporaryDirectory() as tmp:
        saved_tl = os.environ.get("MEMORY_TIER_LOG")
        os.environ["MEMORY_TIER_LOG"] = os.path.join(tmp, "tier.jsonl")
        try:
            now2 = datetime(2026, 10, 21, 18, 0, tzinfo=timezone.utc)
            real_tierlog.record("chuck", "memory", "fact_write", tier="A",
                                evidence=["memory:m1"],
                                revert="digest review", now=now2)
            real_tierlog.record("dylan", "memory", "fact_write", now=now2)
            lines = skill._tierlog_lines("chuck", 7, now2)
            txt = "\n".join(lines)
            check("tier-log: real sink entry rendered",
                  "fact_write" in txt and "memory:m1" in txt, txt[:160])
            check("tier-log: other user excluded", "dylan" not in txt)
            check("tier-log: header with window count",
                  "## Tier A/B auto-write log (1 in window)" in txt)
            # Degradation: a broken sink renders a visible note (the
            # section must never silently vanish).
            class _Boom:
                def render_digest_lines(self, *a, **k):
                    raise RuntimeError("sink broken")
            real_mod = memory_pkg.tierlog
            memory_pkg.tierlog = _Boom()
            try:
                deg = skill._tierlog_lines("chuck", 7, now2)
                check("tier-log: broken sink degrades to visible note",
                      any("unavailable" in ln for ln in deg), str(deg))
            finally:
                memory_pkg.tierlog = real_mod
            empty = skill._tierlog_lines("nobody", 7, now2)
            check("tier-log: empty window renders explicit _none_",
                  any("_none" in ln for ln in empty), str(empty[:2]))
        finally:
            if saved_tl is None:
                os.environ.pop("MEMORY_TIER_LOG", None)
            else:
                os.environ["MEMORY_TIER_LOG"] = saved_tl

    # ── M4: _write_pointer ────────────────────────────────────────
    with tempfile.TemporaryDirectory() as tmp:
        orig_dir = skill.ARTIFACT_DIR
        try:
            skill.ARTIFACT_DIR = Path(tmp)
            skill._write_pointer("chuck", "/x/digest.md", now, 5,
                                 {"stated": [1], "inferred": [2, 3]}, 1)
            ptr = Path(tmp) / "latest_pointer.txt"
            check("_write_pointer: file written", ptr.is_file())
            txt = ptr.read_text()
            check("_write_pointer: counts + user + path, no fact text",
                  "chuck" in txt and "stated 1" in txt
                  and "inferred 2" in txt and "open proposals 1" in txt
                  and "/x/digest.md" in txt and len(txt) <= 500, txt[:120])
        finally:
            skill.ARTIFACT_DIR = orig_dir

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()
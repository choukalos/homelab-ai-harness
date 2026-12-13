#!/usr/bin/env python3
"""
memory_review skill — weekly memory review digest (trust + pruning).

Purpose:
  List the target user's NEW or UPDATED memories (private + household)
  from the last N days, with per-fact ID, date, source, and importance —
  so the user can review what the assistant has stored about them and
  correct or delete anything wrong before it compounds.

  This is the trust/pruning loop of the memory system (2026-10-21 memory
  plan item 3d):
  extraction is LLM-driven and occasionally wrong; a periodic
  "here's what I've stored about you" digest catches errors early.

Workflow:
  1. Resolve the target user:
     - explicit `user` param -> must be a known personal user (from
       MEMORY_USER_KEYS); never service/unknown.
     - no param -> the job's own identity (interactive runs via the
       caller's key). Scheduled jobs carry the service identity, so
       scheduled runs MUST pass `user`.
  2. interface.list_memories(user, limit) — private + household merged
     (the user's own scopes only; never cross-user).
  3. Keep facts whose created_at or updated_at falls in the window
     (undated facts are kept — over-inclusion beats silently hiding).
  4. M4 transparency pass (memory_todo §4 Phase M4 / G7 — "auto-applied
     vs didn't"): best-effort, read-only collection of
       - new STATED facts (record layer origin=stated, in window),
       - new INFERRED facts (origin=inferred, with confidence +
         evidence refs + one-command veto),
       - superseded/applied changes (record status=superseded +
         supersedes_id keeper link),
       - decay-flagged items (Q7: inferred unconfirmed >= 60d —
         recomputed read-only, mirroring memory.synthesis.run_decay),
       - expired items (Q7 120d, status=expired),
       - proposed-not-applied items (scanned from the propose-only
         proposals/ lifecycle dir — the digest NEVER applies or
         transitions a proposal; review is human-only via
         cli/proposals.sh),
       - auto-synced session count (sessions.list_ingests in window),
       - household writes this week (counted from the hit list).
  5. Render a markdown digest (per-scope sections, per-fact ID + date +
     source + importance, transparency sections) and save it as a
     PRIVATE artifact; also write a one-line morning_brief pointer
     (same pattern as harness_reflection's latest_pointer.txt — the
     pointer carries counts/paths only, never fact text).
  6. Return summary + artifact_path + report.

Constraints:
  - Read-only w.r.t. memory: this skill never writes or deletes memories.
    Correction goes through "remember this: ..." (superseding fact) and
    deletion through the admin CLI / assistant, per the digest footer.
  - The artifact is PRIVATE (per-user dir under homelab_reports); it is
    never published to the public drop zone — it contains personal facts.
  - Max runtime: 120 seconds (list_memories is ~2.4s cold; no LLM).

See skill.yml for the full manifest.
"""

import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("memory_review")

ARTIFACT_DIR = Path(
    os.environ.get(
        "MEMORY_REVIEW_ARTIFACT_DIR",
        "/home/chuck/data/media/homelab_reports/memory_review",
    )
)

# Q7 decay-flag window for the digest's read-only decay section (same
# default as memory.synthesis.SynthConfig / the dreamer's write pass).
DECAY_FLAG_DAYS = int(os.environ.get("MEMORY_DREAMER_DECAY_FLAG_DAYS", "60"))

# Propose-only lifecycle dir (same contract as memory.proposal_bridge).
PROPOSALS_DIR = Path(
    os.environ.get(
        "MEMORY_DREAMER_PROPOSALS_DIR",
        "/home/chuck/homelab/proposals",
    )
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _known_users() -> list[str]:
    """All real users from the identity map (excludes 'service')."""
    users: list[str] = []
    for part in os.environ.get("MEMORY_USER_KEYS", "").split(","):
        part = part.strip()
        if "=" not in part:
            continue
        user = part.split("=", 1)[0].strip()
        if user and user != "service" and user not in users:
            users.append(user)
    return users


def _parse_ts(value: Any) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp (mem0 format). None on failure."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _in_window(hit: dict, days: int, now: datetime) -> bool:
    """True when created_at or updated_at falls in the last `days` days.

    Undated facts (no parseable timestamp) are kept — a trust digest
    over-includes rather than silently hides a fact."""
    seen_ts = False
    for key in ("updated_at", "created_at"):
        ts = _parse_ts(hit.get(key))
        if ts is None:
            continue
        seen_ts = True
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if (now - ts) <= timedelta(days=days):
            return True
    return not seen_ts


def _fact_line(hit: dict) -> str:
    """Render one digest bullet: provenance + text + short ID."""
    date = str(hit.get("created_at") or "")[:10] or "undated"
    meta = hit.get("metadata") or {}
    src = str(meta.get("source") or "").strip()
    imp = str(meta.get("importance") or "").strip()
    written_by = str(meta.get("written_by") or "").strip()
    bits = [date]
    if src:
        bits.append(src)
    if imp == "high":
        bits.append("importance=high")
    if written_by:
        bits.append(f"written by {written_by}")
    mid = str(hit.get("id") or "")[:8]
    return (
        f"- [{' · '.join(bits)}] {str(hit.get('text', '')).strip()}\n"
        f"  `id: {mid}`"
    )


def _profile_entries(user: str, days: int, now: datetime) -> list:
    """Profile change-log entries for the digest window (M3/Q13).

    Best-effort and read-only: a missing/corrupt profile or an absent
    memory package yields [] (the digest degrades, never fails). Only
    entries whose ``at`` timestamp falls inside the window are kept
    (undated entries are dropped from the window view — the digest must
    not silently claim staleness is new). Excludes ``skip_denied``
    noise: only actual mutations (create/update/revert) are listed.
    """
    try:
        from memory import profile as _profile  # lazy: standalone import
    except Exception:  # noqa: BLE001
        return []
    try:
        doc = _profile.load_profile(user)
    except Exception:  # noqa: BLE001
        return []
    entries = []
    for e in doc.get("history") or []:
        if e.get("op") not in ("create", "update", "revert",
                               "core_draft", "core_approve"):
            continue
        ts = _parse_ts(e.get("at"))
        if ts is None:
            continue
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if (now - ts) <= timedelta(days=days):
            entries.append(e)
    entries.sort(key=lambda e: str(e.get("at") or ""))
    return entries


def _profile_section_lines(user: str, entries: list) -> list:
    """Render the digest's profile-changes section (M3/Q13 safety net).

    Every auto-learned profile bullet change of the window: field key,
    op, the bullet text, provenance (origin/scope), and the one-command
    revert for the field. The Q13 promise is the digest IS the review
    surface (no approval gate) — a wrong inference must be visible and
    revertible from here.
    """
    lines = [f"## Profile changes ({len(entries)})", ""]
    if not entries:
        lines += ["_none — the profile is unchanged this window._", ""]
        return lines
    for e in entries:
        field = str(e.get("field") or "?")
        op = str(e.get("op") or "?")
        at = str(e.get("at") or "")[:10] or "undated"
        after = e.get("after") or {}
        before = e.get("before") or {}
        if op in ("core_draft", "core_approve"):
            # Layer-1 core profile changes (P1-1): Tier B draft
            # regeneration is flagged here; approvals are the sign-off.
            label = ("core section re-drafted from bullets (Tier B — draft,"
                     " never overwrites an approved section)" if op == "core_draft"
                     else "core section APPROVED (frozen against machine"
                          " re-drafting)")
            lines.append(f"- `[{' · '.join([at, f'op={op}'])}]` **{field}**: {label}")
            continue
        text = str(after.get("text") or before.get("text")
                   or ("(bullet removed)" if op == "revert" else ""))
        bits = [at, f"op={op}"]
        if after.get("origin") or before.get("origin"):
            bits.append(str(after.get("origin") or before.get("origin")))
        scope = after.get("scope") or before.get("scope")
        if scope:
            bits.append(str(scope))
        if op == "revert":
            bits.append("REVERTED")
        lines.append(
            f"- `[{' · '.join(bits)}]` **{field}**: {text.strip()}"
        )
        if op == "revert" and before:
            lines.append(f"    (prior value restored: {str(before.get('text', '')).strip()})")
    lines += [
        "",
        f"Revert any of these in one command: `cli/memory-profile.sh "
        f"revert {user} <field>` — or ask the assistant.",
        "",
    ]
    return lines


def _profile_decay_result(user: str, now: datetime,
                          days: Optional[int] = None,
                          profile_dir=None) -> dict:
    """Best-effort profile decay pass (P1-1 — flag-only, never deletes).

    Flags bullets untouched for >= 90 days (MEMORY_PROFILE_DECAY_DAYS)
    or past their per-bullet expiry condition. An absent/corrupt profile
    or absent memory package degrades to {} (the digest never fails).
    """
    try:
        from memory import profile as _profile  # lazy: standalone import
        return _profile.run_decay(user, days=days, now=now,
                                  profile_dir=profile_dir)
    except Exception:  # noqa: BLE001
        return {}


def _profile_decay_lines(user: str, decay: dict) -> list:
    """Render the digest's profile-decay section (P1-1).

    FLAG, never delete: stale bullets are listed for review; the human
    refreshes one by restating the fact (auto-learn merges the evidence)
    or reverts with one command. (The P1-1 doc names monthly-org-review
    as the flagging surface; the weekly digest is a superset cadence and
    reuses the existing profile plumbing — see docs/harness/
    IMPROVEMENT_STATE.md.)
    """
    flagged = (decay or {}).get("flagged") or []
    dec_days = (decay or {}).get("days") or 90
    lines = [
        f"## Profile decay flags ({len(flagged)}) — {dec_days}d untouched, "
        "flag-only",
        "",
    ]
    if not flagged:
        lines += [f"_none — no bullet is {dec_days}+ days stale._", ""]
        return lines
    for f in flagged:
        age = f.get("age_days")
        age_s = f"{age}d" if age is not None else "undated"
        reasons = "; ".join(str(r) for r in (f.get("reasons") or []))
        lines.append(
            f"- **{f.get('field')}** ({f.get('section')}, {age_s}): "
            f"{str(f.get('text', ''))[:100]} — {reasons}"
        )
    lines += [
        "",
        "Flag-only — nothing was deleted. Refresh a bullet by restating the",
        "fact (\"remember this: ...\") or revert one command:",
        f"`cli/memory-profile.sh revert {user} <field>`.",
        "",
    ]
    return lines


# ---------------------------------------------------------------------
# M4 transparency pass (Phase M4 / G7 — "auto-applied vs didn't")
# ---------------------------------------------------------------------

def _classify_records(recs: list, days: int, now: datetime,
                      flag_days: Optional[int] = None) -> dict:
    """Pure bucketing of record-layer rows into the M4 digest sections.

    Unit-testable without MySQL: takes already-fetched record dicts
    (memory.records.fetch_records shape). Buckets:
      - stated / inferred: status=active records whose
        first_observed/created_at/updated_at falls in the window;
      - superseded: status=superseded (kept linked to the keeper via
        supersedes_id — never silently dropped);
      - expired: status=expired (Q7 120d);
      - decay_flagged: status=active + origin=inferred unconfirmed
        >= flag_days (Q7 60d) — recomputed read-only here (the dreamer
        pass flags for the digest WITHOUT mutating the record).
    """
    flag_days = DECAY_FLAG_DAYS if flag_days is None else int(flag_days)

    def _age_days(value: Any) -> Optional[float]:
        ts = _parse_ts(value)
        if ts is None:
            return None
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (now - ts).total_seconds() / 86400.0

    def _in_rec_window(rec: dict) -> bool:
        for key in ("first_observed", "created_at", "updated_at"):
            age = _age_days(rec.get(key))
            if age is None:
                continue
            if age <= days:
                return True
        return False

    out: dict = {"stated": [], "inferred": [], "superseded": [],
                 "expired": [], "decay_flagged": []}
    for rec in recs or []:
        status = str(rec.get("status") or "active")
        origin = str(rec.get("origin") or "stated")
        if status == "superseded":
            out["superseded"].append(rec)
            continue
        if status == "expired":
            out["expired"].append(rec)
            continue
        if status != "active":
            continue  # deleted/tombstoned — not digest material
        if origin == "inferred":
            # Q7 decay flag: unconfirmed age (last_confirmed, else
            # first_observed, else created_at).
            age = (_age_days(rec.get("last_confirmed"))
                   if _parse_ts(rec.get("last_confirmed")) else None)
            if age is None:
                age = (_age_days(rec.get("first_observed"))
                       if _parse_ts(rec.get("first_observed")) else None)
            if age is None:
                age = _age_days(rec.get("created_at"))
            if age is not None and age >= flag_days:
                out["decay_flagged"].append({**rec, "_age_days": int(age)})
        if _in_rec_window(rec):
            (out["stated"] if origin == "stated" else out["inferred"]).append(rec)
    return out


def _open_proposals(proposals_dir: Optional[Path] = None, limit: int = 20) -> list:
    """Scan the propose-only lifecycle dir for OPEN proposal records.

    READ-ONLY: the digest displays proposed-not-applied items only — it
    never creates, applies, or transitions a proposal (the proposals/
    lifecycle is human-driven via cli/proposals.sh). Parses the record
    header fields (- slug / - date / - status / - target user) and the
    first '# ' title line. Non-fatal: a missing/unreadable dir yields [].
    """
    base = Path(proposals_dir) if proposals_dir else PROPOSALS_DIR
    out: list = []
    try:
        if not base.is_dir():
            return out
        for p in sorted(base.glob("*.md")):
            try:
                text = p.read_text(errors="replace")
            except OSError:
                continue
            fields: dict = {}
            title = ""
            for line in text.splitlines():
                s = line.strip()
                if s.startswith("# ") and not title:
                    title = s[2:].strip()
                elif s.startswith("- ") and ":" in s:
                    k, _, v = s[2:].partition(":")
                    fields[k.strip().lower()] = v.strip()
            if fields.get("status", "open").lower() != "open":
                continue  # accepted/dismissed/applied are not pending
            if not fields.get("slug"):
                continue  # not a proposal record (e.g. README.md)
            out.append({
                "slug": fields.get("slug") or p.stem,
                "title": title or fields.get("slug") or p.stem,
                "date": fields.get("date", ""),
                "target_user": fields.get("target user", ""),
                "file": p.name,
            })
            if len(out) >= limit:
                break
    except Exception as exc:  # noqa: BLE001 - never fail the digest
        logger.warning("memory_review: proposals scan failed: %s", exc)
    return out


def _collect_transparency(user: str, days: int, now: datetime,
                          hits: list) -> dict:
    """Best-effort M4 transparency data collection (never raises).

    Every source degrades independently: an unavailable record layer,
    proposal dir, or session index yields empty/None values plus an
    entry in `errors` — the digest still renders the sections it CAN.
    """
    data: dict = {
        "records_available": False, "buckets": {}, "proposals": [],
        "sessions_synced": None, "household_writes": 0, "errors": [],
        "text_of": {},
    }
    # id->text map so record-layer rows render with their fact text (the
    # records table deliberately carries NO text — the vector store does).
    # Seeded from the caller's (already-limited) hit list, then extended
    # best-effort with a broader fetch so superseded/older records that
    # are still in the store also render their text.
    for h in hits or []:
        mid = str(h.get("id"))
        if mid:
            data["text_of"][mid] = str(h.get("text", "")).strip()
    # 1. Record layer (stated/inferred/superseded/expired/decay).
    try:
        from memory import records as _records  # lazy: standalone import
        recs = _records.fetch_records(user, limit=500) or []
        data["records_available"] = bool(_records.available())
        data["buckets"] = _classify_records(recs, days, now)
    except Exception as exc:  # noqa: BLE001
        data["errors"].append(f"record layer: {exc}")
    # 2. Proposed-not-applied (propose-only lifecycle dir, read-only).
    try:
        data["proposals"] = _open_proposals()
    except Exception as exc:  # noqa: BLE001
        data["errors"].append(f"proposals: {exc}")
    # 3. Auto-synced session count for the window. The index latch needs
    # init_db() first (the runner does it at startup; a fresh skill-process
    # may not have) — one idempotent init + retry, still never fatal.
    try:
        import sessions as _sessions  # lazy: runner module
        since = (now - timedelta(days=days)).replace(microsecond=0).isoformat()
        try:
            rows = _sessions.list_ingests(user, since=since, limit=500)
        except Exception:
            _sessions.init_db()  # idempotent CREATE TABLE IF NOT EXISTS
            rows = _sessions.list_ingests(user, since=since, limit=500)
        data["sessions_synced"] = len(rows)
    except Exception as exc:  # noqa: BLE001 - degrade, never fail
        data["errors"].append(f"session index: {exc}")
    # 4. Household writes this week (from the already-fetched hits).
    data["household_writes"] = sum(
        1 for h in hits if h.get("source") == "household"
    )
    # 5. Extend the id->text map (records bucket non-empty => worth the
    # extra scroll; best-effort, never fatal).
    if any(data["buckets"].get(k) for k in
           ("stated", "inferred", "superseded", "decay_flagged", "expired")):
        try:
            from memory import interface as _iface  # lazy
            for h in _iface.list_memories(user, limit=200) or []:
                mid = str(h.get("id"))
                if mid:
                    data["text_of"][mid] = str(h.get("text", "")).strip()
        except Exception as exc:  # noqa: BLE001
            data["errors"].append(f"text map: {exc}")
    return data


def _transparency_section_lines(user: str, t: dict) -> list:
    """Render the M4 transparency sections (pure; unit-testable).

    Section order per memory_todo §4 Phase M4: stated · inferred
    (confidence + evidence + veto) · superseded/applied · decay-flagged
    (Q7 60d) · expired · proposed-not-applied · session count ·
    household writes. Every memory item carries its id + the one-command
    revert (`cli/memory-admin.sh delete <id>`).
    """
    buckets = t.get("buckets") or {}
    text_of = t.get("text_of") or {}
    lines: list = ["## Transparency — auto-applied vs proposed", ""]

    def _mem_line(rec: dict, extra: str = "") -> str:
        mid = str(rec.get("memory_id") or "?")
        text = text_of.get(mid, "")
        head = f"- `{mid}`" + (f" {text}" if text else "")
        return head + (f" — {extra}" if extra else "") + \
            f"\n  veto: `cli/memory-admin.sh delete {mid}`"

    def _section(title: str, items: list, fmt) -> None:
        lines.append(f"### {title} ({len(items)})")
        if not items:
            lines.append("_none_")
        else:
            for it in items:
                lines.append(fmt(it))
        lines.append("")

    def _fmt_stated(rec: dict) -> str:
        return _mem_line(rec, "stated (explicit)")

    def _fmt_inferred(rec: dict) -> str:
        conf = rec.get("confidence")
        refs = rec.get("evidence_refs") or []
        bits = []
        if conf is not None:
            bits.append(f"conf {conf}")
        if refs:
            bits.append("evidence: " + ", ".join(f"`{r}`" for r in refs[:3]))
        return _mem_line(rec, "; ".join(bits) or "inferred")

    def _fmt_superseded(rec: dict) -> str:
        mid = str(rec.get("memory_id") or "?")
        keeper = rec.get("supersedes_id") or "?"
        return (f"- `{mid}` superseded by `{keeper}` "
                f"(record-layer link — the prior value is kept, never "
                f"silently dropped; restore via the record admin)")

    def _fmt_expired(rec: dict) -> str:
        mid = str(rec.get("memory_id") or "?")
        return (f"- `{mid}` expired (Q7 ≥120d unconfirmed, inferred) "
                f"— reversible: record status→active via the record admin")

    def _fmt_decay(rec: dict) -> str:
        mid = str(rec.get("memory_id") or "?")
        age = rec.get("_age_days")
        text = text_of.get(mid, "")
        return (f"- `{mid}`" + (f" {text}" if text else "") +
                f" — unconfirmed {age}d ≥ {DECAY_FLAG_DAYS}d (Q7 flag — "
                f"review or re-confirm; no auto-action taken)\n"
                f"  veto: `cli/memory-admin.sh delete {mid}`")

    if not t.get("records_available"):
        lines += [
            "_Record layer unavailable or empty — stated/inferred/"
            "superseded/decay sections cannot be sourced this run "
            "(M1 backfill + Step B rebuild pending)._",
            "",
        ]
    _section("New stated facts", buckets.get("stated") or [], _fmt_stated)
    _section("New inferred facts (Q7 confidence lifecycle)",
             buckets.get("inferred") or [], _fmt_inferred)
    _section("Superseded / applied changes", buckets.get("superseded") or [],
             _fmt_superseded)
    _section(f"Decay-flagged (Q7 ≥{DECAY_FLAG_DAYS}d unconfirmed, inferred)",
             buckets.get("decay_flagged") or [], _fmt_decay)
    _section("Expired (Q7 ≥120d)", buckets.get("expired") or [], _fmt_expired)

    props = t.get("proposals") or []
    lines.append(f"### Proposed — NOT applied ({len(props)})")
    if not props:
        lines.append("_none — no open proposals awaiting a decision._")
    else:
        for p in props:
            who = f" (target: {p['target_user']})" if p.get("target_user") else ""
            lines.append(
                f"- `{p['slug']}` — {p['title']}{who} — review: "
                f"`cli/proposals.sh list` (human-only decision; this "
                f"digest never applies proposals)"
            )
    lines.append("")

    sess = t.get("sessions_synced")
    lines.append("### Session sync")
    if sess is None:
        lines.append("_session index unavailable this run._")
    else:
        lines.append(f"- auto-synced sessions this window: {sess}")
    lines.append("")
    lines.append("### Household writes this week")
    lines.append(f"- {t.get('household_writes', 0)} household (family-shared) "
                 f"write(s) in the window.")
    lines.append("")
    for err in t.get("errors") or []:
        lines.append(f"_degraded: {err}_")
    if t.get("errors"):
        lines.append("")
    return lines


def _tierlog_lines(user: str, days: int, now: datetime) -> list:
    """P1-4: the uniform Tier A/B auto-write log section (best-effort).

    Reads the tier sink (MEMORY_TIER_LOG) via memory.tierlog — text-free
    entries (ids/field keys/evidence refs + revert paths), newest first.
    Degrades to a visible "_unavailable_" note: the section must never
    silently vanish from the digest.
    """
    try:
        from memory import tierlog as _tierlog  # lazy: runner module
        return _tierlog.render_digest_lines(user, days=days, now=now)
    except Exception as exc:  # noqa: BLE001 - the digest never breaks
        logger.warning("memory_review: tier log section failed: %s", exc)
        return ["## Tier A/B auto-write log — P1-4", "",
                "_tier log unavailable (sink unreadable) — see runner logs._",
                ""]


def render_digest(user: str, hits: list[dict], days: int,
                  now: datetime, profile_entries: Optional[list] = None,
                  transparency: Optional[dict] = None,
                  decay: Optional[dict] = None,
                  tierlog_lines: Optional[list] = None) -> str:
    """Pure markdown renderer (unit-testable without live services)."""
    window_start = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    total = len(hits)
    private = [h for h in hits if h.get("source") != "household"]
    household = [h for h in hits if h.get("source") == "household"]
    lines = [
        f"# Memory Review — {user} ({window_start} → "
        f"{now.strftime('%Y-%m-%d')})",
        "",
        f"Generated {now.strftime('%Y-%m-%d %H:%M')} UTC by the "
        f"`memory_review` job. {total} new/updated memor(y/ies) in the "
        f"last {days} day(s).",
        "",
    ]
    if total == 0:
        lines += [
            "Nothing new or updated this window — the store is unchanged.",
            "",
        ]
    for title, bucket in (
        ("Private", private),
        ("Household (family-shared)", household),
    ):
        lines.append(f"## {title} ({len(bucket)})")
        if not bucket:
            lines.append("_none_")
        for h in bucket:
            lines.append(_fact_line(h))
        lines.append("")
    if profile_entries is not None:
        lines += _profile_section_lines(user, profile_entries)
    if decay is not None:
        lines += _profile_decay_lines(user, decay)
    if transparency is not None:
        lines += _transparency_section_lines(user, transparency)
    if tierlog_lines is not None:
        lines += tierlog_lines
    lines += [
        "## How to correct or delete",
        "",
        '- **Correct**: tell the assistant "remember this: ..." (stores a',
        "  superseding fact) or \"forget that ...\" (targeted delete).",
        "- **Delete a specific fact**: `cli/memory-admin.sh delete <id>`",
        "  (admin key), or ask the assistant.",
        f"- This digest is private to **{user}**. Household facts are",
        "  visible to all family users.",
    ]
    return "\n".join(lines)


def run(params: dict, job: Any) -> dict:
    """Build the weekly memory review digest for one user."""
    days = max(1, min(int(params.get("days", 7) or 7), 31))
    limit = max(1, min(int(params.get("limit", 50) or 50), 200))
    now = _now()

    # 1. Resolve the target user (identity-safe, never cross-user).
    target = str(params.get("user") or "").strip().lower()
    job_user = str(getattr(job, "user_id", "") or "").strip().lower()
    if target:
        if target in ("service", "unknown"):
            return {"error": f"refusing to review non-personal user '{target}'"}
        known = _known_users()
        if known and target not in known:
            return {"error": f"unknown user '{target}' (known: {', '.join(known)})"}
        user = target
    elif job_user and job_user not in ("service", "unknown"):
        user = job_user  # interactive run under the caller's own identity
    else:
        return {
            "error": (
                "no target user: interactive runs use the caller's identity; "
                "scheduled runs must pass the 'user' param"
            )
        }

    # 2. Retrieve the user's own scopes (private + household merged).
    try:
        from memory import interface  # lazy: standalone-importable skill
    except Exception as exc:  # noqa: BLE001
        return {"error": f"memory package unavailable: {exc}"}

    try:
        hits = interface.list_memories(user, limit=limit)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"list_memories failed: {exc}"}

    # 3. Window filter, newest first.
    fresh = [h for h in hits if _in_window(h, days, now)]
    fresh.sort(
        key=lambda h: str(h.get("updated_at") or h.get("created_at") or ""),
        reverse=True,
    )

    # 3b. Profile changes for the same window (M3/Q13: the digest is the
    # review surface for auto-learned bullets — best-effort, read-only).
    profile_entries = _profile_entries(user, days, now)

    # 3c. M4 transparency pass (G7 — auto-applied vs proposed). Best-
    # effort; every source degrades independently (incl. the id->text
    # map the sections render with).
    transparency = _collect_transparency(user, days, now, fresh)

    # 3d. Profile decay flags (P1-1 — flag-only, 90d untouched or past
    # the bullet's expiry condition; never deletes).
    decay = _profile_decay_result(user, now)

    # 3e. Uniform Tier A/B auto-write log (P1-4 autonomy ladder — every
    # automatic write is user-visible here with evidence + revert path).
    tierlog_lines = _tierlog_lines(user, days, now)

    # 4. Render + save the PRIVATE artifact (never published).
    md = render_digest(user, fresh, days, now, profile_entries, transparency,
                       decay, tierlog_lines)
    artifact_path = None
    try:
        d = ARTIFACT_DIR / user
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"memory_review_{now.strftime('%Y%m%d_%H%M')}.md"
        p.write_text(md)
        artifact_path = str(p)
    except Exception as exc:  # noqa: BLE001
        logger.warning("memory_review: artifact write failed: %s", exc)

    n_priv = sum(1 for h in fresh if h.get("source") != "household")
    n_hh = len(fresh) - n_priv
    buckets = transparency.get("buckets") or {}
    summary_line = (
        f"memory_review: {user} — {len(fresh)} new/updated in {days}d "
        f"(private {n_priv}, household {n_hh}); of {len(hits)} total stored; "
        f"{len(profile_entries)} profile change(s); "
        f"decay-flagged {len((decay or {}).get('flagged') or [])}; "
        f"transparency: "
        f"stated {len(buckets.get('stated') or [])} / "
        f"inferred {len(buckets.get('inferred') or [])} / "
        f"superseded {len(buckets.get('superseded') or [])} / "
        f"decay-flagged {len(buckets.get('decay_flagged') or [])} / "
        f"proposals-open {len(transparency.get('proposals') or [])}"
    )
    logger.info(summary_line)

    # 5. Morning_brief pointer (same pattern as harness_reflection's
    # latest_pointer.txt): counts + path only — NEVER fact text (the
    # pointer can surface in the published brief context; the digest
    # itself stays private).
    _write_pointer(user, artifact_path, now, len(fresh), buckets,
                   len(transparency.get("proposals") or []))

    return {
        "summary": summary_line,
        "artifact_path": artifact_path,
        "report": md,
    }


def _write_pointer(user: str, artifact_path: Optional[str], now: datetime,
                   n_fresh: int, buckets: dict, n_proposals: int) -> None:
    """One-line pointer for the next morning_brief (non-fatal)."""
    try:
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        pointer = (
            f"Memory review {now.strftime('%Y-%m-%d')}: {user} — "
            f"{n_fresh} new/updated, stated "
            f"{len(buckets.get('stated') or [])} / inferred "
            f"{len(buckets.get('inferred') or [])}, superseded "
            f"{len(buckets.get('superseded') or [])}, decay-flagged "
            f"{len(buckets.get('decay_flagged') or [])}, open proposals "
            f"{n_proposals}. Full digest: {artifact_path or 'n/a'}. "
            f"Veto a fact: cli/memory-admin.sh delete <id>."
        )
        (ARTIFACT_DIR / "latest_pointer.txt").write_text(pointer[:500])
    except Exception as exc:  # noqa: BLE001 - pointer is best-effort
        logger.warning("memory_review: pointer write failed: %s", exc)
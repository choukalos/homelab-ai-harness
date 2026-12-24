"""Propose-only bridge — dreamer/profile findings → proposals/ artifacts.

TODO 4 (memory_todo.md §4 chain): every harness/behavior change surfaced
by the dreaming loop (or by an auto-learn pass that opts in) is routed
through the EXISTING ``proposals/`` lifecycle as a proposal record ONLY:

  - a markdown file ``proposals/YYYY-MM-DD-<slug>.md`` (same layout
    conventions as the harness_reflection proposals — metadata lines +
    What / Why (evidence) / Risk + rollback / Files touched), and
  - a best-effort row in the ``proposals`` MySQL table via the runner's
    ``proposals`` module (``status="open"``, INSERT IGNORE — idempotent
    on slug; file-only mode when the index is down).

PROPPOSE ONLY — hard rules (code-enforced, guard-tested in
``tests/test_propose_only_guard.py``):

  - this module ONLY creates ``open`` records. It NEVER calls
    ``proposals.transition`` (accept/dismiss/mark-applied) and never
    writes any other status — applying a proposal is always a human
    decision (``cli/proposals.sh``);
  - the ONLY writable locations are the proposals dir (the proposal
    artifact) and whatever the caller already owns — no memory-store
    mutation, no harness/behavior config mutation, no process spawning,
    no network;
  - every proposal carries: ``type`` (harness-behavior), ``rationale``,
    ``evidence`` refs (>=1 — a synthetic ``dreamer-report:`` ref is used
    when a finding carries no memory ids), ``scope``, and ``status``
    (open);
  - dedupe: one proposal per suggestion key per run per day, plus
    cross-day suppression when the same evidence is already open in a
    proposal file or DB row (same-day re-runs remain idempotent);
    capped at ``MAX_PROPOSALS_PER_RUN``.

Suggestion input shapes:
  - ``emit_from_report(report, ...)`` converts dream-pass findings that
    are tagged ``propose_only: True`` (harness flavor — see
    ``dreaming.py``: capture-coverage gaps and write-time dedupe
    detection gaps) into suggestions, grouped by key;
  - ``suggestions=`` accepts extra suggestion dicts from any dreamer
    component (e.g. the M3 profile auto-learn pass may attach
    ``harness_suggestions`` to its result — wired here, empty today).

A suggestion dict (external form):
    {
      "key": "<slug-safe short key>",     # dedupe identity within a run
      "type": "harness-behavior",         # record type (default)
      "tier": 3,                          # proposals/ priority bucket 1-3
      "title": "...", "what": "...",
      "rationale": "...", "risk": "...",
      "evidence": ["<ref>", ...],         # >=1 required
      "scope": "personal",
    }
"""
from __future__ import annotations

import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("memory.proposal_bridge")

# ── Locations / caps ─────────────────────────────────────────────────
# Same default + mount contract as harness_reflection's PROPOSALS_DIR:
# inside the skill-runner container the repo is mounted read-only with
# proposals/ as a nested read-write mount (kernel-enforced: the pipeline
# can ONLY write inside proposals/). Resolved at call time so tests (and
# env changes) take effect without a reimport.
DEFAULT_PROPOSALS_DIR = "/home/chuck/homelab/proposals"


def _proposals_dir(override: Optional[Path] = None) -> Path:
    if override is not None:
        return Path(override)
    raw = (os.environ.get("MEMORY_DREAMER_PROPOSALS_DIR") or "").strip()
    return Path(raw or DEFAULT_PROPOSALS_DIR)

MAX_PROPOSALS_PER_RUN = 5

# Record vocabulary (proposals/ lifecycle conventions).
PROPOSAL_TYPE = "harness-behavior"
STATUS_OPEN = "open"
SOURCE_TAG = "memory_dreamer"

# Slug charset — same as skills/runner/proposals.py SLUG_RE.
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,127}\Z")

# Mapping from a dream finding to a suggestion key/tier. Findings that
# are harness-flavored carry ``propose_only: True`` + a
# ``harness_implication`` string (set in dreaming.py); the key picks the
# dedupe identity + the proposals/ priority bucket:
#   capture-coverage  → tier3 (backlog: capture-path investigation)
#   dedupe-detection  → tier2 (focused session: policy code review)
_FINDING_MAP = {
    ("gap", "thin_corpus"): ("capture-coverage", 3),
    ("gap", "no_private_corpus"): ("capture-coverage", 3),
    ("duplication", "supersede_stem"): ("dedupe-detection", 2),
    ("duplication", "snapshot_restatement"): ("dedupe-detection", 2),
}


def _slugify(value: str) -> str:
    """kebab-case slug (same discipline as harness_reflection)."""
    s = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return s[:64]


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


# ── Suggestion collection ────────────────────────────────────────────
def findings_to_suggestions(report: Any) -> List[Dict[str, Any]]:
    """Convert harness-flavored dream findings into suggestion dicts.

    Only findings tagged ``propose_only: True`` (harness flavor) are
    converted — flag-only findings (staleness, token-overlap duplicates,
    consent denials) never become proposals. Findings sharing a key are
    merged (evidence unioned) so one run yields at most one proposal per
    key.
    """
    findings = list(getattr(report, "findings", []) or [])
    generated_at = str(getattr(report, "generated_at", "") or "")
    user = str(getattr(report, "user_id", "") or "")
    # Synthetic evidence ref so every proposal carries >=1 evidence link
    # even when the underlying finding cites no memory ids (capture gaps).
    fallback_ref = f"dreamer-report:{user}:{generated_at}" if user and generated_at else ""
    merged: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for f in findings:
        if not isinstance(f, dict) or not f.get("propose_only"):
            continue
        ftype = str(f.get("type") or "")
        signal = str(f.get("gap") or f.get("signal") or "")
        mapped = _FINDING_MAP.get((ftype, signal))
        if mapped is None:
            # Harness-flavored but unmapped: still propose, keyed by
            # type+signal so nothing is silently dropped.
            key = _slugify(f"{ftype}-{signal}") or "unmapped"
            tier = 2
        else:
            key, tier = mapped
        evidence = [str(e) for e in (f.get("evidence") or []) if str(e)]
        if not evidence and fallback_ref:
            evidence = [fallback_ref]
        if key not in merged:
            merged[key] = {
                "key": key,
                "type": PROPOSAL_TYPE,
                "tier": tier,
                "title": _title_for(key, f),
                "what": _what_for(key),
                "rationale": (
                    str(f.get("harness_implication") or "").strip()
                    or str(f.get("detail") or "").strip()
                    or f"harness-flavored dream finding ({ftype}/{signal})"
                ),
                "risk": _risk_for(key),
                "evidence": list(evidence),
                "scope": str(f.get("scope") or "personal"),
                "source": SOURCE_TAG,
                "finding_refs": [f"{ftype}/{signal}"],
            }
            order.append(key)
        else:
            m = merged[key]
            for e in evidence:
                if e not in m["evidence"]:
                    m["evidence"].append(e)
            ref = f"{ftype}/{signal}"
            if ref not in m["finding_refs"]:
                m["finding_refs"].append(ref)
    suggestions = [merged[k] for k in order]
    # External suggestions (e.g. profile auto-learn) append after.
    return suggestions


def _title_for(key: str, finding: Dict[str, Any]) -> str:
    base = {
        "capture-coverage": "dreamer: investigate memory capture coverage gap",
        "dedupe-detection": "dreamer: review write-time dedupe detection gap",
    }.get(key)
    if base:
        return base
    return f"dreamer: review harness-flavored finding ({key})"


def _what_for(key: str) -> str:
    return {
        "capture-coverage": (
            "Investigate why this user's corpus is thin/empty (client "
            "capture path, session-sync enrollment, gateway capture — "
            "memory_todo G13 / harness_todo P2-3). Any capture change is "
            "a human-approved change; this proposal records the evidence."
        ),
        "dedupe-detection": (
            "Review the write-time dedupe/supersede detection "
            "(skills/runner/memory/policy.py: is_supersede / "
            "snapshot_is_restatement) — the dream pass found stored pairs "
            "the write-time guard should have caught. Any policy change "
            "is propose-only until a human applies it."
        ),
    }.get(key, "Review the finding cited in the evidence and decide on a "
                    "harness/behavior change (propose-only until applied "
                    "by a human).")


def _risk_for(key: str) -> str:
    return (
        "Low risk: this is a record only — nothing is applied by the "
        "dreamer. Rollback = dismiss the proposal (cli/proposals.sh "
        "dismiss). A later human-applied change carries its own risk "
        "assessment."
    )


# ── Proposal record + rendering ──────────────────────────────────────
def build_proposal(user_id: str, suggestion: Dict[str, Any],
                   date_str: str, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Build one proposal record (dict) from a suggestion. None when invalid.

    Validation: safe slug, non-empty rationale, >=1 evidence ref, tier
    in 1..3. The record status is ALWAYS ``open`` — this function has no
    code path to any other status.
    """
    now = now or _now_utc()
    date_str = date_str or now.strftime("%Y-%m-%d")
    key = _slugify(suggestion.get("key") or "")
    if not key:
        return None
    tier = suggestion.get("tier")
    try:
        tier = int(tier) if tier is not None else 2
    except (TypeError, ValueError):
        tier = 2
    if tier not in (1, 2, 3):
        tier = 2
    user = _slugify(user_id) or "unknown"
    stamp = now.strftime("%Y%m%d")
    slug = f"tier{tier}-dreamer-{key}-{user}-{stamp}"
    if not SLUG_RE.match(slug):
        return None
    evidence = [str(e) for e in (suggestion.get("evidence") or []) if str(e).strip()]
    if not evidence:
        return None  # every proposal carries evidence — no exceptions
    rationale = str(suggestion.get("rationale") or "").strip()
    if not rationale:
        return None
    return {
        "slug": slug,
        "filename": f"{date_str}-{slug}.md",
        "title": str(suggestion.get("title") or slug).strip()[:512],
        "type": str(suggestion.get("type") or PROPOSAL_TYPE),
        "rationale": rationale,
        "what": str(suggestion.get("what") or "").strip(),
        "risk": str(suggestion.get("risk") or "").strip(),
        "evidence": evidence,
        "scope": str(suggestion.get("scope") or "personal"),
        "tier": tier,
        "status": STATUS_OPEN,  # hard-coded: propose-only
        "target_user": user_id,
        "source": str(suggestion.get("source") or SOURCE_TAG),
        "created_at": now.isoformat(),
        "files": [],  # dreamer proposals propose investigation/review;
                      # a human applies the outcome — file list decided then
    }


def render_proposal_markdown(date_str: str, prop: Dict[str, Any]) -> str:
    """Render one proposal file (harness_reflection layout + dreamer fields)."""
    lines = [
        f"# {prop['title']}",
        "",
        f"- slug: {prop['slug']}",
        f"- date: {date_str}",
        f"- status: {prop['status']}",
        f"- type: {prop['type']}",
        f"- tier: {prop['tier']}",
        f"- source: {prop['source']} (memory dreaming loop — propose-only)",
        f"- target user: {prop['target_user']}",
        f"- scope: {prop['scope']}",
        "",
        "## What",
        prop["what"] or "(see rationale)",
        "",
        "## Why (rationale + evidence)",
        prop["rationale"],
        "",
        "Evidence refs:",
    ]
    lines += [f"- {r}" for r in prop["evidence"]]
    lines += [
        "",
        "## Risk + rollback",
        prop["risk"] or "See rationale; nothing is applied by the dreamer.",
        "",
        "## Files touched",
    ]
    files = prop.get("files") or []
    lines += [f"- {f}" for f in files] if files else ["- (decided at apply time by a human)"]
    lines += [
        "",
        "---",
        "_Proposed by the memory dreaming loop (propose-only, TODO 4). "
        "The dreamer NEVER applies proposals — review with "
        "`cli/proposals.sh`; applying is a human decision._",
        "",
    ]
    return "\n".join(lines)


# ── Emission (the ONLY entry point other code should call) ───────────
def _open_proposals_from_disk(base: Path) -> List[dict]:
    """Read open proposal files for cross-day, read-only dedupe."""
    out: List[dict] = []
    try:
        if not base.is_dir():
            return out
        for path in sorted(base.glob("*.md")):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001 - best-effort dedupe input
                continue
            lines = text.splitlines()
            status_line = next(
                (line for line in lines if line.startswith("- status:")), ""
            )
            slug_line = next(
                (line for line in lines if line.startswith("- slug:")), ""
            )
            if not status_line or not slug_line:
                continue
            if status_line.split(":", 1)[1].strip() != STATUS_OPEN:
                continue
            slug = slug_line.split(":", 1)[1].strip()
            if not slug:
                continue
            title = next(
                (line[2:].strip() for line in lines if line.startswith("# ")), ""
            )
            evidence: List[str] = []
            if "Evidence refs:" in text:
                section = text.split("Evidence refs:", 1)[1].split("\n## ", 1)[0]
                evidence = [
                    line.strip()[2:].strip()
                    for line in section.splitlines()
                    if line.strip().startswith("- ")
                ]
            out.append({
                "slug": slug,
                "title": title,
                "evidence": evidence,
                "status": STATUS_OPEN,
            })
    except Exception as exc:  # noqa: BLE001 - dedupe must not break emission
        logger.warning("proposal_bridge: open-proposal disk scan failed: %s", exc)
    return out


def _collect_open_proposals(base: Path) -> List[dict]:
    """Return open proposals from the DB, with a disk fallback/merge.

    This is read-only. The DB is authoritative when available; disk rows
    fill gaps and provide file-only mode. A fake/legacy proposals module
    without ``list_proposals`` simply uses the disk fallback.
    """
    disk = _open_proposals_from_disk(base)
    try:
        import proposals  # lazy: runner module

        lister = getattr(proposals, "list_proposals", None)
        if not callable(lister):
            return disk
        rows = lister(status=STATUS_OPEN, limit=200) or []
    except Exception as exc:  # noqa: BLE001 - file-only mode remains usable
        logger.info("proposal_bridge: open-proposal query unavailable: %s", exc)
        return disk

    # Merge by slug so a DB row without evidence can still benefit from the
    # corresponding markdown file's evidence refs.
    merged: Dict[str, dict] = {}
    for row in list(rows) + disk:
        if not isinstance(row, dict):
            continue
        slug = str(row.get("slug") or "").strip()
        if not slug:
            continue
        current = merged.setdefault(slug, {"slug": slug, "evidence": []})
        for key in ("title", "status"):
            if row.get(key) and not current.get(key):
                current[key] = row[key]
        current["evidence"] = list(dict.fromkeys(
            list(current.get("evidence") or []) + list(row.get("evidence") or [])
        ))
    return list(merged.values())


def _duplicate_proposal(prop: dict, open_proposals: List[dict],
                        path: Optional[Path] = None) -> tuple:
    """Return ``(is_duplicate, reason)`` for an active open proposal.

    Exact slugs and substantial evidence overlap (at least half of each
    ref set, with at least one shared ref) identify the same finding across
    dates. A missing markdown file for an existing DB slug is allowed to be
    repaired rather than suppressed.
    """
    slug = str(prop.get("slug") or "").strip().lower()
    new_refs = {
        str(ref).strip() for ref in (prop.get("evidence") or [])
        if str(ref or "").strip()
    }
    for old in open_proposals:
        old_slug = str(old.get("slug") or "").strip().lower()
        if slug and slug == old_slug:
            if path is not None and not path.exists():
                continue
            return True, f"slug already open: {old_slug}"
        old_refs = {
            str(ref).strip() for ref in (old.get("evidence") or [])
            if str(ref or "").strip()
        }
        if new_refs and old_refs:
            overlap = len(new_refs & old_refs)
            if (overlap >= 1 and overlap * 2 >= len(new_refs)
                    and overlap * 2 >= len(old_refs)):
                return True, f"evidence already open in {old_slug}"
    return False, ""


def emit_from_report(report: Any,
                     user_id: Optional[str] = None,
                     suggestions: Optional[List[Dict[str, Any]]] = None,
                     proposals_dir: Optional[Path] = None,
                     now: Optional[datetime] = None,
                     persist: bool = True) -> Dict[str, Any]:
    """Emit proposal records (open) for the report's harness-flavored findings.

    ``suggestions`` may carry extra suggestion dicts from other dreamer
    components (e.g. the profile auto-learn pass). Returns a result dict:
    ``{new: [...], skipped: [...], db: bool, errors: [...]}``. Best-effort:
    a write/DB failure is recorded, never raised (the dream pass itself
    already succeeded).
    """
    now = now or _now_utc()
    user_id = str(user_id or getattr(report, "user_id", "") or "").strip().lower()
    date_str = now.strftime("%Y-%m-%d")
    result: Dict[str, Any] = {"new": [], "skipped": [], "db": False, "errors": []}

    # Kill switch (config.dreamer_proposals_enabled / env).
    if (os.environ.get("MEMORY_DREAMER_PROPOSALS_ENABLED", "true").strip().lower()
            in ("0", "false", "no", "off")):
        result["skipped"].append("MEMORY_DREAMER_PROPOSALS_ENABLED=false — no proposals emitted")
        return result

    all_suggestions = findings_to_suggestions(report)
    for s in (suggestions or []):
        if isinstance(s, dict) and s.get("key"):
            all_suggestions.append(dict(s))

    base = _proposals_dir(proposals_dir)
    if not persist:
        result["skipped"].append("persist disabled — no proposals emitted")
        return result
    if not all_suggestions:
        return result

    open_proposals = _collect_open_proposals(base)
    capped = all_suggestions[:MAX_PROPOSALS_PER_RUN]
    if len(all_suggestions) > MAX_PROPOSALS_PER_RUN:
        result["skipped"].append(
            f"cap {MAX_PROPOSALS_PER_RUN}/run reached "
            f"({len(all_suggestions)} candidates)"
        )

    seen_keys = set()
    for s in capped:
        key = _slugify(s.get("key") or "")
        if not key:
            result["skipped"].append("suggestion without a usable key")
            continue
        if key in seen_keys:
            continue
        seen_keys.add(key)
        prop = build_proposal(user_id, s, date_str, now=now)
        if prop is None:
            result["skipped"].append(f"{key or '?'}: invalid suggestion "
                                     "(unsafe slug / no rationale / no evidence)")
            continue
        path = base / prop["filename"]
        if path.exists():
            # Same-day re-run: idempotent — never duplicate a proposal.
            result["skipped"].append(f"{prop['slug']}: proposal file already exists")
            continue
        duplicate, reason = _duplicate_proposal(prop, open_proposals, path=path)
        if duplicate:
            result["skipped"].append(f"{prop['slug']}: {reason}")
            continue

        # (a) file in the repo (best-effort; the file is the source of truth)
        path_written = None
        try:
            base.mkdir(parents=True, exist_ok=True)
            path.write_text(render_proposal_markdown(date_str, prop), encoding="utf-8")
            path_written = str(path)
            open_proposals.append(prop)
        except Exception as exc:  # noqa: BLE001 - file failure is non-fatal
            logger.warning("proposal_bridge: file write failed: %s — fix: "
                           "check the proposals dir is writable", exc)
            result["errors"].append(f"file write failed: {exc}")
        # (b) row in the proposals table (best-effort; INSERT IGNORE on slug).
        #     Status is ALWAYS "open" — this call site has no path to any
        #     other status, and transition() is never called from here.
        db_ok = False
        try:
            import proposals  # lazy: runner module (proposals.py at /app)

            db_ok = bool(proposals.insert(
                prop["slug"], prop["title"], prop["evidence"],
                prop.get("files") or [], status=STATUS_OPEN,
                created_at=prop["created_at"],
            ))
        except Exception as exc:  # noqa: BLE001 - index down => file-only mode
            logger.warning("proposal_bridge: DB insert failed (file-only "
                           "mode): %s — fix: file-only mode still works; "
                           "check the proposals table", exc)
        result["db"] = result["db"] or db_ok
        result["new"].append({
            "slug": prop["slug"],
            "title": prop["title"],
            "type": prop["type"],
            "rationale": prop["rationale"],
            "tier": prop["tier"],
            "status": prop["status"],
            "evidence": prop["evidence"],
            "scope": prop["scope"],
            "path": path_written,
            "db": db_ok,
        })
        logger.info("proposal_bridge: emitted open proposal %s (db=%s)",
                    prop["slug"], db_ok)
    return result
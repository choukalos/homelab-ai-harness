#!/usr/bin/env python3
"""Harness change proposals (Phase 3) — proposals table + gauge metrics.

The ``harness_reflection`` skill (Tier 1, PROPPOSE ONLY) stores each
harness change proposal as:

  - a markdown file ``proposals/YYYY-MM-DD-<slug>.md`` in the homelab repo
    (written by the skill itself; the repo is mounted read-only except
    for the ``proposals/`` subdir, so the kernel enforces the
    "no file outside proposals/ modified" rule), and
  - a row in the ``proposals`` MySQL table (homelab DB) — this module.

Statuses: ``open -> accepted | dismissed -> applied``. Transitions are
done by Chuck via ``cli/proposals.sh`` (or the admin REST endpoints in
``main.py``) — the reflection skill NEVER transitions a proposal, it only
creates ``open`` rows (propose-only, Tier 1; applying is Tier 2 and
requires a human).

Best-effort MySQL, following the durable job index / session_ingests
pattern in ``main.py`` / ``sessions.py``: if MySQL is unreachable the
module degrades to no-ops and never crashes the runner (the proposal
file on disk remains the source of truth).

Metrics: ``proposals_total{status}`` gauge in the dependency-free
Prometheus text format (appended to ``/metrics``). The gauge is
refreshed from the table at startup and after every in-process mutation
(the skill and the admin endpoints run in this same process).

Pure stdlib (pymysql imported lazily) so it is unit-testable on the host
without the runner's dependencies.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("skill_runner.proposals")

# ---------------------------------------------------------------------------
# MySQL index (proposals)
# ---------------------------------------------------------------------------
# Same connection pattern + env vars as the durable job index in main.py
# (MYSQL_DB_HOST / AI_DB_USER / AI_DB_PASS / AI_DB_NAME). The `ai` user has
# ALL PRIVILEGES on homelab.* so the table is auto-created if missing.
_TABLE = "proposals"
_DB_AVAILABLE = False
_DB_LOCK = threading.Lock()
# Serializes the file+DB lifecycle operations performed by the remote API.
# The DB lock remains responsible for individual SQL operations.
_STATE_LOCK = threading.RLock()

# Self-healing reprobe (2026-11-30): a transient MySQL failure at startup
# used to latch _DB_AVAILABLE=False for the process lifetime — the weekly
# reflection run then silently skipped the DB row while still writing the
# proposal file (two-place drift). While degraded, the DB-facing entry
# points re-probe at most once per _REPROBE_INTERVAL_S.
_REPROBE_INTERVAL_S = 60.0
_last_reprobe_at = 0.0  # time.monotonic()

# Status lifecycle (propose-only: the skill creates `open` rows; humans
# drive the rest via cli/proposals.sh / the admin endpoints).
STATUSES = ("open", "accepted", "dismissed", "applied")
# Allowed transitions (single-step; a proposal is never silently reopened).
_TRANSITIONS = {
    "open": ("accepted", "dismissed"),
    "accepted": ("applied",),
    # dismissed / applied are terminal
}

# slug goes into a file name (proposals/YYYY-MM-DD-<slug>.md) — safe
# kebab charset only. ``\Z`` (not ``$``) so a trailing newline can never
# sneak through.
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,127}\Z")


class ProposalsUnavailable(RuntimeError):
    """The proposals MySQL index is unavailable (degraded mode)."""


class ProposalValidationError(ValueError):
    """A remote proposal payload violates the proposal contract."""


class ProposalStateError(RuntimeError):
    """Markdown and MySQL proposal state cannot be updated safely."""


def available() -> bool:
    """True when the MySQL index is reachable (degraded mode otherwise).

    Self-healing (2026-11-30): a degraded latch is re-probed by the
    DB-facing entry points (``_maybe_reprobe``), so this reflects the
    latest probe, not just the startup attempt.
    """
    return _DB_AVAILABLE


def _maybe_reprobe() -> None:
    """Self-heal the degraded latch (2026-11-30).

    Called by every DB-facing entry point while ``_DB_AVAILABLE`` is
    False: re-probe at most once per ``_REPROBE_INTERVAL_S`` so a truly
    down DB is never hammered (and never blocks a caller for long — the
    reprobe uses a single attempt). ``init_db`` is idempotent and
    re-seeds the gauge on recovery.
    """
    global _last_reprobe_at
    if _DB_AVAILABLE:
        return
    with _DB_LOCK:  # check + stamp only — init_db takes the lock itself
        now = time.monotonic()
        if now - _last_reprobe_at < _REPROBE_INTERVAL_S:
            return
        _last_reprobe_at = now
    logger.info("proposals: index degraded — re-probing MySQL")
    init_db(attempts=1)


def _db_conn():
    """Open a short-lived MySQL connection for the proposals index."""
    import pymysql  # lazy: main.py imports on the host without pymysql

    return pymysql.connect(
        host=os.environ.get("MYSQL_DB_HOST", "thor.local"),
        port=int(os.environ.get("MYSQL_DB_PORT", "3306")),
        user=os.environ.get("AI_DB_USER", ""),
        password=os.environ.get("AI_DB_PASS", ""),
        database=os.environ.get("AI_DB_NAME", "homelab"),
        charset="utf8mb4",
        connect_timeout=5,
        read_timeout=10,
        write_timeout=10,
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _close_db(conn) -> None:
    """Close without masking a committed write with a secondary close error."""
    try:
        conn.close()
    except Exception as exc:  # noqa: BLE001 - close is best-effort cleanup
        logger.warning("Proposals DB connection close failed: %s", exc)


def init_db(attempts: int = 3) -> None:
    """Initialise the proposals index (idempotent). Non-fatal on failure.

    Retries ``attempts`` times (2 s backoff) before latching degraded —
    the common failure is MySQL still coming up at container start. The
    self-healing reprobe (``_maybe_reprobe``) calls with attempts=1 so a
    truly-down DB never blocks a caller for long.
    """
    global _DB_AVAILABLE
    n = max(1, int(attempts))
    ok = False
    last_exc: Optional[Exception] = None
    for attempt in range(n):
        try:
            with _DB_LOCK:
                conn = _db_conn()
                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            f"""
                            CREATE TABLE IF NOT EXISTS {_TABLE} (
                                id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                                slug        VARCHAR(192) NOT NULL,
                                title       VARCHAR(512) NOT NULL,
                                evidence    JSON,
                                target_files JSON,
                                status      VARCHAR(32) NOT NULL DEFAULT 'open',
                                created_at  VARCHAR(64) NOT NULL,
                                reviewed_at VARCHAR(64),
                                PRIMARY KEY (id),
                                UNIQUE KEY uq_slug (slug),
                                KEY idx_status (status)
                            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
                            """
                        )
                    conn.commit()
                finally:
                    _close_db(conn)
            ok = True
            break
        except Exception as exc:  # noqa: BLE001 - index must never break startup
            last_exc = exc
            if attempt + 1 < n:
                time.sleep(2.0)
    if ok:
        _DB_AVAILABLE = True
        logger.info(
            "Proposals index ready (MySQL %s.%s)",
            os.environ.get("AI_DB_NAME", "homelab"),
            _TABLE,
        )
    else:
        _DB_AVAILABLE = False
        logger.warning(
            "Proposals index unavailable (MySQL %s: %s); proposals are still "
            "written as files (file-only mode).",
            os.environ.get("AI_DB_NAME", "homelab"),
            last_exc,
        )
    # Seed the gauge from the table (best-effort; no-op when DB is down).
    refresh_counts()


def _row_to_dict(row: tuple) -> Dict[str, Any]:
    """(slug, title, evidence, target_files, status, created_at, reviewed_at) -> dict."""
    def _json(value: Any) -> Any:
        if isinstance(value, (dict, list)):
            return value
        if isinstance(value, (str, bytes)):
            try:
                return json.loads(value)
            except Exception:  # noqa: BLE001 - keep raw string on bad JSON
                return value
        return value

    return {
        "slug": row[0],
        "title": row[1],
        "evidence": _json(row[2]),
        "target_files": _json(row[3]),
        "status": row[4],
        "created_at": row[5],
        "reviewed_at": row[6],
    }


def insert(
    slug: str,
    title: str,
    evidence: List[Any],
    target_files: List[str],
    status: str = "open",
    created_at: Optional[str] = None,
) -> bool:
    """Insert a proposal row (no-op when the index is unavailable).

    Idempotent on slug (INSERT IGNORE): the reflection skill dedups
    against open proposals before calling this, and a re-run on the same
    day must never create a second row for the same slug. Returns True
    when the row exists after the call (inserted or pre-existing),
    False on failure / unavailable index.
    """
    _maybe_reprobe()
    if not _DB_AVAILABLE:
        return False
    if not SLUG_RE.match(slug or ""):
        logger.warning("proposals.insert: refusing unsafe slug %r — fix: "
                       "use a lowercase slug matching the slug pattern",
                       slug)
        return False
    if status not in STATUSES:
        status = "open"
    try:
        with _DB_LOCK:
            conn = _db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        f"""
                        INSERT IGNORE INTO {_TABLE}
                            (slug, title, evidence, target_files, status,
                             created_at, reviewed_at)
                        VALUES (%s, %s, %s, %s, %s, %s, NULL)
                        """,
                        (
                            slug,
                            title[:512],
                            json.dumps(evidence or [], default=str),
                            json.dumps(target_files or [], default=str),
                            status,
                            created_at or _now_iso(),
                        ),
                    )
                conn.commit()
            finally:
                _close_db(conn)
        refresh_counts()
        return True
    except Exception as exc:  # noqa: BLE001 - indexing must never fail a proposal
        logger.warning("Failed to insert proposal %s: %s — fix: check the "
                       "proposals table is writable (docker logs skill-runner)",
                       slug, exc)
        return False


def list_proposals(status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    """List proposal rows, newest first. ``status`` filters (one of the 4).

    Named ``list_proposals`` (not ``list``) on purpose: a module-level
    ``def list`` shadows the builtin ``list`` in this module's globals,
    which breaks ``isinstance(value, (dict, list))`` inside
    ``_row_to_dict`` ("isinstance() arg 2 must be a type...") whenever a
    real row is converted. Same naming convention as sessions.list_ingests.

    Raises ProposalsUnavailable when MySQL is down (callers surface a
    503 / degrade to file-only).
    """
    _maybe_reprobe()
    if not _DB_AVAILABLE:
        raise ProposalsUnavailable("proposals index unavailable (MySQL) — "
                                   "fix: check MySQL connectivity (docker "
                                   "logs skill-runner)")
    limit = max(1, min(int(limit), 200))
    sql = (
        f"SELECT slug, title, evidence, target_files, status, created_at, "
        f"reviewed_at FROM {_TABLE}"
    )
    args: List[Any] = []
    if status:
        sql += " WHERE status = %s"
        args.append(status)
    sql += " ORDER BY created_at DESC, id DESC LIMIT %s"
    args.append(limit)
    with _DB_LOCK:
        conn = _db_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, args)
                rows = cur.fetchall()
        finally:
            _close_db(conn)
    return [_row_to_dict(r) for r in rows]


def get(slug: str) -> Optional[Dict[str, Any]]:
    """Fetch one proposal by slug.

    Returns the row, or None when the slug is missing / unsafe.
    Raises ProposalsUnavailable when the index is unavailable (the admin
    endpoint surfaces 503 — "index unavailable" must not masquerade as
    "not found").
    """
    _maybe_reprobe()
    if not _DB_AVAILABLE:
        raise ProposalsUnavailable("proposals index unavailable (MySQL) — "
                                   "fix: check MySQL connectivity (docker "
                                   "logs skill-runner)")
    if not SLUG_RE.match(slug or ""):
        return None
    with _DB_LOCK:
        conn = _db_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT slug, title, evidence, target_files, status,
                           created_at, reviewed_at
                    FROM {_TABLE} WHERE slug = %s LIMIT 1
                    """,
                    (slug,),
                )
                row = cur.fetchone()
        finally:
            _close_db(conn)
    return _row_to_dict(row) if row else None


def transition(slug: str, new_status: str) -> Optional[Dict[str, Any]]:
    """Apply a status transition (human-driven, via CLI / admin endpoint).

    Allowed: open -> accepted | dismissed; accepted -> applied.
    Returns the updated row, or None when the slug is unknown or the
    transition is invalid (terminal / backwards). Raises
    ProposalsUnavailable when the index is unavailable (the admin endpoint
    surfaces 503 — a DB-down must not masquerade as "not allowed"). Sets
    ``reviewed_at`` on the transition.
    """
    _maybe_reprobe()
    if new_status not in STATUSES:
        return None
    if not _DB_AVAILABLE:
        raise ProposalsUnavailable("proposals index unavailable (MySQL) — "
                                   "fix: check MySQL connectivity (docker "
                                   "logs skill-runner)")
    row = get(slug)
    if row is None:
        return None
    if new_status not in _TRANSITIONS.get(row["status"], ()):
        logger.warning(
            "proposals.transition: %s -> %s not allowed (current status %s)",
            slug,
            new_status,
            row["status"],
        )
        return None
    updated = _update_status(slug, new_status, row["status"], _now_iso())
    if not updated:
        return None
    refresh_counts()
    return get(slug)


# ---------------------------------------------------------------------------
# Remote lifecycle + Markdown synchronization
# ---------------------------------------------------------------------------
# The runner container mounts the homelab repo read-only and mounts only
# proposals/ read-write. Keep all file operations below that boundary. The
# file-first/compensation order is intentional: a failed DB write must not
# leave a new Markdown record behind, and a failed file write must not leave
# a DB-only transition behind. The drift checker remains the final detector
# for a process crash between the two writes (filesystems and MySQL cannot
# provide one distributed transaction).

_DEFAULT_PROPOSALS_DIR = "/home/chuck/homelab/proposals"
_STATUS_LINE_RE = re.compile(r"(?m)^(\s*-\s+status:\s*).*$")
_SLUG_LINE_RE = re.compile(r"(?m)^\s*-\s+slug:\s*([^\s]+)")
_DATE_LINE_RE = re.compile(r"(?m)^\s*-\s+date:\s*([^\s]+)\s*$")
_METADATA_LINE_RE = re.compile(
    r"(?m)^\s*(?:-\s+(?:slug|status|date|tier|target user|source|applied|reviewed)\s*:"
    r"|#{1,6}\s+(?:Applied|Reviewed)\b)"
)


def _proposals_root() -> Path:
    """Return the confined proposals root, rejecting symlinked roots."""
    root = Path(os.environ.get("PROPOSALS_DIR", _DEFAULT_PROPOSALS_DIR))
    if root.is_symlink():
        raise ProposalStateError("Proposals directory must not be a symlink")
    root = root.resolve()
    archive = root / "archive"
    if archive.is_symlink():
        raise ProposalStateError("Proposals archive must not be a symlink")
    return root


def _proposal_files() -> List[Tuple[str, Path, str]]:
    """Read slugged Markdown records without following symlinks."""
    root = _proposals_root()
    found: List[Tuple[str, Path, str]] = []
    for directory in (root, root / "archive"):
        if not directory.exists():
            continue
        if directory.is_symlink() or not directory.is_dir():
            raise ProposalStateError("Proposals directory/archive is not a real directory")
        for path in directory.glob("*.md"):
            if path.name == "README.md":
                continue
            if path.is_symlink() or not path.is_file():
                raise ProposalStateError(f"Unsafe proposal file: {path.name}")
            try:
                text = path.read_text(encoding="utf-8")
            except OSError as exc:
                raise ProposalStateError(f"Cannot read proposal file {path.name}") from exc
            match = _SLUG_LINE_RE.search(text)
            if match:
                found.append((match.group(1), path, text))
    return found


def _find_proposal_file(slug: str) -> Tuple[Optional[Path], Optional[str]]:
    matches = [item for item in _proposal_files() if item[0] == slug]
    if len(matches) > 1:
        raise ProposalStateError(f"Multiple Markdown records exist for slug {slug!r}")
    if not matches:
        return None, None
    _, path, text = matches[0]
    return path, text


def _validate_slug(slug: str) -> None:
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ProposalValidationError(
            "Slug must match [a-z0-9][a-z0-9-]{0,127}"
        )


def _validate_text(label: str, value: str, *, allow_multiline: bool = True) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ProposalValidationError(f"{label} is required")
    if "\r" in value:
        raise ProposalValidationError(f"{label} must use LF newlines")
    if not allow_multiline and "\n" in value:
        raise ProposalValidationError(f"{label} must be a single line")
    if _METADATA_LINE_RE.search(value):
        raise ProposalValidationError(
            f"{label} may not contain proposal lifecycle metadata lines"
        )


def _validate_target_files(target_files: List[str]) -> None:
    for value in target_files:
        _validate_text("target file", value, allow_multiline=False)
        if "\x00" in value:
            raise ProposalValidationError("Target files must be non-empty repo-relative paths")
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or "\\" in value:
            raise ProposalValidationError(
                f"Target file must be repo-relative and confinement-safe: {value!r}"
            )
        if ".env" in path.parts or path.name.startswith(".env."):
            raise ProposalValidationError("Target files may not reference .env files")


def _render_remote_proposal(
    *,
    slug: str,
    title: str,
    what: str,
    why: str,
    risk: str,
    evaluation: str,
    prediction: str,
    evidence: List[Any],
    target_files: List[str],
    tier: int,
    date_str: str,
) -> str:
    """Render the same human-readable sections used by reflection."""
    lines = [
        f"# {title.strip()}",
        "",
        f"- slug: {slug}",
        f"- date: {date_str}",
        "- status: open",
        f"- tier: {tier}",
        "- target user: chuck",
        "- source: mcp_harness",
        "",
        "## What",
        what.strip(),
        "",
        "## Why (evidence)",
        why.strip(),
        "",
        "Evidence refs:",
    ]
    lines += [f"- {ref}" for ref in evidence]
    lines += [
        "",
        "## Prediction (falsifiable — checked next cycle)",
        prediction.strip(),
        "",
        "## Risk + rollback",
        risk.strip(),
        "",
        "## Eval",
        evaluation.strip(),
        "",
        "## Files touched",
    ]
    lines += [f"- {path}" for path in target_files] or ["- None declared"]
    lines += [
        "",
        "---",
        "_Created through mcp_harness. Review with `cli/proposals.sh`; "
        "applying is a human decision._",
        "",
    ]
    return "\n".join(lines)


def _atomic_write(path: Path, text: str) -> None:
    """Write a proposal file atomically within its parent directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def _file_status(text: str) -> Optional[str]:
    match = _STATUS_LINE_RE.search(text)
    if not match:
        return None
    # The drift checker uses the first token so annotations are allowed.
    value = text[match.start():].splitlines()[0].split(":", 1)[1].strip()
    return value.split()[0] if value else None


def _ensure_matching_state(row: Dict[str, Any], path: Path, text: str) -> None:
    """Refuse to bless an already-drifted file/row pair."""
    status = row.get("status")
    if _file_status(text) != status:
        raise ProposalStateError(f"Markdown/MySQL status drift for slug {row.get('slug')!r}")
    in_archive = path.parent == _proposals_root() / "archive"
    if status in ("dismissed", "applied") and not in_archive:
        raise ProposalStateError(f"Closed proposal is not archived: {row.get('slug')!r}")
    if status in ("open", "accepted") and in_archive:
        raise ProposalStateError(f"Active proposal is archived: {row.get('slug')!r}")


def _discard_new_file(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise ProposalStateError(f"Could not roll back proposal file {path.name}") from exc


def create_remote(
    *,
    slug: str,
    title: str,
    what: str,
    why: str,
    risk: str,
    evaluation: str,
    prediction: str,
    evidence: Optional[List[Any]] = None,
    target_files: Optional[List[str]] = None,
    tier: int = 2,
) -> Dict[str, Any]:
    """Create an open proposal in Markdown + MySQL, idempotently by slug.

    There is deliberately no ``status`` argument: remote callers can create
    records but cannot choose accepted/dismissed/applied.
    """
    _validate_slug(slug)
    required = {
        "title": title,
        "what": what,
        "why": why,
        "risk": risk,
        "evaluation": evaluation,
        "prediction": prediction,
    }
    for label, value in required.items():
        _validate_text(label, value, allow_multiline=(label != "title"))
    if len(title) > 512:
        raise ProposalValidationError("title is limited to 512 characters")
    if tier not in (1, 2, 3):
        raise ProposalValidationError("tier must be 1, 2, or 3")
    evidence = list(evidence or [])
    target_files = list(target_files or [])
    for ref in evidence:
        _validate_text("evidence ref", ref, allow_multiline=False)
    _validate_target_files(target_files)
    render_kwargs = {
        "slug": slug,
        "title": title,
        "what": what,
        "why": why,
        "risk": risk,
        "evaluation": evaluation,
        "prediction": prediction,
        "evidence": evidence,
        "target_files": target_files,
        "tier": tier,
    }

    with _STATE_LOCK:
        root = _proposals_root()
        existing_path, existing_text = _find_proposal_file(slug)
        row = get(slug)  # raises ProposalsUnavailable before any file write
        if row is not None or existing_path is not None:
            if row is None or existing_path is None or existing_text is None:
                raise ProposalStateError(
                    f"Proposal {slug!r} is missing its Markdown or MySQL half"
                )
            _ensure_matching_state(row, existing_path, existing_text)
            if (
                row.get("title") != title
                or row.get("evidence") != evidence
                or row.get("target_files") != target_files
            ):
                raise ProposalStateError(
                    f"Proposal slug {slug!r} already exists with different metadata"
                )
            if row.get("status") == "open":
                date_match = _DATE_LINE_RE.search(existing_text)
                if date_match is None:
                    raise ProposalStateError(
                        f"Proposal {slug!r} has no valid date metadata"
                    )
                expected_text = _render_remote_proposal(
                    **render_kwargs, date_str=date_match.group(1)
                )
                if existing_text != expected_text:
                    raise ProposalStateError(
                        f"Proposal slug {slug!r} already exists with different content"
                    )
            return {"created": False, "proposal": row}

        date_str = datetime.now(timezone.utc).date().isoformat()
        path = root / f"{date_str}-{slug}.md"
        if path.exists() or path.is_symlink():
            raise ProposalStateError(f"Proposal filename already exists: {path.name}")
        text = _render_remote_proposal(**render_kwargs, date_str=date_str)
        _atomic_write(path, text)
        indexed = False
        try:
            if not insert(
                slug,
                title,
                evidence,
                target_files,
                status="open",
                created_at=_now_iso(),
            ):
                raise ProposalsUnavailable("Proposals index could not be written")
            indexed = True
            created_row = get(slug)
            if created_row is None:
                raise ProposalStateError(f"Created proposal {slug!r} has no MySQL row")
        except Exception as exc:
            # Once INSERT has returned success, keep the file: a later read
            # error must not turn a committed DB row into a file-only record.
            # If INSERT itself failed, reconcile before deleting the file: a
            # commit-time network error can be ambiguous, and deleting the
            # Markdown would then create the opposite drift.
            if not indexed:
                try:
                    committed_row = get(slug)
                except Exception:
                    logger.error(
                        "Proposal %s insert outcome unknown; retaining Markdown for drift review",
                        slug,
                    )
                    raise exc
                if committed_row is not None:
                    raise ProposalStateError(
                        f"Proposal {slug!r} has a MySQL row after insert failure; "
                        "Markdown retained for drift review"
                    ) from exc
                _discard_new_file(path)
            raise
        return {"created": True, "proposal": created_row}


def _update_status(
    slug: str, new_status: str, expected_status: str, reviewed_at: str
) -> bool:
    """Optimistically update a DB status without touching Markdown."""
    if not _DB_AVAILABLE:
        raise ProposalsUnavailable("proposals index unavailable (MySQL)")
    with _DB_LOCK:
        conn = _db_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE {_TABLE}
                    SET status = %s, reviewed_at = %s
                    WHERE slug = %s AND status = %s
                    """,
                    (new_status, reviewed_at, slug, expected_status),
                )
                updated = cur.rowcount
            conn.commit()
        finally:
            _close_db(conn)
    return bool(updated)


def _transition_markdown(
    text: str, new_status: str, reviewed_at: str
) -> str:
    if not _STATUS_LINE_RE.search(text):
        raise ProposalStateError("Proposal Markdown has no status metadata line")
    updated = _STATUS_LINE_RE.sub(
        lambda match: f"{match.group(1)}{new_status}", text, count=1
    )
    if new_status == "applied":
        updated += (
            f"\n## Applied\n- applied: {reviewed_at}\n"
            f"- reviewed: {reviewed_at}\n"
        )
    else:
        updated += f"\n## Reviewed\n- reviewed: {reviewed_at}\n"
    return updated


def _apply_markdown_transition(path: Path, text: str, new_status: str, reviewed_at: str) -> None:
    updated = _transition_markdown(text, new_status, reviewed_at)
    if new_status not in ("dismissed", "applied"):
        try:
            _atomic_write(path, updated)
        except Exception:
            _restore_markdown_transition(path, text, new_status)
            raise
        return
    archive = _proposals_root() / "archive"
    archive.mkdir(parents=True, exist_ok=True)
    destination = archive / path.name
    if destination.exists() or destination.is_symlink():
        # No mutation has happened; do not remove a pre-existing destination
        # during error compensation.
        raise ProposalStateError(f"Archive destination already exists: {destination.name}")
    try:
        _atomic_write(destination, updated)
        path.unlink()
    except Exception:
        if path.exists():
            # The destination was absent before this operation, so it is safe
            # to remove our partial archive write.
            if destination.exists() or destination.is_symlink():
                destination.unlink()
        else:
            _restore_markdown_transition(path, text, new_status)
        raise


def _restore_markdown_transition(path: Path, text: str, new_status: str) -> None:
    """Compensate a file transition when the DB update cannot complete."""
    if new_status not in ("dismissed", "applied"):
        _atomic_write(path, text)
        return
    destination = _proposals_root() / "archive" / path.name
    if destination.exists() or destination.is_symlink():
        destination.unlink()
    if not path.exists():
        _atomic_write(path, text)


def transition_synced(slug: str, new_status: str) -> Optional[Dict[str, Any]]:
    """Transition MySQL and its Markdown record as one API operation.

    Returns None for an unknown slug or invalid lifecycle transition. A
    missing/ambiguous/drifted Markdown record raises ProposalStateError rather
    than silently producing a DB-only transition.
    """
    if new_status not in STATUSES or not SLUG_RE.fullmatch(slug or ""):
        return None
    with _STATE_LOCK:
        row = get(slug)
        if row is None or new_status not in _TRANSITIONS.get(row["status"], ()):
            return None
        path, text = _find_proposal_file(slug)
        if path is None or text is None:
            raise ProposalStateError(f"Proposal {slug!r} has no Markdown record")
        _ensure_matching_state(row, path, text)
        reviewed_at = _now_iso()
        _apply_markdown_transition(path, text, new_status, reviewed_at)
        try:
            updated = _update_status(slug, new_status, row["status"], reviewed_at)
        except Exception as exc:
            # A commit can succeed before the client sees an error. Reconcile
            # before rolling back the already-written Markdown.
            try:
                current = get(slug)
            except Exception:
                logger.error(
                    "Proposal %s transition outcome unknown; retaining Markdown for drift review",
                    slug,
                )
                raise exc
            if current is not None and current.get("status") == new_status:
                raise ProposalStateError(
                    f"Proposal {slug!r} transition outcome is uncertain; "
                    "Markdown and MySQL retained for drift review"
                ) from exc
            if current is None or current.get("status") != row["status"]:
                raise ProposalStateError(
                    f"Proposal {slug!r} changed during transition; Markdown retained "
                    "for drift review"
                ) from exc
            _restore_markdown_transition(path, text, new_status)
            raise
        if not updated:
            # A zero-row optimistic update may mean another writer won the
            # race. Do not restore over a row that already reached new_status.
            try:
                current = get(slug)
            except Exception as exc:
                logger.error(
                    "Proposal %s transition could not be reconciled; retaining Markdown",
                    slug,
                )
                raise ProposalStateError(
                    f"Proposal {slug!r} transition could not be reconciled"
                ) from exc
            if current is None or current.get("status") != row["status"]:
                raise ProposalStateError(
                    f"Proposal {slug!r} changed during transition; Markdown retained "
                    "for drift review"
                )
            _restore_markdown_transition(path, text, new_status)
            return None
        refresh_counts()
        # Avoid a second DB read after the update: a transient read failure
        # must not trigger a file rollback after MySQL has committed.
        result = dict(row)
        result["status"] = new_status
        result["reviewed_at"] = reviewed_at
        return result


# ---------------------------------------------------------------------------
# Metrics (dependency-free Prometheus text, like memory/metrics.py)
# ---------------------------------------------------------------------------

_gauge: Dict[str, float] = {}
_gauge_lock = threading.Lock()


def _set_gauge(counts: Dict[str, int]) -> None:
    with _gauge_lock:
        # Always carry all four status labels so the series is stable
        # for Grafana (a missing label would look like a scrape gap).
        for s in STATUSES:
            _gauge[s] = float(counts.get(s, 0))


def refresh_counts() -> Dict[str, int]:
    """Recompute the proposals_total{status} gauge from the table.

    Called at startup (init_db) and after every in-process mutation so
    /metrics stays accurate without a DB hit per Prometheus scrape.
    Keeps the previous gauge values when MySQL is down / the query fails.
    """
    counts: Dict[str, int] = {s: 0 for s in STATUSES}
    if not _DB_AVAILABLE:
        return counts
    try:
        with _DB_LOCK:
            conn = _db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT status, COUNT(*) FROM {_TABLE} GROUP BY status"
                    )
                    rows = cur.fetchall()
            finally:
                _close_db(conn)
        for status, n in rows:
            if status in counts:
                counts[status] = int(n)
    except Exception as exc:  # noqa: BLE001 - metrics must never raise
        logger.warning("proposals.refresh_counts failed: %s — fix: check "
                       "the proposals table is reachable", exc)
        with _gauge_lock:
            return {s: int(v) for s, v in _gauge.items()}
    _set_gauge(counts)
    return counts


def counts() -> Dict[str, int]:
    """Current gauge values (int)."""
    with _gauge_lock:
        return {s: int(_gauge.get(s, 0)) for s in STATUSES}


def exposition() -> str:
    """Render the proposals metrics (appended to /metrics)."""
    try:
        lines = [
            "# HELP proposals_total Harness change proposals by status.",
            "# TYPE proposals_total gauge",
        ]
        for s in STATUSES:
            lines.append(f'proposals_total{{status="{s}"}} {counts().get(s, 0):g}')
        return "\n".join(lines) + "\n"
    except Exception:  # noqa: BLE001 - metrics must never raise
        return "# proposals metrics unavailable\n"


def reset_for_tests() -> None:
    """Test hook: drop the gauge + DB-availability flag + reprobe throttle."""
    global _DB_AVAILABLE, _last_reprobe_at
    with _gauge_lock:
        _gauge.clear()
    _DB_AVAILABLE = False
    _last_reprobe_at = 0.0
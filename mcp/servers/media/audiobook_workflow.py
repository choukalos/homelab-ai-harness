"""Owner-scoped, crash-recoverable audiobook staging and submission workflow.

This module is used by the Filebridge edge.  Matrix remains the only OCR,
ingestion, and TTS worker.  The journal contains recovery metadata only: raw
Matrix paths, book text, prompts, and upstream payloads are never returned to
callers and are not written to public state or logs.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timezone

from audiobook_pipeline_client import MEDIA_JOBS_PREFIX, MatrixClient, PipelineError
from audiobook_service import (
    ALLOWED_USERS,
    CLIENT_RE,
    JOB_ID_RE,
    ServiceError,
    _client_tag,
    _public_style,
    _safe_filename,
    _settings,
)


ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
OWNER_RE = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
RECORD_RE = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
MAX_BOOK_BYTES = 500 * 1024 * 1024
BOOK_SUFFIXES = {".epub", ".mobi", ".pdf", ".txt", ".md"}
TERMINAL_STATUSES = {"done", "error", "timeout", "killed", "cancelled", "failed"}
PUBLIC_STATUSES = {
    "uploading", "staged", "unknown", "failed", "superseded", "submitting",
    "queued", "pending", "running", "done", "completed", "error", "timeout",
    "killed", "cancelled",
}
RECORD_FIELDS = (
    "record_id", "staged_id", "upload_id", "submission_id", "job_id", "kind",
    "status", "size_bytes", "created_at", "updated_at", "submitted_at",
    "client", "resumed_from_job_id",
)
JOB_FIELDS = (
    "job_id", "flow", "status", "client", "created", "started", "finished",
    "queue_position",
)
OUTPUT_SCALARS = {
    "chapters", "chapter_count", "duration_s", "resumed_chapters",
    "cover_embedded", "provider", "model", "voice", "status",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _status(value) -> str:
    return value if isinstance(value, str) and value in PUBLIC_STATUSES else "unknown"


def _new_id(prefix: str) -> str:
    return prefix + uuid.uuid4().hex


def _submission_tag(prefix: str, submission_id: str, staged_id: str | None = None) -> str:
    digest = hashlib.sha256(submission_id.encode("utf-8")).hexdigest()[:24]
    middle = f"{staged_id}/" if staged_id else ""
    return _client_tag(None, f"{prefix}/{middle}{digest}")


def _retry_id(value: str | None, prefix: str) -> str:
    value = value or _new_id(prefix)
    if not ID_RE.fullmatch(value):
        raise ServiceError(f"invalid {prefix.rstrip('_')} id", 400, "invalid_id")
    return value


def _job_id(value) -> str:
    return str(value.get("job_id") or value.get("id") or "") if isinstance(value, dict) else ""


def _is_audiobook_job(value: dict) -> bool:
    return bool(
        value.get("flow") == "audiobook"
        or str(value.get("client") or "").startswith(("audiobook/", "preview/"))
    )


def _safe_timestamp(value) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_.:+TZ-]{1,80}", value))


def _public_job(value: dict) -> dict:
    """A path-free, scalar-only job view for status/history responses."""
    result = {}
    job_id = _job_id(value)
    result["job_id"] = job_id if JOB_ID_RE.fullmatch(job_id) else ""
    if value.get("flow") in {"audiobook", "tts"}:
        result["flow"] = value["flow"]
    if "status" in value:
        result["status"] = _status(value.get("status"))
    client = value.get("client")
    if isinstance(client, str) and CLIENT_RE.fullmatch(client):
        result["client"] = client
    for key in ("created", "started", "finished"):
        if _safe_timestamp(value.get(key)):
            result[key] = value[key]
    queue_position = value.get("queue_position")
    if (
        isinstance(queue_position, (int, float))
        and not isinstance(queue_position, bool)
        and math.isfinite(queue_position)
        and queue_position >= 0
    ):
        result["queue_position"] = queue_position
    output = value.get("output") if isinstance(value.get("output"), dict) else {}
    style = _public_style(output.get("style_application"))
    if style is not None:
        result["style_application"] = style
    # Output artifact paths, payloads, errors, progress, and arbitrary nested
    # fields are deliberately not copied.
    return result


def _public_record(value: dict) -> dict:
    result = {}
    for key in ("record_id", "staged_id", "upload_id", "submission_id"):
        item = value.get(key)
        if isinstance(item, str) and ID_RE.fullmatch(item):
            result[key] = item
    for key in ("job_id", "resumed_from_job_id"):
        item = value.get(key)
        if isinstance(item, str) and JOB_ID_RE.fullmatch(item):
            result[key] = item
    if value.get("kind") in {"book", "resume", "preview"}:
        result["kind"] = value["kind"]
    result["status"] = _status(value.get("status"))
    size = value.get("size_bytes")
    if isinstance(size, int) and not isinstance(size, bool) and size >= 0:
        result["size_bytes"] = size
    for key in ("created_at", "updated_at", "submitted_at"):
        if _safe_timestamp(value.get(key)):
            result[key] = value[key]
    client = value.get("client")
    if isinstance(client, str) and CLIENT_RE.fullmatch(client):
        result["client"] = client
    style = _public_style(value.get("style_application"))
    if style is not None:
        result["style_application"] = style
    if result["status"] in {"unknown", "failed", "superseded"}:
        result["recovery_required"] = True
    return result


def _validate_upload_path(value) -> str:
    """Validate a private Matrix staging path without returning it."""
    if not isinstance(value, str) or not value or len(value) > 4096:
        raise PipelineError("Matrix returned an unsafe staging path")
    decoded = value
    for _ in range(3):
        decoded = urllib.parse.unquote(decoded)
    if (
        "\\" in decoded
        or "://" in decoded
        or decoded.startswith("//")
        or any(ord(char) < 32 or ord(char) == 127 for char in decoded)
        or re.search(r"(?:^|/)\.\.(?:/|$)", decoded)
    ):
        raise PipelineError("Matrix returned an unsafe staging path")
    if value.startswith(MEDIA_JOBS_PREFIX):
        relative = value[len(MEDIA_JOBS_PREFIX):]
    elif value.startswith("media_jobs/"):
        relative = value[len("media_jobs/"):]
    else:
        raise PipelineError("Matrix staging path is outside media_jobs")
    parts = relative.split("/")
    if len(parts) < 2 or any(part in ("", ".", "..") for part in parts):
        raise PipelineError("Matrix returned an unsafe staging path")
    if parts[0] != "uploads" and not JOB_ID_RE.fullmatch(parts[0]):
        raise PipelineError("Matrix returned an unsafe staging path")
    return value


class WorkflowService:
    """Synchronous workflow core; Filebridge runs it in worker threads."""

    def __init__(
        self,
        root: str | Path,
        *,
        state_root: str | Path | None = None,
        matrix: MatrixClient | None = None,
        allowed_users=ALLOWED_USERS,
        max_book_bytes: int = MAX_BOOK_BYTES,
    ):
        self.root = Path(root).resolve()
        self.state_root = Path(state_root or self.root / "state").resolve()
        self.incoming_root = self.root / "incoming"
        self.matrix = matrix or MatrixClient()
        self.allowed_users = frozenset(allowed_users)
        self.max_book_bytes = max_book_bytes
        self._lock = threading.RLock()
        for directory in (self.incoming_root, self.state_root / "workflows", self.state_root / "locks"):
            directory.mkdir(parents=True, exist_ok=True)

    def _check_user(self, user: str) -> str:
        if not isinstance(user, str) or not OWNER_RE.fullmatch(user) or user not in self.allowed_users:
            raise ServiceError("caller is not authorized for audiobooks", 403, "forbidden")
        return user

    def _owner_dir(self, user: str) -> Path:
        self._check_user(user)
        return self.state_root / "workflows" / user

    def _record_path(self, user: str, record_id: str) -> Path:
        if not isinstance(record_id, str) or not RECORD_RE.fullmatch(record_id):
            raise ServiceError("invalid record id", 400, "invalid_id")
        return self._owner_dir(user) / f"{record_id}.json"

    @contextmanager
    def _locked(self, user: str, key: str):
        """Serialize retries across threads and the Filebridge/media containers."""
        self._check_user(user)
        self._lock.acquire()
        # One lock per owner covers all retry keys and staged IDs.  This is
        # deliberately simpler than a lock hierarchy and prevents two
        # different submission IDs from submitting the same staged book.
        lock_path = self.state_root / "locks" / f"{user}-workflow.lock"
        try:
            with lock_path.open("a+") as handle:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            self._lock.release()

    def _write_record(self, user: str, record: dict) -> dict:
        self._check_user(user)
        value = dict(record)
        value["owner"] = user
        value["updated_at"] = _now()
        path = self._record_path(user, value["record_id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            fd, temporary = tempfile.mkstemp(prefix=".workflow-", dir=str(path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, path)
            finally:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
        return value

    def _read_record(self, user: str, record_id: str) -> dict | None:
        path = self._record_path(user, record_id)
        if not path.is_file():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(value, dict) and value.get("owner") == user:
                return value
        except (OSError, json.JSONDecodeError):
            pass
        return None

    def _records(self, user: str) -> list[dict]:
        directory = self._owner_dir(user)
        if not directory.is_dir():
            return []
        values = []
        for path in directory.glob("*.json"):
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(value, dict) and value.get("owner") == user:
                    values.append(value)
            except (OSError, json.JSONDecodeError):
                continue
        return sorted(values, key=lambda item: item.get("updated_at", ""), reverse=True)

    def _find_record(self, user: str, field: str, value: str) -> dict | None:
        if field not in {"record_id", "staged_id", "upload_id", "submission_id", "job_id"}:
            raise ValueError("unsupported record lookup")
        matches = [item for item in self._records(user) if item.get(field) == value]
        active = [item for item in matches if item.get("status") != "superseded"]
        if len(active) > 1:
            # Never guess which attempt owns a retry key.
            raise ServiceError("recovery is ambiguous; use a new retry id", 409, "recovery_ambiguous")
        return active[0] if active else (matches[0] if matches else None)

    def _copy_stream(self, user: str, record_id: str, filename: str, stream, content_length: int | None) -> tuple[int, str, Path]:
        if content_length is not None and content_length > self.max_book_bytes:
            raise ServiceError("book exceeds the upload cap", 413, "too_large")
        safe_name = _safe_filename(filename)
        if Path(safe_name).suffix.lower() not in BOOK_SUFFIXES:
            raise ServiceError("use EPUB, MOBI, PDF, TXT, or MD", 400, "unsupported_format")
        incoming_root = self.incoming_root.resolve()
        try:
            incoming_root.relative_to(self.root)
        except ValueError as exc:
            raise ServiceError("unsafe upload staging directory", 502, "upload_failed") from exc
        directory = (incoming_root / user / record_id).resolve()
        try:
            directory.relative_to(incoming_root)
        except ValueError as exc:
            raise ServiceError("unsafe upload staging directory", 502, "upload_failed") from exc
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / safe_name
        partial = destination.with_name(destination.name + ".part")
        digest = hashlib.sha256()
        total = 0
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            fd = os.open(partial, flags, 0o600)
            with os.fdopen(fd, "wb") as output:
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > self.max_book_bytes:
                        raise ServiceError("book exceeds the upload cap", 413, "too_large")
                    digest.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            if total == 0:
                raise ServiceError("uploaded book is empty", 400, "empty_book")
            os.replace(partial, destination)
            os.chmod(destination, 0o600)
            return total, digest.hexdigest(), destination
        except Exception:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def _validate_job(self, user: str, job: dict, requested_job_id: str | None = None) -> dict:
        if not isinstance(job, dict) or job.get("user") != user or not _is_audiobook_job(job):
            raise ServiceError("job not found for this user", 404, "not_found")
        job = dict(job)
        job["job_id"] = _job_id(job)
        if not JOB_ID_RE.fullmatch(job["job_id"]):
            raise ServiceError("Matrix returned an invalid job id", 502, "matrix_contract")
        if requested_job_id is not None and job["job_id"] != requested_job_id:
            raise ServiceError("job not found for this user", 404, "not_found")
        return job

    def job_for_user(self, user: str, job_id: str) -> dict:
        self._check_user(user)
        if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id):
            raise ServiceError("invalid job id", 400, "invalid_id")
        try:
            job = self.matrix.job_status(job_id)
        except PipelineError as exc:
            if exc.status != 404:
                raise ServiceError("Matrix job lookup failed", 502, "matrix_job") from exc
            job = None
        if job is None:
            for flow in ("audiobook", "tts"):
                try:
                    ledger = self.matrix.list_jobs(user=user, flow=flow, limit=200)
                except PipelineError as exc:
                    raise ServiceError("Matrix job ledger is unavailable", 502, "matrix_job") from exc
                job = next(
                    (item for item in ledger.get("jobs", []) if _job_id(item) == job_id),
                    None,
                )
                if job is not None:
                    break
        if job is None:
            raise ServiceError("job not found for this user", 404, "not_found")
        return self._validate_job(user, job, requested_job_id=job_id)

    def _recover_by_tag(self, user: str, tag: str, flows: tuple[str, ...]) -> dict | None:
        found = []
        # Do not depend on Matrix supporting a client query filter.  Query both
        # owner-scoped flows (active + durable ledger) and match the exact
        # server-generated tag locally.  This also covers a lost response after
        # Matrix created the job but before the caller received its job_id.
        for flow in ("audiobook", "tts"):
            try:
                ledger = self.matrix.list_jobs(user=user, flow=flow, limit=200)
            except PipelineError as exc:
                raise ServiceError("Matrix job recovery failed", 502, "matrix_job") from exc
            for job in ledger.get("jobs", []):
                if (
                    isinstance(job, dict)
                    and job.get("user") == user
                    and job.get("client") == tag
                    and _is_audiobook_job(job)
                ):
                    found.append(job)
        ids = {_job_id(job) for job in found}
        if len(ids) > 1:
            raise ServiceError("recovery is ambiguous; use a new retry id", 409, "recovery_ambiguous")
        if not found:
            return None
        return self._validate_job(user, found[0])

    def _update_from_job(self, user: str, record: dict, job: dict) -> dict:
        output = job.get("output") if isinstance(job.get("output"), dict) else {}
        record.update({
            "job_id": _job_id(job),
            "status": _status(job.get("status")),
            "style_application": _public_style(output.get("style_application")),
            "submitted_at": record.get("submitted_at") or _now(),
        })
        if job.get("finished"):
            record["finished_at"] = job["finished"]
        return self._write_record(user, record)

    def _result(self, record: dict, job: dict | None = None) -> dict:
        result = _public_record(record)
        if job is not None:
            result["job"] = _public_job(job)
        return result

    def _unknown(self, user: str, record: dict) -> dict:
        record["status"] = "unknown"
        return self._write_record(user, record)

    @staticmethod
    def _certain_rejection(status: int | None) -> bool:
        """Only definite HTTP rejections may be marked failed.

        Timeouts, transport failures, server errors, and ambiguous conflict/
        rate-limit responses can happen after Matrix committed work.  They must
        stay unknown so a same-key retry never becomes a blind duplicate POST.
        """
        return status is not None and 400 <= status < 500 and status not in {
            408, 409, 425, 429,
        }

    def _matrix_rejected(self, user: str, record: dict, exc: PipelineError, action: str) -> ServiceError:
        if self._certain_rejection(exc.status):
            record["status"] = "failed"
            self._write_record(user, record)
            return ServiceError(f"Matrix rejected {action}", exc.status, "matrix_rejected")
        self._unknown(user, record)
        return ServiceError(f"Matrix {action} outcome is unknown; query recovery status", 202, "recovery_required")

    # ------------------------------------------------------------- upload
    def stage_upload(
        self,
        user: str,
        *,
        upload_id: str | None,
        filename: str,
        stream,
        content_length: int | None = None,
    ) -> dict:
        self._check_user(user)
        upload_id = _retry_id(upload_id, "up_")
        with self._locked(user, "upload:" + upload_id):
            existing = self._find_record(user, "upload_id", upload_id)
            if existing:
                # /upload is non-idempotent.  Never turn a same-key retry into
                # another POST after a crash or uncertain response.  A caller
                # must choose a new upload_id for a genuinely new attempt.
                if existing.get("status") == "uploading":
                    existing["status"] = "unknown"
                    self._write_record(user, existing)
                return self._result(existing)
            staged_id = _new_id("st_")
            record = {
                "record_id": staged_id,
                "staged_id": staged_id,
                "upload_id": upload_id,
                "kind": "book",
                "status": "uploading",
                "created_at": _now(),
            }
            record = self._write_record(user, record)
            try:
                size, digest, source = self._copy_stream(
                    user, staged_id, filename, stream, content_length
                )
            except ServiceError:
                record["status"] = "failed"
                self._write_record(user, record)
                raise
            except OSError as exc:
                record["status"] = "failed"
                self._write_record(user, record)
                raise ServiceError("upload could not be staged", 502, "upload_failed") from exc
            try:
                staged = self.matrix.stage_upload(str(source))
                matrix_path = _validate_upload_path(staged.get("path"))
            except PipelineError as exc:
                if self._certain_rejection(exc.status):
                    record["status"] = "failed"
                    self._write_record(user, record)
                    raise ServiceError("Matrix rejected the upload", exc.status, "matrix_rejected") from exc
                record = self._unknown(user, record)
                return self._result(record)
            except (OSError, ValueError) as exc:
                record = self._unknown(user, record)
                return self._result(record)
            record.update({
                "matrix_path": matrix_path,
                "source_sha256": digest,
                "size_bytes": size,
                "status": "staged",
            })
            record = self._write_record(user, record)
            return self._result(record)

    def upload_status(self, user: str, upload_id: str) -> dict:
        self._check_user(user)
        if not isinstance(upload_id, str) or not ID_RE.fullmatch(upload_id):
            raise ServiceError("invalid upload id", 400, "invalid_id")
        with self._locked(user, "upload:" + upload_id):
            record = self._find_record(user, "upload_id", upload_id)
            if record is None:
                raise ServiceError("upload not found for this user", 404, "not_found")
            if record.get("status") == "uploading":
                record = self._unknown(user, record)
            if record.get("job_id"):
                job = self.job_for_user(user, record["job_id"])
                record = self._update_from_job(user, record, job)
                return self._result(record, job)
            if record.get("client"):
                try:
                    job = self._recover_by_tag(user, record["client"], ("audiobook", "tts"))
                except ServiceError:
                    job = None
                if job is not None:
                    record = self._update_from_job(user, record, job)
                    return self._result(record, job)
            return self._result(record)

    # ------------------------------------------------------------ submit
    def submit_staged(
        self,
        user: str,
        *,
        staged_id: str,
        submission_id: str | None = None,
        voice: str | None = None,
        style_prompt: str | None = None,
        max_chars: int | None = None,
        retries: int | None = None,
        ocr: bool | None = None,
        provider: str | None = None,
    ) -> dict:
        self._check_user(user)
        if not isinstance(staged_id, str) or not ID_RE.fullmatch(staged_id):
            raise ServiceError("invalid staged id", 400, "invalid_id")
        submission_id = _retry_id(submission_id, "sub_")
        with self._locked(user, "submission:" + submission_id):
            record = self._find_record(user, "staged_id", staged_id)
            if record is None:
                raise ServiceError("staged book not found for this user", 404, "not_found")
            previous_submission = record.get("submission_id")
            if record.get("job_id"):
                if previous_submission == submission_id:
                    job = self.job_for_user(user, record["job_id"])
                    record = self._update_from_job(user, record, job)
                    return self._result(record, job)
                raise ServiceError("staged book already belongs to another submission", 409, "submission_conflict")
            if previous_submission not in (None, submission_id):
                if record.get("status") not in {"unknown", "failed", "superseded"}:
                    raise ServiceError("staged book already belongs to another submission", 409, "submission_conflict")
                # Reconcile the old tag before allowing an explicit new attempt.
                old_tag = record.get("client")
                if old_tag:
                    old_job = self._recover_by_tag(user, old_tag, ("audiobook", "tts"))
                    if old_job is not None:
                        record = self._update_from_job(user, record, old_job)
                        return self._result(record, old_job)
            elif previous_submission == submission_id and record.get("status") in {"unknown", "failed", "superseded"}:
                # Same retry key is never a new POST after an uncertain result.
                return self._result(record)
            if record.get("status") not in {"staged", "submitting", "unknown", "failed", "superseded"}:
                raise ServiceError("staged upload is not ready; query recovery status", 409, "staged_not_ready")
            if not record.get("matrix_path"):
                raise ServiceError("staged upload is not ready; query recovery status", 409, "staged_not_ready")
            retry = record.get("status") == "submitting" and bool(record.get("submission_attempted"))
            base = record.get("settings") or {}
            # Never persist style text in the recovery journal.
            supplied = {
                "voice": voice,
                "style_prompt": style_prompt,
                "max_chars": max_chars,
                "retries": retries,
                "ocr": ocr,
                "provider": provider,
            }
            merged = _settings(**{
                **_settings(),
                **base,
                **{key: value for key, value in supplied.items() if value is not None},
            })
            tag = _submission_tag("audiobook", submission_id, staged_id)
            record.update({
                "submission_id": submission_id,
                "client": tag,
                "status": "submitting",
                "settings": {key: value for key, value in merged.items() if key != "style_prompt"},
                "submission_attempted": retry,
            })
            record = self._write_record(user, record)
            recovered = self._recover_by_tag(user, tag, ("audiobook",))
            if recovered is not None:
                record = self._update_from_job(user, record, recovered)
                return self._result(record, recovered)
            if retry:
                record = self._unknown(user, record)
                return self._result(record)
            record["submission_attempted"] = True
            record = self._write_record(user, record)
            try:
                result = self.matrix.submit_audiobook_source(
                    record["matrix_path"], user=user, client=tag, **merged
                )
            except PipelineError as exc:
                error = self._matrix_rejected(user, record, exc, "submission")
                if error.status == 202:
                    return self._result(record)
                raise error from exc
            job_id = result.get("job_id") if isinstance(result, dict) else None
            if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id):
                record = self._unknown(user, record)
                return self._result(record)
            try:
                job = self.job_for_user(user, job_id)
            except ServiceError as exc:
                record = self._unknown(user, record)
                return self._result(record)
            record = self._update_from_job(user, record, job)
            return self._result(record, job)

    # -------------------------------------------------------- resume/preview
    def _new_work_record(self, user: str, kind: str, submission_id: str, **extra) -> dict:
        work_id = _new_id("wk_")
        record = {
            "record_id": work_id,
            "kind": kind,
            "submission_id": submission_id,
            "status": "submitting",
            "created_at": _now(),
            "submission_attempted": False,
            **extra,
        }
        return self._write_record(user, record)

    def resume_new(
        self,
        user: str,
        *,
        resume_job_id: str,
        submission_id: str | None = None,
        voice: str | None = None,
        style_prompt: str | None = None,
        max_chars: int | None = None,
        retries: int | None = None,
        ocr: bool | None = None,
        provider: str | None = None,
    ) -> dict:
        self._check_user(user)
        if not isinstance(resume_job_id, str) or not JOB_ID_RE.fullmatch(resume_job_id):
            raise ServiceError("invalid resume job id", 400, "invalid_id")
        submission_id = _retry_id(submission_id, "sub_")
        with self._locked(user, "submission:" + submission_id):
            existing = self._find_record(user, "submission_id", submission_id)
            if existing is not None:
                if existing.get("resumed_from_job_id") != resume_job_id:
                    raise ServiceError("submission id belongs to another job", 409, "submission_conflict")
                if existing.get("job_id"):
                    job = self.job_for_user(user, existing["job_id"])
                    existing = self._update_from_job(user, existing, job)
                    return self._result(existing, job)
                if existing.get("status") in {"unknown", "failed", "superseded"}:
                    return self._result(existing)
            record = existing
            old_job = self.job_for_user(user, resume_job_id)
            if old_job.get("flow") != "audiobook":
                raise ServiceError("only audiobook jobs can be resumed", 400, "invalid_flow")
            if record is not None:
                tag = record.get("client")
                if not tag:
                    raise ServiceError("resume recovery metadata is incomplete", 409, "recovery_ambiguous")
                recovered = self._recover_by_tag(user, tag, ("audiobook", "tts"))
                if recovered is not None:
                    record = self._update_from_job(user, record, recovered)
                    return self._result(record, recovered)
                if record.get("submission_attempted"):
                    record = self._unknown(user, record)
                    return self._result(record)
            supplied = {
                "voice": voice,
                "style_prompt": style_prompt,
                "max_chars": max_chars,
                "retries": retries,
                "ocr": ocr,
                "provider": provider,
            }
            # Validate overrides without reading or persisting Matrix payloads.
            merged = _settings(**{
                **_settings(),
                **{key: value for key, value in supplied.items() if value is not None},
            })
            overrides = {key: value for key, value in supplied.items() if value is not None}
            tag = record.get("client") if record is not None else _client_tag(
                None, _submission_tag("audiobook/resume", submission_id)
            )
            if record is None:
                record = self._new_work_record(
                    user, "resume", submission_id,
                    resumed_from_job_id=resume_job_id,
                    client=tag,
                    settings={key: value for key, value in merged.items() if key != "style_prompt"},
                )
                recovered = self._recover_by_tag(user, tag, ("audiobook", "tts"))
                if recovered is not None:
                    record = self._update_from_job(user, record, recovered)
                    return self._result(record, recovered)
            else:
                record["status"] = "submitting"
                record["submission_attempted"] = False
                record = self._write_record(user, record)
            record["submission_attempted"] = True
            record = self._write_record(user, record)
            try:
                result = self.matrix.resume_audiobook(
                    resume_job_id, user=user, client=tag, **overrides
                )
            except PipelineError as exc:
                error = self._matrix_rejected(user, record, exc, "resume")
                if error.status == 202:
                    return self._result(record)
                raise error from exc
            new_job_id = result.get("job_id") if isinstance(result, dict) else None
            if not isinstance(new_job_id, str) or not JOB_ID_RE.fullmatch(new_job_id):
                record = self._unknown(user, record)
                return self._result(record)
            try:
                job = self.job_for_user(user, new_job_id)
            except ServiceError:
                record = self._unknown(user, record)
                return self._result(record)
            record = self._update_from_job(user, record, job)
            return self._result(record, job)

    def preview_new(
        self,
        user: str,
        *,
        text: str | None = None,
        voice: str = "default",
        style_prompt: str = "",
        submission_id: str | None = None,
    ) -> dict:
        self._check_user(user)
        submission_id = _retry_id(submission_id, "sub_")
        with self._locked(user, "submission:" + submission_id):
            existing = self._find_record(user, "submission_id", submission_id)
            if existing is not None:
                if existing.get("kind") != "preview":
                    raise ServiceError("submission id belongs to another job", 409, "submission_conflict")
                if existing.get("job_id"):
                    job = self.job_for_user(user, existing["job_id"])
                    existing = self._update_from_job(user, existing, job)
                    return self._result(existing, job)
                if existing.get("status") in {"unknown", "failed", "superseded"}:
                    return self._result(existing)
                record = existing
                tag = record.get("client")
                if not tag:
                    raise ServiceError("preview recovery metadata is incomplete", 409, "recovery_ambiguous")
                recovered = self._recover_by_tag(user, tag, ("audiobook", "tts"))
                if recovered is not None:
                    record = self._update_from_job(user, record, recovered)
                    return self._result(record, recovered)
                if record.get("submission_attempted"):
                    record = self._unknown(user, record)
                    return self._result(record)
            else:
                record = None
            if not isinstance(text, str) or not text.strip() or len(text) > 4000:
                raise ServiceError("preview text must be non-empty and at most 4000 chars")
            # Validate style metadata but never forward it to Matrix /tts.
            _settings(voice=voice, style_prompt=style_prompt)
            tag = record.get("client") if record is not None else _client_tag(
                None, _submission_tag("preview", submission_id)
            )
            if record is None:
                record = self._new_work_record(
                    user, "preview", submission_id, client=tag,
                    style_application={"supported": False, "applied": False, "status": "unsupported"},
                )
                recovered = self._recover_by_tag(user, tag, ("audiobook", "tts"))
                if recovered is not None:
                    record = self._update_from_job(user, record, recovered)
                    return self._result(record, recovered)
            else:
                record["status"] = "submitting"
                record["submission_attempted"] = False
                record = self._write_record(user, record)
            record["submission_attempted"] = True
            record = self._write_record(user, record)
            try:
                result = self.matrix.submit_preview(text, user=user, client=tag, voice=voice)
            except PipelineError as exc:
                error = self._matrix_rejected(user, record, exc, "preview")
                if error.status == 202:
                    return self._result(record)
                raise error from exc
            job_id = result.get("job_id") if isinstance(result, dict) else None
            if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id):
                record = self._unknown(user, record)
                return self._result(record)
            try:
                job = self.job_for_user(user, job_id)
            except ServiceError:
                record = self._unknown(user, record)
                return self._result(record)
            record = self._update_from_job(user, record, job)
            return self._result(record, job)

    # --------------------------------------------------------------- reads
    def status(
        self,
        user: str,
        *,
        job_id: str | None = None,
        upload_id: str | None = None,
        submission_id: str | None = None,
        wait_seconds: float = 0,
    ) -> dict:
        self._check_user(user)
        if sum(value is not None for value in (job_id, upload_id, submission_id)) != 1:
            raise ServiceError("provide exactly one job_id, upload_id, or submission_id")
        try:
            wait = max(0.0, min(float(wait_seconds), 25.0))
        except (TypeError, ValueError) as exc:
            raise ServiceError("wait_seconds must be a number", 400, "invalid_wait") from exc
        if job_id is not None:
            if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id):
                raise ServiceError("invalid job id", 400, "invalid_id")
            job = self.job_for_user(user, job_id)
            if wait and job.get("status") not in TERMINAL_STATUSES:
                try:
                    job = self._validate_job(user, self.matrix.poll_job(job_id, wait_seconds=wait), job_id)
                except PipelineError as exc:
                    if exc.status != 404:
                        raise ServiceError("Matrix job polling failed", 502, "matrix_job") from exc
                    job = self.job_for_user(user, job_id)
            record = self._find_record(user, "job_id", job_id)
            if record is not None:
                record = self._update_from_job(user, record, job)
            return self._result(record or {"record_id": job_id, "status": _status(job.get("status"))}, job)
        if upload_id is not None:
            return self.upload_status(user, upload_id)
        if not isinstance(submission_id, str) or not ID_RE.fullmatch(submission_id):
            raise ServiceError("invalid submission id", 400, "invalid_id")
        with self._locked(user, "submission:" + submission_id):
            record = self._find_record(user, "submission_id", submission_id)
            if record is None:
                raise ServiceError("submission not found for this user", 404, "not_found")
            if record.get("client") and not record.get("job_id"):
                recovered = self._recover_by_tag(
                    user, record["client"], ("tts",) if record.get("kind") == "preview" else ("audiobook",)
                )
                if recovered is not None:
                    record = self._update_from_job(user, record, recovered)
                    return self._result(record, recovered)
                if record.get("submission_attempted") and record.get("status") in {"submitting", "unknown"}:
                    record = self._unknown(user, record)
            elif record.get("job_id"):
                job = self.job_for_user(user, record["job_id"])
                record = self._update_from_job(user, record, job)
                return self._result(record, job)
            return self._result(record)

    def history(self, user: str, limit: int = 50) -> dict:
        self._check_user(user)
        try:
            limit = max(1, min(int(limit), 200))
        except (TypeError, ValueError) as exc:
            raise ServiceError("limit must be an integer", 400, "invalid_limit") from exc
        merged = {}
        for record in self._records(user):
            key = record.get("job_id") or record["record_id"]
            merged[key] = _public_record(record)
        warning = None
        try:
            for flow in ("audiobook", "tts"):
                ledger = self.matrix.list_jobs(user=user, flow=flow, limit=200)
                for job in ledger.get("jobs", []):
                    if not isinstance(job, dict) or job.get("user") != user or not _is_audiobook_job(job):
                        continue
                    jid = _job_id(job)
                    if not JOB_ID_RE.fullmatch(jid) or jid in merged:
                        continue
                    merged[jid] = _public_job(job)
        except PipelineError:
            warning = "Matrix history is unavailable"
        values = sorted(
            merged.values(),
            key=lambda item: item.get("updated_at") or item.get("finished") or item.get("created") or "",
            reverse=True,
        )[:limit]
        result = {"count": len(values), "jobs": values}
        if warning:
            result["warning"] = warning
        return result

"""Per-user state and workflow logic for the audiobooks pilot.

The server wrappers are intentionally thin: this module owns the security
and durability rules so HTTP and MCP cannot accidentally diverge.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
import importlib.util

from audiobook_pipeline_client import MEDIA_JOBS_PREFIX, MatrixClient, PipelineError


ALLOWED_USERS = frozenset({"chuck", "dylan"})
BOOK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
CLIENT_RE = re.compile(r"^[A-Za-z0-9_./-]{1,120}$")
MAX_BOOK_BYTES = 500 * 1024 * 1024


def _load_egress_guard():
    """Load the shared SSRF guard, failing closed for URL fetching if absent."""
    try:
        import egress_guard  # type: ignore
        return egress_guard
    except ImportError:
        pass
    here = Path(__file__).resolve().parent
    for candidate in (here / "egress_guard.py", here.parent.parent / "egress_guard.py"):
        if candidate.exists():
            spec = importlib.util.spec_from_file_location("egress_guard", candidate)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    return None


class ServiceError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "invalid_request"):
        super().__init__(message)
        self.status = status
        self.code = code


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


_PUBLIC_OUTPUT_FIELDS = frozenset({
    # Artifact fields are explicit; arbitrary scalar Matrix fields are not.
    "m4b", "audiobook", "manifest", "cover", "audio", "preview",
    "chapters", "chapter_count", "duration_s", "resumed_chapters",
    "cover_embedded", "provider", "model", "voice", "status",
})
_PUBLIC_JOB_FIELDS = (
    "job_id", "flow", "status", "client", "user", "created", "started",
    "finished", "queue_position",
)
_PUBLIC_RECORD_FIELDS = (
    "book_id", "job_id", "resumed_from_job_id", "title", "kind", "status",
    "created_at", "updated_at", "submitted_at", "finished_at",
)
_PUBLIC_ARTIFACT_FIELDS = frozenset({"m4b", "manifest", "cover", "preview"})
_PUBLIC_STYLE_STATUSES = frozenset({
    "unsupported", "supported", "applied", "not_applied", "pending", "failed",
})
_PUBLIC_JOB_STATUSES = frozenset({
    "queued", "pending", "running", "done", "completed", "error", "failed",
    "timeout", "killed", "cancelled", "staged", "submitting",
})
_PUBLIC_OUTPUT_PATH_FIELDS = frozenset({
    "m4b", "audiobook", "manifest", "cover", "audio", "preview",
})
_PUBLIC_OUTPUT_ID_FIELDS = frozenset({"provider", "model", "voice"})


def _public_status(value) -> str:
    return value if isinstance(value, str) and value in _PUBLIC_JOB_STATUSES else "unknown"


def _public_artifact_path(value) -> str | None:
    """Accept only bounded Matrix artifact paths/simple filenames."""
    if not isinstance(value, str) or not value or len(value) > 4096:
        return None
    decoded = value
    for _ in range(3):
        decoded = urllib.parse.unquote(decoded)
    if "\\" in decoded or any(ord(char) < 32 or ord(char) == 127 for char in decoded):
        return None
    if re.search(r"(?:^|/)\.\.(?:/|$)", decoded):
        return None
    if value.startswith(MEDIA_JOBS_PREFIX) or value.startswith("media_jobs/"):
        return value
    if re.fullmatch(r"[A-Za-z0-9_.-]{1,255}", value):
        return value
    return None


def _public_style(value) -> dict | None:
    """Return only bounded style metadata, never a prompt or free-text reason."""
    if not isinstance(value, dict):
        return None
    result = {}
    for key in ("supported", "applied"):
        if isinstance(value.get(key), bool):
            result[key] = value[key]
    status = value.get("status")
    if isinstance(status, str) and status in _PUBLIC_STYLE_STATUSES:
        result["status"] = status
    for key in ("provider", "model"):
        item = value.get(key)
        if isinstance(item, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", item):
            result[key] = item
    return result


def _public_output(value) -> dict:
    """Keep only approved artifact/metadata fields, never payloads or text."""
    if not isinstance(value, dict):
        return {}
    result = {}
    for key in _PUBLIC_OUTPUT_FIELDS:
        item = value.get(key)
        if key in _PUBLIC_OUTPUT_PATH_FIELDS:
            path = _public_artifact_path(item)
            if path is not None:
                result[key] = path
        elif key in _PUBLIC_OUTPUT_ID_FIELDS:
            if isinstance(item, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", item):
                result[key] = item
        elif key == "status":
            if isinstance(item, str) and item in _PUBLIC_JOB_STATUSES:
                result[key] = item
        elif key in {"chapter_count", "duration_s", "resumed_chapters"}:
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                result[key] = item
        elif key == "cover_embedded":
            if isinstance(item, bool):
                result[key] = item
        elif key == "chapters":
            # Matrix may use this as a count, or as chapter titles/text.
            # Preserve only the bounded numeric form.
            if isinstance(item, int) and not isinstance(item, bool):
                result[key] = item
    style = _public_style(value.get("style_application"))
    if style is not None:
        result["style_application"] = style
    return result


def _public_artifacts(value) -> dict:
    if not isinstance(value, dict):
        return {}
    return {
        key: value[key]
        for key in _PUBLIC_ARTIFACT_FIELDS
        if isinstance(value.get(key), str)
    }


def _public_job(value: dict) -> dict:
    # Matrix error/progress objects are deliberately not public: they can
    # contain source paths, payload text, or nested book metadata.
    result = {key: value[key] for key in _PUBLIC_JOB_FIELDS if key in value}
    result["job_id"] = str(value.get("job_id") or value.get("id") or "")
    if "status" in result:
        result["status"] = _public_status(result["status"])
    if "flow" in result and result["flow"] not in {"audiobook", "tts"}:
        result.pop("flow")
    if "client" in result and not (
        isinstance(result["client"], str) and CLIENT_RE.fullmatch(result["client"])
    ):
        result.pop("client")
    if not JOB_ID_RE.fullmatch(result["job_id"]):
        result["job_id"] = ""
    result["output"] = _public_output(value.get("output"))
    return result


def _public_record(value: dict | None) -> dict | None:
    if value is None:
        return None
    result = {key: value[key] for key in _PUBLIC_RECORD_FIELDS if key in value}
    if "status" in result:
        result["status"] = _public_status(result["status"])
    result["artifacts"] = _public_artifacts(value.get("artifacts"))
    style = _public_style(value.get("style_application"))
    if style is not None:
        result["style_application"] = style
    return result


def _is_audiobook_job(value: dict) -> bool:
    return value.get("flow") == "audiobook" or str(
        value.get("client") or ""
    ).startswith(("audiobook/", "preview/"))


def _safe_filename(value: str) -> str:
    if not isinstance(value, str):
        raise ServiceError("book filename is required")
    # Both slash styles are treated as separators; never trust a client path.
    name = value.replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = "".join(char for char in name if ord(char) >= 32 and ord(char) != 127)
    if not name or name in (".", "..") or len(name) > 180:
        raise ServiceError("invalid book filename")
    return name


def _safe_id(value: str, label: str) -> str:
    pattern = BOOK_ID_RE if label == "book" else JOB_ID_RE
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ServiceError(f"invalid {label} id", 400, "invalid_id")
    return value


def _client_tag(value: str | None, fallback: str) -> str:
    tag = value or fallback
    if not CLIENT_RE.fullmatch(tag):
        raise ServiceError("client tag may contain only letters, numbers, _ . / - and be at most 120 chars")
    return tag


def _settings(
    voice: str = "default",
    style_prompt: str = "",
    max_chars: int = 6000,
    retries: int = 2,
    ocr: bool = True,
    provider: str = "xtts-v2",
) -> dict:
    if not isinstance(voice, str) or not voice.strip() or len(voice) > 80:
        raise ServiceError("voice must be a non-empty catalog name (at most 80 chars)")
    if not isinstance(style_prompt, str) or len(style_prompt) > 2000 or "\x00" in style_prompt:
        raise ServiceError("style_prompt must be text of at most 2000 chars without NUL")
    if not isinstance(max_chars, int) or isinstance(max_chars, bool) or not 20 <= max_chars <= 100000:
        raise ServiceError("max_chars must be an integer between 20 and 100000")
    if not isinstance(retries, int) or isinstance(retries, bool) or not 0 <= retries <= 2:
        raise ServiceError("retries must be an integer between 0 and 2")
    if not isinstance(ocr, bool):
        raise ServiceError("ocr must be true or false")
    if not isinstance(provider, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", provider):
        raise ServiceError("invalid TTS provider name")
    return {
        "voice": voice.strip(),
        "style_prompt": style_prompt,
        "max_chars": max_chars,
        "retries": retries,
        "ocr": ocr,
        "provider": provider,
    }


class IdentityResolver:
    """Resolve a forwarded LiteLLM key to an allowed user, fail closed.

    Only a SHA-256 digest of the key is used as an in-memory cache key.  The
    key itself is never written to state, logs, or this file.
    """

    def __init__(self, litellm_url: str, allowed_users=ALLOWED_USERS):
        self.base = litellm_url.rstrip("/")
        self.allowed_users = frozenset(allowed_users)
        self._cache: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _bearer(authorization: str | None) -> str:
        if not authorization:
            raise ServiceError("Authorization Bearer key required", 401, "unauthorized")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise ServiceError("Authorization Bearer key required", 401, "unauthorized")
        return token.strip()

    def resolve(self, authorization: str | None) -> str:
        token = self._bearer(authorization)
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(digest)
            if cached and cached[1] > now:
                user = cached[0]
                if user in self.allowed_users:
                    return user
        request = urllib.request.Request(
            self.base + "/key/info",
            headers={"Authorization": "Bearer " + token},
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                value = json.loads(response.read(1024 * 1024))
        except urllib.error.HTTPError as exc:
            raise ServiceError("caller identity could not be verified", 403, "forbidden") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            # Do not fall back to a default user: an unverified caller is not
            # Chuck, and an internal service key is not a family key.
            raise ServiceError("caller identity could not be verified", 403, "forbidden") from exc
        info = value.get("info") if isinstance(value, dict) else None
        user = info.get("user_id") if isinstance(info, dict) else None
        if not isinstance(user, str) or user not in self.allowed_users:
            raise ServiceError("this audiobook service is available only to chuck and dylan", 403, "forbidden")
        with self._lock:
            self._cache[digest] = (user, now + 300)
            # Bound the cache without ever retaining the token itself.
            if len(self._cache) > 256:
                oldest = min(self._cache, key=lambda key: self._cache[key][1])
                self._cache.pop(oldest, None)
        return user


class AudiobookService:
    def __init__(
        self,
        root: str | Path = "/home/chuck/workspace/audio-book",
        *,
        matrix: MatrixClient | None = None,
        identity: IdentityResolver | None = None,
        litellm_url: str = "http://litellm-proxy:4000",
        workspace_root: str | Path | None = None,
        max_book_bytes: int = MAX_BOOK_BYTES,
        egress=None,
    ):
        self.root = Path(root).resolve()
        self.workspace_root = Path(workspace_root or self.root.parent).resolve()
        self.state_root = self.root / "state"
        self.incoming_root = self.root / "incoming"
        self.outputs_root = self.root / "outputs"
        for directory in (self.state_root, self.incoming_root, self.outputs_root):
            directory.mkdir(parents=True, exist_ok=True)
        self.matrix = matrix or MatrixClient()
        self.identity = identity or IdentityResolver(litellm_url)
        self.max_book_bytes = max_book_bytes
        self.egress = egress if egress is not None else _load_egress_guard()
        self._lock = threading.RLock()

    # ------------------------------------------------------------ identity
    def authenticate(self, authorization: str | None) -> str:
        return self.identity.resolve(authorization)

    def _check_user(self, user: str) -> str:
        if user not in ALLOWED_USERS:
            raise ServiceError("this audiobook service is available only to chuck and dylan", 403, "forbidden")
        return user

    def _user_dir(self, root: Path, user: str) -> Path:
        self._check_user(user)
        return root / user

    # --------------------------------------------------------------- state
    def _record_path(self, user: str, book_id: str) -> Path:
        _safe_id(book_id, "book")
        return self._user_dir(self.state_root, user) / f"{book_id}.json"

    def _write_record(self, user: str, record: dict) -> dict:
        self._check_user(user)
        record = dict(record)
        record["user"] = user
        record["updated_at"] = _utc_now()
        path = self._record_path(user, record["book_id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            fd, temporary = tempfile.mkstemp(prefix=".record-", dir=str(path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(record, handle, ensure_ascii=False, indent=2, sort_keys=True)
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, path)
            finally:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
        return record

    def _read_record(self, user: str, book_id: str) -> dict | None:
        path = self._record_path(user, book_id)
        if not path.is_file():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(value, dict) and value.get("user") == user:
                return value
        except (OSError, json.JSONDecodeError):
            pass
        return None

    def _records(self, user: str) -> list[dict]:
        directory = self._user_dir(self.state_root, user)
        if not directory.is_dir():
            return []
        records = []
        for path in directory.glob("*.json"):
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(value, dict) and value.get("user") == user:
                    records.append(value)
            except (OSError, json.JSONDecodeError):
                continue
        return sorted(records, key=lambda item: item.get("updated_at", ""), reverse=True)

    def _find_job_record(self, user: str, job_id: str) -> dict | None:
        _safe_id(job_id, "job")
        for record in self._records(user):
            if record.get("job_id") == job_id:
                return record
        return None

    # -------------------------------------------------------------- staging
    def _new_book_dir(self, user: str, book_id: str) -> Path:
        directory = self._user_dir(self.incoming_root, user) / book_id
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def _copy_stream(self, source, destination: Path, content_length: int | None = None) -> tuple[int, str]:
        if content_length is not None and content_length > self.max_book_bytes:
            raise ServiceError("book exceeds the 500 MiB upload cap", 413, "too_large")
        digest = hashlib.sha256()
        total = 0
        partial = destination.with_name(destination.name + ".part")
        try:
            with partial.open("xb") as output:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > self.max_book_bytes:
                        raise ServiceError("book exceeds the 500 MiB upload cap", 413, "too_large")
                    digest.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            os.replace(partial, destination)
            os.chmod(destination, 0o600)
            return total, digest.hexdigest()
        except Exception:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def _copy_local(self, source: Path, destination: Path) -> tuple[int, str]:
        try:
            resolved = source.resolve(strict=True)
        except (OSError, FileNotFoundError) as exc:
            raise ServiceError("local book source does not exist", 400, "source_not_found") from exc
        try:
            resolved.relative_to(self.workspace_root)
        except ValueError as exc:
            raise ServiceError("local book source must be under /home/chuck/workspace", 400, "source_outside_workspace") from exc
        if not resolved.is_file():
            raise ServiceError("local book source is not a regular file", 400, "source_not_found")
        if resolved == destination.resolve():
            digest = hashlib.sha256()
            with resolved.open("rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
            return resolved.stat().st_size, digest.hexdigest()
        if resolved.stat().st_size > self.max_book_bytes:
            raise ServiceError("book exceeds the 500 MiB upload cap", 413, "too_large")
        with resolved.open("rb") as handle:
            return self._copy_stream(handle, destination, resolved.stat().st_size)

    def _url_parts(self, source_url: str) -> urllib.parse.SplitResult:
        parsed = urllib.parse.urlsplit(source_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ServiceError("book URL must be an http(s) URL", 400, "invalid_url")
        if parsed.username or parsed.password:
            raise ServiceError("book URL must not contain credentials", 400, "invalid_url")
        return parsed

    def _download_url(self, source_url: str, destination: Path) -> tuple[int, str]:
        self._url_parts(source_url)
        if self.egress is None:
            raise ServiceError("URL fetching is disabled because the egress guard is unavailable", 502, "upload_failed")

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(NoRedirect)
        current = source_url
        redirect_statuses = {301, 302, 303, 307, 308}
        for _ in range(self.egress.MAX_REDIRECTS + 1):
            try:
                self.egress.validate_url(current)
                request = urllib.request.Request(current, headers={"User-Agent": "homelab-audiobooks-pilot/1"})
                response = opener.open(request, timeout=45)
            except urllib.error.HTTPError as exc:
                location = exc.headers.get("Location")
                if exc.code in redirect_statuses and location:
                    try:
                        current = self.egress.resolve_redirect(current, location)
                    except Exception as redirect_exc:
                        raise ServiceError("book URL redirect was refused", 502, "upload_failed") from redirect_exc
                    exc.close()
                    continue
                raise ServiceError("book URL could not be downloaded", 502, "upload_failed") from exc
            except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
                # Do not include the URL: it can contain a query token.
                raise ServiceError("book URL could not be downloaded", 502, "upload_failed") from exc
            try:
                with response:
                    self.egress.validate_url(response.geturl())
                    length = response.headers.get("Content-Length")
                    content_length = int(length) if length and length.isdigit() else None
                    return self._copy_stream(response, destination, content_length)
            except ServiceError:
                raise
            except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
                raise ServiceError("book URL could not be downloaded", 502, "upload_failed") from exc
        raise ServiceError("book URL exceeded the redirect limit", 502, "upload_failed")

    def create_book(
        self,
        user: str,
        *,
        filename: str,
        source_path: str | None = None,
        source_url: str | None = None,
        stream=None,
        content_length: int | None = None,
        settings: dict | None = None,
    ) -> dict:
        self._check_user(user)
        if sum(value is not None for value in (source_path, source_url, stream)) != 1:
            raise ServiceError("provide exactly one of local path, URL, or upload stream")
        book_id = uuid.uuid4().hex[:12]
        directory = self._new_book_dir(user, book_id)
        destination = directory / _safe_filename(filename)
        if source_path is not None:
            size, digest = self._copy_local(Path(source_path), destination)
            origin = "local"
        elif source_url is not None:
            size, digest = self._download_url(source_url, destination)
            origin = "url"
        else:
            size, digest = self._copy_stream(stream, destination, content_length)
            origin = "upload"
        record = {
            "book_id": book_id,
            "title": Path(destination.name).stem,
            "filename": destination.name,
            "kind": "book",
            "origin": origin,
            "source_path": str(destination.resolve()),
            "source_sha256": digest,
            "source_size_bytes": size,
            "status": "staged",
            "settings": settings or _settings(),
            "artifacts": {},
            "created_at": _utc_now(),
        }
        return self._write_record(user, record)

    def create_upload(
        self,
        user: str,
        *,
        filename: str,
        stream,
        content_length: int | None,
        settings: dict | None = None,
    ) -> dict:
        return self.create_book(
            user,
            filename=filename,
            stream=stream,
            content_length=content_length,
            settings=settings,
        )

    async def create_upload_async(
        self,
        user: str,
        *,
        filename: str,
        stream,
        content_length: int | None,
        settings: dict | None = None,
    ) -> dict:
        """Async counterpart used by Starlette's bounded request stream."""
        self._check_user(user)
        if content_length is not None and content_length > self.max_book_bytes:
            raise ServiceError("book exceeds the 500 MiB upload cap", 413, "too_large")
        book_id = uuid.uuid4().hex[:12]
        directory = self._new_book_dir(user, book_id)
        destination = directory / _safe_filename(filename)
        partial = destination.with_name(destination.name + ".part")
        digest = hashlib.sha256()
        total = 0
        try:
            with partial.open("xb") as output:
                async for chunk in stream:
                    total += len(chunk)
                    if total > self.max_book_bytes:
                        raise ServiceError("book exceeds the 500 MiB upload cap", 413, "too_large")
                    digest.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            os.replace(partial, destination)
            os.chmod(destination, 0o600)
        except Exception:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        record = {
            "book_id": book_id,
            "title": Path(destination.name).stem,
            "filename": destination.name,
            "kind": "book",
            "origin": "upload",
            "source_path": str(destination.resolve()),
            "source_sha256": digest.hexdigest(),
            "source_size_bytes": total,
            "status": "staged",
            "settings": settings or _settings(),
            "artifacts": {},
            "created_at": _utc_now(),
        }
        return self._write_record(user, record)

    # -------------------------------------------------------------- submit
    def submit_book(
        self,
        user: str,
        *,
        book_id: str | None = None,
        book: str | None = None,
        force: bool = False,
        voice: str | None = None,
        style_prompt: str | None = None,
        max_chars: int | None = None,
        retries: int | None = None,
        ocr: bool | None = None,
        provider: str | None = None,
        client: str | None = None,
    ) -> dict:
        self._check_user(user)
        if bool(book_id) == bool(book):
            raise ServiceError("provide exactly one of book_id or book")
        if book is not None:
            if "://" in book:
                parsed = self._url_parts(book)
                filename = Path(parsed.path).name or "downloaded-book"
                record = self.create_book(user, filename=filename, source_url=book)
            else:
                source = Path(book)
                record = self.create_book(user, filename=source.name, source_path=str(source))
        else:
            record = self._read_record(user, _safe_id(book_id, "book"))
            if record is None:
                raise ServiceError("staged book not found for this user", 404, "not_found")
        base_settings = _settings() if book is not None else (record.get("settings") or _settings())
        overrides = {
            "voice": voice,
            "style_prompt": style_prompt,
            "max_chars": max_chars,
            "retries": retries,
            "ocr": ocr,
            "provider": provider,
        }
        settings = _settings(**{
            **base_settings,
            **{key: value for key, value in overrides.items() if value is not None},
        })
        # A retry of the same submit is idempotent unless force is explicit.
        if record.get("job_id") and not force:
            return {
                "book_id": record["book_id"],
                "job_id": record["job_id"],
                "status": _public_status(record.get("status", "queued")),
                "already_submitted": True,
                "style_application": _public_style(record.get("style_application")),
            }
        tag = _client_tag(client, f"audiobook/{record['book_id']}")
        record.update({"status": "submitting", "settings": settings, "error": None})
        record = self._write_record(user, record)
        try:
            result = self.matrix.submit_audiobook(
                record["source_path"],
                user=user,
                client=tag,
                **settings,
            )
        except (PipelineError, OSError) as exc:
            record["status"] = "error"
            record["error"] = "Matrix submission failed"
            self._write_record(user, record)
            raise ServiceError("Matrix submission failed", 502, "matrix_submit_failed") from exc
        job_id = result.get("job_id")
        if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id):
            raise ServiceError("Matrix returned an invalid job id", 502, "matrix_contract")
        record.update({"job_id": job_id, "status": "queued", "submitted_at": _utc_now(), "error": None})
        record = self._write_record(user, record)
        return {
            "book_id": record["book_id"],
            "job_id": job_id,
            "status": "queued",
            "client": tag,
            "voice": settings["voice"],
            "note": "Submission is non-blocking; poll audiobook_status. style_prompt is metadata unless Matrix reports style_application.applied=true.",
        }

    # -------------------------------------------------------------- status
    def _validate_job(
        self, user: str, job: dict, record: dict | None = None,
        requested_job_id: str | None = None,
    ) -> dict:
        """Enforce identity and namespace on every Matrix response."""
        if not isinstance(job, dict) or job.get("user") != user:
            # Unattributed legacy jobs and all other users remain invisible.
            raise ServiceError("job not found for this user", 404, "not_found")
        if not _is_audiobook_job(job):
            raise ServiceError("job not found for this user", 404, "not_found")
        if record is not None and record.get("job_id") != job.get("job_id") and record.get("job_id") != job.get("id"):
            raise ServiceError("job not found for this user", 404, "not_found")
        job = dict(job)
        job["job_id"] = str(job.get("job_id") or job.get("id") or "")
        if not job["job_id"]:
            raise ServiceError("Matrix returned an invalid job id", 502, "matrix_contract")
        if requested_job_id is not None and job["job_id"] != requested_job_id:
            raise ServiceError("job not found for this user", 404, "not_found")
        return job

    def _job_for_user(self, user: str, job_id: str, record: dict | None = None) -> dict:
        _safe_id(job_id, "job")
        try:
            job = self.matrix.job_status(job_id)
        except PipelineError as exc:
            if exc.status != 404:
                raise ServiceError("Matrix job lookup failed", 502, "matrix_job") from exc
            job = None
        if job is None:
            # The single-job route is live-only.  Recover finished books and
            # previews from the durable ledger before declaring them absent.
            for flow in ("audiobook", "tts"):
                try:
                    ledger = self.matrix.list_jobs(user=user, flow=flow, limit=200)
                except PipelineError as exc:
                    raise ServiceError(
                        "Matrix job ledger is unavailable", 502, "matrix_job"
                    ) from exc
                job = next(
                    (item for item in ledger.get("jobs", [])
                     if str(item.get("job_id") or item.get("id")) == job_id),
                    None,
                )
                if job is not None:
                    break
        if job is None:
            raise ServiceError("job not found for this user", 404, "not_found")
        return self._validate_job(user, job, record, requested_job_id=job_id)

    def _update_from_job(self, user: str, record: dict | None, job: dict) -> dict | None:
        if record is None:
            return None
        output = job.get("output") or {}
        record.update(
            {
                "status": _public_status(job.get("status", record.get("status", "unknown"))),
                "output": _public_output(output),
                "error": "Matrix job reported an error" if job.get("error") else None,
                "style_application": _public_style(output.get("style_application")),
                "finished_at": job.get("finished"),
            }
        )
        return self._write_record(user, record)

    def status(
        self,
        user: str,
        *,
        job_id: str | None = None,
        book_id: str | None = None,
        wait_seconds: float = 0,
    ) -> dict:
        self._check_user(user)
        if bool(job_id) == bool(book_id):
            raise ServiceError("provide exactly one of job_id or book_id")
        record = self._read_record(user, book_id) if book_id else self._find_job_record(user, job_id)
        if book_id and record is None:
            raise ServiceError("book not found for this user", 404, "not_found")
        if job_id:
            _safe_id(job_id, "job")
        else:
            job_id = record.get("job_id")
            if not job_id:
                return {
                    "book_id": book_id,
                    "status": _public_status(record.get("status", "staged")),
                    "record": _public_record(record),
                }
        try:
            job = self._job_for_user(user, job_id, record)
            if wait_seconds and job.get("status") not in {"done", "error", "timeout", "killed"}:
                try:
                    polled = self.matrix.poll_job(job_id, wait_seconds=wait_seconds)
                except PipelineError as exc:
                    if exc.status != 404:
                        raise ServiceError("Matrix job polling failed", 502, "matrix_job") from exc
                    # A job can move from the live registry to the durable
                    # ledger between polls; recover it before failing.
                    job = self._job_for_user(user, job_id, record)
                else:
                    job = self._validate_job(user, polled, record, requested_job_id=job_id)
        except ServiceError:
            raise
        record = self._update_from_job(user, record, job)
        public_job = _public_job(job)
        public_output = _public_output(job.get("output"))
        return {
            "book_id": record.get("book_id") if record else None,
            "job_id": job_id,
            "user": user,
            "status": _public_status(job.get("status")),
            "job": public_job,
            "output": public_output,
            "style_application": public_output.get("style_application"),
            "local_artifacts": _public_artifacts((record or {}).get("artifacts")),
            "record": _public_record(record),
        }

    # ------------------------------------------------------------- history
    def history(self, user: str, limit: int = 50) -> dict:
        self._check_user(user)
        limit = max(1, min(int(limit), 200))
        local = self._records(user)
        merged: dict[str, dict] = {}
        for record in local:
            key = record.get("job_id") or record["book_id"]
            merged[key] = {
                "book_id": record["book_id"],
                "job_id": record.get("job_id"),
                "title": record.get("title"),
                "kind": record.get("kind", "book"),
                "status": _public_status(record.get("status")),
                "created_at": record.get("created_at"),
                "updated_at": record.get("updated_at"),
                "local": True,
                "style_application": _public_style(record.get("style_application")),
            }
        try:
            for flow in ("audiobook", "tts"):
                ledger = self.matrix.list_jobs(user=user, flow=flow, limit=200)
                for job in ledger.get("jobs", []):
                    if job.get("user") != user or not _is_audiobook_job(job):
                        continue
                    job_id = job.get("job_id") or job.get("id")
                    if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id) or job_id in merged:
                        continue
                    merged[job_id] = {
                        "book_id": None,
                        "job_id": job_id,
                        "title": None,
                        "kind": "preview" if job.get("flow") == "tts" else "book",
                        "status": _public_status(job.get("status")),
                        "created_at": job.get("created"),
                        "updated_at": job.get("finished") or job.get("created"),
                        "local": False,
                        "style_application": _public_style((job.get("output") or {}).get("style_application")),
                    }
            warning = None
        except PipelineError as exc:
            warning = "Matrix ledger unavailable"
        values = sorted(merged.values(), key=lambda item: item.get("updated_at") or "", reverse=True)[:limit]
        result = {"user": user, "count": len(values), "jobs": values}
        if warning:
            result["ledger_warning"] = warning
        return result

    # -------------------------------------------------------------- resume
    def resume(
        self,
        user: str,
        job_id: str,
        *,
        voice: str | None = None,
        style_prompt: str | None = None,
        max_chars: int | None = None,
        retries: int | None = None,
        ocr: bool | None = None,
        provider: str | None = None,
        client: str | None = None,
    ) -> dict:
        self._check_user(user)
        _safe_id(job_id, "job")
        record = self._find_job_record(user, job_id)
        old_job = self._job_for_user(user, job_id, record)
        if old_job.get("flow") != "audiobook":
            raise ServiceError("only audiobook jobs can be resumed", 400, "invalid_flow")
        old_payload = old_job.get("payload") or {}
        # Matrix owns resume defaults.  Overrides are passed only when given;
        # the original payload is used to populate local display metadata.
        settings = {
            "voice": voice if voice is not None else (old_payload.get("voice") or "default"),
            "style_prompt": style_prompt if style_prompt is not None else (old_payload.get("style_prompt") or ""),
            "max_chars": max_chars if max_chars is not None else (old_payload.get("max_chars") or 6000),
            "retries": retries if retries is not None else (old_payload.get("retries") if old_payload.get("retries") is not None else 2),
            "ocr": ocr if ocr is not None else (old_payload.get("ocr") if old_payload.get("ocr") is not None else True),
            "provider": provider if provider is not None else (old_payload.get("provider") or "xtts-v2"),
        }
        settings = _settings(**settings)
        if record is None:
            book_id = uuid.uuid4().hex[:12]
            record = {
                "book_id": book_id,
                "title": f"resumed-{job_id}",
                "filename": None,
                "kind": "book",
                "origin": "resume",
                "source_path": None,
                "settings": settings,
                "artifacts": {},
                "created_at": _utc_now(),
            }
        tag = _client_tag(client, f"audiobook/{record['book_id']}")
        record.update({"status": "submitting", "settings": settings, "error": None})
        record = self._write_record(user, record)
        try:
            result = self.matrix.resume_audiobook(
                job_id,
                user=user,
                client=tag,
                voice=voice,
                style_prompt=style_prompt,
                max_chars=max_chars,
                retries=retries,
                ocr=ocr,
                provider=provider,
            )
        except (PipelineError, OSError) as exc:
            record["status"] = "error"
            record["error"] = "Matrix resume failed"
            self._write_record(user, record)
            raise ServiceError("Matrix resume failed", 502, "matrix_resume_failed") from exc
        new_job_id = result.get("job_id")
        if not isinstance(new_job_id, str) or not JOB_ID_RE.fullmatch(new_job_id):
            raise ServiceError("Matrix returned an invalid job id", 502, "matrix_contract")
        record.update(
            {
                "job_id": new_job_id,
                "resumed_from_job_id": job_id,
                "status": "queued",
                "submitted_at": _utc_now(),
                "error": None,
            }
        )
        record = self._write_record(user, record)
        return {"book_id": record["book_id"], "job_id": new_job_id, "resumed_from_job_id": job_id, "status": "queued", "client": tag}

    # -------------------------------------------------------------- preview
    def preview(
        self,
        user: str,
        *,
        text: str,
        voice: str = "default",
        style_prompt: str = "",
        client: str | None = None,
    ) -> dict:
        self._check_user(user)
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ServiceError("preview text must be non-empty and at most 4000 chars")
        settings = _settings(voice=voice, style_prompt=style_prompt)
        book_id = "preview_" + uuid.uuid4().hex[:12]
        tag = _client_tag(client, f"preview/{book_id}")
        record = {
            "book_id": book_id,
            "title": "voice preview",
            "filename": None,
            "kind": "preview",
            "origin": "preview",
            "source_path": None,
            "settings": settings,
            "artifacts": {},
            "status": "submitting",
            "created_at": _utc_now(),
            # /tts has no style_prompt parameter.  Keep the requested value
            # as metadata and make the limitation explicit in the response.
            "style_application": {
                "supported": False,
                "applied": False,
                "status": "unsupported",
                "reason": "The Matrix /tts preview endpoint has no style_prompt parameter; use audiobook_submit for the full-book style field and inspect style_application.",
            },
        }
        record = self._write_record(user, record)
        try:
            result = self.matrix.submit_preview(text, user=user, client=tag, voice=settings["voice"])
        except (PipelineError, OSError) as exc:
            record["status"] = "error"
            record["error"] = "Matrix preview submission failed"
            self._write_record(user, record)
            raise ServiceError("Matrix preview submission failed", 502, "matrix_preview_failed") from exc
        job_id = result.get("job_id")
        if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id):
            raise ServiceError("Matrix returned an invalid job id", 502, "matrix_contract")
        record.update({"job_id": job_id, "status": "queued", "submitted_at": _utc_now()})
        record = self._write_record(user, record)
        return {
            "book_id": book_id,
            "job_id": job_id,
            "status": "queued",
            "voice": settings["voice"],
            "style_application": _public_style(record["style_application"]),
            "note": "Preview is non-blocking; poll audiobook_status then audiobook_fetch artifact=preview.",
        }

    # --------------------------------------------------------------- fetch
    def fetch(self, user: str, job_id: str, artifact: str = "m4b") -> dict:
        self._check_user(user)
        _safe_id(job_id, "job")
        if artifact not in ("m4b", "manifest", "cover", "preview"):
            raise ServiceError("artifact must be m4b, manifest, cover, or preview")
        record = self._find_job_record(user, job_id)
        job = self._job_for_user(user, job_id, record)
        if job.get("status") != "done":
            raise ServiceError("job is not done; wait for done before fetching", 409, "job_not_done")
        output = job.get("output") or {}
        if artifact == "m4b":
            host_path = output.get("m4b") or output.get("audiobook")
        elif artifact == "preview":
            host_path = output.get("audio") or output.get("m4b") or output.get("audiobook")
        else:
            host_path = output.get(artifact)
        if not host_path:
            raise ServiceError(f"job output has no {artifact} artifact", 404, "artifact_not_found")
        if not isinstance(host_path, str) or "media_jobs/" not in host_path:
            raise ServiceError("Matrix returned an unsafe artifact path", 502, "matrix_contract")
        relative = host_path.split("media_jobs/", 1)[1]
        if relative.split("/", 1)[0] != job_id:
            raise ServiceError("Matrix artifact belongs to a different job", 502, "matrix_contract")
        destination = self._user_dir(self.outputs_root, user) / job_id
        try:
            local_path = self.matrix.fetch_file(host_path, str(destination))
        except (PipelineError, OSError) as exc:
            raise ServiceError("Matrix artifact fetch failed", 502, "artifact_fetch_failed") from exc
        artifacts = dict((record or {}).get("artifacts", {}))
        artifacts[artifact] = local_path
        if record is not None:
            record["artifacts"] = artifacts
            record["output"] = _public_output(output)
            record["style_application"] = _public_style(output.get("style_application"))
            record = self._write_record(user, record)
        os.chmod(local_path, 0o600)
        size = Path(local_path).stat().st_size
        return {
            "job_id": job_id,
            "artifact": artifact,
            "local_path": local_path,
            "size_bytes": size,
            "output": _public_output(output),
            "style_application": _public_style(output.get("style_application")),
            "note": "local_path is on the client workspace mount, not a Matrix host path",
        }

    # --------------------------------------------------------------- voices
    def voices(self, user: str) -> dict:
        self._check_user(user)
        try:
            values = self.matrix.voices()
        except PipelineError as exc:
            raise ServiceError("Matrix voice catalog unavailable", 502, "matrix_voices") from exc
        voices = []
        for value in values:
            if not isinstance(value, dict) or not value.get("name"):
                continue
            voices.append(
                {
                    key: value.get(key)
                    # Voice style/sample fields can be free text or host
                    # paths; the audiobook catalog exposes bounded metadata only.
                    for key in ("name", "description", "gender", "protected", "ref_exists")
                    if key in value
                }
            )
        return {"user": user, "voices": voices, "count": len(voices)}

    def health(self) -> dict:
        try:
            self.matrix.health()
            return {"ok": True}
        except PipelineError as exc:
            return {"ok": False, "matrix_error": "Matrix unavailable"}

"""Small, non-blocking HTTP client for Matrix's audiobook endpoints.

This module deliberately contains no FastMCP code.  It is also usable from
standalone tests and from the CLI.  Matrix remains the OCR/ingestion/TTS
worker; this container is only a thin, per-user bridge.

All job submissions return a job id immediately.  Callers poll with
``job_status``/``poll_job``; no tool call waits for a whole book.
"""
from __future__ import annotations

import http.client
import json
import mimetypes
import os
import re
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


JOB_PREFIX = "/home/chuck/data/comfyui/run/"
MEDIA_JOBS_PREFIX = JOB_PREFIX + "media_jobs/"
TERMINAL_STATUSES = {"done", "error", "timeout", "killed"}


class PipelineError(Exception):
    """A Matrix HTTP or contract error (safe to return to an MCP caller)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _json_error(body: bytes) -> str:
    try:
        value = json.loads(body)
        if isinstance(value, dict):
            value = value.get("detail", value)
        return str(value)[:600]
    except Exception:
        return body.decode("utf-8", "replace")[:600]


def _safe_relative_job_path(host_path: str) -> str:
    """Return Matrix's job-relative ``<job_id>/<filename>`` path.

    ``/files/{name}`` is relative to the pipeline's media_jobs directory;
    including the media_jobs prefix a second time produces a 404.
    """
    if not isinstance(host_path, str) or not host_path:
        raise PipelineError("Matrix returned an empty artifact path")
    decoded = host_path
    for _ in range(3):
        decoded = urllib.parse.unquote(decoded)
    if "\\" in decoded or "://" in decoded or any(ord(char) < 32 or ord(char) == 127 for char in decoded):
        raise PipelineError("unsafe Matrix artifact path")
    if re.search(r"(?:^|/)\.\.(?:/|$)", decoded):
        raise PipelineError("unsafe Matrix artifact path")
    if host_path.startswith(MEDIA_JOBS_PREFIX):
        rel = host_path[len(MEDIA_JOBS_PREFIX):]
    elif host_path.startswith("media_jobs/"):
        rel = host_path[len("media_jobs/"):]
    else:
        raise PipelineError(f"artifact is outside the Matrix media_jobs directory: {host_path!r}")
    parts = rel.split("/")
    if len(parts) < 2 or any(part in ("", ".", "..") for part in parts):
        raise PipelineError(f"unsafe Matrix artifact path: {host_path!r}")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", parts[0]):
        raise PipelineError(f"invalid Matrix job directory: {host_path!r}")
    return rel


def _form_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


class MatrixClient:
    def __init__(self, base_url: str = "http://192.168.4.55:8189", timeout: float = 60):
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.poll = 2.0

    # ---------------------------------------------------------------- HTTP
    def _url(self, path: str) -> str:
        return self.base + path

    def _get_json(self, path: str, timeout: float | None = None, headers: dict | None = None) -> dict:
        request = urllib.request.Request(self._url(path), headers=headers or {})
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                raw = response.read(8 * 1024 * 1024 + 1)
                if len(raw) > 8 * 1024 * 1024:
                    raise PipelineError("Matrix JSON response exceeded 8 MiB")
                value = json.loads(raw)
                if not isinstance(value, dict):
                    raise PipelineError("Matrix returned a non-object JSON response")
                return value
        except PipelineError:
            raise
        except urllib.error.HTTPError as exc:
            raise PipelineError(
                f"GET {path} -> HTTP {exc.code}: {_json_error(exc.read())}", exc.code
            ) from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise PipelineError(f"GET {path} failed: {exc}") from exc

    def _post_json(self, path: str, payload: dict, timeout: float | None = None, headers: dict | None = None) -> dict:
        request_headers = {"Content-Type": "application/json"}
        request_headers.update(headers or {})
        request = urllib.request.Request(
            self._url(path),
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers=request_headers,
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                raw = response.read(8 * 1024 * 1024 + 1)
                if len(raw) > 8 * 1024 * 1024:
                    raise PipelineError("Matrix JSON response exceeded 8 MiB")
                value = json.loads(raw)
                if not isinstance(value, dict):
                    raise PipelineError("Matrix returned a non-object JSON response")
                return value
        except PipelineError:
            raise
        except urllib.error.HTTPError as exc:
            raise PipelineError(
                f"POST {path} -> HTTP {exc.code}: {_json_error(exc.read())}", exc.code
            ) from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise PipelineError(f"POST {path} failed: {exc}") from exc

    # ------------------------------------------------------- streaming POST
    def _post_multipart(self, path: str, filepath: str, fields: dict, headers: dict | None = None, filename: str | None = None) -> dict:
        """POST one file without reading the book into memory.

        A Content-Length is calculated from the file size and the small form
        headers.  The file is sent in 1 MiB chunks.  This matters for EPUB/PDF
        inputs, which can be large and must not become a second copy in RAM.
        """
        source = Path(filepath)
        if not source.is_file():
            raise PipelineError(f"book source is not a file: {filepath}")
        size = source.stat().st_size
        boundary = "----audiobook" + uuid.uuid4().hex
        filename = filename or source.name
        if not filename or any(ord(char) < 32 or ord(char) == 127 for char in filename):
            raise PipelineError("unsafe upload filename")
        filename = filename.replace("\\", "_").replace('"', "_")
        prefix = bytearray()
        for key, value in fields.items():
            if value is None:
                continue
            prefix.extend(
                (
                    f"--{boundary}\r\nContent-Disposition: form-data; "
                    f"name=\"{key}\"\r\n\r\n{_form_value(value)}\r\n"
                ).encode("utf-8")
            )
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        prefix.extend(
            (
                f"--{boundary}\r\nContent-Disposition: form-data; "
                f"name=\"file\"; filename=\"{filename}\"\r\n"
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode("utf-8")
        )
        suffix = f"\r\n--{boundary}--\r\n".encode("ascii")
        parsed = urllib.parse.urlsplit(self.base)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise PipelineError(f"unsupported Matrix URL: {self.base!r}")
        connection_class = (
            http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        )
        connection = connection_class(parsed.hostname, parsed.port, timeout=900)
        request_path = (parsed.path.rstrip("/") if parsed.path else "") + path
        try:
            connection.putrequest("POST", request_path)
            for key, value in (headers or {}).items():
                connection.putheader(key, value)
            connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
            connection.putheader("Content-Length", str(len(prefix) + size + len(suffix)))
            connection.endheaders()
            connection.send(bytes(prefix))
            with source.open("rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    connection.send(chunk)
            connection.send(suffix)
            response = connection.getresponse()
            raw = response.read(8 * 1024 * 1024 + 1)
            if response.status >= 400:
                raise PipelineError(
                    f"POST {path} -> HTTP {response.status}: {_json_error(raw)}", response.status
                )
            try:
                value = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise PipelineError("Matrix upload returned invalid JSON") from exc
            if not isinstance(value, dict):
                raise PipelineError("Matrix upload returned a non-object JSON response")
            return value
        except PipelineError:
            raise
        except (OSError, http.client.HTTPException, TimeoutError) as exc:
            raise PipelineError(f"POST {path} failed: {exc}") from exc
        finally:
            connection.close()

    # ------------------------------------------------------------- public API
    def health(self) -> dict:
        return self._get_json("/health", timeout=15)

    def voices(self) -> list[dict]:
        value = self._get_json("/voices", timeout=30)
        voices = value.get("voices", [])
        if not isinstance(voices, list):
            raise PipelineError("Matrix /voices returned an invalid voice catalog")
        return voices

    def job_status(self, job_id: str) -> dict:
        if not isinstance(job_id, str) or not job_id or "/" in job_id:
            raise PipelineError("invalid job id")
        value = self._get_json(f"/jobs/{urllib.parse.quote(job_id, safe='')}")
        # The single-job endpoint calls this field `id`; the ledger calls it
        # `job_id`.  Normalize once so service/code never depends on the route.
        # Some Matrix responses include an explicit null job_id alongside
        # the canonical id. setdefault() would preserve that null.
        if not value.get("job_id"):
            value["job_id"] = value.get("id")
        return value

    def list_jobs(self, user: str | None, flow: str = "audiobook", limit: int = 200, client: str | None = None) -> dict:
        # Owner history always supplies a user.  The generic-media guard uses
        # an empty user deliberately: omitting the query parameter is required
        # to find finished jobs in the durable ledger when the live route 404s.
        filters = {"flow": flow, "limit": max(1, min(int(limit), 200))}
        if user:
            filters["user"] = user
        if client:
            filters["client"] = client
        query = urllib.parse.urlencode(filters)
        return self._get_json(f"/jobs?{query}", timeout=60)

    def poll_job(self, job_id: str, wait_seconds: float = 0) -> dict:
        """Poll for at most wait_seconds; return the latest job even while running."""
        wait_seconds = max(0.0, min(float(wait_seconds), 25.0))
        deadline = time.monotonic() + wait_seconds
        while True:
            job = self.job_status(job_id)
            if job.get("status") in TERMINAL_STATUSES or time.monotonic() >= deadline:
                return job
            time.sleep(min(self.poll, max(0.0, deadline - time.monotonic())))

    def stage_upload(self, source_path: str) -> dict:
        """Stage through the same Matrix ``/upload`` relay target as Filebridge.

        No caller credential is accepted or forwarded by this method.  The
        returned path is private to the owner-scoped workflow journal.
        """
        value = self._post_multipart("/upload", source_path, {})
        if not isinstance(value.get("path"), str) or not value["path"]:
            raise PipelineError("Matrix upload returned no staged path")
        return value

    def submit_audiobook_source(
        self,
        source_path: str,
        *,
        user: str,
        client: str,
        voice: str = "default",
        style_prompt: str = "",
        max_chars: int = 6000,
        retries: int = 2,
        ocr: bool = True,
        provider: str = "xtts-v2",
    ) -> dict:
        """Submit a previously staged source through canonical JSON /audiobook."""
        payload = {
            "source": source_path,
            "user": user,
            "client": client,
            "voice": voice,
            "style_prompt": style_prompt,
            "max_chars": max_chars,
            "retries": retries,
            "ocr": ocr,
            "provider": provider,
        }
        value = self._post_json("/audiobook", payload)
        if not value.get("job_id") and value.get("id"):
            value["job_id"] = value["id"]
        if not value.get("job_id"):
            raise PipelineError("Matrix /audiobook response has no job_id")
        return value

    def submit_audiobook(
        self,
        source_path: str,
        *,
        user: str,
        client: str,
        voice: str = "default",
        style_prompt: str = "",
        max_chars: int = 6000,
        retries: int = 2,
        ocr: bool = True,
        provider: str = "xtts-v2",
    ) -> dict:
        """Retired compatibility shim; never submits through the legacy route."""
        raise PipelineError(
            "legacy audiobook submission is retired; use Filebridge staging and "
            "submit_audiobook_source through the owner-scoped workflow",
            410,
        )

    def submit_preview(self, text: str, *, user: str, client: str, voice: str) -> dict:
        value = self._post_json(
            "/tts", {"text": text, "voice": voice, "user": user, "client": client}
        )
        if not value.get("job_id") and value.get("id"):
            value["job_id"] = value["id"]
        if not value.get("job_id"):
            raise PipelineError("Matrix /tts response has no job_id")
        return value

    def resume_audiobook(
        self,
        resume_job_id: str,
        *,
        user: str,
        client: str,
        voice: str | None = None,
        style_prompt: str | None = None,
        max_chars: int | None = None,
        retries: int | None = None,
        ocr: bool | None = None,
        provider: str | None = None,
    ) -> dict:
        # Only include explicit overrides.  Matrix's resume path reads the
        # original manifest when these are absent.
        payload = {
            "resume_job_id": resume_job_id,
            "user": user,
            "client": client,
        }
        for key, value in {
            "voice": voice,
            "style_prompt": style_prompt,
            "max_chars": max_chars,
            "retries": retries,
            "ocr": ocr,
            "provider": provider,
        }.items():
            if value is not None:
                payload[key] = value
        value = self._post_json("/audiobook", payload)
        if not value.get("job_id") and value.get("id"):
            value["job_id"] = value["id"]
        if not value.get("job_id"):
            raise PipelineError("Matrix /audiobook response has no job_id")
        return value

    # ------------------------------------------------------------- downloads
    def _open_artifact(self, host_path: str):
        rel = _safe_relative_job_path(host_path)
        url = self._url("/files/" + urllib.parse.quote(rel, safe=""))
        try:
            return urllib.request.urlopen(url, timeout=900)
        except urllib.error.HTTPError as exc:
            raise PipelineError(
                f"GET artifact -> HTTP {exc.code}: {_json_error(exc.read())}", exc.code
            ) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise PipelineError(f"GET artifact failed: {exc}") from exc

    def fetch_file(self, host_path: str, local_dir: str, max_bytes: int = 500 * 1024 * 1024) -> str:
        """Download an artifact into local_dir, never overwriting a collision."""
        rel = _safe_relative_job_path(host_path)
        destination_dir = Path(local_dir).resolve()
        destination_dir.mkdir(parents=True, exist_ok=True)
        filename = Path(rel).name
        if not filename or filename in (".", ".."):
            raise PipelineError("Matrix artifact has no usable filename")
        destination = destination_dir / filename
        if destination.exists():
            stem, dot, extension = filename.partition(".")
            base, suffix = (stem, "." + extension) if dot else (filename, "")
            number = 2
            while True:
                candidate = destination_dir / f"{base}_{number}{suffix}"
                if not candidate.exists():
                    destination = candidate
                    break
                number += 1
        partial = destination.with_name(destination.name + ".part")
        try:
            with self._open_artifact(host_path) as response, partial.open("xb") as output:
                total = 0
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise PipelineError("Matrix artifact exceeded the 500 MiB download cap")
                    output.write(chunk)
            os.replace(partial, destination)
            return str(destination.resolve())
        except Exception:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def fetch_json(self, host_path: str, max_bytes: int = 4 * 1024 * 1024) -> dict:
        with self._open_artifact(host_path) as response:
            raw = response.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise PipelineError("Matrix manifest exceeded the 4 MiB read cap")
            try:
                value = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise PipelineError("Matrix manifest is not valid JSON") from exc
            if not isinstance(value, dict):
                raise PipelineError("Matrix manifest is not a JSON object")
            return value

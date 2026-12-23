"""Authenticated client for the internal Filebridge audiobook edge.

The edge owns owner checks and Matrix access.  This client never accepts a
caller-selected owner and never forwards credentials to Matrix.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid

from audiobook_pipeline_client import MatrixClient, PipelineError


JOB_RE = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
RETRY_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
ARTIFACT_RE = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


def _authorization(value: str | None) -> str:
    if not isinstance(value, str) or not value.lower().startswith("bearer ") or not value[7:].strip():
        raise PipelineError("Authorization Bearer key required")
    return value


class FilebridgeClient(MatrixClient):
    """JSON/multipart and artifact access through the Filebridge boundary."""

    def action(self, action: str, payload: dict, authorization: str | None) -> dict:
        if action not in {"submit", "resume", "preview"}:
            raise PipelineError("unsupported audiobook action")
        body = {"action": action}
        body.update(payload)
        # Owner and client identity are server-derived by Filebridge.  Reject
        # attempts to smuggle either into the action payload.
        if "user" in payload or "client" in payload or "action" in payload:
            raise PipelineError("caller-selected identity or action is not accepted")
        return self._post_json(
            "/media/audiobook/actions", body, headers={"Authorization": _authorization(authorization)}
        )

    def get_json(self, path: str, authorization: str | None) -> dict:
        parsed = urllib.parse.urlsplit(path)
        if parsed.scheme or parsed.netloc or not re.fullmatch(
            r"/media/audiobook/(?:jobs|uploads|submissions)(?:/[A-Za-z0-9_.%/-]+)?",
            parsed.path,
        ):
            raise PipelineError("unsupported Filebridge read path")
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        if set(query) - {"limit", "wait_seconds"} or any(
            len(values) != 1 for values in query.values()
        ):
            raise PipelineError("unsupported Filebridge read query")
        return self._get_json(path, headers={"Authorization": _authorization(authorization)})

    def upload_file(
        self,
        source_path: str,
        *,
        upload_id: str,
        filename: str,
        authorization: str | None,
    ) -> dict:
        if not RETRY_RE.fullmatch(upload_id):
            raise PipelineError("invalid upload id")
        return self._post_multipart(
            "/media/audiobook/upload",
            source_path,
            {"upload_id": upload_id},
            headers={"Authorization": _authorization(authorization)},
            filename=filename,
        )

    def fetch_artifact(
        self,
        job_id: str,
        artifact: str,
        local_dir: str,
        authorization: str | None,
        max_bytes: int = 500 * 1024 * 1024,
    ) -> dict:
        if not JOB_RE.fullmatch(job_id) or not ARTIFACT_RE.fullmatch(artifact):
            raise PipelineError("invalid artifact id")
        path = (
            "/media/audiobook/jobs/" + urllib.parse.quote(job_id, safe="")
            + "/artifacts/" + urllib.parse.quote(artifact, safe="")
        )
        request = urllib.request.Request(
            self._url(path), headers={"Authorization": _authorization(authorization)}
        )
        try:
            response = urllib.request.urlopen(request, timeout=900)
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            raise PipelineError("Filebridge artifact download failed") from exc
        base_dir = Path(local_dir).resolve()
        destination_dir = (base_dir / job_id).resolve()
        try:
            destination_dir.relative_to(base_dir)
        except ValueError as exc:
            raise PipelineError("unsafe artifact destination") from exc
        destination_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(destination_dir, 0o700)
        filename = f"{job_id}.{artifact}"
        disposition = response.headers.get("Content-Disposition", "")
        match = re.search(r"filename=\"?([^\";]+)\"?", disposition)
        if match:
            candidate = match.group(1).replace("\\", "/").rsplit("/", 1)[-1]
            if (
                candidate
                and candidate not in {".", ".."}
                and len(candidate) <= 180
                and all(ord(char) >= 32 and ord(char) != 127 for char in candidate)
            ):
                filename = candidate
        if not ARTIFACT_RE.fullmatch(Path(filename).suffix.lstrip(".")) and artifact == "manifest":
            filename = f"{job_id}.json"
        destination = destination_dir / filename
        if destination.exists():
            destination = destination_dir / f"{job_id}-{uuid.uuid4().hex}.{artifact}"
        partial = destination.with_name(destination.name + ".part")
        total = 0
        try:
            # Do not follow a pre-existing .part symlink while writing.
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            fd = os.open(partial, flags, 0o600)
            with os.fdopen(fd, "wb") as output, response:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise PipelineError("audiobook artifact exceeded the download cap")
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            os.replace(partial, destination)
            os.chmod(destination, 0o600)
            return {
                "job_id": job_id,
                "artifact": artifact,
                "local_path": str(destination),
                "size_bytes": total,
            }
        except Exception:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass
            raise

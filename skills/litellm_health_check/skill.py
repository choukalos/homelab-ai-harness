#!/usr/bin/env python3
"""
litellm_health_check skill — LiteLLM proxy outage poller.

Purpose:
  Request metrics only show model health while traffic flows. This skill
  probes the proxy on a 5-minute schedule so a dead upstream surfaces
  even with zero traffic — the macstudio OMLX outage (dead since at least
  2026-11-17) sat undetected for days because nothing polled /health
  (tier2-litellm-health-visibility).

Workflow (two-stage probe, 2026-11-30 fix):
  1. GET {proxy_url}/health/liveliness (fast, no key) — is the proxy
     process up at all?
  2. If alive: GET {proxy_url}/health with the LiteLLM key (the runner's
     LITELLM_API_KEY by default; `api_key` param overrides). NOTE: /health
     can take ~60s when a deployment's health probe hangs (e.g. an
     unloaded ollama model on matrix:11434), so the timeout is 90s and
     the skill's max_runtime is 120s.
  3. Healthy (HTTP 200 + empty unhealthy_endpoints): SILENT — remove any
     existing alert file.
  4. Unhealthy (liveliness failed, unhealthy_endpoints non-empty, /health
     timed out while liveliness passed, non-200, or unparseable payload):
     write/refresh the alert file in the RUNNER LOG DIR (non-public —
     2026-11-30: moved out of the public blog drop zone, where it was
     being rewritten every 5 min at
     https://choukalos.com/files/briefs/litellm-health-alert.md).
     Rewrite throttle: the file is rewritten only when the alert is NEW,
     the reason CHANGED (state transition), or the last rewrite is more
     than 1 hour old — no more 5-minute churn. The file keeps the FIRST
     detection timestamp and refreshes last_confirmed on every unhealthy
     check.

Constraints:
  - No LLM, no MCP — stdlib urllib only (works standalone and via runner).
  - Writes only the alert file (atomic tmp+replace) and its own logs.
  - Fail-closed: any probe error is treated as unhealthy (an outage
    detector that goes quiet when it cannot verify is worse than one
    that over-alerts).
  - Max runtime: 120 seconds.

See skill.yml for the manifest and README.md for usage.
"""

import argparse
import json
import logging
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("skill.litellm_health_check")

# ---------------------------------------------------------------------------
# Configuration (env-overridable; params override env)
# ---------------------------------------------------------------------------

DEFAULT_PROXY_URL = os.environ.get("LITELLM_BASE_URL", "http://litellm-proxy:4000")
# 2026-11-30: alert file moved OUT of the public blog drop zone (it was
# being rewritten every 5 min at https://choukalos.com/files/briefs/ —
# visible public-surface churn + personal-infra detail on a public path).
# New home: the runner's own log dir (mounted rw, chuck-owned, non-public).
DEFAULT_ALERT_PATH = os.environ.get(
    "LITELLM_HEALTH_ALERT_PATH",
    "/home/chuck/data/logs/skill_runner/litellm-health-alert.md",
)
DEFAULT_TIMEOUT_SECS = 90  # /health can take ~60s when a probe hangs (see docstring)
LIVENESS_TIMEOUT_SECS = 10
REWRITE_MIN_INTERVAL_SECS = 3600  # throttle: max one rewrite per hour while continuously unhealthy
ERROR_TRUNCATE_CHARS = 300  # per-endpoint error detail in the alert file
_FIRST_DETECTED_RE = re.compile(r"\*\*first_detected:\*\*\s*(\S+)")
_LAST_WRITTEN_RE = re.compile(r"\*\*last_written:\*\*\s*(\S+)")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _log(job: Any, msg: str) -> None:
    """Log to the job (when running via the runner) and the logger."""
    logger.info(msg)
    if job is not None and hasattr(job, "add_log"):
        job.add_log(msg)


def _truncate(text: str, limit: int = ERROR_TRUNCATE_CHARS) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit] + " …(truncated)"


def _md_cell(text: str) -> str:
    """Make a string safe for a markdown table cell (single line)."""
    return _truncate(text).replace("|", "\\|").replace("\n", " ").strip()


def _probe_liveliness(proxy_url: str, timeout: int = LIVENESS_TIMEOUT_SECS) -> bool:
    """
    GET {proxy_url}/health/liveliness (no key needed).

    Fast liveness check: distinguishes "proxy process is down" from
    "/health is slow because an upstream health probe is hanging".
    """
    url = proxy_url.rstrip("/") + "/health/liveliness"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError, TimeoutError, urllib.error.HTTPError):
        return False


def _probe_health(
    proxy_url: str, api_key: str, timeout: int
) -> tuple[bool, dict[str, Any]]:
    """
    GET {proxy_url}/health with a Bearer key.

    Returns (healthy, detail). On healthy: detail carries the endpoint
    lists. On unhealthy: detail carries `reason` (and the endpoint lists
    when the payload was parseable). Fail-closed: any error -> unhealthy.
    """
    url = proxy_url.rstrip("/") + "/health"
    req = urllib.request.Request(url, method="GET")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    req.add_header("Accept", "application/json")

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail_body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return False, {
            "reason": f"proxy /health returned HTTP {exc.code}",
            "detail": _truncate(detail_body),
        }
    except TimeoutError:
        # Distinguished from URLError below: liveliness already told us
        # the proxy process is up, so this is a SLOW /health (a hung
        # upstream health probe), not an outage. run() annotates.
        return False, {
            "reason": "slow_health",
            "detail": f"GET {url} did not return within {timeout}s",
        }
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", None) or str(exc)
        return False, {
            "reason": f"proxy unreachable at {url}: {reason}",
        }

    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return False, {
            "reason": "proxy /health returned HTTP 200 but an unparseable payload",
            "detail": _truncate(body),
        }
    if not isinstance(payload, dict):
        return False, {
            "reason": "proxy /health returned an unexpected payload shape",
            "detail": _truncate(body),
        }

    healthy_eps = payload.get("healthy_endpoints") or []
    unhealthy_eps = payload.get("unhealthy_endpoints") or []
    if status != 200:
        return False, {
            "reason": f"proxy /health returned HTTP {status}",
            "healthy_endpoints": healthy_eps,
            "unhealthy_endpoints": unhealthy_eps,
        }
    if unhealthy_eps:
        return False, {
            "reason": f"{len(unhealthy_eps)} unhealthy endpoint(s) reported by /health",
            "healthy_endpoints": healthy_eps,
            "unhealthy_endpoints": unhealthy_eps,
        }
    return True, {
        "reason": "all endpoints healthy",
        "healthy_endpoints": healthy_eps,
        "unhealthy_endpoints": [],
    }


def _render_alert(
    detail: dict[str, Any],
    proxy_url: str,
    now: datetime,
    first_detected: str,
    last_written: str,
) -> str:
    """Render the alert markdown (non-public runner-log alert file)."""
    lines = [
        "# ⚠️ LiteLLM proxy health alert",
        "",
        f"- **status:** UNHEALTHY — {detail.get('reason', 'unknown')}",
        f"- **first_detected:** {first_detected}",
        f"- **last_confirmed:** {now.isoformat()}",
        f"- **last_written:** {last_written}",
        f"- **proxy:** {proxy_url}",
        "",
    ]
    unhealthy = detail.get("unhealthy_endpoints") or []
    if unhealthy:
        lines += [
            "## Unhealthy endpoints",
            "",
            "| api_base | model | error |",
            "|---|---|---|",
        ]
        for ep in unhealthy:
            if not isinstance(ep, dict):
                continue
            lines.append(
                "| {} | {} | {} |".format(
                    _md_cell(ep.get("api_base", "")),
                    _md_cell(ep.get("model", "")),
                    _md_cell(ep.get("error", "")),
                )
            )
        lines.append("")
    if detail.get("detail"):
        lines += ["## Detail", "", "```", _truncate(detail["detail"], 1000), "```", ""]
    healthy = detail.get("healthy_endpoints") or []
    if healthy:
        lines += [
            "## Healthy endpoints (for reference)",
            "",
            "| api_base | model |",
            "|---|---|",
        ]
        for ep in healthy:
            if not isinstance(ep, dict):
                continue
            lines.append(
                f"| {_md_cell(ep.get('api_base', ''))} | {_md_cell(ep.get('model', ''))} |"
            )
        lines.append("")
    lines += [
        "_Checked every 5 minutes by the `litellm_health_check` scheduled job",
        "(proposals/2026-11-19-tier2-litellm-health-visibility). This file is removed",
        "automatically on the next healthy check. While continuously unhealthy it is",
        "rewritten only on a state change or at most once per hour._",
        "",
    ]
    return "\n".join(lines)


def _existing_alert_state(alert_path: Path) -> tuple[str, str, str]:
    """
    Read (first_detected, last_written, reason) from an existing alert
    file. Missing fields -> empty strings. Never raises.
    """
    first_detected = last_written = reason = ""
    try:
        if alert_path.is_file():
            existing = alert_path.read_text(encoding="utf-8", errors="replace")
            m = _FIRST_DETECTED_RE.search(existing)
            if m:
                first_detected = m.group(1)
            m = _LAST_WRITTEN_RE.search(existing)
            if m:
                last_written = m.group(1)
            m = re.search(r"\*\*status:\*\*\s*UNHEALTHY — (.+)$", existing, re.M)
            if m:
                reason = m.group(1).strip()
    except OSError as exc:
        logger.warning("Could not read existing alert file (%s) — using now.", exc)
    return first_detected, last_written, reason


def _rewrite_needed(
    alert_path: Path, detail: dict[str, Any], now: datetime
) -> tuple[bool, str]:
    """
    Rewrite throttle (2026-11-30): while continuously unhealthy, rewrite
    only when the alert is NEW, the reason CHANGED (state transition), or
    the last rewrite is older than REWRITE_MIN_INTERVAL_SECS. Returns
    (needed, why).
    """
    first_detected, last_written, old_reason = _existing_alert_state(alert_path)
    if not first_detected:
        return True, "new alert"
    new_reason = str(detail.get("reason", ""))
    if old_reason and old_reason != new_reason:
        return True, f"state change: {old_reason!r} -> {new_reason!r}"
    if last_written:
        try:
            age = (now - datetime.fromisoformat(last_written)).total_seconds()
        except ValueError:
            age = float("inf")
        if age >= REWRITE_MIN_INTERVAL_SECS:
            return True, f"last rewrite {int(age // 60)} min ago (>= {REWRITE_MIN_INTERVAL_SECS // 60} min)"
        return False, f"unchanged, last rewrite {int(age // 60)} min ago (< {REWRITE_MIN_INTERVAL_SECS // 60} min)"
    return True, "no last_written in existing file"


def _write_alert(
    alert_path: Path, detail: dict[str, Any], proxy_url: str, now: datetime
) -> str:
    """
    Write/refresh the alert file (atomic). Preserves the original
    first_detected timestamp when the file already exists.
    """
    first_detected, _last_written, _old_reason = _existing_alert_state(alert_path)
    if not first_detected:
        first_detected = now.isoformat()

    content = _render_alert(detail, proxy_url, now, first_detected, now.isoformat())
    alert_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = alert_path.with_name(alert_path.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, alert_path)
    return first_detected


def _remove_alert(alert_path: Path) -> bool:
    """Remove the alert file if present (healthy -> silent). Returns True if removed."""
    try:
        if alert_path.is_file():
            alert_path.unlink()
            return True
    except OSError as exc:
        logger.warning("Could not remove alert file %s: %s", alert_path, exc)
    return False


# ---------------------------------------------------------------------------
# Skill entry point
# ---------------------------------------------------------------------------


def run(
    params: Optional[dict[str, Any]] = None,
    job: Any = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """
    Probe the LiteLLM proxy (liveliness + /health) and alert via the
    non-public runner-log alert file when unhealthy. See module docstring
    for the contract.
    """
    params = params or {}
    proxy_url = str(
        params.get("proxy_url") or os.environ.get("LITELLM_BASE_URL") or DEFAULT_PROXY_URL
    ).rstrip("/")
    api_key = str(
        params.get("api_key")
        or os.environ.get("LITELLM_API_KEY")
        or os.environ.get("LITELLM_MASTER_KEY")
        or ""
    )
    alert_path = Path(
        str(params.get("alert_path") or os.environ.get("LITELLM_HEALTH_ALERT_PATH") or DEFAULT_ALERT_PATH)
    )
    try:
        timeout = int(params.get("timeout_seconds") or DEFAULT_TIMEOUT_SECS)
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT_SECS

    now = datetime.now(timezone.utc)

    # Stage 1: fast liveness (no key). Distinguishes "proxy down" from
    # "/health slow because an upstream health probe is hanging".
    _log(job, f"Probing {proxy_url}/health/liveliness (timeout={LIVENESS_TIMEOUT_SECS}s)")
    alive = _probe_liveliness(proxy_url)

    healthy = False
    detail: dict[str, Any] = {}
    if not alive:
        detail = {
            "reason": f"proxy unreachable at {proxy_url}/health/liveliness (process down or network fault)",
        }
    else:
        _log(job, f"Probing {proxy_url}/health (timeout={timeout}s)")
        healthy, detail = _probe_health(proxy_url, api_key, timeout)
        if not healthy and detail.get("reason") == "slow_health":
            detail["reason"] = (
                "proxy alive but /health timed out — a hung upstream health probe "
                "(check OMLX/ollama deployments); the proxy itself is serving traffic"
            )

    report: dict[str, Any] = {
        "healthy": healthy,
        "reason": detail.get("reason", ""),
        "proxy_url": proxy_url,
        "checked_at": now.isoformat(),
        "liveliness_ok": alive,
        "healthy_endpoints": len(detail.get("healthy_endpoints") or []),
        "unhealthy_endpoints": [
            {
                "api_base": ep.get("api_base", "") if isinstance(ep, dict) else str(ep),
                "model": ep.get("model", "") if isinstance(ep, dict) else "",
                "error": _truncate(ep.get("error", "")) if isinstance(ep, dict) else "",
            }
            for ep in (detail.get("unhealthy_endpoints") or [])
        ],
        "alert_path": str(alert_path),
        "alert_written": False,
        "alert_removed": False,
    }

    if healthy:
        report["alert_removed"] = _remove_alert(alert_path)
        summary = (
            f"LiteLLM proxy healthy ({report['healthy_endpoints']} endpoint(s)) — "
            "no alert."
            + (" Alert removed." if report["alert_removed"] else "")
        )
        _log(job, summary)
    else:
        needed, why = _rewrite_needed(alert_path, detail, now)
        if needed:
            first_detected = _write_alert(alert_path, detail, proxy_url, now)
            report["alert_written"] = True
            report["first_detected"] = first_detected
            _log(job, f"Alert written to {alert_path} ({why}; first_detected={first_detected})")
        else:
            report["first_detected"] = _existing_alert_state(alert_path)[0]
            _log(job, f"Alert unchanged — no rewrite ({why})")
        bad = ", ".join(
            f"{e['api_base']} ({e['model']})" for e in report["unhealthy_endpoints"]
        )
        summary = f"ALERT: {detail.get('reason')}" + (f" — {bad}" if bad else "")
        _log(job, summary)

    return {
        "summary": summary,
        "artifact_path": str(alert_path) if report["alert_written"] else None,
        "report": report,
    }


# ---------------------------------------------------------------------------
# Standalone CLI (testing / manual runs outside the runner)
# ---------------------------------------------------------------------------


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Probe the LiteLLM proxy /health endpoint and manage the "
        "public alert file (see skill docstring)."
    )
    parser.add_argument("--proxy-url", default=None, help="Override the proxy base URL.")
    parser.add_argument("--api-key", default=None, help="Override the LiteLLM key.")
    parser.add_argument("--alert-path", default=None, help="Override the alert file path.")
    parser.add_argument("--timeout", type=int, default=None, help="HTTP timeout seconds.")
    parser.add_argument("--quiet", action="store_true", help="Print only the summary.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING if args.quiet else logging.INFO)

    params: dict[str, Any] = {}
    if args.proxy_url:
        params["proxy_url"] = args.proxy_url
    if args.api_key:
        params["api_key"] = args.api_key
    if args.alert_path:
        params["alert_path"] = args.alert_path
    if args.timeout:
        params["timeout_seconds"] = args.timeout

    result = run(params)
    if args.quiet:
        print(result["summary"])
        return 0 if result["report"]["healthy"] else 1
    print(json.dumps(result, indent=2))
    return 0 if result["report"]["healthy"] else 1


if __name__ == "__main__":
    sys.exit(main())

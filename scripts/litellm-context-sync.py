#!/usr/bin/env python3
"""litellm-context-sync.py — keep litellm model_info honest against upstream.

Problem
-------
The litellm config declares ``model_info.max_input_tokens`` statically. The
real context window lives upstream: OMLX and vLLM both report
``max_model_len`` at ``/v1/models``. Static declarations drift (evidence
2026-12-12: studio-inkling-mini declared 128000 vs OMLX max_model_len 30000
— a 4.3x over-declaration that misinforms every agent reading model
metadata: pi's models-store cache, kanban worker sessions).

What it does
------------
For every model in the config that (a) declares ``max_input_tokens`` and
(b) routes to an OpenAI-compatible backend (``model: openai/<id>``), it
queries ``{api_base}/models``, reads the upstream ``max_model_len``, and
recomputes::

    max_input_tokens = max(FLOOR, max_model_len - max_output_tokens)

The configured ``max_output_tokens`` is preserved (the output reservation
stays as authored). FLOOR (default 4096) keeps a tiny window usable; a
clamp is reported loudly, never silent.

Modes
-----
--check (default)  report drift; exit 0 = clean, 1 = drift or error.
--fix              rewrite the ``max_input_tokens`` lines in place. The
                   edit is surgical (line-level): comments and formatting
                   are preserved byte-for-byte — no YAML round-trip. After
                   the edit the file is re-parsed (yaml.safe_load) and
                   re-scanned; a failed validation refuses to leave a
                   broken file.
--json             machine-readable output (for a scheduled drift job).

Resolution details
------------------
* Hostname: ``api_base`` hosts that don't resolve on the runner are mapped
  via the repo .env convention — any ``<HOST>_IP`` var maps to hostname
  ``<host>`` (MAC_STUDIO_IP -> macstudio, MATRIX_IP -> matrix, ...).
* api_key: ``os.environ/VAR`` indirection is resolved from --env-file;
  ``unused``/absent sends a dummy bearer (vLLM does not check).
* One fetch per unique api_base (models sharing a backend reuse it).
* Upstream errors never rewrite a value: --fix leaves the declared number
  and WARNs (an outage must not corrupt config); --check exits 1 so a
  drift job notices.

Exit codes
----------
--check: 0 clean, 1 drift or error.
--fix:   0 applied-or-nothing-to-do (warnings printed), 1 hard error
         (missing/unparseable config, failed post-validation).

Usage
-----
  scripts/litellm-context-sync.py --config litellm/config.proposed.yml
  scripts/litellm-context-sync.py --config litellm/config.proposed.yml --fix
  scripts/litellm-context-sync.py --config litellm/config.yml --check --json
"""

import argparse
import difflib
import json
import os
import re
import socket
import sys
import urllib.request

try:
    import yaml
except ImportError:  # pragma: no cover
    print("FATAL: pyyaml is required (python3 -m pip install pyyaml)", file=sys.stderr)
    sys.exit(1)

FLOOR = 4096

# --- config text scanning (line-level; values + line indices) ---------------

RE_MODEL_START = re.compile(r"^(\s*)-\s+model_name:\s*(\S+)\s*$")
RE_MAX_INPUT = re.compile(r"^(\s*)max_input_tokens:\s*(\d+)\s*$")
RE_MAX_OUTPUT = re.compile(r"^(\s*)max_output_tokens:\s*(\d+)\s*$")
RE_API_BASE = re.compile(r"^(\s*)api_base:\s*(\S+)\s*$")
RE_MODEL = re.compile(r"^(\s*)model:\s*(\S+)\s*$")
RE_API_KEY = re.compile(r"^(\s*)api_key:\s*(.+?)\s*$")


def scan_models(text):
    """Extract model entries from the config text.

    Returns a list of dicts: name, api_base, model, api_key,
    max_input (int|None), max_output (int|None), max_input_line (int|None).
    Only ``- model_name:`` list items are entries, so mcp_servers and other
    top-level sections are ignored.
    """
    models = []
    cur = None
    for idx, line in enumerate(text.splitlines()):
        m = RE_MODEL_START.match(line)
        if m:
            cur = {
                "name": m.group(2),
                "api_base": None,
                "model": None,
                "api_key": None,
                "max_input": None,
                "max_output": None,
                "max_input_line": None,
            }
            models.append(cur)
            continue
        if cur is None:
            continue
        m = RE_MAX_INPUT.match(line)
        if m and cur["max_input"] is None:
            cur["max_input"] = int(m.group(2))
            cur["max_input_line"] = idx
            continue
        m = RE_MAX_OUTPUT.match(line)
        if m and cur["max_output"] is None:
            cur["max_output"] = int(m.group(2))
            continue
        m = RE_API_BASE.match(line)
        if m and cur["api_base"] is None:
            cur["api_base"] = m.group(2).strip("'\"")
            continue
        m = RE_MODEL.match(line)
        if m and cur["model"] is None:
            cur["model"] = m.group(2).strip("'\"")
            continue
        m = RE_API_KEY.match(line)
        if m and cur["api_key"] is None:
            cur["api_key"] = m.group(2).strip("'\"")
    return models


def validate_shape(text, models):
    """yaml.safe_load must parse and the model_list count must match the scan."""
    doc = yaml.safe_load(text)
    ml = (doc or {}).get("model_list")
    if not isinstance(ml, list) or len(ml) != len(models):
        raise ValueError(
            "config shape mismatch: yaml model_list=%s vs scanned=%d"
            % (len(ml) if isinstance(ml, list) else "?", len(models))
        )
    # Cross-check the scanned values against the parsed structure.
    by_name = {e.get("model_name"): e for e in ml if isinstance(e, dict)}
    for mo in models:
        entry = by_name.get(mo["name"])
        if entry is None:
            raise ValueError("scanned model %r not in parsed model_list — "
                             "fix: reconcile the scanned model_list with "
                             "config.yml (re-run the sync after correcting "
                             "one side)" % mo["name"])
        mi = entry.get("model_info") or {}
        lp = entry.get("litellm_params") or {}
        if mi.get("max_input_tokens") != mo["max_input"]:
            raise ValueError("max_input mismatch for %r — fix: reconcile the "
                             "scanned value with config.yml model_info" % mo["name"])
        if mi.get("max_output_tokens") != mo["max_output"]:
            raise ValueError("max_output mismatch for %r — fix: reconcile the "
                             "scanned value with config.yml model_info" % mo["name"])
        if lp.get("api_base") != mo["api_base"]:
            raise ValueError("api_base mismatch for %r — fix: reconcile the "
                             "scanned value with config.yml litellm_params" % mo["name"])
    return doc


# --- env / hostname / key resolution ----------------------------------------


def parse_env_file(path):
    env = {}
    if not path or not os.path.isfile(path):
        return env
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip("'\"")
    return env


def build_host_map(env):
    """<HOST>_IP vars -> {host: ip} (MAC_STUDIO_IP -> macstudio)."""
    hm = {}
    for k, v in env.items():
        if k.endswith("_IP") and v:
            hm[k[: -len("_IP")].lower().replace("_", "")] = v
    return hm


def resolve_host(host, host_map):
    """DNS first; fall back to the .env <HOST>_IP map."""
    try:
        socket.gethostbyname(host)
        return host  # resolvable as-is
    except socket.gaierror:
        return host_map.get(host)


def resolve_api_key(raw, env):
    """Resolve 'os.environ/VAR' indirection from the env file."""
    if not raw:
        return "unused"
    m = re.match(r"^os\.environ/(\w+)$", raw)
    if m:
        return env.get(m.group(1), "unused")
    return raw


def fetch_upstream_models(api_base, api_key_raw, host_map, env, timeout=10):
    """GET {api_base}/models -> ({id: max_model_len}, errors)."""
    from urllib.parse import urlparse, urlunparse

    parsed = urlparse(api_base)
    host = parsed.hostname
    resolved = resolve_host(host, host_map)
    if resolved is None:
        return {}, ["%s: hostname %r does not resolve and no <HOST>_IP map entry" % (api_base, host)]
    netloc = parsed.netloc.replace(host, resolved, 1)
    url = urlunparse(parsed._replace(netloc=netloc, path=parsed.path.rstrip("/") + "/models", query="", fragment=""))
    key = resolve_api_key(api_key_raw, env)
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 — report, never crash
        return {}, ["%s: fetch failed: %s" % (api_base, exc)]
    out = {}
    for item in doc.get("data", []):
        mid = item.get("id")
        if not mid:
            continue
        # OMLX/vLLM use max_model_len; Basalt exposes the same window as
        # context_length (and some responses nest it as meta.n_ctx).
        length = item.get("max_model_len")
        if length is None:
            length = item.get("context_length")
        if length is None:
            length = (item.get("meta") or {}).get("n_ctx")
        if length:
            out[mid] = int(length)
    return out, []


# --- the sync computation ----------------------------------------------------


def compute_new_max_input(max_model_len, max_output, floor=FLOOR):
    """(new_value, clamped) — honest input budget for the total window."""
    raw = max_model_len - (max_output or 0)
    if raw < floor:
        return floor, True
    return raw, False


def sync(config_path, env_file=None, fix=False, timeout=10):
    """Run the sync. Returns a report dict. Never raises for upstream issues."""
    report = {
        "config": config_path,
        "mode": "fix" if fix else "check",
        "models": [],
        "errors": [],
        "warnings": [],
        "summary": {"checked": 0, "drifted": 0, "upstream_errors": 0, "rewritten": 0},
    }
    try:
        with open(config_path) as fh:
            text = fh.read()
    except OSError as exc:
        report["errors"].append("cannot read config: %s" % exc)
        return report

    try:
        models = scan_models(text)
        doc = validate_shape(text, models)
        blocked = {
            entry.get("model_name")
            for entry in doc.get("model_list", [])
            if isinstance(entry, dict)
            and (entry.get("model_info") or {}).get("blocked") is True
        }
        report["skipped_blocked"] = sorted(blocked)
    except Exception as exc:  # noqa: BLE001
        report["errors"].append("config parse/shape error: %s" % exc)
        return report

    env = parse_env_file(env_file)
    host_map = build_host_map(env)

    # Group syncable models by api_base (one fetch per backend).
    syncable = [
        mo for mo in models
        if mo["max_input"] is not None
        and mo["name"] not in blocked
        and (mo["model"] or "").startswith("openai/")
        and mo["api_base"]
    ]
    bases = {}
    for mo in syncable:
        bases.setdefault(mo["api_base"], (mo["api_key"], []))
        bases[mo["api_base"]][1].append(mo)

    upstream_cache = {}
    upstream_failed = set()
    for base, (key_raw, members) in bases.items():
        up, errs = fetch_upstream_models(base, key_raw, host_map, env, timeout)
        for e in errs:
            report["errors"].append(e)
        if errs:
            upstream_failed.add(base)
            report["summary"]["upstream_errors"] += 1
        upstream_cache[base] = up

    changes = []  # (model, old, new, clamped, upstream_len)
    for mo in syncable:
        up = upstream_cache.get(mo["api_base"], {})
        upstream_id = mo["model"][len("openai/"):]
        row = {
            "name": mo["name"],
            "api_base": mo["api_base"],
            "upstream_id": upstream_id,
            "declared": mo["max_input"],
            "max_output": mo["max_output"],
            "upstream_max_model_len": up.get(upstream_id),
            "new": None,
            "drift": False,
            "status": "ok",
        }
        if upstream_id not in up:
            if mo["api_base"] in upstream_failed:
                row["status"] = "upstream-unavailable"
            else:
                row["status"] = "upstream-model-missing"
                report["errors"].append(
                    "%s: upstream model %r not found at %s (reported: %s)"
                    % (mo["name"], upstream_id, mo["api_base"], sorted(up) or "none")
                )
                report["summary"]["upstream_errors"] += 1
            report["models"].append(row)
            continue
        ulen = up[upstream_id]
        new, clamped = compute_new_max_input(ulen, mo["max_output"])
        row["new"] = new
        row["drift"] = new != mo["max_input"]
        if clamped:
            row["status"] = "clamped"
            report["warnings"].append(
                "%s: window %d - output %d < floor %d — clamped to %d; "
                "the window is too small for honest agent use (fix upstream, "
                "not the declaration)" % (mo["name"], ulen, mo["max_output"] or 0, FLOOR, new)
            )
        if row["drift"]:
            report["summary"]["drifted"] += 1
            changes.append((mo, row))
        report["summary"]["checked"] += 1
        report["models"].append(row)

    # Models that declare max_input but are not syncable (ollama etc.) — note.
    for mo in models:
        if mo["name"] in blocked:
            continue
        if mo["max_input"] is not None and mo not in syncable:
            report["warnings"].append(
                "%s: declares max_input_tokens=%d but is not OpenAI-compatible "
                "— skipped (no upstream max_model_len to sync against)"
                % (mo["name"], mo["max_input"])
            )

    if fix and changes:
        lines = text.splitlines(keepends=True)
        rewrite_failures = []
        for mo, row in changes:
            idx = mo["max_input_line"]
            old_line = lines[idx]
            newline = re.sub(r"(max_input_tokens:\s*)\d+", r"\g<1>%d" % row["new"], old_line)
            if newline == old_line:
                msg = "%s: line rewrite failed at line %d" % (mo["name"], idx + 1)
                rewrite_failures.append(msg)
                report["errors"].append(msg)
                continue
            lines[idx] = newline
            report["summary"]["rewritten"] += 1
        if rewrite_failures:
            # Only genuine line-rewrite failures abort the write. Upstream
            # fetch errors (already recorded in report["errors"] above) must
            # NOT block syncing the reachable models — spec: "an outage must
            # not corrupt config or block an unrelated apply" (proposal
            # tier1-litellm-context-sync). Regression: 2026-12-13, a down
            # macstudio upstream aborted the whole fix while matrix-coder
            # was reachable and drifted.
            report["errors"].append("fix aborted — no changes written")
            return report
        new_text = "".join(lines)
        # Post-validate: must parse and re-scan to the new values.
        try:
            validate_shape(new_text, scan_models(new_text))
        except Exception as exc:  # noqa: BLE001
            report["errors"].append("post-fix validation failed — no changes written: %s" % exc)
            return report
        with open(config_path, "w") as fh:
            fh.write(new_text)
        report["diff"] = "".join(
            difflib.unified_diff(text.splitlines(True), new_text.splitlines(True),
                                 fromfile="before", tofile="after", n=1)
        )
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", required=True, help="litellm config YAML path")
    ap.add_argument("--env-file", default="/home/chuck/homelab/.env",
                    help=".env for <HOST>_IP map + api_key resolution (default: repo .env)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="report only (default)")
    mode.add_argument("--fix", action="store_true", help="rewrite max_input_tokens in place")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--timeout", type=int, default=10, help="upstream fetch timeout seconds")
    args = ap.parse_args()

    report = sync(args.config, env_file=args.env_file, fix=args.fix, timeout=args.timeout)

    if args.json:
        print(json.dumps(report, indent=1))
    else:
        print("litellm-context-sync [%s] %s" % (report["mode"], report["config"]))
        for name in report.get("skipped_blocked", []):
            print("  SKIP: %s (blocked; not synced)" % name)
        for row in report["models"]:
            if row["status"] == "upstream-model-missing":
                print("  %-22s ERROR upstream model missing (%s @ %s)"
                      % (row["name"], row["upstream_id"], row["api_base"]))
                continue
            if row["status"] == "upstream-unavailable":
                print("  %-22s UNAVAILABLE (upstream fetch failed; see error above)"
                      % row["name"])
                continue
            mark = "DRIFT" if row["drift"] else "ok   "
            extra = " [CLAMPED]" if row["status"] == "clamped" else ""
            print("  %-22s declared=%-8s upstream max_model_len=%-8s -> new=%-8s %s%s"
                  % (row["name"], row["declared"], row["upstream_max_model_len"],
                     row["new"], mark, extra))
        for w in report["warnings"]:
            print("  WARN: %s" % w)
        for e in report["errors"]:
            print("  ERROR: %s" % e)
        s = report["summary"]
        print("summary: checked=%d drifted=%d upstream_errors=%d rewritten=%d"
              % (s["checked"], s["drifted"], s["upstream_errors"], s["rewritten"]))
        if report.get("diff"):
            print(report["diff"])

    if args.fix:
        sys.exit(1 if report["errors"] else 0)
    sys.exit(1 if (report["summary"]["drifted"] or report["errors"]) else 0)


if __name__ == "__main__":
    main()
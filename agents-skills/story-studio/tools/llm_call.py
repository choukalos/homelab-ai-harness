#!/usr/bin/env python3
"""llm_call.py — call a LiteLLM proxy model (story-studio writer/critic routing).

Usage:
  llm_call.py --model matrix-copywriter --prompt FILE [--system FILE|STR]
              [--max-tokens 8000] [--temperature 0.9] [--out FILE]

Env:
  LITELLM_KEY_INTERNAL or LITELLM_MASTER_KEY — if unset, parsed from
  /home/chuck/homelab/.env (or $LITELLM_ENV_FILE).
  LITELLM_BASE_URL — optional; default: probe localhost:4000 then
  http://192.168.4.54:4000 (the port is published on the LAN IP, not
  127.0.0.1).

Behavior:
  - POST /v1/chat/completions; up to 2 retries on 5xx / timeout / empty
    content (10 s backoff).
  - 300 s timeout per call (matrix-copywriter cold-loads in 10-46 s).
  - gemma reasoning-model gotcha: short max_tokens -> empty content (the
    text lands in the reasoning field). Default max_tokens 8000; when
    content comes back empty the report includes the reasoning length as
    a diagnostic.
  - stdout: JSON report {ok, model, base_url, content_length,
    reasoning_length, usage, retries, error}.
  - --out: writes the content to a file (the artifact).

Exit: 0 ok, 1 failure.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

DEFAULT_CANDIDATES = ["http://localhost:4000", "http://192.168.4.54:4000"]
ENV_FILE_CANDIDATES = [
    os.environ.get("LITELLM_ENV_FILE", ""),
    "/home/chuck/homelab/.env",
    os.path.expanduser("~/homelab/.env"),
]
TIMEOUT_S = 300
RETRIES = 2
BACKOFF_S = 10


def load_env_file():
    for path in ENV_FILE_CANDIDATES:
        if not path or not os.path.isfile(path):
            continue
        try:
            with open(path) as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k, v = k.strip(), v.strip().strip("'\"")
                    if k.startswith("LITELLM_") and v:
                        os.environ.setdefault(k, v)
        except OSError:
            continue
        break  # first readable file wins


def get_key():
    for var in ("LITELLM_KEY_INTERNAL", "LITELLM_MASTER_KEY"):
        if os.environ.get(var):
            return os.environ[var]
    load_env_file()
    for var in ("LITELLM_KEY_INTERNAL", "LITELLM_MASTER_KEY"):
        if os.environ.get(var):
            return os.environ[var]
    return None


def probe_base_url():
    if os.environ.get("LITELLM_BASE_URL"):
        return os.environ["LITELLM_BASE_URL"].rstrip("/")
    for url in DEFAULT_CANDIDATES:
        try:
            with urllib.request.urlopen(
                url + "/health/liveliness", timeout=3
            ) as r:
                if r.status == 200:
                    return url
        except Exception:
            continue
    return DEFAULT_CANDIDATES[-1]


def read_input(value):
    """File path or inline string."""
    if value and os.path.isfile(value):
        with open(value) as f:
            return f.read()
    return value or ""


def call(base_url, key, model, system, prompt, max_tokens, temperature):
    body = {
        "model": model,
        "messages": [],
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if system:
        body["messages"].append({"role": "system", "content": system})
    body["messages"].append({"role": "user", "content": prompt})
    req = urllib.request.Request(
        base_url + "/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return json.loads(r.read().decode())


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", required=True,
                    help="LiteLLM alias (matrix-copywriter | matrix-coder | "
                         "matrix-coder-fast)")
    ap.add_argument("--prompt", required=True,
                    help="prompt text or path to a prompt file")
    ap.add_argument("--system", default="",
                    help="system prompt text or path (optional)")
    ap.add_argument("--max-tokens", type=int, default=8000,
                    help="default 8000 — never below ~2000 for creative "
                         "output (gemma reasoning-model gotcha)")
    ap.add_argument("--temperature", type=float, default=0.9)
    ap.add_argument("--out", default="", help="write content to this file")
    args = ap.parse_args()

    key = get_key()
    if not key:
        print(json.dumps({"ok": False, "error": "no LITELLM key found "
              "(LITELLM_KEY_INTERNAL / LITELLM_MASTER_KEY / .env)"}))
        return 1
    base_url = probe_base_url()
    system = read_input(args.system)
    prompt = read_input(args.prompt)
    if not prompt.strip():
        print(json.dumps({"ok": False, "error": "empty prompt"}))
        return 1

    last_err = None
    for attempt in range(RETRIES + 1):
        try:
            data = call(base_url, key, args.model, system, prompt,
                        args.max_tokens, args.temperature)
            choice = data["choices"][0]
            content = (choice.get("message") or {}).get("content") or ""
            reasoning = (choice.get("message") or {}).get("reasoning") \
                or choice.get("message", {}).get("reasoning_content") or ""
            if not content.strip():
                last_err = ("empty content (reasoning_length=%d) — if this "
                            "is matrix-copywriter, raise --max-tokens "
                            "(gemma reasoning-model gotcha)" % len(reasoning))
                if attempt < RETRIES:
                    time.sleep(BACKOFF_S)
                    continue
                report = {"ok": False, "model": args.model,
                          "base_url": base_url, "content_length": 0,
                          "reasoning_length": len(reasoning),
                          "retries": attempt, "error": last_err}
                print(json.dumps(report))
                return 1
            if args.out:
                with open(args.out, "w") as f:
                    f.write(content if content.endswith("\n")
                            else content + "\n")
            usage = data.get("usage") or {}
            report = {"ok": True, "model": args.model, "base_url": base_url,
                      "content_length": len(content),
                      "reasoning_length": len(reasoning),
                      "usage": usage, "retries": attempt,
                      "out": args.out or None}
            print(json.dumps(report))
            return 0
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:500]
            last_err = "HTTP %d: %s" % (e.code, body)
            if e.code < 500 and e.code not in (408, 429):
                break  # client error — retrying won't help
        except Exception as e:  # timeout, connection, JSON
            last_err = "%s: %s" % (type(e).__name__, e)
        if attempt < RETRIES:
            time.sleep(BACKOFF_S)

    print(json.dumps({"ok": False, "model": args.model, "base_url": base_url,
                      "retries": RETRIES, "error": last_err}))
    return 1


if __name__ == "__main__":
    sys.exit(main())

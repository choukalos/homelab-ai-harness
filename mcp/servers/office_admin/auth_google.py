"""Google OAuth — paste-the-code first run + token cache (requirements §Access).

No local callback port is ever bound: `url` prints the authorization URL,
chuck opens it in his browser, approves, and the browser redirects to a
http://localhost URL that fails to load — he copies the `code` (or the whole
redirect URL) and runs `code <paste>`. The exchange happens here on Thor.

Why not run_console()/OOB: Google retired the out-of-band flow for desktop
apps; the localhost-redirect-then-copy-the-code pattern is the supported
headless equivalent.

CLI (run inside the container):
    python auth_google.py url              # print the authorization URL
    python auth_google.py code <CODE|URL>  # exchange + cache token (0600)
    python auth_google.py status           # token present / expiry
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]

TOKEN_PATH = os.environ.get(
    "GOOGLE_TOKEN_PATH", "/data/ai-admin/google-token.json")
# PKCE code_verifier must survive between the `url` and `code` commands
# (separate processes) — Google rejects the exchange otherwise.
VERIFIER_PATH = "/data/ai-admin/.google-auth-verifier"


def _client_config() -> dict:
    cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    if not cid or not secret:
        sys.exit("GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET not set")
    return {
        "installed": {
            "client_id": cid,
            "client_secret": secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }


def _flow():
    from google_auth_oauthlib.flow import Flow
    flow = Flow.from_client_config(_client_config(), scopes=SCOPES)
    flow.redirect_uri = "http://localhost"
    return flow


def cmd_url() -> int:
    flow = _flow()
    url, _state = flow.authorization_url(
        # consent every time (fresh refresh token), offline -> refresh token
        prompt="consent", access_type="offline")
    # persist the PKCE verifier for the `code` step (0600, short-lived)
    vp = Path(VERIFIER_PATH)
    vp.parent.mkdir(parents=True, exist_ok=True)
    vp.write_text(flow.code_verifier)
    os.chmod(vp, stat.S_IRUSR | stat.S_IWUSR)
    print(url)
    print(
        "\nOpen the URL above in a browser, click Allow. The browser will then "
        "fail to reach http://localhost — that is EXPECTED. Copy the `code` "
        "value from the address bar (or the whole URL) and run:\n"
        "  python auth_google.py code <paste>",
        file=sys.stderr)
    return 0


def cmd_code(paste: str) -> int:
    flow = _flow()
    # restore the PKCE verifier from the `url` step
    vp = Path(VERIFIER_PATH)
    if vp.exists():
        flow.code_verifier = vp.read_text().strip()
        vp.unlink(missing_ok=True)
    else:
        sys.exit("no PKCE verifier found — run `python auth_google.py url` "
                 "first and use the URL it prints")
    # Accept the full redirect URL or just the code value.
    code = paste.strip()
    if "code=" in code:
        from urllib.parse import urlparse, parse_qs
        code = parse_qs(urlparse(code).query).get("code", [code])[0]
    flow.fetch_token(code=code)
    creds = flow.credentials
    path = Path(TOKEN_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(creds.to_json())
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)  # 0600
    print(f"token cached at {path} (mode 0600)")
    if creds.expiry:
        print(f"access token expires: {creds.expiry} "
              "(auto-refreshes via refresh_token afterwards)")
    if not creds.refresh_token:
        print("WARNING: no refresh_token returned — re-run `url` with the "
              "consent screen published (Testing mode can withhold it)",
              file=sys.stderr)
        return 1
    return 0


def cmd_status() -> int:
    path = Path(TOKEN_PATH)
    if not path.exists():
        print("no token cached — run `url` then `code <paste>`")
        return 1
    data = json.loads(path.read_text())
    print(f"token present: {path}")
    print(f"scopes: {data.get('scopes')}")
    print(f"has refresh_token: {bool(data.get('refresh_token'))}")
    if data.get("expiry"):
        print(f"access-token expiry: {data['expiry']} (auto-refreshes)")
    return 0


def load_credentials():
    """Credentials for the server path (auto-refresh wired; refreshes are
    persisted back to the cache file). Returns None when unavailable."""
    path = Path(TOKEN_PATH)
    if not path.exists():
        return None
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request

        def _save(new_creds) -> None:
            path.write_text(new_creds.to_json())

        creds = Credentials.from_authorized_user_file(str(path), SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            _save(creds)
        if creds and creds.valid:
            return creds
        if creds and creds.refresh_token:
            # let googleapiclient trigger the refresh via the callback below
            import google.auth.transport.requests as greq
            creds.refresh(greq.Request())
            _save(creds)
            return creds
        return None
    except Exception as e:  # fail closed — caller returns UNAVAILABLE
        print(f"token load/refresh failed: {e}", file=sys.stderr)
        return None


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("url", "code", "status"):
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == "url":
        sys.exit(cmd_url())
    if cmd == "code":
        if len(sys.argv) < 3:
            sys.exit("usage: python auth_google.py code <CODE|URL>")
        sys.exit(cmd_code(sys.argv[2]))
    sys.exit(cmd_status())
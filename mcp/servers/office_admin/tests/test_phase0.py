"""Phase-0 unit tests: config, audit, limits, tool stubs.

Run: pytest (in the built image or any python 3.12 env with `pip install -e .[test]`).
"""

import json
import time
from pathlib import Path

import pytest


# --- config -----------------------------------------------------------------

def test_config_defaults(monkeypatch):
    for var in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
                "YAHOO_USERNAME", "YAHOO_APP_PASSWORD"):
        monkeypatch.delenv(var, raising=False)
    from config import Config
    c = Config()
    assert c.mode == "read"
    assert c.calendar_max_events == 200
    assert c.mail_max_messages == 100
    assert c.rate_global_per_min == 60
    assert c.rate_read_message_per_min == 20
    assert set(c.missing()) == {"GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
                                "YAHOO_USERNAME", "YAHOO_APP_PASSWORD"}
    assert not c.google_ready() and not c.yahoo_ready()


# --- audit ------------------------------------------------------------------

def test_audit_appends_jsonl(tmp_path):
    from guards.audit import AuditLogger
    a = AuditLogger(str(tmp_path))
    a.log("ping", {}, 5, 100)
    a.log("mail.search", {"folder": "INBOX"}, 12, 5000)
    lines = (tmp_path / "audit.jsonl").read_text().strip().splitlines()
    assert len(lines) == 2
    rec = json.loads(lines[1])
    assert rec["tool"] == "mail.search"
    assert rec["args"] == {"folder": "INBOX"}
    assert rec["duration_ms"] == 12
    assert rec["caller"] == "mcp"


def test_audit_rotates(tmp_path):
    from guards.audit import AuditLogger
    a = AuditLogger(str(tmp_path), max_bytes=200, retention_days=7)
    for i in range(30):
        a.log("ping", {"i": i}, 1, 10)
    assert (tmp_path / "audit.jsonl.1").exists()
    # live file restarted after rotation; it can hold up to cap + one line
    assert (tmp_path / "audit.jsonl").stat().st_size < 400


# --- rate limiter -------------------------------------------------------------

def test_rate_limiter_global_exhaustion():
    from guards.limits import RateLimiter
    rl = RateLimiter(3)
    assert rl.allow("calendar.search")[0] is True
    assert rl.allow("mail.list_recent")[0] is True
    assert rl.allow("calendar.list_events")[0] is True
    ok, retry = rl.allow("calendar.search")
    assert ok is False and retry > 0


def test_rate_limiter_per_tool():
    from guards.limits import RateLimiter
    rl = RateLimiter(1000, per_tool={"mail.read_message": 2})
    assert rl.allow("mail.read_message")[0] is True
    assert rl.allow("mail.read_message")[0] is True
    ok, retry = rl.allow("mail.read_message")
    assert ok is False and retry > 0
    # other tools unaffected
    assert rl.allow("mail.search")[0] is True


# --- tool stubs (phase-0 contract) ----------------------------------------------

def test_ping_and_stub_shapes(monkeypatch, tmp_path):
    monkeypatch.setenv("AUDIT_DIR", str(tmp_path))
    import importlib
    import config as config_mod
    importlib.reload(config_mod)
    import guards.audit as audit_mod
    import guards.limits as limits_mod
    importlib.reload(audit_mod)
    importlib.reload(limits_mod)
    import server as server_mod
    importlib.reload(server_mod)

    ping = server_mod.ping()
    assert ping["status"] == "ok" and ping["mode"] == "read"

    # backend stubs fail closed with structured UNAVAILABLE (no creds)
    for call in (
        lambda: server_mod.calendar_list_events(),
        lambda: server_mod.calendar_search("dentist"),
        lambda: server_mod.mail_list_recent(),
        lambda: server_mod.mail_search(frm="mom"),
        lambda: server_mod.mail_read_message("12345"),
        lambda: server_mod.summarize_day(),
    ):
        out = call()
        assert out["status"] == "UNAVAILABLE"

    # every call was audited
    lines = (tmp_path / "audit.jsonl").read_text().strip().splitlines()
    assert len(lines) == 7
    tools = [json.loads(x)["tool"] for x in lines]
    assert "ping" in tools and "summarize_day" in tools
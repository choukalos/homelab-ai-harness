"""Office-admin config — env-driven, single source of truth.

Phase 0 contract: the server ALWAYS starts (so it can be wired into
LiteLLM and smoke-tested before credentials exist). Missing/empty config is
reported at startup (logged) and surfaces per-tool as a structured
UNAVAILABLE error — fail-CLOSED at the tool boundary, never a silent
fallback or broader scope (requirements §"Read-Only Protections" #8).

Later phases keep this module as the only place that reads env.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


@dataclass(frozen=True)
class Config:
    # --- mode (escalation knob; ONLY "read" exists in phase 1) ------------
    mode: str = "read"

    # --- Google Calendar (phase 1) ----------------------------------------
    google_client_id: str = field(default_factory=lambda: _env("GOOGLE_CLIENT_ID"))
    google_client_secret: str = field(default_factory=lambda: _env("GOOGLE_CLIENT_SECRET"))
    google_token_path: str = field(
        default_factory=lambda: _env("GOOGLE_TOKEN_PATH", "/data/ai-admin/google-token.json")
    )

    # --- Yahoo Mail (phase 2) ---------------------------------------------
    yahoo_username: str = field(
        default_factory=lambda: _env("YAHOO_USERNAME"))  # the Yahoo EMAIL address (IMAP login user)
    yahoo_app_password: str = field(default_factory=lambda: _env("YAHOO_APP_PASSWORD"))
    yahoo_imap_host: str = field(
        default_factory=lambda: _env("YAHOO_IMAP_HOST", "imap.mail.yahoo.com")
    )
    yahoo_imap_port: int = field(default_factory=lambda: _env_int("YAHOO_IMAP_PORT", 993))

    # --- per-call caps (hard; the LLM cannot override) ---------------------
    calendar_max_events: int = field(default_factory=lambda: _env_int("CALENDAR_MAX_EVENTS", 200))
    calendar_default_days: int = field(
        default_factory=lambda: _env_int("CALENDAR_DEFAULT_DAYS", 7)
    )
    mail_max_messages: int = field(default_factory=lambda: _env_int("MAIL_MAX_MESSAGES", 100))
    mail_default_limit: int = field(default_factory=lambda: _env_int("MAIL_DEFAULT_LIMIT", 25))
    mail_body_max_bytes: int = field(
        default_factory=lambda: _env_int("MAIL_BODY_MAX_BYTES", 50 * 1024)
    )
    mail_attachment_max_bytes: int = field(
        default_factory=lambda: _env_int("MAIL_ATTACHMENT_MAX_BYTES", 5 * 1024 * 1024)
    )
    summarize_max_events: int = field(
        default_factory=lambda: _env_int("SUMMARIZE_MAX_EVENTS", 50)
    )
    summarize_max_highlights: int = field(
        default_factory=lambda: _env_int("SUMMARIZE_MAX_HIGHLIGHTS", 25)
    )

    # --- rate limits (calls/minute) -----------------------------------------
    rate_global_per_min: int = field(
        default_factory=lambda: _env_int("RATE_GLOBAL_PER_MIN", 60)
    )
    rate_read_message_per_min: int = field(
        default_factory=lambda: _env_int("RATE_READ_MESSAGE_PER_MIN", 20)
    )

    # --- audit ---------------------------------------------------------------
    audit_dir: str = field(default_factory=lambda: _env("AUDIT_DIR", "/data/ai-admin"))
    audit_max_bytes: int = field(
        default_factory=lambda: _env_int("AUDIT_MAX_BYTES", 10 * 1024 * 1024)
    )
    audit_retention_days: int = field(
        default_factory=lambda: _env_int("AUDIT_RETENTION_DAYS", 7)
    )

    # --- egress allowlist (phase 4 wires this into the clients) --------------
    egress_allowlist: tuple[str, ...] = (
        "oauth2.googleapis.com",
        "www.googleapis.com",
        "calendar.google.com",
        "imap.mail.yahoo.com",
    )

    # --- availability checks (phase-gated) -----------------------------------
    def google_ready(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    def google_token_present(self) -> bool:
        return os.path.exists(self.google_token_path)

    def yahoo_ready(self) -> bool:
        return bool(self.yahoo_username and self.yahoo_app_password)

    def missing(self) -> list[str]:
        """Config keys that are empty — for the startup log + UNAVAILABLE msgs."""
        out = []
        if not self.google_client_id:
            out.append("GOOGLE_CLIENT_ID")
        if not self.google_client_secret:
            out.append("GOOGLE_CLIENT_SECRET")
        if not self.yahoo_username:
            out.append("YAHOO_USERNAME")
        if not self.yahoo_app_password:
            out.append("YAHOO_APP_PASSWORD")
        return out


CONFIG = Config()
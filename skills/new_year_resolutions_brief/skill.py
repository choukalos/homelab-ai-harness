#!/usr/bin/env python3
"""Annual, privacy-safe New Year resolutions brief for the homelab owner.

The scheduled job reads chuck's memory/profile read-only through the runner's
memory interface.  Only generalized themes are sent to the synthesis model;
raw transcripts and identifying details are never written to the public page.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from annual_brief_common import (  # noqa: E402
    atomic_write,
    chat_json,
    public_url,
    render_html,
    resolve_litellm_client,
)

logger = logging.getLogger("skill.new_year_resolutions_brief")

MODEL_ALIAS = (
    os.environ.get("RESOLUTIONS_BRIEF_MODEL_ALIAS")
    or os.environ.get("HARNESS_DEFAULT_MODEL")
    or "matrix-main"
)
ARTIFACT_DIR = Path(
    os.environ.get("RESOLUTIONS_BRIEF_ARTIFACT_DIR", "/home/chuck/data/media/annual_briefs")
)
PUBLIC_ROOT = Path(
    os.environ.get("RESOLUTIONS_BRIEF_PUBLIC_ROOT", "/home/chuck/data/media/public")
)
PUBLIC_BASE = os.environ.get("RESOLUTIONS_BRIEF_PUBLIC_BASE", "https://choukalos.com/files")
LATEST_PATH = PUBLIC_ROOT / "briefs" / "new_year_resolutions_brief.html"
MAX_PUBLIC_BYTES = 1_000_000

APPROVED_INTEREST_AREAS = [
    "guitar and music practice",
    "TTRPGs and wargames",
    "weightlifting and recovery",
    "homelab, AI, and creative projects",
    "family time and shared activities",
]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?1[-. ]?)?\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}(?!\d)")
# These are deliberately broad enough to fail closed on identifying or
# sensitive personal material, while still allowing generic words like family,
# health, music, games, and homelab.
SENSITIVE_RE = re.compile(
    r"\b(?:medical|diagnos\w*|treatment|therapy|appointment|condition|symptom|"
    r"wife|daughter|son|bella|dylan|chuck|choukalos|address|birth(?:day)?|"
    r"school|college|university|lehigh|uvm|ibm|vermont|austin|white river junction)\b",
    re.I,
)
ADDRESS_RE = re.compile(r"\b\d{1,5}\s+[A-Za-z0-9.-]+\s+(?:Rd|Road|St|Street|Ave|Avenue|Blvd|Drive|Dr)\b", re.I)
UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")


def _known_users() -> list[str]:
    users: list[str] = []
    for part in os.environ.get("MEMORY_USER_KEYS", "").split(","):
        if "=" not in part:
            continue
        user = part.split("=", 1)[0].strip().lower()
        if user and user != "service" and user not in users:
            users.append(user)
    return users


def _resolve_user(params: dict[str, Any], job: Any) -> tuple[Optional[str], Optional[str]]:
    target = str(params.get("user") or "").strip().lower()
    job_user = str(getattr(job, "user_id", "") or "").strip().lower()
    if not target:
        target = job_user
    if not target or target in ("service", "unknown"):
        return None, "Scheduled runs must pass a personal 'user' parameter; service identity is not allowed."
    known = _known_users()
    if not known or target not in known:
        return None, f"Unknown or unconfigured memory user '{target}'."
    return target, None


_THEME_RULES = (
    ("guitar and music", ("guitar", "music", "song", "band", "chord", "tablature")),
    ("TTRPGs and wargames", ("ttrpg", "dungeons", "dragons", "d&d", "wargame", "miniatures", "campaign")),
    ("weightlifting and recovery", ("weightlifting", "weight lifting", "workout", "gym", "strength", "recovery")),
    ("homelab, AI, and creative projects", ("homelab", "artificial intelligence", "coding", "creative", "docker", "linux")),
    ("family time and shared activities", ("family", "bella", "dylan", "child", "kids", "parent", "home time")),
    ("communication clarity and missing context", ("unclear", "confus", "direction", "instruction", "guidance", "missing context", "clarification")),
    ("unstructured screen time", ("screen time", "procrastinat", "doomscroll", "social media")),
    ("reading and writing", ("reading", "book", "writing")),
)


def _memory_themes(value: Any) -> list[str]:
    """Map free text to fixed labels; never return the source text.

    This is deliberately deterministic. Raw memories, transcripts, names,
    locations, medical/family details, and other identifiers never enter the
    synthesis prompt, even if a future memory record contains new PII.
    """
    text = str(value or "").lower()
    return [
        label
        for label, keywords in _THEME_RULES
        if any(keyword in text for keyword in keywords)
    ]


def _collect_memory(user: str, max_memories: int) -> dict[str, Any]:
    """Retrieve read-only memory/profile context with conservative filtering."""
    result: dict[str, Any] = {
        "available": False,
        "snippets": [],
        "profile_bullets": [],
        "household_available": False,
        "communication_snippets": [],
        "error": None,
    }
    try:
        from memory import interface, profile  # lazy: available in skill-runner
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"memory interface unavailable: {exc}"
        return result

    result["available"] = True
    queries = [
        "interests hobbies guitar music weightlifting TTRPG wargames homelab creative family time",
        "communication unclear directions confusion missing context instructions guidance",
        "habits routines screen time procrastination exercise sleep reading goals",
    ]
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for query in queries:
        try:
            for hit in interface.search_memory(user, query, top_k=8) or []:
                key = str(hit.get("id") or hit.get("text") or "")
                if key not in seen:
                    hits.append(hit)
                    seen.add(key)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Memory search failed for %s: %s", user, exc)
    try:
        for hit in interface.list_memories(user, limit=max_memories) or []:
            key = str(hit.get("id") or hit.get("text") or "")
            if key not in seen:
                hits.append(hit)
                seen.add(key)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Memory list failed for %s: %s", user, exc)

    seen_snippets: set[tuple[str, str]] = set()
    for hit in hits:
        source = str(hit.get("source") or "")
        themes = _memory_themes(hit.get("text"))
        if source != "private":
            result["household_available"] = True
            # Household facts are never sent verbatim. A fixed family-time
            # label is sufficient to inform that one general suggestion.
            if "family time and shared activities" in themes:
                snippet = {"text": "family time and shared activities", "source": "household"}
                key = ("household", snippet["text"])
                if key not in seen_snippets:
                    result["snippets"].append(snippet)
                    seen_snippets.add(key)
            continue
        source_label = "chat" if source in ("pi_chat", "litellm_capture", "scheduled") else "memory"
        for theme in themes:
            snippet = {"text": theme, "source": source_label}
            key = (snippet["source"], theme)
            if key not in seen_snippets:
                result["snippets"].append(snippet)
                seen_snippets.add(key)
            if source in ("pi_chat", "litellm_capture", "scheduled") or theme in (
                "communication clarity and missing context",
                "unstructured screen time",
            ):
                result["communication_snippets"].append(snippet)

    try:
        document = profile.load_profile(user)
        bullets = document.get("bullets") or {}
        seen_profile_themes: set[str] = set()
        for bullet in bullets.values():
            if not isinstance(bullet, dict):
                continue
            for theme in _memory_themes(bullet.get("text")):
                if theme not in seen_profile_themes:
                    result["profile_bullets"].append({"text": theme, "source": "profile"})
                    seen_profile_themes.add(theme)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Profile read failed for %s: %s", user, exc)

    # Keep the model context bounded even if a large memory store is available.
    result["snippets"] = result["snippets"][:35]
    result["profile_bullets"] = result["profile_bullets"][:35]
    result["communication_snippets"] = result["communication_snippets"][:15]
    return result


def _fallback_payload() -> dict[str, Any]:
    """Generic, clearly labeled fallback when synthesis or memory is unavailable."""
    return {
        "new_habits": [
            {
                "title": "One guitar practice block each week",
                "why": "A small, repeatable creative practice can fit an existing music interest without requiring a large time commitment.",
                "how_to_start": "Choose one 20–30 minute session and keep the same guitar and a simple song or exercise ready.",
                "first_step": "Schedule the first session this week and record one thing you want to improve.",
            },
            {
                "title": "A monthly TTRPG or wargame session",
                "why": "A recurring tabletop or wargaming event can reconnect a long-standing interest through a social, low-pressure ritual.",
                "how_to_start": "Pick a simple scenario, invite one or two people, and agree on a start time and end time.",
                "first_step": "Choose a date and a small scenario for the next month.",
            },
            {
                "title": "Protect recovery around weightlifting",
                "why": "Treat recovery as part of the training plan rather than an afterthought.",
                "how_to_start": "Add one consistent recovery block and a simple sleep/warm-up routine to the existing training schedule.",
                "first_step": "Write down the recovery block before the next training session.",
            },
        ],
        "habits_to_stop": [
            {
                "title": "Unstructured screen time",
                "why_stop": "Open-ended screen time can crowd out creative, gaming, exercise, and family time.",
                "how_to_stop": "Set a phone-free start to the evening and use a timer for one defined screen block.",
                "pattern_evidence": "This is a general experiment to try, not a claim about a specific incident.",
            }
        ],
        "notes": ["Structured synthesis was unavailable; these are generic starting suggestions, not evidence-based personal conclusions."],
    }


def _normalize_payload(payload: dict[str, Any]) -> dict[str, Any]:
    fallback = _fallback_payload()

    def normalize_items(raw: Any, kind: str) -> list[dict[str, str]]:
        items: list[dict[str, str]] = []
        if not isinstance(raw, list):
            return items
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            if kind == "new":
                item = {
                    "title": str(entry.get("title") or "").strip(),
                    "why": str(entry.get("why") or entry.get("why_it_fits") or "").strip(),
                    "how_to_start": str(entry.get("how_to_start") or "").strip(),
                    "first_step": str(entry.get("first_step") or "").strip(),
                }
            else:
                item = {
                    "title": str(entry.get("title") or "").strip(),
                    "why_stop": str(entry.get("why_stop") or entry.get("why") or "").strip(),
                    "how_to_stop": str(entry.get("how_to_stop") or "").strip(),
                    "pattern_evidence": str(entry.get("pattern_evidence") or entry.get("evidence") or "").strip(),
                }
            if all(item.values()):
                items.append(item)
            if len(items) >= (3 if kind == "new" else 2):
                break
        return items

    new_habits = normalize_items(payload.get("new_habits"), "new")
    stop_habits = normalize_items(payload.get("habits_to_stop"), "stop")
    if len(new_habits) < 2:
        new_habits = (new_habits + fallback["new_habits"])[:3]
    if not stop_habits:
        stop_habits = fallback["habits_to_stop"]
    raw_notes = payload.get("notes") or []
    if isinstance(raw_notes, str):
        raw_notes = [raw_notes]
    if not isinstance(raw_notes, list):
        raw_notes = []
    notes = [str(note).strip() for note in raw_notes if isinstance(note, str) and str(note).strip()][:4]
    return {"new_habits": new_habits[:3], "habits_to_stop": stop_habits[:2], "notes": notes}


def _pii_reason(text: str) -> Optional[str]:
    """Return a generic reason if public text contains identifying/sensitive data."""
    if EMAIL_RE.search(text):
        return "email address"
    if PHONE_RE.search(text):
        return "phone number"
    if "@" in text:
        return "handle or account identifier"
    if UUID_RE.search(text):
        return "record identifier"
    if ADDRESS_RE.search(text):
        return "street address"
    match = SENSITIVE_RE.search(text)
    if match:
        return f"sensitive or identifying term: {match.group(0)}"
    return None


def _render_report(payload: dict[str, Any], outlook_year: int, memory: dict[str, Any]) -> str:
    lines: list[str] = [
        f"# Homelab Suggested New Year Resolutions — {outlook_year}",
        "",
        "_A privacy-safe, generalized edition for the new year._",
        "",
        "These suggestions are starting points, not obligations. Pick one new habit and one habit to reduce, then adjust them to fit your life.",
        "",
        "## New habits and hobbies to try",
        "",
    ]
    for index, item in enumerate(payload["new_habits"], start=1):
        lines += [
            f"### {index}. {item['title']}",
            "",
            f"- **Why it could be interesting or beneficial:** {item['why']}",
            f"- **How to get started:** {item['how_to_start']}",
            f"- **First step:** {item['first_step']}",
            "",
        ]
    lines += ["## Habits to stop or reduce", ""]
    for index, item in enumerate(payload["habits_to_stop"], start=1):
        lines += [
            f"### {index}. {item['title']}",
            "",
            f"- **Why consider stopping or reducing it:** {item['why_stop']}",
            f"- **How to stop or reduce it:** {item['how_to_stop']}",
            f"- **Pattern note:** {item['pattern_evidence']}",
            "",
        ]
    lines += ["## A gentle way to begin", ""]
    lines += [
        "- Choose only one new habit for the first month; keep the first step small enough to repeat.",
        "- Pair one reduction with a replacement activity so the change does not feel like pure restriction.",
        "- Review what worked after 30 days and keep the experiment only if it is sustainable.",
        "",
        "## Evidence and privacy note",
        "",
    ]
    safe_theme_count = len(memory.get("snippets", [])) + len(memory.get("profile_bullets", []))
    if memory.get("available") and safe_theme_count:
        lines.append(
            f"- Suggestions were informed by generalized stored interests and interaction themes "
            f"({safe_theme_count} fixed, non-identifying theme labels)."
        )
    elif memory.get("available"):
        lines.append("- Stored memory was readable, but no safe generalized themes were available; these are generic suggestions.")
    else:
        lines.append("- Stored memory context was unavailable, so these are generic suggestions rather than personalized conclusions.")
    if memory.get("household_available"):
        lines.append("- Shared/family context was detected; only a generic family-time category is used, with identifying details omitted.")
    lines += [
        "- No names, account keys, contact details, family specifics, sensitive personal details, locations, personal timelines, or raw transcripts are included.",
        "",
    ]
    if payload.get("notes"):
        lines += ["## Notes", ""]
        lines += [f"- {note}" for note in payload["notes"]]
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _int_param(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(parsed, maximum))


def _bool_param(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ("0", "false", "no", "off")


def run(params: dict[str, Any], job: Any, litellm_client: Any = None) -> dict[str, Any]:
    """Generate and optionally publish the privacy-checked resolutions brief."""
    user, user_error = _resolve_user(params, job)
    if user_error or not user:
        return {"error": user_error or "No target user", "summary": user_error or "No target user"}
    client = resolve_litellm_client(litellm_client)
    publish = _bool_param(params.get("publish"), True)
    max_memories = _int_param(params.get("max_memories"), 80, 10, 200)
    local_now = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Chicago"))
    outlook_year = _int_param(params.get("outlook_year"), local_now.year + 1, 2000, 2100)

    try:
        if hasattr(job, "add_log"):
            job.add_log(f"New Year resolutions brief: user={user}, outlook_year={outlook_year}, publish={publish}")
        memory = _collect_memory(user, max_memories)
        context = {
            "approved_interest_areas": APPROVED_INTEREST_AREAS,
            "generalized_memory_snippets": memory.get("snippets", []),
            "generalized_profile_themes": memory.get("profile_bullets", []),
            "communication_themes": memory.get("communication_snippets", []),
            "household_context": "Shared/family memories may be present; use only a generic family-time theme and do not disclose details." if memory.get("household_available") else "No household context used.",
            "memory_available": memory.get("available", False),
        }
        system_prompt = f"""You write a privacy-safe New Year resolutions brief for a homelab owner.
Use the supplied generalized interests and interaction themes, plus these approved areas: guitar/music, TTRPGs/wargames, weightlifting/recovery, homelab/AI/creative projects, and family time.
Look for patterns in the communication themes such as unclear directions, missing context, or insufficient guidance, but do not quote or attribute them.
Return ONLY a JSON object with this shape:
{{
  "new_habits": [{{"title":"...", "why":"...", "how_to_start":"...", "first_step":"..."}}],
  "habits_to_stop": [{{"title":"...", "why_stop":"...", "how_to_stop":"...", "pattern_evidence":"..."}}],
  "notes": ["..."]
}}
Requirements:
- Provide 2 or 3 new habits/hobbies and 1 or 2 habits to stop or reduce.
- Each item must have a useful why and a concrete getting-started or stopping method.
- Base recommendations on the supplied themes; do not invent medical, financial, family, or personal-history facts.
- If there is no evidence for a bad habit, offer one low-risk general experiment and label it as such in pattern_evidence.
- Never include names, the user key, email addresses, handles, family member names, ages, locations, medical details, school/career history, street addresses, record IDs, raw quotes, or transcript text.
- Use generalized second-person language and keep the tone warm and practical.
"""
        try:
            payload = chat_json(
                client,
                MODEL_ALIAS,
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
                ],
                max_tokens=3500,
                temperature=0.4,
            )
            normalized = _normalize_payload(payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Resolution synthesis failed; using generic fallback: %s", exc)
            normalized = _fallback_payload()
            normalized["notes"] = [
                "Structured synthesis was unavailable; these are generic starting suggestions, not evidence-based personal conclusions."
            ]
        report = _render_report(normalized, outlook_year, memory)
        reason = _pii_reason(report)
        if reason:
            # Do not write the draft or touch the existing public page.
            raise ValueError(f"privacy check blocked public resolutions brief ({reason})")

        artifact_path = ARTIFACT_DIR / f"new_year_resolutions_brief_{outlook_year}.md"
        atomic_write(artifact_path, report, mode=0o600)
        published_path: Optional[str] = None
        published_url: Optional[str] = None
        dated_path: Optional[str] = None
        if publish:
            html_page = render_html(
                f"Homelab Suggested New Year Resolutions — {outlook_year}",
                report,
                "Generalized habits and hobbies only; personal identifiers and family details omitted.",
            )
            # CSS at-rules such as @media are not account handles. Check the
            # rendered markup with style blocks removed so visible content and
            # attributes are still covered without false positives.
            html_for_privacy = re.sub(
                r"<style\b[^>]*>.*?</style>", "", html_page, flags=re.I | re.S
            )
            reason = _pii_reason(html_for_privacy)
            if reason:
                raise ValueError(f"privacy check blocked rendered resolutions page ({reason})")
            if len(html_page.encode("utf-8")) > MAX_PUBLIC_BYTES:
                raise ValueError("rendered public resolutions brief exceeds size cap")
            dated = PUBLIC_ROOT / "briefs" / f"new_year_resolutions_brief_{outlook_year}.html"
            atomic_write(LATEST_PATH, html_page)
            atomic_write(dated, html_page)
            published_path = str(LATEST_PATH)
            dated_path = str(dated)
            published_url = public_url(LATEST_PATH, PUBLIC_ROOT, PUBLIC_BASE)

        return {
            "summary": f"New Year resolutions brief generated for {outlook_year}: {len(normalized['new_habits'])} new habits, {len(normalized['habits_to_stop'])} habits to reduce.",
            "report": report,
            "artifact_path": str(artifact_path),
            "published_path": published_path,
            "dated_path": dated_path,
            "published_url": published_url,
            "new_habits_count": len(normalized["new_habits"]),
            "stop_habits_count": len(normalized["habits_to_stop"]),
            "memory_available": memory.get("available", False),
            "privacy_checked": True,
        }
    except Exception as exc:  # noqa: BLE001 - job boundary must return a dict
        logger.exception("New Year resolutions brief failed")
        if hasattr(job, "add_log"):
            job.add_log(f"New Year resolutions brief failed: {exc}")
        return {
            "error": str(exc),
            "summary": f"New Year resolutions brief failed: {exc}",
            "published_path": None,
            "published_url": None,
            "privacy_checked": False,
        }


if __name__ == "__main__":
    result = run({"user": "chuck"}, type("Job", (), {"user_id": "chuck", "add_log": lambda self, message: print(message)})())
    print(json.dumps(result, indent=2, default=str))

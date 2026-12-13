"""Steering gate — governs how profile bullets may change behavior.

P1-1 (harness_todo.md): itemized preference/steering bullets carry
explicit steering rules — ``steer-N``: "if a request contradicts a stated
goal in docs/org/goals.md or a known pitfall, surface a one-paragraph
heads up with a better path, then defer to Chuck" (challenge, never
silently comply or silently refuse).

This module is the DETERMINISTIC half of that gate:

  - the policy mapping (bullet kind -> the only behavior change it may
    cause): preference bullets ground silently, pitfall bullets warn
    when relevant, steer bullets challenge (heads-up + better path +
    defer);
  - relevance evaluation with scope discipline: a rule only fires when
    the request touches its domain or an explicit trigger — an unscoped
    rule (domain "general" and no triggers) NEVER fires, so bullets stay
    inside their scope (mobile-app localization != architecture docs);
  - the steering block rendered into the injected context (the profile
    layer), carrying the challenge directive verbatim.

The BEHAVIORAL half (surfacing the heads-up, then deferring) lives in
the directive text the agent reads — the gate adds a challenge step; it
never adds a refusal step and never blocks a request ("challenge, never
silently comply or silently refuse").

Pure stdlib, no I/O: unit-testable on both sides (must-fire and
must-not-fire) without services.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# ── Policy: what each bullet kind may change ────────────────────────
KIND_PREFERENCE = "preference"
KIND_PITFALL = "pitfall"
KIND_STEER = "steer"
BULLET_KINDS = (KIND_PREFERENCE, KIND_PITFALL, KIND_STEER)

# The P1-1 steer rule, verbatim in spirit: challenge, never silent.
STEERING_DIRECTIVE = (
    "If a request contradicts a stated goal (docs/org/goals.md) or a "
    "known pitfall, surface a one-paragraph heads-up with a better "
    "path, then defer to the user — never silently comply and never "
    "silently refuse."
)

KIND_POLICY = {
    KIND_PREFERENCE: "ground silently; cite provenance on correction",
    KIND_PITFALL: "warn when the request touches the pitfall's scope",
    KIND_STEER: "challenge: one-paragraph heads-up + better path, then "
                "defer to the user (never silent comply/refuse)",
}

# Stopwords excluded from domain/trigger token matching.
_STOPWORDS = frozenset("""
a an and are as at be but by for from has have if in into is it its of
on or that the this to was were what when which who will with you your
not no me my we us do does did
""".split())

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")


def _tokens(text: str) -> set:
    return {t for t in _TOKEN_RE.findall(str(text or "").lower())
            if len(t) > 2 and t not in _STOPWORDS}


def is_steer_bullet(bullet: Any) -> bool:
    return isinstance(bullet, dict) and str(bullet.get("kind") or "") == KIND_STEER


def steer_rules(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The profile's steering rules: bullets with ``kind == "steer"``.

    Sorted by field key for deterministic rendering. Rules are added by
    the human only (Tier C — adding/editing steering rules requires
    approval; the auto-learn pass never produces kind=steer).
    """
    bullets = (profile or {}).get("bullets") or {}
    rules = [dict(b, field=str(k)) for k, b in bullets.items()
             if is_steer_bullet(b)]
    rules.sort(key=lambda b: b.get("field") or "")
    return rules


def rule_domain(bullet: Dict[str, Any]) -> str:
    return str(bullet.get("domain") or "general").strip().lower() or "general"


def rule_triggers(bullet: Dict[str, Any]) -> List[str]:
    raw = bullet.get("triggers") or []
    if isinstance(raw, str):
        raw = [raw]
    return [str(t).strip().lower() for t in raw if str(t).strip()]


def match_rule(request_text: str, bullet: Dict[str, Any]) -> Optional[str]:
    """Scope-discipline relevance: does the request touch this rule?

    Returns the match basis ("domain" or "trigger") or None. A rule
    fires when the request shares a content token with the rule's
    domain (domain != "general") or contains one of its explicit
    trigger phrases. An unscoped rule (general domain, no triggers)
    never fires — scope discipline: every bullet applies only inside
    its scope.
    """
    hay = str(request_text or "").lower()
    if not hay.strip():
        return None
    for trig in rule_triggers(bullet):
        if trig in hay:
            return "trigger"
    domain = rule_domain(bullet)
    if domain and domain != "general":
        dom_tokens = _tokens(domain.replace("-", " ").replace("_", " "))
        if dom_tokens & _tokens(hay):
            return "domain"
    return None


def evaluate(request_text: str, profile: Dict[str, Any]) -> Dict[str, Any]:
    """Run the gate for one request against the profile's steer rules.

    Returns {fired: [{field, text, domain, match, directive}], policy,
    checked}. ``fired`` rules carry the challenge directive; the caller
    (or the agent reading the injected block) surfaces the heads-up and
    then defers. Never blocks, never mutates.
    """
    rules = steer_rules(profile)
    fired: List[Dict[str, Any]] = []
    for rule in rules:
        basis = match_rule(request_text, rule)
        if basis is None:
            continue
        fired.append({
            "field": rule.get("field"),
            "text": str(rule.get("text") or ""),
            "domain": rule_domain(rule),
            "match": basis,
            "directive": STEERING_DIRECTIVE,
        })
    return {
        "fired": fired,
        "policy": STEERING_DIRECTIVE,
        "checked": len(rules),
        "scope_note": "a steer rule fires only inside its domain or on "
                      "an explicit trigger; unscoped rules never fire",
    }


def render_steering_block(profile: Dict[str, Any], token_budget: int,
                          query: Optional[str] = None) -> str:
    """The ``[steering]`` block for the injected context.

    With ``query``: only the rules the gate FIRES for that request are
    listed (scope discipline at render time). Without: all rules are
    listed (session-start load — the agent applies the gate itself).
    The directive line always leads. Returns "" when there are no steer
    rules or nothing fits the budget.
    """
    rules = steer_rules(profile)
    if not rules or token_budget <= 0:
        return ""
    if query is not None and str(query).strip():
        fired = evaluate(query, profile)["fired"]
        fired_fields = {f["field"] for f in fired}
        rules = [r for r in rules if r.get("field") in fired_fields]
        if not rules:
            return ""
    header = "[steering]"
    directive_line = f"- policy: {STEERING_DIRECTIVE}"
    out: List[str] = [header, directive_line]
    used = (len(header) + 1) // 4 + (len(directive_line) + 1) // 4
    if used > token_budget:
        return ""
    for rule in rules:
        text = str(rule.get("text") or "").strip()
        if not text:
            continue
        field = str(rule.get("field") or "steer")
        domain = rule_domain(rule)
        scope = "" if domain == "general" else f" [scope: {domain}]"
        line = f"- {field}{scope}: {text}"
        cand = used + (len(line) + 1) // 4
        if cand > token_budget:
            continue  # whole lines only — never a half rule
        out.append(line)
        used = cand
    if len(out) <= 2:
        return ""  # header + directive but no rule fit
    return "\n".join(out)

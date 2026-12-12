#!/usr/bin/env python3
"""
memory_dreamer skill — nightly dreaming gap-analysis pass (memory_todo M2).

Purpose:
  Run the "dreaming" gap-analysis loop for one user INSIDE the existing
  Personal Memory Service (the in-process ``memory`` package — no new
  service, no forked store):

    1. standing-consent checks for personal / household / medical scopes
       (memory.consent — the single choke point; fail-closed until the
       TODO 2 consent registry lands);
    2. read the user's own scopes through interface.list_memories (the
       SAME capture/ingest path the review digest uses — never a second
       store);
    3. deterministic consolidation checks: thin-corpus / coverage gaps,
       store-wide duplicate detection (FLAG ONLY — merges are a later
       phase), staleness review flags (nothing auto-expires);
    4. persist findings as private data artifacts (JSON + markdown)
       under the dreamer artifact dir;
    5. M3 profile sub-pass (TODO 3 / Q13): after the gap-analysis pass,
       the user's profile auto-learns (delta-only, memory/profile.py —
       provenance + scope-checked + revertible; no approval gate per
       Q13). The sub-pass never mutates memories or harness/behavior.
    6. Propose-only bridge (TODO 4): harness-flavored findings
       (``propose_only: true`` — capture-coverage / dedupe-detection
       gaps) and any harness suggestions attached by the auto-learn
       pass are emitted as OPEN proposal records (markdown file in
       proposals/ + best-effort proposals-table row) via
       memory/proposal_bridge.py. The bridge NEVER applies a proposal —
       accepting/dismissing/applying is a human decision
       (cli/proposals.sh).

Constraints (hard rules, code-enforced):
  - DATA ARTIFACT + PROPOSAL RECORDS ONLY: this skill NEVER mutates
    memories (read-only w.r.t. the store), NEVER mutates harness/
    behavior config, never restarts anything, and NEVER applies a
    proposal. Harness/behavior implications of a finding go through
    the proposals/ lifecycle as OPEN records (memory/proposal_bridge,
    TODO 4) — findings carry ``propose_only`` for that, never an apply
    path (guard-tested: tests/test_propose_only_guard.py).
  - Consent fail-closed: household/medical records without a satisfied
    standing rule are skipped and the denial is recorded in the artifact
    (withheld_scope + reason). Medical-tagged content is never read into
    an unconsented finding.
  - Scheduled jobs run under the `service` identity: the pass targets an
    explicit `user` param (like memory_review); the consent choke point
    refuses service/unknown principals.
  - Best-effort: an artifact write failure is recorded on the report,
    never fails the job.

Run: python3 skills/memory_dreamer/skill.py (self-test) — or via the
skill-runner as a scheduled/CLI job. See skill.yml for the manifest.
"""

import logging
import os
import sys
from typing import Any

logger = logging.getLogger("memory_dreamer")

# The memory package lives in skills/runner (baked into the image at
# /app/memory; volume-mounted at /skills/runner/memory in dev). Lazy
# import keeps this file standalone-importable for its tests.
for _candidate in (
    os.environ.get("MEMORY_PKG_PARENT", ""),
    "/app",
    os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "..", "runner")),
):
    if _candidate and _candidate not in sys.path:
        sys.path.insert(0, _candidate)


def _known_users() -> list:
    """All real users from the identity map (excludes service/unknown)."""
    users = []
    for part in os.environ.get("MEMORY_USER_KEYS", "").split(","):
        part = part.strip()
        if "=" not in part:
            continue
        user = part.split("=", 1)[0].strip()
        if user and user not in ("service", "unknown") and user not in users:
            users.append(user)
    return users


def run(params: dict, job: Any = None, client: Any = None) -> dict:
    """One dreaming gap-analysis pass for one user (read-only)."""
    from memory import dreaming  # lazy: needs the runner's memory package

    # 1. Resolve the target user (same identity rules as memory_review).
    target = str(params.get("user") or "").strip().lower()
    job_user = str(getattr(job, "user_id", "") or "").strip().lower()
    if target:
        if target in ("service", "unknown"):
            return {"error": f"refusing to dream about non-personal user '{target}'"}
        known = _known_users()
        if known and target not in known:
            return {"error": f"unknown user '{target}' (known: {', '.join(known)})"}
        user = target
    elif job_user and job_user not in ("service", "unknown"):
        user = job_user
    else:
        return {
            "error": (
                "no target user: interactive runs use the caller's identity; "
                "scheduled runs must pass the 'user' param"
            )
        }

    persist = bool(params.get("persist", True))
    report = dreaming.run_dream_pass(user, persist=persist)
    counts = report.counts()
    summary = (
        f"memory_dreamer: {user} — corpus={report.corpus_size} "
        f"findings={sum(counts.values())} "
        f"({', '.join(f'{k}={v}' for k, v in sorted(counts.items())) or 'none'}) "
        f"withheld={len(report.withheld)}"
    )
    # M3 profile sub-pass (TODO 3 / Q13): the dreamer updates the
    # user's profile automatically (delta-only) after the gap-analysis
    # pass — no approval gate; every bullet carries provenance and is
    # revertible. Consent-gated inside memory.profile (fail-closed).
    profile_summary = None
    profile_pres: dict = {}
    try:
        from memory import profile as _profile
        profile_pres = _profile.run_profile_pass(user, persist=persist)
        if profile_pres.get("disabled"):
            profile_summary = "profile: disabled (MEMORY_PROFILE_ENABLED)"
        else:
            profile_summary = (
                f"profile: created={len(profile_pres.get('created') or [])} "
                f"updated={len(profile_pres.get('updated') or [])} "
                f"unchanged={len(profile_pres.get('unchanged') or [])} "
                f"skipped={len(profile_pres.get('skipped') or [])} "
                f"denied={len(profile_pres.get('denied') or [])}"
            )
            summary += f" | {profile_summary}"
    except Exception as exc:  # noqa: BLE001 - profile failure never breaks the dream
        profile_summary = f"profile pass failed: {exc}"
        logger.warning("profile sub-pass failed for %s: %s", user, exc)
    # Propose-only bridge (TODO 4): harness-flavored dream findings +
    # any harness suggestions attached by the auto-learn pass become
    # OPEN proposal records (proposals/ file + best-effort DB row).
    # The bridge never applies a proposal — that stays a human decision.
    proposal_summary = None
    try:
        from memory import proposal_bridge as _bridge
        emitted = _bridge.emit_from_report(
            report, user,
            suggestions=(profile_pres or {}).get("harness_suggestions"),
            persist=persist,
        )
        new_props = emitted.get("new") or []
        proposal_summary = (
            f"proposals: emitted={len(new_props)} "
            f"skipped={len(emitted.get('skipped') or [])} "
            f"db={'yes' if emitted.get('db') else 'file-only'}"
        )
        summary += f" | {proposal_summary}"
        for p in new_props:
            logger.info("proposal emitted (open, propose-only): %s", p.get("slug"))
    except Exception as exc:  # noqa: BLE001 - proposal failure never breaks the dream
        proposal_summary = f"proposal bridge failed: {exc}"
        logger.warning("proposal bridge failed for %s: %s", user, exc)
    logger.info(summary)
    if job is not None and hasattr(job, "add_log"):
        job.add_log(summary)
    return {
        "summary": summary,
        "counts": counts,
        "withheld": report.withheld,
        "errors": report.errors,
        "profile": profile_summary,
        "proposals": proposal_summary,
        "report": report.to_dict(),
    }


if __name__ == "__main__":
    # Minimal manual smoke: python3 skill.py [user]
    logging.basicConfig(level=logging.INFO)
    u = sys.argv[1] if len(sys.argv) > 1 else ""
    print(run({"user": u, "persist": False}))

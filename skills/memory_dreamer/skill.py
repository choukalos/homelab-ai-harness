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
    6. M2 write passes (Phase M2 completion, memory/synthesis.py —
       Tier A/B within the P1-4 autonomy ladder): Option C hybrid
       pattern synthesis (deterministic candidates + LLM naming via the
       runner's LiteLLM client, >=2 evidence refs, min-observation
       floor, confidence 0.3-0.5 cap 0.9, Q7 decay 60d flag / 120d
       expire), episodic summaries (Q2 Option A, inject:false), dedupe
       MERGE execution + confidence-decay writes, and the weekly (Sun)
       contradiction/supersede-repair sub-pass. Writes go through
       interface.write_dreamer_fact (hard rules code-enforced: family
       keys only, tombstone respect, no assistant/quoted text, evidence
       refs on every write); every write lands in a digest with evidence
       + revert path. Harness/behavior implications STILL go propose-only
       through proposals/ — the write passes never touch those.
    7. Propose-only bridge (TODO 4): harness-flavored findings
       (``propose_only: true`` — capture-coverage / dedupe-detection
       gaps) and any harness suggestions attached by the auto-learn
       pass are emitted as OPEN proposal records (markdown file in
       proposals/ + best-effort proposals-table row) via
       memory/proposal_bridge.py. The bridge NEVER applies a proposal —
       accepting/dismissing/applying is a human decision
       (cli/proposals.sh).
    8. M6 project sub-pass (G6, 2026-12-13): the weekly ``type=project``
       summary refreshed from kanban + sessions + git (memory/
       projects.py). Deterministic (no LLM), idempotent per ISO week,
       family keys + personal consent gated; writes go through
       interface.write_dreamer_fact (kind=project) + a private per-user
       sidecar the injection layer renders (interface._project_layer).

Constraints (hard rules, code-enforced):
  - DATA ARTIFACT + PROPOSAL RECORDS ONLY (the M2/M6 sub-passes write
    DREAMER memory records only — within the P1-4 autonomy ladder): this skill NEVER mutates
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
from pathlib import Path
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


def _make_namer(client: Any):
    """Build the Option-C LLM naming hook from the runner's LiteLLM client.

    The LLM only NAMES/SCOPES a deterministically-generated candidate —
    it never generates facts. Returns None when no client is available
    (synthesis then falls back to the deterministic statement builder;
    a naming failure degrades the same way — synthesis never dies on the
    LLM).
    """
    if client is None or not hasattr(client, "chat_completion"):
        return None

    def namer(candidate: dict, prompt_text: str, prompt_version: str) -> dict:
        import json as _json
        from memory.config import load_config
        cfg = load_config()
        evidence = "\n".join(
            f"- [memory:{i}] {t}" for i, t in zip(
                candidate.get("evidence") or [], candidate.get("texts") or []))
        messages = [
            {"role": "system", "content": prompt_text},
            {"role": "user", "content": (
                f"Candidate pattern (scope hint: {candidate.get('scope')}).\n"
                f"Evidence ({len(candidate.get('evidence') or [])} memories):\n"
                f"{evidence}\n\nReturn the JSON object only."
            )},
        ]
        resp = client.chat_completion(
            cfg.extraction_model, messages, temperature=0.1, max_tokens=300)
        content = (resp.get("choices") or [{}])[0].get("message", {}).get(
            "content", "") or ""
        m = _json_search(content)
        if not m:
            return {}
        try:
            obj = _json.loads(m)
        except ValueError:
            return {}
        return obj if isinstance(obj, dict) else {}

    return namer


def _json_search(text: str) -> str:
    """First {...} block in an LLM response (tolerates prose around it)."""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return ""
    return text[start:end + 1]


def seed(params: dict, job: Any = None) -> dict:
    """M3 seed bootstrap: (re)run the profile auto-learn pass for users.

    memory_todo.md Phase M3: "chuck.md seed: bootstrapped from ... the
    existing memories; from then on the dreamer updates it
    automatically (delta-only, weekly sub-pass)." The seed IS a profile
    pass — the pass is delta-only, so this is idempotent (a second run
    is a no-op except for updated_at; identical memories merge evidence).

    The ChatGPT-example-profile referenced in the plan does not exist as
    a file; the seed is derived from the existing memory corpus through
    the consent-gated auto-learn core (memory.profile.run_profile_pass),
    which applies the full Q13 rules (stated overrides inferred, medical
    fail-closed, household gate, provenance + revert).

    Params:
      users: comma-separated family keys (default MEMORY_DREAMER_FAMILY_KEYS,
             else chuck,dylan). Non-family/service keys are refused.

    Never writes memories or harness config; the only writes are the
    per-user profile files (0600, outside the repo). Consent-gated per
    user inside run_profile_pass.
    """
    from memory import profile as _profile  # lazy: needs the memory package

    raw = str(params.get("users") or "").strip()
    if not raw:
        raw = os.environ.get("MEMORY_DREAMER_FAMILY_KEYS", "chuck,dylan")
    allowed = {k.strip() for k in raw.split(",") if k.strip()}
    results = {}
    for user in sorted(allowed):
        if user in ("service", "unknown", "household", "guest"):
            results[user] = {"error": "refusing non-family key"}
            continue
        try:
            results[user] = _profile.run_profile_pass(user)
        except Exception as exc:  # noqa: BLE001 - per-user isolation
            logger.warning("profile seed failed for %s: %s", user, exc)
            results[user] = {"errors": [str(exc)]}
    ok = all(
        not v.get("error") and not v.get("errors")
        for v in results.values()
    )
    summary = (
        "profile seed: " + "; ".join(
            f"{u}: +{len(r.get('created') or [])} "
            f"~{len(r.get('updated') or [])} "
            f"={len(r.get('unchanged') or [])}"
            + (f" denied" if r.get("denied") else "")
            + (f" errors={len(r.get('errors') or [])}" if r.get("errors") else "")
            for u, r in results.items()
        )
    )
    logger.info(summary)
    return {"summary": summary, "results": results, "ok": ok}


def run(params: dict, job: Any = None, client: Any = None) -> dict:
    """One dreaming gap-analysis pass for one user (read-only)."""
    # M3 seed bootstrap mode (memory_todo Phase M3): mode='seed' runs the
    # idempotent profile auto-learn pass for the family keys instead of
    # the dream pass (bootstraps chuck.md/dylan.md from the corpus).
    if str(params.get("mode") or "dream").strip().lower() == "seed":
        return seed(params, job)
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
    # M2 write passes (Phase M2 completion): Tier A/B writes within the
    # P1-4 autonomy ladder — synthesis (Option C), episodic summaries
    # (Q2 Option A), dedupe MERGE + decay (Q7), weekly sub-pass on Sun.
    # Hard rules are code-enforced inside memory/synthesis.py +
    # interface.write_dreamer_fact (family keys only, tombstone respect,
    # no assistant/quoted text, evidence refs on every write).
    m2_summary = None
    try:
        from memory import synthesis as _synth
        m2_cfg = _synth.SynthConfig.from_env()
        memories = []
        try:
            from memory import interface as _iface
            memories = _iface.list_memories(user, m2_cfg_max(user)) or []
        except Exception as exc:  # noqa: BLE001 - corpus read is best-effort
            logger.warning("m2 write pass: list_memories failed: %s", exc)
        m2 = _synth.run_m2_write_pass(
            user, memories, report=report, namer=_make_namer(client),
            cfg=m2_cfg, weekly=None)
        n_written = (
            len((m2.get("synthesis") or {}).get("written") or [])
            + len((m2.get("episodic") or {}).get("written") or [])
            + len((m2.get("merge") or {}).get("merged") or [])
            + len((m2.get("decay") or {}).get("expired") or [])
        )
        m2_summary = (
            f"m2-writes: synthesis={len((m2.get('synthesis') or {}).get('written') or [])} "
            f"reconfirmed={len((m2.get('synthesis') or {}).get('reconfirmed') or [])} "
            f"episodic={len((m2.get('episodic') or {}).get('written') or [])} "
            f"merges={len((m2.get('merge') or {}).get('merged') or [])} "
            f"decay_flagged={len((m2.get('decay') or {}).get('flagged') or [])} "
            f"decay_expired={len((m2.get('decay') or {}).get('expired') or [])}"
        )
        summary += f" | {m2_summary}"
        if persist:
            try:
                from memory import dreaming as _dreaming
                _ad = os.environ.get("MEMORY_DREAMER_ARTIFACT_DIR", "").strip()
                wdir = Path(_ad or _dreaming.DEFAULT_ARTIFACT_DIR) / user
                wdir.mkdir(parents=True, exist_ok=True)
                wp = wdir / f"dream_writes_{now_stamp()}.md"
                wp.write_text(_synth.render_write_digest(user, m2))
                wp.chmod(0o600)
            except Exception as exc:  # noqa: BLE001 - digest failure non-fatal
                logger.warning("m2 write digest failed: %s", exc)
        logger.info("m2 write pass done (writes=%d)", n_written)
    except Exception as exc:  # noqa: BLE001 - write-pass failure never breaks the dream
        m2_summary = f"m2 write pass failed: {exc}"
        logger.warning("m2 write pass failed for %s: %s", user, exc)
    # M6 project sub-pass (G6): weekly type=project summary refreshed
    # from kanban + sessions + git (the same inputs harness_reflection
    # collects). Deterministic + idempotent per ISO week; family keys +
    # personal consent gated inside memory/projects.py; writes go
    # through interface.write_dreamer_fact (kind=project).
    proj_summary = None
    try:
        from memory import projects as _projects
        pres = _projects.run_project_pass(user)
        proj_summary = (f"projects: {pres.get('status')} "
                        f"week={pres.get('week')} "
                        f"kanban={pres.get('counts', {}).get('kanban', 0)} "
                        f"sessions={pres.get('counts', {}).get('sessions', 0)} "
                        f"git={pres.get('counts', {}).get('git', 0)}")
        summary += f" | {proj_summary}"
        for e in (pres.get("errors") or []):
            logger.warning("projects pass: %s", e)
    except Exception as exc:  # noqa: BLE001 - projects failure never breaks the dream
        proj_summary = f"projects pass failed: {exc}"
        logger.warning("projects pass failed for %s: %s", user, exc)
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
        "m2_writes": m2_summary,
        "projects": proj_summary,
        "report": report.to_dict(),
    }


def m2_cfg_max(user: str) -> int:
    """Corpus cap for the write-pass read (same knob as the dream pass)."""
    import os as _os
    try:
        return int(_os.environ.get("MEMORY_DREAMER_MAX_MEMORIES", "").strip() or 200)
    except ValueError:
        return 200


def now_stamp() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


if __name__ == "__main__":
    # Minimal manual smoke: python3 skill.py [user]
    logging.basicConfig(level=logging.INFO)
    u = sys.argv[1] if len(sys.argv) > 1 else ""
    print(run({"user": u, "persist": False}))

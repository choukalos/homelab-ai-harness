"""Dreaming gap-analysis pipeline (memory_todo.md M2 / Phase-4 chain).

The capture → consolidate → dream loop for personal memory, built INSIDE
the existing Personal Memory Service (the in-process ``memory`` package
on top of mem0/Qdrant — no new service, no forked store):

  capture/ingest   existing writeback path (interface.learn_from_turn /
                   remember_direct) — reused, not re-implemented. This
                   module only READS through the same interface.
  consolidate      existing write-time dedupe/supersede (policy +
                   interface) — reused. The dream pass adds store-wide
                   DUPLICATE DETECTION (flag-only; merges are a later
                   phase per the autonomy ladder).
  dream            ``run_dream_pass`` — the gap-analysis pass. Pure
                   DATA-ARTIFACT output: findings of type
                   gap / duplication / staleness / consent-denied,
                   persisted as JSON (+ a markdown digest) under the
                   dreamer artifact dir. It NEVER mutates memories,
                   the harness, or any behavior config — harness/
                   behavior changes are propose-only via proposals/
                   (TODO 4, LANDED: ``memory.proposal_bridge`` converts
                   findings tagged ``propose_only: true`` — capture-
                   coverage and dedupe-detection gaps — into open
                   proposal records; nothing is ever applied here).

Consent gating (standing consent, Chuck 2026-12-11): every scope is
checked through ``memory.consent.check`` — the single choke point
(stub-safe until TODO 2 lands the full registry). Fail-closed: a scope
without a satisfied standing rule is SKIPPED and its denial is recorded
in the artifact (withheld_scope + reason); personal facts of
medical-scope records are never read into an unconsented finding.

Hard rules (code-enforced, memory_todo M2):
  - read-only w.r.t. memory (no add/update/delete anywhere here);
  - no direct harness/behavior mutation (artifact writes only);
  - every finding carries evidence refs (memory ids) and a scope;
  - empty corpus is a valid outcome (an artifact with zero findings);
  - findings NEVER include household/medical record TEXT — only ids,
    scope, and the finding type (consent-gated content is withheld).

Pure stdlib on top of the interface: unit-testable with a fake client
(no mem0, no Qdrant, no live services), same pattern as the rest of the
package.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import consent as _consent
from . import policy as _policy

logger = logging.getLogger("memory.dreaming")

# ── Artifact location (private; same pattern as memory_review) ───────
DEFAULT_ARTIFACT_DIR = Path(
    os.environ.get(
        "MEMORY_DREAMER_ARTIFACT_DIR",
        "/home/chuck/data/media/homelab_reports/memory_dreamer",
    )
)

# Finding types (the gap-analysis vocabulary — memory_todo M2).
FINDING_GAP = "gap"                # coverage hole (no memories at all / thin corpus)
FINDING_DUPLICATION = "duplication"  # likely-duplicate pair (flag-only)
FINDING_STALENESS = "staleness"      # untouched past the staleness window
FINDING_CONSENT_DENIED = "consent_denied"  # scope withheld + why

# Corpus-size floor: fewer memories than this = thin-corpus gap finding.
THIN_CORPUS_FLOOR = 3


@dataclass
class DreamConfig:
    """Knobs for one dream pass (env-driven defaults)."""

    staleness_flag_days: int = 90
    dup_threshold: float = 0.85
    max_memories: int = 200

    @classmethod
    def from_env(cls) -> "DreamConfig":
        def _i(name: str, default: int) -> int:
            try:
                return int(os.environ.get(name, "").strip() or default)
            except ValueError:
                return default

        def _f(name: str, default: float) -> float:
            try:
                return float(os.environ.get(name, "").strip() or default)
            except ValueError:
                return default

        return cls(
            staleness_flag_days=_i("MEMORY_STALENESS_FLAG_DAYS", 90),
            dup_threshold=_f("MEMORY_DREAMER_DUP_THRESHOLD", 0.85),
            max_memories=_i("MEMORY_DREAMER_MAX_MEMORIES", 200),
        )


@dataclass
class DreamReport:
    """The gap-analysis artifact for one run (serializable)."""

    user_id: str
    generated_at: str
    corpus_size: int = 0
    findings: List[dict] = field(default_factory=list)
    consents: List[dict] = field(default_factory=list)
    withheld: List[dict] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    def counts(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for f in self.findings:
            t = str(f.get("type") or "unknown")
            out[t] = out.get(t, 0) + 1
        return out

    def to_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "generated_at": self.generated_at,
            "corpus_size": self.corpus_size,
            "findings": self.findings,
            "consents": self.consents,
            "withheld": self.withheld,
            "errors": self.errors,
            "counts": self.counts(),
            # Hard-rule marker: this artifact is DATA ONLY. Any harness or
            # behavior change implied by a finding goes through the
            # proposals/ lifecycle (TODO 4) — never applied from here.
            "side_effects": "none",
        }


# ── Timestamp parsing (same shape as the interface's) ────────────────
def _parse_ts(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        ts = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


# ── Pass implementations (each pure; no store mutation) ──────────────
def _pass_gap(report: DreamReport, memories: List[dict]) -> None:
    """Coverage gaps: thin/empty corpus, and scope-coverage holes."""
    if len(memories) < THIN_CORPUS_FLOOR:
        report.findings.append({
            "type": FINDING_GAP,
            "gap": "thin_corpus",
            "detail": (
                f"corpus has {len(memories)} memor"
                f"{'y' if len(memories) == 1 else 'ies'} "
                f"(< {THIN_CORPUS_FLOOR}) — recall quality is unproven"
            ),
            "evidence": [],
            "scope": "personal",
            # Harness flavor: a thin corpus usually means the capture/
            # ingest path is not reaching this user's clients (memory_todo
            # G13, harness_todo P2-3). Any capture change is a HARNESS/
            # BEHAVIOR change -> propose-only via proposals/ (TODO 4).
            "propose_only": True,
            "harness_implication": (
                "capture/ingest coverage may not reach this user's clients "
                "— investigate the capture path (memory_todo G13, "
                "harness_todo P2-3); any capture change is propose-only "
                "via proposals/"
            ),
        })
    # A personal-memory system that has only ever stored household-scope
    # facts has a personal-corpus gap ( Chuck has no private learning yet).
    scopes = {str(m.get("source") or "private") for m in memories}
    if memories and "private" not in scopes:
        report.findings.append({
            "type": FINDING_GAP,
            "gap": "no_private_corpus",
            "detail": "no private-scope memories — only shared-space facts",
            "evidence": [],
            "scope": "personal",
            "propose_only": True,  # capture-coverage flavor (see above)
            "harness_implication": (
                "no private-scope corpus — capture/ingest may not reach "
                "this user's private traffic (memory_todo G13, harness_todo "
                "P2-3); any capture change is propose-only via proposals/"
            ),
        })


def _pass_duplication(report: DreamReport, memories: List[dict],
                      cfg: DreamConfig) -> None:
    """Store-wide duplicate detection — FLAG ONLY (merges are later).

    Reuses the write-time dedupe signals (policy.is_supersede /
    snapshot_is_restatement) and token-overlap similarity as a
    deterministic stand-in for embedding similarity (the dreamer runs
    without the embedding endpoint; a flagged pair is evidence for a
    human/LLM merge decision in a later phase, never an auto-merge).
    """
    n = len(memories)
    if n < 2:
        return
    normed = [(m, _norm_text(str(m.get("text") or ""))) for m in memories]
    for i in range(n):
        mi, ti = normed[i]
        if not ti:
            continue
        for j in range(i + 1, n):
            mj, tj = normed[j]
            if not tj:
                continue
            pair = _duplicate_evidence(ti, tj, mi, mj, cfg.dup_threshold)
            if pair is not None:
                # supersede-stem / snapshot-restatement signals mean the
                # write-time dedupe GUARD missed a pair -> harness flavor
                # (propose-only). Pure token-overlap is statistical — a
                # later-phase merge DECISION input, not a harness gap.
                harness = bool(pair.get("harness_implication"))
                finding = {
                    "type": FINDING_DUPLICATION,
                    "detail": pair["detail"],
                    "evidence": [str(mi.get("id") or ""), str(mj.get("id") or "")],
                    "scope": str(mi.get("source") or "private"),
                    "similarity": pair["similarity"],
                    "signal": pair["signal"],
                    "propose_only": harness,
                }
                if harness:
                    finding["harness_implication"] = pair["harness_implication"]
                report.findings.append(finding)


def _token_set(text: str) -> set:
    return {t for t in re.split(r"[^a-z0-9]+", text) if len(t) > 2}


def _duplicate_evidence(ti: str, tj: str, mi: dict, mj: dict,
                        threshold: float) -> Optional[dict]:
    """Deterministic duplicate signals between two normalized texts.

    Returns {detail, similarity, signal} when the pair looks duplicated:
      - policy.is_supersede (same lesson stem, newer date / explicit
        supersede wording) — the write-time dedupe's own signal;
      - policy.snapshot_is_restatement (same event key, no new detail);
      - jaccard token overlap >= threshold (0.85 default — same knob as
        MEMORY_DEDUPE_THRESHOLD).
    """
    if _policy.is_supersede(str(mi.get("text") or ""), str(mj.get("text") or "")) \
            or _policy.is_supersede(str(mj.get("text") or ""), str(mi.get("text") or "")):
        return {"detail": "supersede-stem pair still both stored (write-time dedupe missed it)",
                "similarity": 1.0, "signal": "supersede_stem",
                # Harness flavor: the write-time dedupe GUARD (policy.py)
                # missed a pair it should catch -> a detection-logic review
                # is a behavior change -> propose-only (TODO 4).
                "harness_implication": (
                    "write-time dedupe detection (policy.is_supersede) missed "
                    "a stored pair — review the dedupe policy; any change is "
                    "propose-only via proposals/"
                )}
    if _policy.snapshot_is_restatement(str(mi.get("text") or ""), str(mj.get("text") or "")) \
            or _policy.snapshot_is_restatement(str(mj.get("text") or ""), str(mi.get("text") or "")):
        return {"detail": "same event restated without new detail",
                "similarity": 1.0, "signal": "snapshot_restatement",
                "harness_implication": (
                    "write-time dedupe detection (policy.snapshot_is_restatement) "
                    "missed a stored restatement — review the dedupe policy; "
                    "any change is propose-only via proposals/"
                )}
    a, b = _token_set(ti), _token_set(tj)
    if not a or not b:
        return None
    jac = len(a & b) / float(len(a | b))
    if jac >= threshold:
        return {"detail": f"token overlap {jac:.2f} >= {threshold:.2f}",
                "similarity": round(jac, 3), "signal": "token_overlap"}
    return None


def _pass_staleness(report: DreamReport, memories: List[dict],
                    cfg: DreamConfig, now: datetime) -> None:
    """Staleness findings for facts untouched past the window (Q7 spirit:
    a FLAG for review — never an auto-expire; stated facts never expire)."""
    cutoff = now - timedelta(days=cfg.staleness_flag_days)
    for m in memories:
        meta = m.get("metadata") or {}
        # Inferred-only decay applies to origin=inferred facts; without
        # the M1 record layer we cannot know origin, so staleness is a
        # REVIEW flag for everything — the digest decides, nothing is
        # mutated here.
        ts = _parse_ts(m.get("updated_at")) or _parse_ts(m.get("created_at"))
        if ts is None or ts >= cutoff:
            continue
        age_days = (now - ts).days
        report.findings.append({
            "type": FINDING_STALENESS,
            "detail": f"untouched for {age_days}d (>= {cfg.staleness_flag_days}d) — review for currency",
            "evidence": [str(m.get("id") or "")],
            "scope": str(m.get("source") or "private"),
            "last_touched": ts.date().isoformat(),
            "age_days": age_days,
            "importance": str(meta.get("importance") or "normal"),
            "propose_only": False,
        })


# ── Consent gating + record admission ────────────────────────────────
def _admit(memories: List[dict], user_id: str,
           report: DreamReport) -> List[dict]:
    """Filter memories through the consent choke point + medical exclusion.

    Denied/medical records are DROPPED here (their text never enters any
    finding); the denial is recorded on the report (fail-closed, visible).
    Household records admitted by a satisfied standing rule keep id/scope
    but have their TEXT withheld from findings (consent-gated content).
    """
    admitted: List[dict] = []
    denied_ids: List[str] = []
    for m in memories:
        meta = m.get("metadata") or {}
        text = str(m.get("text") or "")
        tag = _consent.scope_tag(m.get("source"), meta)
        if tag == _consent.SCOPE_MEDICAL or _consent.is_medical_text(text):
            # Medical scope: NO standing rule exists (memory_todo Q2/Q12,
            # fail-closed) — metadata tag OR the text-content net.
            denied_ids.append(str(m.get("id") or ""))
            if not any(w["withheld_scope"] == _consent.SCOPE_MEDICAL
                       for w in report.withheld):
                report.withheld.append(_consent.denied_result(
                    _consent.check(_consent.SCOPE_MEDICAL, user_id)))
            continue
        if tag == _consent.SCOPE_HOUSEHOLD:
            decision = _consent.check(_consent.SCOPE_HOUSEHOLD, user_id)
            if not decision.allowed:
                denied_ids.append(str(m.get("id") or ""))
                if not any(w["withheld_scope"] == _consent.SCOPE_HOUSEHOLD
                           for w in report.withheld):
                    report.withheld.append(_consent.denied_result(decision))
                continue
            # Household allowed by the standing rule: admitted but its
            # TEXT is still withheld from findings (id/scope only).
            m = dict(m)
            m["_text_withheld"] = True
            admitted.append(m)
            continue
        admitted.append(m)
    if denied_ids:
        report.findings.append({
            "type": FINDING_CONSENT_DENIED,
            "detail": (
                f"{len(denied_ids)} record(s) withheld from consolidation "
                f"(no satisfied standing rule for their scope)"
            ),
            "evidence": denied_ids,
            "scope": "consent",
            "propose_only": False,
        })
    return admitted


def _safe_text(m: dict) -> str:
    """Finding text for a memory — withheld for consent-gated scopes."""
    if m.get("_text_withheld"):
        return "[withheld: scope text consent-gated]"
    return str(m.get("text") or "")[:200]


# ── Artifact persistence ─────────────────────────────────────────────
def render_digest(report: DreamReport) -> str:
    """Human-readable (<=1 page) markdown digest of one dream pass."""
    lines = [
        f"# Memory dream pass — {report.user_id}",
        "",
        f"- generated: {report.generated_at}",
        f"- corpus: {report.corpus_size} memories",
        f"- findings: {sum(report.counts().values())} "
        f"({', '.join(f'{k}={v}' for k, v in sorted(report.counts().items())) or 'none'})",
        "",
    ]
    if report.withheld:
        lines += ["## Withheld scopes (no satisfied standing rule)", ""]
        for w in report.withheld:
            lines.append(f"- **{w['withheld_scope']}** (user {w['user_id']}): {w['reason']}")
        lines.append("")
    by_type: Dict[str, List[dict]] = {}
    for f in report.findings:
        by_type.setdefault(str(f.get("type")), []).append(f)
    titles = {
        FINDING_GAP: "Gaps",
        FINDING_DUPLICATION: "Duplication candidates (flag-only)",
        FINDING_STALENESS: "Staleness (review flags — nothing auto-expires)",
        FINDING_CONSENT_DENIED: "Consent denials",
    }
    for t in (FINDING_GAP, FINDING_DUPLICATION, FINDING_STALENESS,
              FINDING_CONSENT_DENIED):
        items = by_type.get(t)
        if not items:
            continue
        lines += [f"## {titles[t]}", ""]
        for f in items:
            ev = ", ".join(f" `{e}`" for e in f.get("evidence", []) if e)
            lines.append(f"- {f.get('detail', '')}{ev}")
        lines.append("")
    n_propose = sum(1 for f in report.findings if f.get("propose_only"))
    if n_propose:
        lines += [
            f"{n_propose} harness-flavored finding(s) — emitted as "
            "proposals/ records (open, propose-only) by the dreamer run.",
            "",
        ]
    lines += [
        "---",
        "_Data artifact only — no memory, harness, or behavior change was "
        "applied by this pass. Harness/behavior implications go through the "
        "proposals/ lifecycle (proposal_bridge — open records only; "
        "applying is a human decision)._",
    ]
    return "\n".join(lines) + "\n"


def persist_report(report: DreamReport, artifact_dir: Optional[Path] = None,
                   now: Optional[datetime] = None) -> Dict[str, str]:
    """Write the JSON artifact + markdown digest. Returns paths.

    Private per-user directory (same pattern as memory_review — never
    published). Best-effort: a write failure is recorded on the report
    and returned as an empty path map (the pass itself is still valid).
    """
    base = Path(artifact_dir) if artifact_dir else DEFAULT_ARTIFACT_DIR
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    paths: Dict[str, str] = {}
    try:
        d = base / report.user_id
        d.mkdir(parents=True, exist_ok=True)
        jp = d / f"dream_{stamp}.json"
        jp.write_text(json.dumps(report.to_dict(), indent=2, sort_keys=False))
        jp.chmod(0o600)
        paths["json"] = str(jp)
        mp = d / f"dream_{stamp}.md"
        mp.write_text(render_digest(report))
        mp.chmod(0o600)
        paths["markdown"] = str(mp)
    except Exception as exc:  # noqa: BLE001 - artifact failure is non-fatal
        logger.warning("dream pass artifact write failed: %s", exc)
        report.errors.append(f"artifact write failed: {exc}")
    return paths


# ── The dream pass ───────────────────────────────────────────────────
def run_dream_pass(user_id: str, lister=None, cfg: Optional[DreamConfig] = None,
                   artifact_dir: Optional[Path] = None, now: Optional[datetime] = None,
                   persist: bool = True) -> DreamReport:
    """One dreaming gap-analysis pass for one user. READ-ONLY.

    ``lister(user_id, limit)`` mirrors ``interface.list_memories`` —
    injected for tests; defaults to the real interface (lazy import so
    the module stays importable without the mem0 stack).

    Returns the DreamReport (findings + consent decisions + withheld
    scopes). Persists JSON + markdown artifacts unless ``persist=False``.
    """
    cfg = cfg or DreamConfig.from_env()
    now = now or datetime.now(timezone.utc)
    user_id = str(user_id or "").strip().lower()
    report = DreamReport(user_id=user_id, generated_at=now.isoformat())
    started = time.time()

    # 1. Standing-consent checks for every scope this pass could touch —
    #    recorded on the artifact either way (satisfied or not).
    for scope in (_consent.SCOPE_PERSONAL, _consent.SCOPE_HOUSEHOLD,
                  _consent.SCOPE_MEDICAL):
        decision = _consent.check(scope, user_id)
        report.consents.append(decision.as_dict())
        if not decision.allowed:
            report.withheld.append(_consent.denied_result(decision))

    personal_ok = any(c["scope"] == _consent.SCOPE_PERSONAL and c["allowed"]
                      for c in report.consents)
    if not personal_ok:
        # Fail-closed: without personal standing consent there is no
        # corpus to analyze. Record + return (valid empty outcome).
        report.findings.append({
            "type": FINDING_CONSENT_DENIED,
            "detail": "dream pass refused: no satisfied standing consent "
                      "for the personal scope",
            "evidence": [],
            "scope": "consent",
            "propose_only": False,
        })
        if persist:
            persist_report(report, artifact_dir=artifact_dir, now=now)
        return report

    # 2. Capture side (reuse): read the user's own scopes through the
    #    SAME interface the review digest uses — never a second store.
    if lister is None:
        from . import interface as _interface  # lazy: keeps this module importable
        lister = _interface.list_memories
    try:
        memories = lister(user_id, cfg.max_memories) or []
    except Exception as exc:  # noqa: BLE001 - degrade, record, keep going
        logger.warning("dream pass: list_memories failed for %s: %s", user_id, exc)
        memories = []
        report.errors.append(f"list_memories failed: {exc}")

    # 3. Consent admission (medical/household gating, fail-closed).
    admitted = _admit(memories, user_id, report)
    report.corpus_size = len(admitted)

    # 4. Consolidation checks (deterministic; flag-only).
    _pass_gap(report, admitted)
    _pass_duplication(report, admitted, cfg)
    _pass_staleness(report, admitted, cfg, now)

    # 5. Persist the data artifact (findings ONLY — no side effects).
    if persist:
        persist_report(report, artifact_dir=artifact_dir, now=now)

    logger.info(
        "dream pass %s: corpus=%d findings=%s withheld=%d errors=%d (%.2fs)",
        user_id, report.corpus_size, report.counts() or "none",
        len(report.withheld), len(report.errors), time.time() - started,
    )
    return report

# Extraction Privacy Posture — chat-client memory capture (P2-1/P2-3)

**Status:** decided 2026-12-13 (P1-4 bookkeeping) — BEFORE the P2-3 gateway
extraction callback is built. This document is the privacy contract the
callback must implement; it cites the §3 standing consent (no new consent is
invented here). Env var NAMES only — no secret values.

## 1. The standing consent (quoted source)

harness_todo.md P1-4, "Standing consent — personal auto-sync (DECIDED by
Chuck, 2026-12-11)":

> "I really want it to be frictionless and that's part of what I want for
> memory. As long as it's scoped to one's personal key that's fine and should
> be an automatic thing. Its storing info / accessing family memories is
> maybe a bit more challenging and we need a mechanism for that. That should
> be opt-in / explicitly stated perhaps?"

Design consequences (harness_todo P1-4, quoted in full there):

- **Personal key → frictionless (auto).** A registered personal key carries
  standing consent for its OWN sessions; enrollment is the
  `MEMORY_USER_KEYS` / `MEMORY_CAPTURE_IDENTITIES` membership check
  (per-key, per-hostname allowlist — the full per-key/per-hostname consent
  registry is P1-4/TODO 4 territory; enrollment membership is the interim
  rule, documented in `consent.py`). Revocable with one command; the weekly
  digest lists what synced so it stays visible.
- **Household/family scope → explicit (opt-in), Tier C.** The capture path
  NEVER writes household scope. Cross-user statements ("the family should
  know X") stay deliberate human statements; the memory-review digest is the
  standing safety net (it must list auto-synced session counts + household
  writes per week).
- **Derived data follows the source.** Deleting a session (or revoking
  consent) must also purge derived profile bullets/lessons that cite it
  (evidence-ref check) — a P2-3 build requirement, not a later cleanup.

## 2. What the callback may store (conservative extraction)

The gateway capture callback (`litellm/homelab_memory_capture.py` →
`POST /api/memory/capture`) stores DURABLE FACTS ONLY — never transcripts,
never conversation text, never telemetry payloads:

1. **Policy pre-filter at the source:** secret-like content is refused
   (`memory.policy.is_secret_like` — same filter as every other write
   path); medical content is tagged at the SOURCE (medical-skill sessions)
   and excluded from profile learning fail-closed (memory_todo Q2/Q12).
2. **Identity/model allowlists:** capture runs ONLY for enrolled identities
   (`MEMORY_CAPTURE_IDENTITIES` — comma-separated identity NAMES, values
   mapped through `MEMORY_INJECT_IDENTITIES`; unenrolled keys capture
   nothing even with the flag on) and allowlisted models
   (`MEMORY_INJECT_MODELS`).
3. **Turn-size bounds:** `MEMORY_CAPTURE_MIN_TURN_CHARS` ..
   `MEMORY_CAPTURE_MAX_TURN_CHARS` (noise floor / abuse ceiling).
4. **Inflight cap:** `MEMORY_CAPTURE_MAX_INFLIGHT` (backpressure; capture
   is fire-and-forget on a thread — it never blocks the event loop or the
   user's response).
5. **Memory-echo self-block:** the callback refuses to capture its own
   injected memory context (no recursive memory).
6. **Fail-closed silent skip:** any gate failure stores nothing (stored:0
   is the NORMAL state, not an error).

## 3. Temp-chat exclusion (implemented at the gate)

Requests tagged `metadata.temp_chat` are skipped by the capture gate
(`litellm/homelab_memory_capture.py`: `meta.get("temp_chat")` → return).
Nothing is stored, nothing is logged beyond the existing request log. The
same exclusion applies to session sync: a "don't sync this session"
command uploads nothing and marks the session (harness_todo P1-4
exclusions paragraph).

## 4. Retention + provenance

- Raw transcripts live ONLY in the privacy-gated session store
  (`/data/sessions`, 0600 files, per-user scope) — never in memory facts.
- Derived memory facts carry provenance metadata (`source`, `agent`,
  `turn_id`/`run_id`, `evidence_refs`) — every auto write is traceable to
  its session evidence and appears in the weekly memory_review digest.
- Deletion/revocation cascade: session delete or consent revoke → purge
  derived profile bullets/lessons citing the deleted evidence
  (evidence-ref check). DECIDED 2026-12-13 (`proposals/2026-12-13-tier2-
  p2-3-audit-remediation.md`, accepted with option-(b) scope): the cascade
  lands WITH the session-sync delete path — building it before a delete
  path exists is dead code (audit finding). Until then, derived data that
  cites a deleted session is flagged by the weekly digest decay pass
  (flag-only, never silent). The cascade REMAINS a build requirement at
  that point (this section is its standing spec).

## 5. Coding-agent surfaces (pi) stay skill-driven

No gateway injection or capture in coding-agent sessions: pi sessions sync
through the session-sync path (auto-sync for consent-enrolled personal keys
per §1; prompt-per-session for non-enrolled keys). The gateway capture
callback serves CHAT clients only.

## 6. What it must NEVER do

- Recursive memory: dreamer/eval/reflection calls are excluded from
  capture; the memory-echo self-block refuses captured injection context.
- Cross-user access: a key's capture writes land ONLY on that key's private
  scope (household = opt-in Tier C, never automatic).
- Secret values: env var NAMES only, everywhere (code, docs, digests).
- Conversation text in telemetry: P2-1 execution traces carry ids/durations/
  outcomes — never message content (separation enforced by design).
- Bypassing the ladder: captured facts are Tier A writes — they land in the
  uniform tier log (`MEMORY_TIER_LOG`) with evidence + revert path, and are
  reviewable/deletable via the weekly digest.

## 7. Relationship to the autonomy ladder (P1-4)

Captured facts are Tier A (automatic: reversible, own-data,
provenance-carrying) — the same tier as every other memory fact write.
They are logged, digested, and revertible like all Tier A writes; nothing
about capture moves a tier. Promotion of captured preferences into
behavior-affecting artifacts (steering rules, core sections) stays Tier C
(propose-only via `proposals/`).

## 8. Work-confidential exclusion (DECIDED 2026-12-13 — option (b): key hygiene)

Decision (Chuck, 2026-12-13, via
`proposals/2026-12-13-tier2-p2-3-audit-remediation.md` — accepted with
option-(b) scope): work-confidential data is kept out of memory by
IDENTITY-LEVEL key hygiene, not by a content classifier.

- **The rule:** work-adjacent conversations run under separate, UNENROLLED
  LiteLLM keys. The enrollment allowlists (`MEMORY_INJECT_IDENTITIES` /
  `MEMORY_CAPTURE_IDENTITIES`) are the only choke point — unenrolled keys
  are never captured and never receive injection (fail-closed; verified
  in the 2026-12-13 P2-3 audit).
- **No classifier is built:** a content classifier for "work-confidential"
  carries high false-negative risk and adds a failure mode to a path whose
  contract is conservative-skip (audit finding, recorded in the proposal;
  registry row in `docs/harness/DECLINED_PROPOSALS.md`).
- **Key hygiene is a human rule:** if work content enters an enrolled
  key's conversation, it is captured like any other turn — the rule IS
  the guard. Keys are created/rotated via `cli/litellm-keys.sh`; changing
  enrollment is Tier C (explicit, never automatic).
- **Fallback:** option (a) — a deterministic marker pre-filter on the
  capture path (Chuck-maintained marker list, refuse-and-log) — remains
  the documented fallback if key hygiene ever proves insufficient.
  Revisit IMMEDIATELY on any work-data leak incident.

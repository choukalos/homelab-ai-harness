# Preflight the review-doc target and surface real write errors in the review skills

- slug: review-doc-write-preflight
- date: 2026-12-06
- status: applied
- applied: 2026-12-10 (pi, thor) — both skills: `_preflight_target` (create-and-remove probe in the target's parent, one retry for transient failures) runs BEFORE any collection/model work; an unwritable target aborts with `error_code: write-target-unwritable` + the real exception (type/message/errno), never after a ~5-minute synthesis run. `_write_file`/`_write_doc` now return the actual exception text instead of a generic message; monthly also records sidecar/goals write failures in notes. weekly_agent_reviews collapses identical per-agent failures into one root-cause line + count (grouping strips the per-agent path from the exception text). Verified: 5 new monthly checks (124 total) + 5 new weekly checks (89 total) incl. LLM-not-called assertions; no schedule/cadence/config change; skill code is bind-mounted (`/app/skills:ro`) so no image rebuild was needed for this item.
- target user: chuck

## What
In the monthly_org_review and weekly_agent_reviews skills: (1) before any model work, resolve the review-doc target path and perform a writability probe (create-and-remove a temp file, or a stat/permission check for the remote target); (2) if the probe fails, abort fast with a distinct error code and a message naming the target path and the underlying exception; (3) wrap the actual write so the caught exception text (errno/HTTP status/remote host) is appended to the job error field instead of the generic 'failed to write the review doc'; (4) in weekly_agent_reviews, de-duplicate identical per-agent failures into one root-cause line plus a count. No change to schedule, cadence, or any proxy/service config.

## Why (evidence)
On 2026-12-04 monthly_org_review failed after 303s and weekly_agent_reviews failed after 315s with 'all agents failed: failed to write the review doc' repeated four times — one shared write target failed and both skills reported the same opaque message, costing ~10 minutes of run time and leaving no diagnosable root cause.

Evidence refs:
- job:f47acf6ac0df
- job:6148da6185ee

## Risk + rollback
Low. The preflight adds one filesystem/remote probe per run; a false-negative probe could block a run that would have succeeded, mitigated by making the probe non-fatal on the first attempt (retry once, then fail). Rollback: revert the two skill definitions to the previous version; no state or config is mutated.

## Files touched
- agents-skills/proposals/review-doc-write-preflight.md

---
_Proposed by the weekly harness_reflection run (Tier 1, propose-only). Review with `cli/proposals.sh`; applying is a human decision (Tier 2)._

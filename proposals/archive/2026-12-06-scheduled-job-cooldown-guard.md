# Add a per-skill cooldown/dedupe guard so repeated identical scheduled runs are skipped, not stacked

- slug: scheduled-job-cooldown-guard
- date: 2026-12-06
- status: applied
- applied: 2026-12-10 (pi, thor) — scheduler-side guard in `main.py` (not in skill bodies or proxy config): `_schedule_dispatch_fn` checks the most recent COMPLETED run of the same skill+params before enqueueing; window = per-skill override (`SCHEDULER_COOLDOWN_OVERRIDES` "skill=hours"; harness_reflection mirrors its 24h window guard) else the skill's own cron interval (min trigger gap, sampled). Skips record a `skipped-cooldown` job row naming the deferred-to job id. Safety valves per the proposal: failed/cancelled/interrupted runs never block; in-flight runs bypass (the duplicate window guard handles those); manual/run-now always bypass; ships OBSERVE-ONLY (`SCHEDULER_COOLDOWN_MODE=observe` default, set in compose) — would-skip rows are recorded and the run still happens. Flip to `enforce` after a clean observation week (~2026-12-17). Verified: 18 new checks in `tests/test_cooldown_guard.py` (window resolution, observe/enforce, all bypasses, cron sampling, no-raise guarantee) run green in-container against the new image; runner rebuilt + recreated, startup clean, 11 schedules loaded, 369 existing runner checks re-pass.
- target user: chuck

## What
In the job scheduler (not in any skill body and not in any proxy/model config): before enqueueing a scheduled run, look up the most recent run of the same skill+intent; if it completed successfully within a per-skill cooldown window (default: the skill's own schedule interval, overridable per skill), skip the enqueue and record a 'skipped-cooldown' job row with the id of the run it deferred to. Always bypass the guard when the previous run failed, was cancelled, or is still running, and provide an explicit force-run flag for manual invocations. Ship with the guard in observe-only mode for one week (log the would-be skip, still run) before enforcing.

## Why (evidence)
litellm_health_check fired 22 times between 16:30 and 18:15 on 2026-11-30 (every 5 minutes, all 'completed', 30s then 60s each), which is roughly a third of all job rows in the 7-day window and buries genuine failures in the job log; the same pattern of near-identical repeated runs appears across recent_activity (7 runs) and monthly_org_review (6 runs).

Evidence refs:
- job:0a20d6340e85
- job:5463711f26d4
- job:8bcf4e242e95
- job:bb7c5b2fb520
- job:1307c642f6a2
- job:8300424ef491

## Risk + rollback
Medium — an over-eager cooldown could suppress a run that was genuinely due, masking a degradation. Mitigated by the observe-only first week, the failure/cancel bypass, and the force-run flag. Rollback: set the guard back to observe-only or remove it; no historical job rows are altered.

## Files touched
- agents-skills/proposals/scheduled-job-cooldown-guard.md

---
_Proposed by the weekly harness_reflection run (Tier 1, propose-only). Review with `cli/proposals.sh`; applying is a human decision (Tier 2)._

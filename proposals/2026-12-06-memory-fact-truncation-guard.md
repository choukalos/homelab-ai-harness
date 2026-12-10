# Stop hard-cutting memory facts mid-sentence; trim at a boundary and mark truncation

- slug: memory-fact-truncation-guard
- date: 2026-12-06
- status: open
- target user: chuck

## What
In the memory write path, when a composed fact exceeds the storage cap: (1) trim back to the last sentence/clause boundary rather than cutting mid-token; (2) append an explicit '[truncated]' marker; (3) store the source reference (session id or job id) alongside the fact so the full text can be recovered; (4) emit a warning-level log line naming the fact id and the dropped length. For pi_chat-sourced facts, prefer persisting the full text and applying the length cap at retrieval/display time instead of at write time.

## Why (evidence)
Two durable facts from 2026-11-30 are stored cut off mid-sentence — the creative-studio direction ends at 'Required fixes: action sequences need' and the vision-QC finding ends at 'comic pages 3-4 have near-' — so the actual required fixes and QC defects are unrecoverable from memory even though they drive the next production run.

Evidence refs:
- memory:102af1bb-7030-445b-b955-28eff65825ef
- memory:43854f32-8630-4e57-94ab-46c545174c17

## Risk + rollback
Low. Longer stored facts increase retrieval payload slightly; the '[truncated]' marker keeps downstream consumers aware. Rollback: revert the write-path change; existing truncated entries are left as-is (they can be re-captured from their source sessions).

## Files touched
- agents-skills/proposals/memory-fact-truncation-guard.md

---
_Proposed by the weekly harness_reflection run (Tier 1, propose-only). Review with `cli/proposals.sh`; applying is a human decision (Tier 2)._

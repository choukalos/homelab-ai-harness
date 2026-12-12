---
name: memory-review
description: Weekly memory review digest — lists the caller's new/updated private + household memories (with IDs + dates), the profile auto-learn changes of the window, and the M4 transparency view (stated vs inferred auto-applied writes with confidence/evidence/one-command veto, superseded changes, Q7 decay flags, proposed-not-applied items, session-sync count) so the user sees everything the system learned or changed. Private artifact, never published.
---

# Memory Review

Weekly memory review digest — lists the caller's new/updated private + household memories (with IDs + dates), the profile auto-learn changes, and the M4 transparency view so the user can correct or delete anything wrong and see everything the system learned or changed. Private artifact, never published.

## Digest contents

- **New/updated memories** (private + household, per-fact ID + date + source + importance)
- **Profile changes** (auto-learned bullets, one-command revert per field)
- **M4 transparency — auto-applied vs proposed**:
  - new **stated** facts and new **inferred** facts (confidence + evidence refs + one-command veto `cli/memory-admin.sh delete <id>`)
  - **superseded/applied** changes (keeper link kept, never silently dropped)
  - **decay-flagged** items (Q7: inferred unconfirmed ≥60d — review only, no auto-action)
  - **proposed — NOT applied** items (routed only through the propose-only `proposals/` lifecycle; review with `cli/proposals.sh list`)
  - auto-synced **session count** and **household writes** this week

A one-line pointer (counts + digest path only, never fact text) lands in the next morning brief via the same pattern as the harness-reflection pointer.

## How to run

Call the `mcp_skills` MCP tool **`run_skill`** with:

- `name`: `memory_review`
- `params`: (optional) `{"user": "chuck", "days": 7, "limit": 50}`

Omit `user` for interactive runs (uses the caller's own identity). The job blocks up to 120s and returns the digest as the artifact.

## Inputs

| Input | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| user | string | no | caller | User to review (scheduled runs must set it) |
| days | integer | no | 7 | Window in days of new/updated memories |
| limit | integer | no | 50 | Max memories to fetch (private + household merged) |

## Example

/skill:memory-review review my memories from the last 7 days
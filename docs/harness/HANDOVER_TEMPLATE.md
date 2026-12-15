# Handover template

> Source: `proposals/2026-12-13-handover-accepted-deviations-section.md`.
> Copy this template for every handover/verification doc. A handover doc is
> **not complete** until the `## Accepted deviations` table below is filled
> for EVERY signed-off or accepted-for-the-window finding — including items
> discoverable only by reading the plan doc. Placeholders only in this
> template; never carry invented results into a real doc.

---

# Handover: <title>

- date: <YYYY-MM-DD>
- author: <who ran the work>
- plan doc: <path to the TODO/plan this handover closes>
- status: <complete | partial | blocked>

## Scope

<What this piece of work covered — one short paragraph.>

## What changed

<Bulleted list of files/services/configs touched, or "none".>

## Verification

<Commands run and their observed results. Evidence, not claims — every
"done" line must name the check that proved it.>

## Accepted deviations

**Mandatory.** Every signed-off or accepted-for-the-window finding gets one
row here BEFORE the handover doc is considered complete. If there are none,
write "None." — do not delete the section.

| Item | What was accepted | Why | Owner | Revisit-by date |
|------|-------------------|-----|-------|-----------------|
| <F-x / finding id> | <the gap or exception accepted> | <rationale / risk accepted> | <person> | <YYYY-MM-DD> |

## Remaining work

<Open items, follow-ups, or "none".>

## Rollback

<How to revert this work, or "n/a".>

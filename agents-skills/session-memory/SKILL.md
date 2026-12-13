---
name: session-memory
description: Use at the start of any substantive session and before ending one — fetches relevant long-term memory and captures durable session outcomes.
---

# Session Memory

Use long-term memory at session start and close out durable facts at session
end. Works on any pi connected to the litellm gateway (homelab and Mac).
This skill only calls `mcp_memory` / `mcp_knowledge` tools — it never touches
services.

## Session start

Trigger: the first substantive request of a new session, or
`/skill:session-memory` (force-load).

1. Call `memory_get_profile` (no args) to load the user's profile — the
   two-layer user model (memory plan M3 / Q13 + harness_todo P1-1):
   - **Core profile** (`core` / `core_rendered`): synthesized sections
     (identity, communication, decision style, interests, goals). Machine-
     drafted; sections marked `approved` are Chuck's sign-off — treat them
     as ground truth. Apply as grounding (communication tone, decision
     style, known interests/goals); do NOT dump the profile at the user.
   - **Itemized bullets** (`sections`): stable field keys, kinds
     (preference/pitfall), scope + domain tags. Apply a bullet ONLY
     inside its domain (mobile-app localization ≠ architecture docs);
     cite provenance on correction ("per <field-key>").
   - **Steering rules** (`steering`, kind=steer — Tier C, human-added):
     when a request touches a rule's domain/trigger and contradicts a
     stated goal (docs/org/goals.md) or a known pitfall, surface a
     one-paragraph heads-up with a better path, THEN DEFER to the user —
     never silently comply and never silently refuse.
   If the result has `available: false`, note the consent reason internally
   and proceed without profile grounding — never fabricate profile facts.
   If the user corrects a profile bullet, tell them the field key and the
   one-command revert (`memory_get_profile` shows keys; `cli/memory-profile.sh
   revert <user> <field>` reverts).
2. Call `memory_search` for the topic(s) the user is working on
   (top_k 5–10). If the session touches an active project, also call
   `memory_get_project()` — the dreamer-refreshed weekly summary of the
   user's kanban/sessions/git activity (skip when `available: false`).
3. If the session touches family, health, or projects, also run `kb_search`
   (use `kb_medical` for medical) per `memory-conventions`.
4. Call `memory_get_lessons` for the skill(s) the session will use (e.g.
   `media-film`, `story-studio`, `song-create`) — skill-scoped procedural
   lessons (harness_todo P1-2): apply `validated` lessons as ground truth;
   treat `(candidate)` rows as unreviewed hints, never as rules. Skip when
   the session touches no production skill.
5. Surface retrieved context briefly, with provenance ("per your note
   2026-11-02…"). If nothing relevant came back, say "no relevant memory
   found". Never fabricate memory. When the user questions a stored
   fact, ground the answer with `memory_explain(memory_id)` — it returns
   the memory's record + every evidence ref resolved (per
   `memory-conventions`).

## During the session

Defer to the `memory-conventions` skill for all `memory_remember` and KB
rules — when to remember, private vs `household`, research notes, the
medical reference split. Do not duplicate those rules here.

### Voice notes / personal transcriptions

After transcribing a personal voice note (medical, family, personal), follow
`memory-conventions`:

- Evolving reference material → `kb_medical`.
- Durable facts → `memory_remember`.
- **Default scope: private to the caller.** `household=true` only if the
  user explicitly says the family should know.
- Never auto-upload raw transcript text to memory — store distilled facts
  only.

## Session closeout

Trigger: the user ends the session, or says "wrap up" / "close out".

1. If durable outcomes occurred (decisions, new facts, completed work worth
   remembering), call `memory_remember` with **1–3 distilled facts**
   (`importance='high'` for medical / key dates).
2. If nothing durable: do nothing — no noise writes.
3. Offer (don't do): "Want me to sync this session transcript to the
   homelab? (`session-sync` skill)" — only if the `session-sync` skill is
   installed.

## Constraints

- No raw transcript content in memory facts — distilled facts only.
- No writes on behalf of another identity — facts are stored under the
  caller's own identity.
- Respect the no-restart / no-reboot standing rules — this skill never
  touches services.
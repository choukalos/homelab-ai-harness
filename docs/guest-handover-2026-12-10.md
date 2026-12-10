# Guest handover doc — holiday guest key (2026-12-10)

**STATUS: PREPARED — NOT EXECUTED.** This doc is the ready-to-send handover
package. The handover itself (delivering the key to the guest) happens only
after Chuck signs off on plan §4.7
(`2026-12-10-guest-access.md`) and sends it. Nothing in this doc has been
delivered to anyone.

Plan of record: `/home/chuck/homelab/2026-12-10-guest-access.md`
(handover checklist, "Decision for the window": the handover message = base
URL + key + the client setup snippet + the observation disclosure).
Revoke procedure (if ever needed): `docs/guest-revoke-runbook-2026-12-10.md`.

---

## The handover message

Send the guest the four pieces below (base URL, key, client setup snippet,
observation disclosure). The seeded public memory space doubles as the
guest-facing reference doc — the assistant surfaces MOTD, models, tools, and
limits from it on request (facts 1–19, seeded 2026-12-10; see
`tmp/guest-access-phase3b-seeding-2026-12-10.md`).

### 1. Base URL (what to point the client at)

```
https://llm.choukalos.com/v1
```

OpenAI-compatible API. Any OpenAI-compatible client works (Open WebUI, curl,
SDKs, …). Auth: the API key below as a Bearer token.

### 2. Guest key reference (identifier only — never paste key material here)

- **Alias**: `guest-holiday` · **user_id**: `coworker`
- **Key material location (Chuck, internal)**: `.env` →
  `LITELLM_KEY_GUEST_HOLIDAY` (gitignored). Deliver the key value to the
  guest out-of-band (do not email it in the same message as the URL if you
  can help it; never commit it anywhere).
- **Limits**: budget $20 total · expires 2026-12-24 · 30 requests/minute ·
  3 models: `matrix-coder`, `matrix-coder-fast`, `studio-inkling-mini` ·
  tools: web search, vision analysis, private memory + the shared info space.
- Guest-visible details (models, limits, tips) live in the public memory
  space — the guest can ask the assistant "what can I do here?" and get the
  current answers.

### 3. Client setup snippet (one-time paste — guest-scoped conditional wording)

Have the guest paste this into their client's **system prompt** setting
(Open WebUI: personal settings → System Prompt; most OpenAI-compatible
clients have an equivalent):

```
At the start of every new conversation, search the shared memory space for
the `guest-welcome` fact. IF one is returned: greet the user with (1) the
message of the day, (2) a one-line summary of what they can do (models,
search, vision, their private memory), and (3) 2–3 example prompts from the
shared space — a few lines, then get to work. IF the search returns nothing
guest-welcome-shaped: say nothing about intros; just be a helpful assistant.
If memory tools error: greet with the static "Welcome to the Choukalos
Homelab!" line and carry on.
```

Why the conditional wording matters: the guest-welcome facts are tagged
`audience: guest` server-side, so ONLY keys that resolve to the guest
identity get them back. The same snippet pasted with a family key returns
nothing guest-welcome-shaped and produces no intro — scope is enforced
where identity is known, not by trusting the client (plan Phase 3 item 6;
verified in `tmp/guest-access-phase3b-seeding-2026-12-10.md` V4).

### 4. Observation disclosure (one line — required, plan "Open question: does
observing the guest need to be disclosed? Recommend yes")

> Your session usage is reviewed to find improvements for the homelab
> harness. Your key's access scope means reviews can only ever contain
> search results, image analyses, the public info space, and YOUR OWN
> memory — no other user's data is reachable from your key.

(Matches seeded public fact 10 — the guest can find the same wording by
asking.)

---

## After handover (Chuck)

- Monitor spend: `./homelab.sh key info guest-holiday` (key-watch alerts
  already cover the key).
- MOTD rotation / fact corrections: seed facts are discrete and individually
  editable/deletable via the memory admin API (`admin.seed_space` provenance
  metadata `source: admin_seed`).
- Abuse / early termination / expiry: follow
  `docs/guest-revoke-runbook-2026-12-10.md` (explicit, five steps).
- Extension = re-mint under the SAME `user_id` (`coworker`) — private memory
  is preserved across extensions and wiped when the key is deleted
  (seeded fact 9; rev 2 item 5).

## Constraints honored in this doc

- No secret key value (pointer to `.env` only), no IP addresses, no
  family-person data — guest-visible by construction (TODO global rules).
- Distribution rule: the client setup snippet ships ONLY in this guest
  handover, never in family docs/skills (plan, "Scoping to guest-group keys
  only" — distribution layer).
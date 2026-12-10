# Guest handover doc — holiday guest key (2026-12-10)

**STATUS: TEMPLATE — key deleted 2026-12-10, handover never executed.** The
test key `guest-holiday` was revoked the same day it was built (window closed
pre-handover; full procedure in `docs/guest-revoke-runbook-2026-12-10.md`,
recorded under "Revoke record" below). This doc is the ready-to-adapt
handover package for a FUTURE guest window: re-mint a key, re-verify
(`scripts/security-scan.sh` guest-surface assertions + a live adversarial
pass), update the identifiers/limits below, then send.

Plan of record: `docs/guest-access-plan-2026-12-10.md`
(handover checklist, "Decision for the window": the handover message = base
URL + key + the client setup snippet + the observation disclosure).
Revoke procedure (if ever needed): `docs/guest-revoke-runbook-2026-12-10.md`.

---

## The handover message

Send the guest the four pieces below (base URL, key, client setup snippet,
observation disclosure). The seeded public memory space doubles as the
guest-facing reference doc — the assistant surfaces MOTD, models, tools, and
limits from it on request (facts 1–19, seeded 2026-12-10; see
`/home/chuck/workspace/tmp/guest-access-phase3b-seeding-2026-12-10.md`).

### 1. Base URL (what to point the client at)

```
https://llm.choukalos.com/v1
```

OpenAI-compatible API. Any OpenAI-compatible client works (Open WebUI, curl,
SDKs, …). Auth: the API key below as a Bearer token.

### 2. Guest key reference (identifier only — never paste key material here)

- **Naming convention (2026-12-10)**: mint guest keys as `guest-<name>`
  (e.g. `guest-gordon`) — one key per person. `./homelab.sh key add
  guest-<name> …` auto-wires all identity surfaces (.env + skill-runner +
  mcp_vision) and `key delete guest-<name>` fully unwinds (key, env, wiring,
  private memory), so the guest is identifiable in the key inventory, spend
  watch, and Grafana (guest-* series are orange), and removal is unambiguous.
  The `guest-holiday`/`coworker` names below are the historical 2026-12-10
  test key (deleted); substitute the current guest's name at mint time.
- **Alias**: `guest-holiday` · **user_id**: `coworker`
- **Key material location (Chuck, internal)**: `.env` →
  `LITELLM_KEY_GUEST_HOLIDAY` (gitignored). Deliver the key value to the
  guest out-of-band (do not email it in the same message as the URL if you
  can help it; never commit it anywhere).
- **Limits (as verified live, 2026-12-10)**: budget $20 total · 14-day
  expiry · 3 models: `matrix-coder`, `matrix-coder-fast`,
  `studio-inkling-mini` · tools: web search, vision analysis, private memory
  + the shared info space. Per-minute rate cap configured but NOT enforced by
  LiteLLM v1.104.0, and no concurrency cap is enforceable on the MCP path —
  do not promise those to a guest (see "Known limitations" below; public
  memory fact 8 was corrected to match).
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
verified in `/home/chuck/workspace/tmp/guest-access-phase3b-seeding-2026-12-10.md` V4).

### 4. Observation disclosure (one line — required, plan "Open question: does
observing the guest need to be disclosed? Recommend yes")

> Your session usage is reviewed to find improvements for the homelab
> harness. Your key's access scope means reviews can only ever contain
> search results, image analyses, the public info space, and YOUR OWN
> memory — no other user's data is reachable from your key.

(Matches seeded public fact 10 — the guest can find the same wording by
asking.)

---

## Known limitations — accepted exceptions (INTERNAL — do not send to the guest)

Recorded so a future handover re-verifies or re-accepts each one explicitly.
Full evidence: `/home/chuck/workspace/tmp/guest-access-phase4-verification-2026-12-10-RERUN.md`
(§4.7 GREEN disposition table, findings F-1…F-9).

| # | Gap | What it means | Disposition |
|---|-----|---------------|-------------|
| F-3 | No concurrency cap | `max_parallel_requests=1` is unimplementable on the LiteLLM v1.104.0 MCP path (the MCP session permanently occupies the slot) — a guest can run unbounded concurrent requests | Signed off 2026-12-10; do NOT set it on future keys |
| F-7 | No rate enforcement | `rpm_limit=30` is recorded on the key but NOT enforced by this build — a 45-request burst in <1s returned all 200s | Accepted for the window; investigate config/version post-window. Real containment = **$20 budget + 14d expiry + model/tool scope** |
| F-8 | `/model/info` open to any valid key | Returns 200 to any authenticated key, exposing model names and internal `api_base` hostnames (matrix/macstudio) — **no api_key values or secrets**; `/team/list` 500s for unauthenticated input | Accepted (LOW); restrict later if desired |
| Edge | No edge rate limit on API traffic | Cloudflare (free plan) rate-limits only auth attempts (3/10s → 10s block on `llm.choukalos.com`); API traffic itself is ungated at the edge — containment is entirely LiteLLM-side (budget + expiry + scope) | Recorded fact so §4.7-style scans don't chase a non-existent edge throttle |

Also verified FIXED (no longer gaps): F-1 caller-identity forwarding (all 17
MCP servers), F-2/F-5 guest vision refusals, F-4 egress guard bundled, F-9
edge key-gate removed (LiteLLM is the sole auth authority on the public edge).

## Revoke record (2026-12-10)

`guest-holiday` deleted the same day, window closed pre-handover: block →
delete (edge probe 401) → `MEMORY_USER_KEYS` `coworker` entry removed →
skill-runner recreated (healthy; guest key 403 on the memory API) → private
scope confirmed empty (`deleted: 0`; the 10 facts visible under the admin
`scope=all` merged view are household, admin-only) → `key audit` 0 findings
after baseline-snapshot update. The `guest` access group was kept for reuse.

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
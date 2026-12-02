# Remote proposals CRUD: full lifecycle with the family LiteLLM key (no LAN hop)

- slug: tier2-remote-proposals-crud
- date: 2026-12-01
- status: open
- tier: 2
- target user: chuck
- source: 2026-12-01 — the two image-cap proposals (`tier1-media-qc-image-cap`, `tier2-matrix-structural-image-cap`) were drafted on the Mac and pushed to GitHub, but the `proposals` DB rows could not be inserted remotely (admin API is LAN-only, `http://192.168.4.54:8091`); chuck: "we should be able to update proposals (all crud actions) while remote using my key" + "we have per key access — only certain keys (my key) should accept/dismiss/mark-applied; others can only propose an improvement"

## What
Make the full proposals lifecycle work from any machine that has a family LiteLLM key, mirroring the existing remote patterns (`/siri/*` on `siri.choukalos.com` with `X-Api-Key` = chuck/dylan key; sessions ingest via `resolve_user_id(x_api_key)`):

1. **Caddy route** on `siri.choukalos.com` (no new CF DNS record — same pattern as the `/media/pipeline` route, 2026-09-07): `handle /api/proposals/* { reverse_proxy http://skill-runner:8091 }`.
2. **Per-key role model on the proposals endpoints** (`skills/runner/main.py`), built on the existing `resolve_user_id(x_api_key)` (`skills/runner/memory/identity.py:202`) — the same identity resolution `/siri/*` and sessions ingest already use. Two roles, keyed to the caller's LiteLLM key:
   - **`chuck` (lifecycle role) — full CRUD:** read, create, and **transition** (`POST /api/proposals/{slug}/{new_status}`: accept / dismiss / mark-applied). Single-step lifecycle invariants unchanged (`open → accepted|dismissed`, `accepted → applied`).
   - **any other family key (propose-only role):** read + create only. Transition attempts get a **403 with a clear message** ("propose-only key — lifecycle transitions require the lifecycle key"), so a remote pi session with another key can file an improvement proposal but cannot move it.
   - Role assignment = `user_id == "chuck"` by default, overridable via env (e.g. `PROPOSALS_LIFECYCLE_USER_IDS=chuck`) so the set of lifecycle keys is a config decision, not a code change. This mirrors the per-key MCP scoping pattern (`family-mcp-full` access group, security_todo Phase 2) — per-key access is the house pattern; proposals roles reuse it rather than inventing a new mechanism.
   - **Create** (`POST /api/proposals` — **new endpoint**, does not exist today; creation is currently only the reflection skill's internal `proposals.insert`): any family key (both roles); body = `(slug, title, evidence, target_files)`; status forced to `open`; slug validated by `SLUG_RE`; idempotent `INSERT IGNORE` (re-submitting the same slug is a no-op, not an error). Proposals created by a propose-only key are indistinguishable from any other open proposal — the role gates the *lifecycle*, not the *authorship*.
   - Admin key continues to work everywhere (backward compatible with `cli/proposals.sh`).
3. **CLI remote mode**: `cli/proposals.sh` — add a `create` subcommand and document `SKILL_RUNNER_URL=https://siri.choukalos.com/api` + `MEMORY_ADMIN_API_KEY=$LITELLM_KEY_CHUCK` for remote use (the script already supports both as env overrides).
4. **Docs**: add the route to the access tables in `docs/thor_public_access_model.md` (purpose, auth layer, key scope) and to `proposals/README.md` (lifecycle note: rows can now be created remotely).

## Why (evidence)
- 2026-12-01: two proposals were authored on the Mac (high_noon_duel 524 investigation). The markdown files landed on GitHub (branch `proposals/2026-12-01-image-cap`), but the DB rows — the durable index the reflection pipeline reads for dedup and the surface `cli/proposals.sh list` shows — **could not be created from the Mac**: the API is LAN-only and admin-key-only, and the Mac had no route to the LAN (router OpenVPN down, tailnet peer absent). The documented two-place invariant (file + DB row must agree) was left in limbo: files open, no rows.
- Remote pi sessions (Mac) are a normal authoring surface for this repo; the lifecycle currently forces a LAN round-trip for the index half of every proposal.
- Precedents already in place: `/siri/*` (family-key auth, public route) and sessions ingest (`resolve_user_id` on the caller's own key) — this extends the same pattern to the proposals index.

## Risk + rollback
- **New public surface**: mitigated by key gating (family LiteLLM keys only — same trust boundary as `/siri/*`), `SLUG_RE` validation, idempotent insert, and the existing single-step transition invariants. No admin key is ever exposed publicly.
- **Transitions on a public route**: moving accept/dismiss/mark-applied off-LAN changes where the human lifecycle is driven. The per-key role model is the mitigation: **only the lifecycle key (chuck) can transition** — every other family key is propose-only and gets a 403 with an explanatory message. If that still feels too broad, the fallback is read + create remote, transitions stay LAN/admin — one auth-check line either way.
- **Create without the file**: `POST /api/proposals` can create a row with no matching markdown file (the inverse of today's drift). Mitigation: the endpoint records `source`/evidence verbatim, the reflection run already reconciles file↔row drift, and `cli/proposals.sh show` surfaces rows so an orphan is visible.
- Rollback: delete the caddy route (one handle block) + `caddy reload`; the endpoints revert to admin-only by keeping `_require_admin` as the fallback branch.

## Files touched
- `caddy/Caddyfile` (route on `siri.choukalos.com`)
- `skills/runner/main.py` (tiered auth on `/api/proposals/*` + new `POST /api/proposals` create endpoint)
- `skills/runner/proposals.py` (only if the create path needs a wrapper around the existing `insert()`)
- `cli/proposals.sh` (`create` subcommand + remote URL docs)
- `docs/thor_public_access_model.md`, `proposals/README.md` (access + lifecycle notes)

---
_Drafted 2026-12-01 (pi, macbook) at chuck's request. Review with `cli/proposals.sh`; applying is a human decision._

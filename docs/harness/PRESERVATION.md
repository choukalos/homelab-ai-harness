# Preservation Inventory — what works, where it lives, how it's protected (P0-2)

> harness_todo.md P0-2: "Preserve and version what works." This is the
> human-readable inventory; the machine-checkable registries are
> `evals/preserved.json` (removal protection), `evals/pairs.json`
> (artifact + workflow-config pairs), and `evals/baselines.json` (P0a
> artifact baselines). Governing rule: **Principle 2** — no capability
> deletion without golden-suite ablation evidence
> (`docs/harness/ABLATION.md`) + explicit approval.

## Inventory audit (2026-12-13)

**Result: no production prompt/skill/workflow is missing from git.**
Every production surface is tracked; the registries below make that
checkable instead of assumed.

| Surface | Where it lives | Git state | Provenance / notes |
|---|---|---|---|
| Agent skills + prompts (pi/kanban) | `agents-skills/` (172 tracked files) | tracked | SKILL.md bodies, references, workflows, tools; deployed to kanban containers via `/data/harness` mount |
| Skill-runner skills + prompts | `skills/` (incl. `skills/memory_dreamer/prompts/*.md`, `harness_reflection/skill.py` prompts) | tracked | Container mounts the working tree (verified 2026-12-13: repo md5 == container md5 for `harness_reflection/skill.py`) |
| Gateway config | `litellm/config.yml`, `litellm/config.proposed.yml` | tracked | Applied only via `scripts/litellm-config-apply.sh` (pre-validation + backup + rollback); `litellm/backups/` is gitignored generated state |
| Gateway callbacks | `litellm/homelab_guardrails.py`, `homelab_memory_inject.py` (M5, live), `homelab_memory_capture.py` (M6, live) | tracked | Live on litellm-proxy; recreates are Chuck's explicit-ask action |
| Job schedule | `scheduler/schedules.json` | tracked | Dreaming cadence, weekly reflection/reviews; mounted into skill-runner |
| Compose stacks | `compose/` (10 files) | tracked | Recreates manual/batched |
| MCP servers | `mcp/servers/` (memory, knowledge, sessions, kanban, media, vision, …) | tracked | `kanban/dist/` is gitignored build output; `src/` is source of truth |
| Ops scripts / CLIs | `scripts/`, `cli/`, `lib/` | tracked | config-apply/rollback, memory-regression, backups, proposals.sh |
| Proposal lifecycle | `proposals/` + `proposals/README.md` | tracked | Propose-only; human transitions via `cli/proposals.sh` |
| Golden suite + registries | `evals/` (fixtures, baselines, pairs, preserved) | tracked (pending first commit — added 2026-12-13) | See `evals/README.md` |
| Harness docs + state log | `docs/harness/` | tracked (pending first commit — added 2026-12-13) | EVAL_PROTOCOL, ABLATION, IMPROVEMENT_STATE |

### Intentionally OUT of git (recorded so nobody "fixes" them)

- `/home/chuck/data/user-model/` — personal profile data; **never in git**
  (Chuck decision 2026-12-11; private data dir, backup-covered).
- `/home/chuck/data/media/` — artifact store; referenced by path+sha256
  from `evals/baselines.json` / `evals/pairs.json`, not committed.
- `.env` — secrets; env var NAMES only everywhere in the repo.
- `litellm/backups/`, `mcp/servers/kanban/dist/`,
  `skills/market_research_brief/references/*.crawls.json`, `__pycache__/`,
  `*.bak*` — generated/transient (gitignored by design).

### Deployed-snapshot observation (not a git gap)

`/home/chuck/data/ai-kanban/harness/` is a **synced mirror** of this repo
for the kanban containers. As of 2026-12-13 it lags the repo (e.g.
`album-production/references/packaging.md`: mirror 2026-11-29 vs repo
2026-12-05, which is committed). The repo is the source of truth; mirror
refresh happens with Chuck's batched deploy actions. No action needed —
recorded so a future audit doesn't mistake mirror lag for missing
provenance.

## Dreamer/proposer output discipline (extended to skill-body edits)

Automated loops (`harness_reflection`, `memory_dreamer`, monthly
gardener-to-be) **never direct-edit** production surfaces — including
skill bodies (`agents-skills/*/SKILL.md`, `skills/*/skill.py`, prompts).
Their output lands ONLY as:

1. a `proposals/` entry (propose-only lifecycle; human applies via
   `cli/proposals.sh`), or
2. a candidate branch for human review.

This was already enforced for proposals (`harness_reflection` writes only
to `proposals/` + its artifact dir — asserted in `test_skill.py`); P0-2
makes the skill-body-edit extension explicit here and in
`proposals/README.md`.

## Removal protection (Principle 2 mechanism)

- `evals/preserved.json` lists every preserved production surface.
- `python3 evals/preservation.py verify` fails (exit 1) when a preserved
  path disappears or loses its git tracking — i.e. a deletion happened
  WITHOUT the ablation-evidence + approval path. New-but-uncommitted
  files warn (expected while the tree is uncommitted), never fail.
- Deletion of a preserved capability still requires: golden-suite
  ablation evidence + explicit human approval + a rollback path
  (Principle 2; `docs/harness/ABLATION.md` for the procedure).

## Artifact + workflow-config pairs (successful examples)

`evals/pairs.json` — 6 pairs at launch (song, comic, infographic,
presentation, market brief, video), each pinning: artifact path +
sha256, the workflow config(s)/prompt(s) that produced it, and provenance
(kanban card, ledger job, dates). Query as few-shot context per skill:

```bash
python3 evals/pairs.py list
python3 evals/pairs.py query --skill song-create
python3 evals/pairs.py show pair-song-country-roads
python3 evals/pairs.py verify   # paths exist, hashes match, configs tracked
```

Adding a pair after a new accepted success: append to `pairs.json`
(compute sha256, cite the config paths + evidence), keep `protected:
true`, run `verify`, commit with the artifact's baseline entry.

## Refresh procedure

- New production surface → add to `evals/preserved.json` (path, kind,
  what, provenance) + a row in the inventory table above.
- New accepted best-of-breed artifact → `evals/baselines.py capture`
  (P0a) + a new pair in `evals/pairs.json`.
- Registry edits are propose-only territory: they change what counts as
  "protected", so they follow the normal review flow — never silent.
# agents-skills — pi-native skills

Pi-native skills for the family agent. Each skill is a `SKILL.md` (workflow
guide) that pi discovers from this directory (the `skills` entry in
`~/.pi/agent/settings.json`) and exposes as a `/skill:<name>` command
(`enableSkillCommands: true`).

**These are agent-driven workflows, not skill-runner jobs.** The agent reads
the SKILL.md and does the work (calling MCP tools, running scripts, reading
files). They are distinct from the skill-runner skills in `/home/chuck/homelab/skills/`
(`skill.yml`, one-shot jobs run by `mcp_skills`).

## The digest / comprehension layer

A **digest** is a structured *model* of a document (not a summary) — the
action-relevant structure with source refs — so a downstream task can be run
**from the digest** and **independently verified**. The `digest` skill builds
digests; the applier skills run tasks from them.

```
        source doc (PDF / text / video)
                 │
        ┌────────▼────────┐
        │   /skill:digest  │  classify → read TOC-guided pages (or vision
        └────────┬────────┘  frames) → fill template → verify → store
                 │  (mcp_knowledge: kb_digest, kb_get_pages, kb_digest_store)
        ┌────────▼────────┐
        │  digest (file +  │  /home/chuck/data/ai-kb/digests/<type>/<slug>.md
        │  KB facts)       │  + searchable sections in the source doc's KB
        └────────┬────────┘
   ┌─────────────┼──────────────┬───────────────┬────────────────┐
   ▼             ▼              ▼               ▼                ▼
 ttrpg      digest-book    digest-algo     digest-music     digest-media
 (game)      (story)        (whitepaper)    (music_theory)   (film/TV)
```

## Digest types & templates

Templates live in `digest/references/templates/`:

| type | template | downstream task | applier skill |
|------|----------|-----------------|---------------|
| `game_system` | `game_system.md` | generate a character, adjudicate combat/skills/social, recovery, leveling | `ttrpg` |
| `story` | `story.md` | plot summary, character arcs, thematic analysis | `digest-book` |
| `whitepaper` | `whitepaper.md` | implement the algorithm | `digest-algo` |
| `music_theory` | `music_theory.md` | answer theory questions, generate scales/chords | `digest-music` |
| `media` | `media.md` | insight on a film/TV work from 3 perspectives (cinematics / entertainment / art critics) | `digest-media` |

Every template has a `## Downstream Task` and a `## Verification` section —
verification is not optional (a confident-but-wrong digest is otherwise
indistinguishable from a correct one).

**Status:** all five types are stress-tested end-to-end (harness:
`/home/chuck/workspace/tm_test/run_all.sh`, 5/5 PASS) with one exemplar
digest per type stored in the KB via `kb_digest_store` (`attention_transformer`,
`gurps_basic_4e`, `music_theory_core`, `time_machine`, `peanut_doc`).

## Skills

### Comprehension
- **`digest`** — build a digest of a document. Classifies the type, reads
  TOC-guided pages (or vision frames for media), fills the template, verifies
  load-bearing claims, stores it (file + KB facts). The generic primitive.

### Appliers (run a task from a digest)
- **`ttrpg`** — run a TTRPG session from a `game_system` digest. Deterministic
  `scripts/dice.py` (seeded rolls) + `scripts/state.py` (derived stats,
  point-buy validation, HP tracking); the agent handles narrative.
- **`digest-book`** — analyze a novel/story from a `story` digest (plot,
  arcs, themes, open questions), grounded in the digest's beats.
- **`digest-algo`** — implement an algorithm from a `whitepaper` digest and
  verify it against the digest's invariants. Ships
  `references/transformer_from_digest.py` as the pattern.
- **`digest-music`** — answer theory questions / generate scales/chords from a
  `music_theory` digest, verified by `scripts/theory.py`.
- **`digest-media`** — analyze a film/TV work (video/image/URL) and provide
  insight from three perspectives in one pass: **cinematics** (how it's
  made/looks), **entertainment** (will it hold an audience — critics be
  damned), **art critics** (thematic/artistic merit). Builds/stores a `media`
  digest via vision frame analysis (`mcp_vision`), so the three angles are
  queryable later.

### Other pi-native skills
- `business-analyst`, `content-writer`, `deep-research`, `demo-browse`,
  `demo-workflow`, `homelab-report`, `investment-brief`, `marketing-strategy`,
  `memory-conventions`, `media-film`, `morning-brief`, `presentation-build`,
  `presentation-update`, `publish-file`, `research-brief`, `siri-ask`,
  `siri-chat`, `roadtrip-planner`.
- **`roadtrip-planner`** (2026-12-06) — orchestrates the `mcp_roadtrip`
  MCP server into one trip plan: resolve user → `plan_trip_days` (stored
  memory limits; prompt overrides win) → hotels/POIs per overnight stop →
  static map + Apple Maps links → present; partial re-runs on edits;
  cost-aware (shared $50/mo Maps cap, warn $35; never retries into
  `BUDGET_EXCEEDED`). Registered in the LiteLLM Skill Hub.
- **`media-film`** — multi-shot film orchestration through `mcp_media`
  (keyframes → I2V → audio → assemble → QC → publish), crash-proof via
  on-disk state file + retried MCP calls + timeboxed codemode chunks +
  resume protocol on the durable job ledger (`media_list_jobs`). Spec:
  `~/Code/media_film_skill_spec.md`; dry run + kill test verified 2026-11-04
  (report: `~/Code/media-film/mf-test-3shot/TEST_REPORT.md`).
- **`memory-conventions`** — pure instruction skill (no runner job): when to
  `memory_search`/`memory_remember`, the research-note convention, and the
  medical-reference split (reference-grade → `kb_medical` KB, conversational
  → memory). Closes the 2026-10-21 memory-plan items 1a (research-outcome
  convention) + 4 (pi memory-conventions skill).

## Imported skill collections

Two collections imported 2026-12-10 from
[github.com/ibelick/skills](https://github.com/ibelick/skills) at sha `aa3806d`
(MIT © Julien Thibeaut) — each skill directory carries a `NOTICE.md` with the
attribution. Descriptions/triggers were adapted for this repo per
`skill-authoring` conventions; the workflow bodies are upstream's. Upstream's
`ui-skills-root` router was dropped (it routes to upstream's own CLI, not our
flow), and a per-skill usage-tracking workstream was dropped too (per-skill
"loaded" events aren't observable at the LiteLLM Skills Gateway; the
skill-runner job metrics in harness-learning are the appropriate level).

### ux-design (9)

Reach for these for interface work on the blog, Bluebovine, or portfolio
sites — they complement, not replace, `code-reviewer` (logic/security/code
quality) and the content skills.

| Skill | One line |
| --- | --- |
| `baseline-ui` | Fast "deslop" cleanup pass — spacing, hierarchy, type, layout against an opinionated baseline. |
| `improve-ui` | Read-only UI audit → self-contained implementation plans for another agent (not a code review — that's `code-reviewer`). |
| `fixing-accessibility` | WCAG audit + targeted fixes (ARIA, keyboard navigation, focus, contrast, form errors). |
| `fixing-motion-performance` | Animation performance audit (compositor props, scroll-linked motion, blur/jank). |
| `fixing-metadata` | SEO/social metadata — titles, canonicals, Open Graph/Twitter cards, JSON-LD. |
| `create-design-md` | Reconstruct a DESIGN.md (tokens, visual system) from a repo or live site, evidence-gated. |
| `extract-taste` | Visual reference → palette/fonts/type-scale "taste" canvas to build from. |
| `create-canvas` | Freeform exploration canvas (pan/zoom, named movable pieces). |
| `component-canvas` | Component-variant exploration canvas that wraps (never changes) components. |

### media (4)

**These complement the media pipeline** — use `device-frames` /
`photographing-software` for framed/photoreal screen visuals and
`filming-software` for screen-filmed product films. They are deterministic
capture/render techniques alongside the generative GPU pipelines
(`art-director` for images, `media-film` for video); `art-director`,
`media-film`, and `publish-file` each link back to them in their SKILL.md.

| Skill | One line |
| --- | --- |
| `device-frames` | Device-framed screenshots/videos (phone, tablet, watch, laptop, browser frames) with verified geometry. |
| `photographing-software` | Photoreal "shot through a lens" product images of a screen (real room light, depth of field). |
| `filming-software` | Frame-by-frame product films of software → MP4 (hard cuts, rack focus, scroll moves). |
| `session-reels` | Coding sessions → swipeable visual reels; local transcript reader, export to MP4. |

**Applied + verified (2026-12-10):** registered + enabled in the LiteLLM Skill
Hub (`scripts/skill-hub-register.sh` — 13 added, 0 failed; all 13 listed in
`marketplace.json`); `tests/test_skills_yaml.py` green (7/7); trigger evals for
the three overlap risks (`filming-software`↔`media-film`,
`photographing-software`↔`art-director`, `improve-ui`↔`code-reviewer`) passed
in both directions, 2 runs each (12/12), before landing here.

## Verification strategy

- **Per-digest**: the `digest` skill's step 5 (follow the template's
  `## Verification`; fix + re-verify on failure).
- **Reusable checkers**: `digest-music/scripts/theory.py`,
  `digest-algo/references/transformer_from_digest.py`,
  `ttrpg/scripts/{dice,state}.py`.
- **Stress-test harness**: `/home/chuck/workspace/tm_test/run_all.sh` (proves
  the digest capability across all five domains, incl. media).

## Extending the digest layer (add a new type, e.g. `recipe`)

1. **Template** — add `digest/references/templates/<type>.md`; copy an
   existing one and keep the `## Downstream Task` and `## Verification`
   sections. Update `digest/references/templates/README.md`.
2. **Applier skill** — new dir `digest-<name>/` with a `SKILL.md`
   (pi-native: no `skill.yml`; frontmatter `name` must match the dir name —
   lowercase a-z, 0-9, hyphens only). It reads the digest via
   `kb_digest_get`/`kb_digest` and runs the downstream task.
3. **Verification pattern** — a per-type independent check (script or
   grounded re-read); wire it into the tm_test harness (`run_all.sh`).
4. **Docs** — update the type tables here and in the main `README.md`, and
   the `digest` skill's type list.
5. **KB** — store exemplar digests with `kb_digest_store` (type = new type;
   they land at `/home/chuck/data/ai-kb/digests/<type>/<slug>.md` +
   `kind=digest` facts in the source doc's KB).

## Notes
- **Skills are distributed via this dir** — pi's settings already point at
  `/home/chuck/homelab/agents-skills`, so a new skill here is live as
  `/skill:<name>` in any pi client (no install step).
- **Scripts are deterministic** — dice, derived stats, and math never come
  from the LLM.
- **Digests are lossy** by design; out-of-scope queries fall back to source
  lookup via the digest's `page_refs`.
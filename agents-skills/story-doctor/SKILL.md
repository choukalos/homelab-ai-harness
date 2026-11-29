---
name: story-doctor
description: "Critique and improve stories — the independent editorial pass of the story-studio pipeline. Runs three review types (analytical/structural, creative, and reader simulation with 3-5 distinct reader personas) on a story project's bibles, outline, scene specs, and drafts, scores against the narrative quality scorecard, and produces an editorial report with prioritized fixes (blocker/major/minor), a revision plan, and alternative beats for weak sections. Use when asked to critique, edit, or improve a story or draft, check why a story feels flat or predictable, or run the S8/S10 critique stages of story-studio. The critic is always a different model than the writer (matrix-coder critiques matrix-copywriter drafts) — never self-critique."
---

# story-doctor — independent narrative critique

The story's quality control. The core rule from the narrative insight
docs: **a model that has just written something is too attached to its
own choices.** This skill runs critique on `matrix-coder` (qwen3 27b) —
never on the model that wrote the piece — and combines three review
types so structural, creative, and reader-experience problems each get
their own pass.

## When to use

- S8 (per-chapter editorial report) and S10 (continuity QA) of
  `story-studio`.
- "Critique this story / why does it feel flat / is this plot working?"
  on any story project (or loose files: outline + draft).
- Revision support: turning a critique into a prioritized revision plan
  (S9 input).

Not for: writing the story itself (`story-studio`), analyzing an
existing published book (`digest-book`), line-editing prose style only
(use the Literary Editor pass below on the existing draft), or
continuity-only checks (run `validate_story.py continuity` first — the
machine checks are free and deterministic).

## Inputs

A story project dir (`/mnt/lego-media-store/creative-studio/projects/<slug>/`)
or loose files. Minimum usable input: the outline + the material to
critique. The richer the input (bible, scene specs, previous critiques),
the better the report — the critic checks the draft *against the
contract*, not just the prose.

## Workflow

1. **Machine pass first (free, deterministic):**
   ```bash
   python3 agents-skills/story-studio/tools/validate_story.py all <project>
   ```
   Every error is a blocker in the report. Don't spend LLM critique on
   what the validator already found.
2. **Scope the critique** — what stage is the material at? The scorecard
   is applied per stage (`references/scorecard.md`): a premise is
   scored on originality/sustainability, not prose. Name the stage in
   the report header.
3. **Analytical review** (critic model, structural prompt): plot holes,
   contrivances, pacing, character consistency, continuity. Input:
   outline + scene specs + bible + the draft. Output: a list of
   structural findings, each with a quote, the problem, and the fix.
4. **Creative review** (critic model, creative prompt): originality,
   emotional power, voice, surprise, ambition. Input: the draft +
   blueprint. Output: what's generic, what's alive, what's missing.
5. **Reader simulation** (critic model, **one call per persona** — 3–5
   personas from `references/scorecard.md`): each persona reads the
   material cold and reports what they felt, anticipated, questioned,
   misunderstood, or found boring. Personas run independently — no
   shared context between them (that's the point: different readers).
6. **Score it** — the narrative quality scorecard
   (`references/scorecard.md`), applied at the right stage. Scores are
   diagnostic, not gates: the user decides what to fix.
7. **Write the report** to `critiques/<scope>.md` (project) or
   `critiques/<name>-<date>.md` (loose files):
   - header: scope, stage, date, models used, validator result
   - **blockers** (breaks the story: plot holes, knowledge leaks,
     broken promise) — each: quote, problem, proposed fix
   - **majors** (weakens: pacing sags, flat characters, predictable
     beats) — same format
   - **minors** (polish: voice drift, weak image, tight phrasing)
   - reader-simulation digest (per persona, 3–5 bullets)
   - scorecard table
   - **alternative beats** — for each major weak section, 1–2
     alternative directions (the doc's "propose alternative story
     directions" — the user picks, the writer executes)
8. **Hand to revision (S9):** the report is the input. The writer
   (`matrix-copywriter`) gets the blockers + chosen majors + the
   alternative the user picked — and the instruction to **preserve
   strong material** (don't change what the creative review praised).

## The prompts

Use `agents-skills/story-studio/tools/llm_call.py` with `--model
matrix-coder` (or `matrix-coder-fast` for the analytical pass if the
material is long — the creative pass and reader simulation always get
the full model). System prompts (from
`story-studio/references/model-routing.md`):

- **Analytical:** "You are a developmental editor. You did NOT write
  this. Find what doesn't work: weak characterization, predictable
  plotting, poor pacing, emotional flatness. Be specific: quote the
  text, name the problem, propose the fix. Do not rewrite it. Do not be
  polite about mediocrity."
- **Creative:** "You are a literary critic with strong taste. Judge
  originality, emotional power, voice, surprise, and ambition. What is
  generic? What is alive? What is this story trying to say, and does it
  say it? Be specific and quote the text."
- **Reader persona:** "You are <persona>. You are reading this for the
  first time, cold. Report: what you felt, what you anticipated (and
  whether it paid off), what you questioned, what you misunderstood,
  where you got bored. First person, concrete, no editorial advice —
  just the experience."

## Rules

- **Never self-critique.** If the draft was written by `matrix-coder`
  (e.g. the writer fell back during a GPU-busy window — noted in the
  artifact header), the critique runs on `matrix-copywriter` instead.
  The critic is always the *other* model.
- **Quote everything.** A finding without a quote is an opinion. The
  report must be actionable by a writer who hasn't seen this
  conversation.
- **Scores are diagnostic.** The scorecard informs prioritization; it
  never auto-blocks. The user (and the gates) decide.
- **Bounded scope per report.** One report covers one stage of one
  scope (a chapter, the outline, the premise). Big critiques get split
  — a 500-finding report is a wall, not a tool.
- **The validator's errors are blockers, always.** Don't let an LLM
  critique bury a machine-verified knowledge leak.

## References

- `references/scorecard.md` — the narrative quality scorecard (weights,
  per-stage application, the three review types, reader personas).
  Read before step 3.

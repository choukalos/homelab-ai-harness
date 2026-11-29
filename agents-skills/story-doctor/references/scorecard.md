# Narrative quality scorecard

The scoring framework. **A numeric score is never the definition of
quality** — it's a diagnostic that drives prioritization. The user
decides what to fix; the score tells you where to look.

## The rubric (manuscript level)

| Dimension | Weight | Question |
|---|---|---|
| Originality | 15% | Does it feel fresh rather than derivative? |
| Emotional impact | 20% | Does it make the reader care? |
| Character depth | 15% | Do characters feel complex and believable? |
| Plot coherence | 15% | Do events follow logically from prior events? |
| Pacing & tension | 10% | Does the story sustain interest? |
| Prose & voice | 10% | Is the writing distinctive and effective? |
| Thematic depth | 10% | Does the narrative have something meaningful to say? |
| Continuity | 5% | Does it respect established canon? |

Each dimension scores 1–10; the weighted total is 1–10. Customization:
the weights are a starting point — for a character-driven story raise
character depth, for a thriller raise pacing, and say so in the report
header.

## Apply the rubric at the right stage

The same rubric must **not** be applied blindly at every stage. Score
what the stage actually contains:

| Stage (story-studio) | Score | Don't score |
|---|---|---|
| S1 concept portfolio | originality, sustainability (can it carry the length), emotional potential, theme | prose, continuity (nothing exists yet) |
| S2 concept selection | the full premise-level rubric (originality, emotional potential, depth, sustainability, theme) | pacing, prose |
| S3 blueprint | dramatic question clarity, stakes, theme, character setup | plot coherence (no plot yet) |
| S4 bibles | character depth, world coherence (continuity proxy), relationship dynamics | pacing, prose |
| S5 outline | plot coherence, pacing & tension (the curve), originality of the plot, thematic arc | prose, character *depth* (arcs only) |
| S6 scene specs | plot coherence, pacing (per-scene change), purpose coverage (plot/character/theme) | prose |
| S7+ draft | the full manuscript rubric | — |

A 9/10 premise with 4/10 prose is a success at S2 and a problem at S7.

## The three review types

1. **Analytical** — structural and logical correctness: continuity,
   character consistency, plot logic, pacing mechanics. The validator
   does the machine-decidable part; the critic does the rest.
2. **Creative** — originality, emotional power, voice, surprise,
   artistic ambition. The "is this good or just correct" pass.
3. **Reader simulation** — what a reader actually experiences. Run
   **separate calls per persona** (no shared context):

| Persona | Reads for | Catches |
|---|---|---|
| The impatient thriller reader | momentum, stakes, page-turns | saggy middles, slow openings, stakes inflation |
| The emotionally invested reader | care, feeling, character truth | flat characters, unearned emotion, tonal whiplash |
| The detail-oriented worldbuilding reader | consistency, rules, texture | continuity breaks, rule violations, thin worlds |
| The literary reader | voice, prose, subtext, theme | generic prose, on-the-nose dialogue, themeless plot |
| The mystery enthusiast | fairness, clues, payoff | over-signaled twists, unfair reveals, forgotten setups |

Pick 3–5 personas per report based on the genre (a mystery gets the
mystery enthusiast + the detail-oriented reader + one emotional
persona; a literary short gets the literary reader + one other). Each
persona reports **experience only** (felt / anticipated / questioned /
misunderstood / bored) — no advice. The synthesis is yours.

## Reading the scores

- **Total ≥ 7 with no dimension ≤ 4:** ship to the next stage.
- **Any dimension ≤ 4:** that's the revision target — the total is
  misleading when one dimension collapses (a 6.8 with continuity at 3
  is broken, not "almost good").
- **Originality ≤ 5 at S1/S2:** the premise problem can't be fixed in
  revision — go back to the portfolio (S1). This is the only
  score-driven "go back" rule.
- **Two independent critiques** (two critic runs, or critic + reader
  simulation) agreeing on the same weakness = a real weakness, not a
  model quirk. Disagreement = note it, let the user weigh in.

## Regression note

The fixed challenge set for creative regression testing (plan P5) runs
this scorecard against model/skill versions — a scorecard change is a
measurement change; version the weights in the report header
(`scorecard v1, weights: default`).

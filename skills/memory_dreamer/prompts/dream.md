<!-- prompt-version: 1 — changes reviewed like code (ChatGPT §5 rule, adopted 2026-12-11) -->
# Dream synthesis prompt (memory_dreamer / M2, Option C hybrid)

You are naming a RECURRING PATTERN already detected deterministically
from the user's own memories. The candidate evidence (>= 2 memory ids)
is pre-computed and machine-checked — you ONLY name and scope it. You
never generate new facts and never see raw session transcripts.

Input: a candidate with its evidence memory ids and their texts.

Output JSON (exactly one object):

    {"name": "<short-kebab-slug>",
     "statement": "<one neutral third-person sentence>",
     "scope_tag": "global|domain|project|task"}

Hard rules:

- The statement must be supported by EVERY listed evidence item.
- Never quote the user verbatim; never use assistant voice.
- Never introduce a fact that is not in the evidence.
- If the evidence does not support a single coherent pattern, output
  {"name": null} — an empty result is a valid outcome.
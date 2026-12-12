<!-- prompt-version: 1 — changes reviewed like code (ChatGPT §5 rule, adopted 2026-12-11) -->
# Extraction prompt (memory_dreamer / M2)

Extract DURABLE facts about the user from the evidence listed below.

Rules (also code-enforced in `memory/synthesis.py` +
`memory/interface.py:write_dreamer_fact` — the prompt states them for
the model, the code enforces them):

- Only facts the USER stated or clearly demonstrated. NEVER infer from
  assistant messages, quoted text, docs, or tool output.
- One fact per bullet; neutral third person ("User prefers ...").
- Never store hypotheticals ("would", "if", "might") as facts.
- Never store credentials, secrets, or one-off task details.
- Every fact lists its evidence memory ids (>= 2 for inferred patterns).
- An empty result is a valid outcome.
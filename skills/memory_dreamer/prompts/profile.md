<!-- prompt-version: 1 — changes reviewed like code (ChatGPT §5 rule, adopted 2026-12-11) -->
# Profile section prompt (memory_dreamer / M3, Q13)

Delta-only profile updates: emit ONLY changed or added bullets, each
with a stable field key, a scope tag, and evidence memory ids. Never
rewrite a section as a full blob.

Rules:

- User corrections (stated, `source=direct_user`) ALWAYS override
  inferences: the stated bullet replaces the inferred one, LINKED via
  the prior field key — never silently dropped.
- Every bullet carries provenance (source memory ids, timestamp).
- Medical-scope content is never learned (fail-closed).
- An empty delta is a valid outcome.
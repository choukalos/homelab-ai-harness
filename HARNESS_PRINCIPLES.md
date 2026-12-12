# Harness Principles

> Codified from the ChatGPT advisory conversation (2026-12-11) and the harness engineering literature. These principles govern all self-improvement proposals, skill edits, and architectural changes to the homelab AI harness.

## Governing Principles

### 1. Primary objective: first-pass user satisfaction and output quality

Latency, token spend, and architectural simplicity are **secondary**. A faster or cheaper harness that produces worse outputs is not an improvement. Optimize for the user getting what they asked for, right, on the first try.

### 2. Capability preservation

Remove capabilities **only** with explicit approval and regression evidence. Prefer selective or dynamic context loading over deletion. The garage rule: you don't throw away the torque wrench because it's rarely used; you don't put every tool on the workbench every time.

**Deletion requires:**
- Golden-suite ablation evidence (P0-1) showing the capability is unused or harmful
- Explicit human approval (propose-only lifecycle)
- A rollback path

### 3. Articles are hypotheses, not directives

Any harness change — inspired by a blog post, paper, or vendor pitch — must be compared against a baseline. Require regression tests. Keep rollback configs. The literature is a source of ideas to test, not commands to follow blindly.

### 4. Definition of improvement

**Equal-or-better user outcomes** with better reliability, maintainability, or efficiency. Lower tool count or token spend alone is *not* an improvement. A change that reduces cost but increases correction rate or user frustration has failed.

### 5. Evaluator and approval gates live outside the self-improvement loop

No evolving component (dreamer, reflec

… (truncated)
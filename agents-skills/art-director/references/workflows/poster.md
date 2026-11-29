# Workflow: poster

**Use:** event/film/product posters — a single image that must
communicate the event's promise at distance, hold a title zone, and
survive print.

## Style block (prepend verbatim)

```
Poster artwork, bold graphic composition, strong focal point,
dramatic lighting, high impact, clean negative space reserved for
title and event text, no text, no letters, no typography, no
watermark.
```

## Prompt template

```
[style block]
<subject: the poster's central image — the promise, not the
description>.
Composition: <framing>, subject <position>, <title zone: upper /
lower / side third — must be clean>.
Lighting: <dramatic: rim / spotlight / storm / neon>, <direction>,
<contrast — posters run high contrast>.
Color: <palette — 2–3 dominant colors; posters read flat and bold>.
Mood: <the promise: "the heist", "the storm", "the comeback">.
Constraints: title zone clean, reads at distance (10ft) AND at
256px, no text of any kind.
```

## Reference slots

- **composition**: 2–3 posters with the layout (title zone placement
  is the key field).
- **color**: 1–2 posters with the palette family.
- **medium**: photographic / illustrative / flat graphic — the
  poster's register.

## QC notes

- **Two-size test.** Reads at distance (the promise lands) *and* at
  256px (the subject survives). Most poster failures are
  "works large, mushes small" — check both.
- **Flat and bold.** Posters compress: 2–3 dominant colors, hard
  value contrast. A busy, mid-tone, photographic-noise poster is a
  major finding.
- **No generated text.** Event details, dates, titles are set in
  real type later — automatic FIX if the model rendered text.
- **Title zone clean.** Check the actual reserved area — a poster
  with the subject encroaching on the title zone is a FIX.

## Revision patterns

- Busy / mid-tone → V6 edit: "simplify to <2–3 colors>, increase
  contrast, preserve the subject."
- Title zone encroached → V6 edit: "clear <zone>, preserve the
  subject."
- Promise doesn't land → spec change (the subject line is the
  promise) — RESEED with a bolder subject.

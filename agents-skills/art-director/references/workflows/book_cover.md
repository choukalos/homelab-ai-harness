# Workflow: book cover

**Use:** book covers (fiction/nonfiction), ebook + print. The use is
extreme: the cover is read at thumbnail size in a store, and it must
hold a title zone.

## Style block (prepend verbatim)

```
Book cover artwork, professional graphic design, strong focal
point, clean composition with generous negative space reserved for
title text, high contrast, legible at small size, no text, no
letters, no typography, no watermark.
```

## Prompt template

```
[style block]
<subject: the cover's central image, concrete — the visual metaphor,
not the plot summary>.
Composition: <framing>, subject <position>, <the title zone: upper
third / lower third / left third — must be clean>.
Lighting: <type>, <direction>, <contrast>.
Color: <palette — genre-appropriate: see QC notes>.
Mood: <the genre promise>.
Constraints: title zone must stay clean, subject must read at
256px, no text of any kind.
```

## Genre palette notes (starting points — the spec decides)

- **Thriller/mystery**: high contrast, desaturated with one hot
  accent, night/dark dominant.
- **Fantasy**: rich saturated palette, epic scale, gold/teal or
  crimson/forest families.
- **Romance**: warm soft light, pink/coral/cream families, soft
  edges.
- **Sci-fi**: cool teal/slate with a single warm accent, hard
  geometry, clean.
- **Nonfiction**: flat graphic, bold shapes, 2–3 colors, big
  negative space.

## Reference slots

- **composition**: 2–3 covers with the layout you want (title zone
  placement is the key field).
- **color**: 1–2 covers with the palette family.
- **medium**: the quality target (painterly / photographic / flat
  graphic).

## QC notes

- **The thumbnail test is the test.** 256px: subject reads, genre
  promise lands, title zone is clean. If it fails at 256px, it's a
  RESEED — a cover that only works large is not a cover.
- **No generated text, ever.** The model's title text is warped —
  automatic FIX. The title is set in a real typeface later (the
  deterministic overlay rule).
- **Genre fit.** Does a reader of the genre pick this up off a shelf
  of the genre's covers? Wrong-genre palette is a major finding.
- Title zone: check the *actual* reserved area is clean — a ridge or
  cloud in the title zone is a FIX.

## Revision patterns

- Title zone cluttered → V6 edit: "clear <zone>, preserve the
  subject."
- Genre mismatch → spec change (V3, re-G1) — palette/mood are
  contract fields, not edit-round improvisations.
- Subject weak at thumbnail → RESEED with a bolder subject line.

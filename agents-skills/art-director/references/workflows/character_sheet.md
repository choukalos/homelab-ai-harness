# Workflow: character sheet

**Use:** character turnaround sheets — the **identity anchor** for
comic projects, film character consistency, and any multi-image job
where one character must stay the same person.

## Style block (prepend verbatim)

```
Character concept sheet, digital concept art, painterly rendering,
neutral studio lighting, clean light-grey background, consistent
character design across all views, no text, no labels, no
watermark, no photorealism, no cartoon, no anime.
```

## Prompt template

```
[style block]
<subject: the full character description — age, build, face, hair,
wardrobe, distinctive details, expression. This line is the identity
contract; it is reused verbatim in every downstream prompt.>
Composition: turnaround — front, 3/4, side, back — four views,
equal scale, full body, centered per view.
Lighting: neutral studio, front soft, low contrast.
Color: <palette — the character's colors, exact>.
Mood: <the character's read: "competent, worn, trustworthy">.
Constraints: identical character in all four views, wardrobe
details consistent across views, no text or labels.
```

## Reference slots

- **subject** (required if the character exists in a story bible):
  the character bible entry's description; any prior approved images
  of the character.
- **medium**: one character-sheet quality target.

## QC notes

- **Cross-view consistency is the whole point.** Same face, same
  proportions, same wardrobe details in all four views. A sheet where
  the back view is a different person is an automatic RESEED.
- **Distinctive details present.** The 2–3 details that make the
  character *them* (scar, worn knee patch, the orange accent) must be
  in every view.
- **Neutral background, neutral light.** The sheet is a reference
  document — dramatic lighting or environment is a style break (it
  pollutes downstream identity matching).
- **This sheet gates everything downstream.** No panel/shot spend
  before the sheet is approved (the comic-book C1 rule). A bad sheet
  poisons every image that follows — the cost of re-doing a sheet is
  one image; the cost of re-doing 40 panels is 40 images.

## Revision patterns

- One view inconsistent → V6 edit on that view: "match <view> to the
  front view — same face, same wardrobe, preserve the pose."
- Detail missing → V6 edit: "add <detail> to <views>, preserve
  everything else."
- Character reads wrong (not *them*) → RESEED; the subject line is
  the identity contract — rewrite it against the bible, don't edit
  the image into it.

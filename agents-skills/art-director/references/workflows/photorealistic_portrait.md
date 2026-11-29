# Workflow: photorealistic portrait

**Use:** portraits (character identity, people, headshots) where
photographic realism is the goal.

## Style block (prepend verbatim)

```
Photorealistic portrait photography, shot on a professional 85mm
lens, natural skin texture and realistic detail, shallow depth of
field, clean background, true-to-life color, no stylization, no
illustration, no painting, no cartoon.
```

## Prompt template

```
[style block]
Portrait of <subject: age, build, face, hair, expression, wardrobe>.
Composition: <framing: headshot / bust / waist-up>, subject
<position>, <foreground/background>.
Lighting: <type: soft window / Rembrandt / butterfly / rim>,
<direction>, <contrast>.
Color: <palette>.
Camera: 85mm, f/<aperture>, <eye level / slight low / slight high>.
Mood: <mood>.
Constraints: <no text, no other people, ...>.
```

## Reference slots

- **subject** (required for identity work): the identity sheet or a
  reference face — the single most load-bearing reference.
- **lighting**: one portrait with the intended light setup.
- **medium**: one example of the photographic quality target.

## Lens note (the doc's core insight)

A lens is a *meaning* decision, not a spec detail:
- **24–35mm** — environmental portrait; the room is part of the story;
  perspective distortion is expressive.
- **50mm** — natural, neutral; the default.
- **85mm** — classic portrait; compression flatters faces; isolates
  the subject.
- **100mm+** — extreme compression, telephoto feel; background falls
  away completely.
Pick by what the portrait should *say*, not by habit.

## QC notes

- Face: symmetry, eyes aligned, hands (if present) — the artifact
  hot zone.
- Skin: "photoreal" means *texture* — a smooth, airbrushed face is a
  style break against the photoreal spec.
- Identity fidelity: against the subject reference — the person must
  be recognizable as the same person.

## Revision patterns

- Wrong face → RESEED (a new family); editing a face into another face
  is a re-generation, not a fix.
- Wrong light → V6 edit ("re-light from <direction>, preserve the
  subject").
- Background clutter → V6 edit or crop (local PIL).

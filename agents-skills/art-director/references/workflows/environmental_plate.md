# Workflow: environmental plate

**Use:** environment plates — locations for film storyboards, comic
backdrops, worldbuilding. The location must be *re-usable*: the same
place, from different angles, in different shots.

## Style block (prepend verbatim)

```
Environmental concept plate, digital concept art, painterly
rendering, strong atmospheric perspective, designed space with
lived-in detail, consistent lighting logic, no text, no watermark,
no photorealism, no cartoon, no anime.
```

## Prompt template

```
[style block]
<subject: the location — what it is, its function, its history,
its scale relative to a person>.
Composition: <framing — wide establishing / interior / detail>,
<camera height: eye level / low / high / bird's eye>.
Lighting: <type — the location's canonical light: time of day,
sources, mood>, <direction>, <contrast>.
Color: <palette — the location's canonical palette>.
Mood: <mood>.
Constraints: <scale reference if people are shown / no text>.
```

## Reference slots

- **subject**: 1–3 location references (real places, film frames).
- **color**: the location's palette reference.
- **medium**: one plate quality target.

## The re-usability rule (why plates differ from one-off scenes)

A plate is a **location asset**, not a finished image. Before approval:

1. **Lighting logic is stated.** "Golden hour from the west, interior
   lit by practicals" — so the next shot of the same location from
   another angle can match. The spec's `lighting` field is the
   canonical light for the location.
2. **The palette is canonical.** The location's palette is fixed in
   the spec; every later image of the location re-uses it.
3. **Scale is anchored.** A person or a known object (a door, a
   vehicle) in the plate sets the scale for later shots.
4. **The plate set.** For a location used from multiple angles:
   2–3 plates (wide + one working angle + one detail) as a family —
   same seed family, same palette, same light. Approved as a set.

## QC notes

- **Atmospheric perspective.** Distant planes must recede (haze,
  desaturation) — a flat, evenly-sharp background is a style break
  against the "strong atmospheric perspective" block.
- **Lived-in detail.** The location must show *use* (wear, clutter,
  function) — a sterile showroom is a major finding for a
  story-world location.
- **Lighting logic consistency.** Shadows must match the stated
  light direction; interior practicals must not contradict the
  exterior light.

## Revision patterns

- Scale wrong → V6 edit: "add a <scale reference> at <position>,
  preserve the space."
- Light logic inconsistent → V6 edit: "re-light from <direction>,
  preserve the space and palette."
- The location isn't *there* (reads as a different place) → RESEED;
  the subject line is the location brief.

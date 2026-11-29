# Workflow: landscape

**Use:** landscape/nature imagery — environment art, backgrounds,
wallpapers, nature photography.

## Style block (prepend verbatim)

```
Landscape photography, 24mm wide-angle, natural light, realistic
atmospheric depth, layered foreground and background, true color,
no stylization, no illustration, no painting, no text, no
watermark.
```

## Prompt template

```
[style block]
<subject: the landscape — terrain, vegetation, water, weather,
time of day, season>.
Composition: <framing — wide / layered planes / leading lines>,
<foreground element>, <midground>, <background>, <rule of thirds /
centered / horizon position>.
Lighting: <type — golden hour / blue hour / overcast / storm /
midday>, <direction>, <contrast>, <atmosphere — haze, mist, rain>.
Color: <palette — the season/time-of-day palette>.
Camera: 24mm (wide, environmental) or 35mm, f/<aperture — f/8–f/11
for deep focus is the landscape default>, <angle>.
Mood: <mood>.
Constraints: <no people / no structures / horizon level>.
```

## Reference slots

- **composition**: 1–2 landscapes with the framing (horizon
  placement, leading lines).
- **color**: 1–2 with the time-of-day/season palette.
- **medium**: the quality target (photographic — this is a
  photoreal workflow).

## QC notes

- **Layered depth.** Foreground, midground, background must be
  *distinct* planes (atmospheric perspective: distant planes hazier
  and desaturated). A flat, single-plane landscape is a major
  finding.
- **Horizon level.** A tilted horizon is an automatic FIX (it's also
  fixable with a local PIL crop/rotate if minor).
- **Light logic.** Shadows must match the stated sun direction;
  "golden hour" must actually look like golden hour (warm, low,
  long shadows) — a midday-lit image labeled golden hour is a style
  break.
- **Deep focus.** The landscape default is f/8–f/11 — a creamy
  bokeh landscape is a camera-field violation unless the spec says
  otherwise.

## Revision patterns

- Flat depth → V6 edit: "add <haze/mist> in the <background>,
  strengthen the <foreground> plane, preserve the terrain."
- Wrong time of day → V6 edit: "re-light to <golden hour>, preserve
  the landscape."
- Tilted horizon → local PIL crop/rotate (cheaper than an edit
  round).

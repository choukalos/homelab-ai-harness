# Workflow: cinematic photography

**Use:** cinematic stills, film frames, environmental scenes,
establishing shots, campaign/hero images with a "frame from a film"
quality.

## Style block (prepend verbatim)

```
Cinematic film still, 35mm anamorphic photography, natural film
grain, subtle lens character, realistic atmospheric depth,
high-contrast directional lighting, muted cinematic color grade,
shallow depth of field where specified, no text, no watermark,
no illustration, no cartoon, no painting.
```

## Prompt template

```
[style block]
<subject: what is in the frame, concrete, one sentence>.
Composition: <framing: wide establishing / medium / close-up>,
subject <position>, <foreground>, <background>, <negative space
reserved for: text / nothing>.
Lighting: <type: golden hour / overcast / neon night / interior
practical>, <direction>, <contrast>, <atmosphere: haze, dust, rain>.
Color: <palette, named>.
Camera: <24/35/50/85mm>, f/<aperture>, <angle>.
Mood: <mood>.
Constraints: <no people / no text / must read at thumbnail>.
```

## Reference slots

- **composition**: one frame with the framing you want.
- **color**: one frame/palette with the grade you want.
- **lighting**: one frame with the light setup you want.
- **medium**: one frame that is the quality target (film still, not
  stock photo).

## QC notes

- **Film still ≠ stock photo.** The medium check: does it look like a
  frame from a movie (grade, grain, lens character) or like a
  brochure? A flat, perfectly-lit, no-grain image is a style break
  against this spec.
- Negative space: the text zone must be *clean* — check at thumbnail.
- Atmosphere: haze/dust/rain must be *consistent* with the light
  direction (long shadows + haze from the wrong side = artifact).

## Revision patterns

- Grade wrong (too saturated / wrong temperature) → V6 edit: "grade
  toward <palette>, preserve composition and subject."
- Missing atmosphere → V6 edit: "add <haze/dust/rain> in the
  <foreground/background>, preserve the subject."
- Framing wrong → RESEED (composition is the root; editing a reframe
  is a new image).

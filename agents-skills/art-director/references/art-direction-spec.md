# Art direction spec format

The spec is the **contract** every generation, edit, and QC check runs
against. It lives at `<project>/art-direction.json` (or in the host
project's `art-direction/` for shared-service jobs). The LLM writes it
at V3; the user approves it (G1); the prompt is its translation.

## Format

```json
{
  "id": "ad-001",
  "version": 1,
  "project": "cinematic-desert-campaign",
  "workflow": "cinematic_photography",
  "brief_ref": "brief.md",
  "medium": "photorealistic photography",
  "style": "cinematic editorial, muted palette, high-contrast directional light",
  "subject": "single vintage vehicle, dusty, parked on open desert plain",
  "composition": {
    "framing": "wide establishing shot",
    "subject_position": "left third, low in frame",
    "foreground": "textured desert sand, raked light",
    "background": "distant mountains, atmospheric haze",
    "depth": "strong atmospheric perspective, 3 planes",
    "negative_space": "upper two-thirds sky — reserved for headline text",
    "camera_angle": "eye level, slight low angle"
  },
  "lighting": {
    "type": "golden hour",
    "direction": "low side light from camera-left",
    "contrast": "high",
    "atmosphere": "dust and haze, long shadows"
  },
  "color_palette": ["warm amber", "burnt orange", "muted brown", "deep charcoal"],
  "camera": {"lens": "35mm", "aperture": "f/4", "perspective": "eye level"},
  "mood": "lonely, vast, patient",
  "constraints": ["no text in image", "no people", "subject must read at thumbnail size"],
  "output": {"aspect_ratio": "16:9", "resolution": "1920x1080",
             "final_use": "blog hero + presentation slide"}
}
```

## Field rules

- **`workflow`**: one of the named workflows (`references/workflows/`).
  The style block for this workflow is prepended to every prompt.
- **`medium` + `style`**: the rendering decision. "Photorealistic
  photography" and "painterly illustration" are different media — the
  QC pass judges against the medium, not against realism in general
  (an intentionally stylized image is not penalized for not looking
  photoreal — qc-checklist.md).
- **`subject`**: what the image is *of*, one sentence. If the subject
  needs a paragraph, the brief is under-specified — go back to V1.
- **`composition`**: the spatial contract. `subject_position` and
  `negative_space` are the fields QC checks hardest — they're where
  generations drift and where text/layout needs live.
- **`lighting`**: type + direction + contrast + atmosphere. Lighting is
  the cheapest mood control in the prompt — never leave it implicit.
- **`color_palette`**: 3–6 named colors. Extracted from the reference
  board's color references (V2) or stated from the brief. The prompt
  names the palette; the QC checks the image against it.
- **`camera`**: lens/aperture/perspective for photographic media;
  "flat, frontal" or similar for illustrative. Lens numbers are
  *meaning* (a 24mm environmental portrait ≠ an 85mm portrait), not
  decoration — the photography workflow doc explains the difference.
- **`mood`**: the emotional target, 2–4 words. The QC pass asks "does
  this feel like <mood>?"
- **`constraints`**: the hard rules — no text (the model's text is
  warped; text is overlaid deterministically, the comic-book/meme
  pattern), no people, aspect requirements, what must read at
  thumbnail size.
- **`output`**: aspect + resolution + **final use**. The use drives the
  spec: a website hero needs text room; a product shot needs the
  product to read; a cover needs a title zone.
- **`version`**: bumped on every spec change after G1 (a v2 spec
  re-runs G1). The prompt is the *translation* — if the spec changes,
  the prompt changes.

## The prompt translation (V5/V6)

The generation prompt = **workflow style block (verbatim) + spec
translation**, in this order:

1. style block (the workflow's tested prefix)
2. medium + style line
3. subject (full, concrete)
4. composition (framing, subject position, fg/mg/bg, negative space)
5. lighting (type, direction, contrast, atmosphere)
6. color palette (named)
7. camera (lens/aperture/perspective)
8. mood
9. constraints (as negative guidance where the model supports it;
   Qwen-Image-2.1: state the absence positively — "empty sky, no
   text, no people")

**Stop adding detail when the spec runs out.** More adjectives don't
make better images — they make vaguer ones. Every prompt element must
trace to a spec field; an element with no spec field is improvisation
and gets cut (or the spec gets a field — that's a V3 change, not a V5
one).

## Worked example 2 — concept art (character)

```json
{
  "id": "ad-007",
  "version": 1,
  "project": "the-last-signal",
  "workflow": "character_sheet",
  "medium": "digital concept art, painterly",
  "style": "character concept sheet, neutral studio lighting, clean background",
  "subject": "Aria Chen, 30s, Asian, short dark hair, orbital research suit (navy, grey panels, worn), tired but sharp",
  "composition": {
    "framing": "turnaround: front, 3/4, side, back — four views, equal scale",
    "subject_position": "centered per view, full body",
    "negative_space": "clean light-grey background, no props except the suit's own details",
    "camera_angle": "eye level, orthographic"
  },
  "lighting": {"type": "neutral studio", "direction": "front, soft",
               "contrast": "low", "atmosphere": "none"},
  "color_palette": ["navy", "grey", "skin tone", "muted orange (suit accent)"],
  "camera": {"lens": "50mm equivalent", "aperture": "f/8",
             "perspective": "orthographic, no perspective distortion"},
  "mood": "competent, worn, trustworthy",
  "constraints": ["no text or labels", "identical character in all four views",
                  "suit details consistent across views"],
  "output": {"aspect_ratio": "16:9", "resolution": "1920x1080",
             "final_use": "character bible sheet — identity reference for every panel/shot"}
}
```

This spec is the **identity anchor**: every later panel/shot prompt
re-uses the `subject` line verbatim (the media-film `identity` pattern)
and references the approved sheet image (the `media_edit_image`
references slot). A bad sheet poisons every downstream image — QC the
sheet before any panel spend (the comic-book C1 rule).

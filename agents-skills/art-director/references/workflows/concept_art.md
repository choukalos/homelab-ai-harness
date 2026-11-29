# Workflow: concept art

**Use:** concept art for worlds, places, props, vehicles — design
exploration where the image communicates an idea, not a final render.

## Style block (prepend verbatim)

```
Digital concept art, painterly rendering, confident brushwork,
strong value structure, atmospheric depth, designed forms with
functional detail, clean readable silhouette, no text, no
watermark, no photorealism, no cartoon, no anime.
```

## Prompt template

```
[style block]
<subject: what is being designed, concrete, with function —
"an orbital station airlock, built for a 3-person crew, worn by
years of use">.
Composition: <framing>, subject <position>, <context: isolated on
neutral background / in environment>.
Lighting: <type>, <direction>, <contrast>.
Color: <palette>.
Mood: <mood>.
Constraints: <readable silhouette / no text / design must be
legible at medium size>.
```

## Reference slots

- **subject**: 1–3 design references (real vehicles, props,
  architecture) for the *forms*.
- **medium**: one concept-art quality target (painterly, not
  photoreal).
- **color**: one palette reference.

## QC notes

- **Silhouette test.** Silhouette the subject (PIL: flatten to
  black) — is it readable? Concept art that needs labels to be
  understood is a design failure, not a rendering failure.
- **Function visible.** Does the design show *why* it's shaped that
  way (doors where people enter, wear where hands grip)? Flat
  "cool" shapes without functional logic are a major finding.
- Painterly medium: the spec's medium is the standard — "too rough"
  is only a problem if the brushwork hides the design.

## Revision patterns

- Design unclear → V6 edit: "clarify <feature> — <what it should
  show>, preserve the overall form."
- Too photoreal (drifted) → V6 edit: "loosen to painterly concept
  rendering, preserve the design."
- Wrong forms at the root → RESEED with the subject line rewritten
  (the subject line is the design brief — if it's vague, the image is
  vague).

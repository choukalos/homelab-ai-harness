# Workflow: product

**Use:** product shots — e-commerce, marketing, packaging. The
product must be *accurate* (it's a real object people will compare
against) and *clean* (no environment that distracts).

## Style block (prepend verbatim)

```
Professional product photography, studio lighting, clean seamless
background, accurate product detail and true colors, crisp focus
on the product, subtle reflections and shadows, no text, no
watermark, no illustration, no cartoon.
```

## Prompt template

```
[style block]
<subject: the product — exact form, materials, colors, branding
placement. If the product has a logo: "logo area left clean —
text will be added later" (never let the model render the brand
mark — it will warp it).>
Composition: <hero shot / 3/4 / flat lay / in-context>, product
<position>, <background: seamless white / color / texture>.
Lighting: <key + fill + rim — product shots are 3-point>,
<direction>, <contrast — soft for beauty, hard for industrial>.
Color: <the product's exact colors + the background color>.
Mood: <premium / utilitarian / playful>.
Constraints: product must be geometrically accurate, logo area
clean, no text.
```

## Reference slots

- **subject** (required): the real product — a user photo or a
  reference image. Product accuracy is judged against *this*, not
  against the prompt.
- **medium**: one product-shot quality target.

## QC notes

- **Accuracy is the standard.** Against the subject reference: form,
  proportions, colors, materials, logo placement. A product that's
  "close" is not a product — it's a different product. Wrong
  geometry → RESEED (editing a product into the right shape is a
  re-generation).
- **Logo/branding.** Never generated — warped text is an automatic
  FIX. The logo is composited deterministically (PIL) from the real
  asset.
- **Shadow and reflection logic.** The product's shadow must match
  the light direction; a floating product with no contact shadow is a
  FIX.
- **Background clean.** A seamless background with gradient banding
  or dust is a FIX (local PIL clean-up is often cheaper than an edit
  round).

## Revision patterns

- Color off → V6 edit: "correct <part> to <exact color>, preserve
  the product geometry."
- Detail wrong (a button, a seam) → V6 edit: "fix <detail> to match
  the reference, preserve everything else."
- Geometry wrong → RESEED with the subject reference in
  `media_edit_image` references (or a new V5 family with the
  reference-driven prompt).

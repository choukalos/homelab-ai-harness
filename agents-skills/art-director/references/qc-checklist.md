# Three-way QC (V8)

The QC pass compares three things — **what the user asked**, **what
the spec says**, and **what the image contains** — and produces a
specific verdict. "Make it better" feedback is banned; every note is
a named violation of a named spec field (or of the brief).

## The pass

1. **Pull the image** — `media_pull` for GPU-host results; local file
   for V7 outputs.
2. **Read it with vision** (the session's vision model, or a
   `media_montage_image` contact sheet for a candidate family — one
   vision call reviews the whole family).
3. **Run the three comparisons:**

| Comparison | Question | Fails on |
|---|---|---|
| Brief vs image | Does it do the job the user asked? (use, audience, emotion) | wrong subject, wrong mood, unusable for the stated use |
| Spec vs image | Does it match the art direction contract? | any spec field violated (checklist below) |
| Image vs image | Is it internally consistent and clean? | artifacts, style breaks, impossible geometry |

4. **Score the quality dimensions** (1–5 each, from the vision read):
   composition, lighting, color, detail, style consistency, subject
   fidelity (for character/product work: is it *the* character / *the*
   product).
5. **Verdict:**
   - **PASS** — no blocker violations, no dimension ≤ 2. → V8 archive
     (provenance + approval).
   - **FIX** — named violations. → back to V6 with the specific-fix
     prompt (each violation = one edit instruction).
   - **RESEED** — the candidate family is wrong at the root (subject
     wrong, style wrong, composition unworkable). → new V5 family with
     the prompt translation fixed. Two failed families → stop, flag to
     the user with the QC evidence.

## The spec-field checklist (per image)

- [ ] **subject** — present, correct, the right emphasis
- [ ] **composition** — subject position matches; negative space
      preserved (the text zone is *there*); fg/mg/bg planes as specced
- [ ] **lighting** — type + direction + contrast match; shadows
      consistent with the light direction
- [ ] **color** — palette present; saturation/temperature in range
- [ ] **camera** — lens/perspective as specced (a 35mm wide ≠ an 85mm
      compressed — check the perspective, not just "looks fine")
- [ ] **mood** — "does this feel like <mood>?" (the 2–4 words from the
      spec)
- [ ] **constraints** — every hard rule (no text, no people, thumbnail
      readability)
- [ ] **medium/style** — matches the *intended* medium (an
      intentionally stylized image is not penalized for not being
      photoreal — the spec's medium is the standard)
- [ ] **artifacts** — warped hands/limbs, duplicated elements, broken
      text (there should be none), seams, banding, style breaks
- [ ] **subject fidelity** (character/product) — against the identity
      reference (the approved sheet / product ref): face, proportions,
      colors, details unchanged

## The specific-feedback template (FIX notes)

Each note: **what** (spec field), **where** (region of the image),
**what's wrong**, **the fix**, **what to preserve**:

```
FIX-1  composition.negative_space   upper third
      headline zone filled by mountain ridge
      lower the ridge line / push haze higher
      preserve: subject position, lighting, palette
```

The V6 edit prompt is built from the FIX notes: "Fix: <FIX-1>. Fix:
<FIX-2>. Preserve everything else exactly — same subject, same
lighting, same palette, same composition."

## Pass/fail rules (hard)

- **No text rendering.** If the image needs text, the model's text
  never ships — it's overlaid deterministically (PIL), the
  comic-book/meme rule. A generated image with warped text is an
  automatic FIX even if everything else passes.
- **Artifact blockers.** Broken hands, duplicated limbs, impossible
  geometry: automatic FIX (or RESEED if the subject itself is broken).
- **The medium is the standard.** Judge a painterly concept sheet as
  concept art, a photoreal still as photography — never "this isn't
  realistic enough" against a stylized spec.
- **Thumbnail test.** For any image with a use (cover, hero, poster):
  downsize to ~256px and check the subject reads. Most "it looks fine"
  images fail here.
- **Vision QC is the check, but it's one reader.** A PASS on a
  load-bearing asset (cover, hero, identity sheet) also gets the
  user's eyes at G2 — vision QC catches spec violations; the user
  catches taste.

## Archival (after PASS + G2)

1. Copy the final to `approved/<name>.png` (immutable versioning —
   v2 is a new file).
2. Write `approved/<name>.provenance.json`:

```json
{
  "asset": "cover.png",
  "version": 1,
  "approved": "2026-11-29T14:02:00Z",
  "approved_by": "chuck",
  "spec": "art-direction.json (v1)",
  "workflow": "book_cover",
  "model": "qwen21 (Qwen-Image-2.1-20B)",
  "seed": 123456789,
  "prompt_original": "...",
  "prompt_final": "...",
  "references": ["reference-board/color-01.jpg", "reference-board/subject-01.jpg"],
  "edits": ["v1→v2: FIX-1 negative space"],
  "upscale": "pipeline a2, 1920x1080",
  "qc": {"verdict": "PASS", "dimensions": {"composition": 4, "lighting": 5,
        "color": 4, "detail": 4, "style": 4, "fidelity": 5}}
}
```

3. Promote to the NAS library when the asset is a deliverable
   (`library/images/<project>/<name>.png`).
4. Update `project.json` (status, gates, updated).

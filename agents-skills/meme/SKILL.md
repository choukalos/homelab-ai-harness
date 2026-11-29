---
name: meme
description: "Make memes — two modes: classic template memes (deterministic PIL overlay of top/bottom captions in the classic bold-white-with-outline style, no GPU) and AI-scene memes (a fresh scene drawn by media_generate_image on the GPU pipeline, then a deterministic caption overlay via the meme skill's meme_make.py). Use when asked to make/create a meme, caption an image in meme style, or generate a funny scene with a punchline caption. All lettering is overlaid deterministically — the image model never renders text."
---

# meme — template + AI-scene memes

Lightweight meme production. The image model (when used at all) draws the
picture; **all text is overlaid deterministically** with the skill's local
`scripts/meme_make.py` (PIL, no GPU) — generative lettering is warped and
unusable, so it is never requested.

## When to use

- "Make a meme of X" / "caption this image meme-style".
- A classic top-text/bottom-text meme on a provided (or stock) image.
- A fresh AI-drawn scene with a punchline caption.

Not for: comic panels with lettering (`comic-book`), infographics
(`infographic`), video with text (`media-film` — assemble `text_overlays`).

## Tools

- **`scripts/meme_make.py`** (local, Pillow, JSON result on stdout):
  - `classic -i IMG -o OUT --top "..." --bottom "..."` — the classic format:
    bold white text, black outline, auto-sized to width, top + bottom.
    `--font /path/to/Impact.ttf` if you have a real Impact (default is
    DejaVuSans-Bold — the stock substitute).
  - `caption -i IMG -o OUT --text "..." --position top|center|bottom
    --bg 0.5` — single caption with an optional translucent box; the
    AI-scene-meme overlay.
  - `--font` on both: any .ttf path.
- **`media_generate_image(prompt, width, height, seed, model="qwen21")`** —
  AI-scene mode only: draw the scene. `non_blocking: true` + poll
  `media_job_result` (the 60 s gateway timeout is transient; the job is
  unaffected).
- **`media_fetch(host_path, subdirectory)`** — bring the generated scene
  local for the overlay pass.
- Optional: `media_montage_image` for a contact sheet of meme candidates.

## Mode 1 — Template meme (no GPU)

1. Get the base image (user-provided path, or a stock/known image).
2. Write the captions: top = setup, bottom = punchline. ALL CAPS is the
   house style (it's what the format reads as). Keep each line ≤ ~30 chars
   when possible (the auto-fit shrinks long lines).
3. `meme_make.py classic` → done. Output is exact text on the exact image —
   no QC loop needed; a visual check that the text doesn't cover the gag is
   the whole review.

## Mode 2 — AI-scene meme (GPU)

1. **Prompt the scene without the text.** Describe the visual gag fully
   (who/what/where/expression) and end with an explicit
   `no text, no lettering, no words, no speech bubbles` clause.
2. `media_generate_image` (square 1024×1024 is the meme-native aspect;
   `non_blocking` + poll). Vision-check the scene: is the gag actually in
   the frame? (Bounded fix-forward: 2 attempts, then accept-with-note or
   re-prompt — memes are cheap, don't burn the queue on a third.)
3. `media_fetch` the scene local.
4. Overlay the punchline: `meme_make.py caption` (bottom, `--bg 0.5` when
   the bottom of the scene is busy) — or `classic` if the scene has clean
   top/bottom bands.
5. Deliver. One or two caption variants are a normal part of the job
   (punchline A/B) — cheap local re-runs of step 4.

## Crash-proofing (condensed media-film rules)

- AI-scene jobs: `non_blocking: true` + poll `media_job_result`
  (`wait_seconds=20`); client tag `<meme>/scene` for ledger recovery.
- Queue: 1 running + 5 queued globally; on 503 stop submitting, poll, honor
  `retry_after_seconds`.
- The local overlay pass is instant and idempotent — always re-runnable from
  the fetched scene; no state file needed for single memes (a multi-meme
  batch: keep a small JSON of `{scene_job, scene_path, captions}` on disk).

## Gotchas

- **Never let the model render the caption.** The no-text clause in the
  scene prompt is mandatory (P2 step 1); leaked text in the scene =
  regenerate, don't paint over it.
- **Impact vs DejaVuSans-Bold:** the classic look is Impact; DejaVu is a
  close-enough substitute and what's installed on thor. If the user has an
  Impact .ttf, pass `--font`.
- **Don't cover the gag.** If the caption lands on the funny part, move the
  position (`--position`), raise `--bg`, or regenerate the scene with the
  subject higher/lower in frame.
- **Memes are square or 16:9** — generate at the native aspect; upscaling a
  cropped square is the same quality killer as in `comic-book`.
- **Taste is the product.** The image model gets the picture; the captions
  are yours. Write them like a person, not a model (specific beats clever,
  dry beats loud).

## Verification (definition of done)

- Classic: output exists, text present (white pixels in the caption bands),
  captions match the request verbatim.
- AI-scene: scene vision-checked (gag present, no leaked text), caption
  overlaid at the requested position, final image delivered with the
  scene's seed + prompt recorded (reproducibility).

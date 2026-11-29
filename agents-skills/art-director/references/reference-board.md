# Reference boards (V2)

Professional artists don't approach a complex image with one sentence
of inspiration — they gather references, each for a different reason.
The reference board is that practice, made explicit: **every reference
has a stated purpose**, and the board is small enough that each
reference earns its place.

## Format

`reference-board.json` next to the images in `reference-board/`:

```json
{
  "board": "cinematic-desert-campaign",
  "spec_ref": "art-direction.json",
  "references": [
    {"file": "comp-01.jpg", "source": "user-supplied",
     "purpose": "composition",
     "contributes": "wide establishing framing, subject low-left, sky as negative space"},
    {"file": "color-01.jpg", "source": "mcp_search: 'desert golden hour palette'",
     "purpose": "color",
     "contributes": "warm amber / burnt orange / muted brown palette, low saturation"},
    {"file": "light-01.jpg", "source": "existing asset: <project>/approved/dune-study.png",
     "purpose": "lighting",
     "contributes": "low side light, long raked shadows, dust haze"},
    {"file": "medium-01.jpg", "source": "mcp_search: 'cinematic editorial photography'",
     "purpose": "medium",
     "contributes": "rendering quality target — film still, not stock photo"}
  ]
}
```

- **`purpose`**: `composition | color | lighting | medium | subject`
  (one primary purpose per reference; a reference that "contributes
  everything" contributes nothing specifically).
- **`contributes`**: one line — what the spec takes *from* this
  reference. This is what makes the board a direction tool instead of
  a moodboard collage.
- **`source`**: where it came from (attribution + licensing — see
  below).

## Board size and shape

- **4–12 references.** One per purpose minimum (composition + color +
  lighting + medium = the floor for a photographic job; + subject for
  character/product work). More than 12 means the board is doing the
  spec's job — trim it or split the job.
- **One reference per sub-purpose is enough.** Two composition
  references that agree reinforce; two that disagree is a decision to
  make in V3 (pick one, note why).
- **The board feeds the spec, not the prompt.** V3 reads the board and
  writes the palette/lighting/composition fields. The board images are
  *not* all fed to the generator — the generation prompt gets the spec's
  translation, and `media_edit_image` references get at most the
  2–4 most load-bearing images (the 9-ref limit is a ceiling, not a
  target).

## Sourcing (in order of preference)

1. **Existing assets** — the project's own approved images, other
   projects' approved assets, the NAS library
   (`/mnt/lego-media-store/creative-studio/library/`). Best references
   are the ones already in your visual world (continuity for free).
2. **User-supplied** — the user's own images, screenshots, "like this"
   examples. Always ask at V1: "do you have references?"
3. **`mcp_search` + download** — search for the *purpose* ("desert
   golden hour color palette", "low angle vehicle composition"), not
   the subject. Download to `reference-board/` (the media pipeline's
   `media_download` or direct curl to a stable URL).
4. **Generated studies** — a cheap `media_generate_image` study of the
   lighting/composition you want (e.g. "empty desert at golden hour,
   low side light, long shadows, no subject") as a lighting reference.
   Mark the source `generated-study`.

## Licensing and attribution

- Reference images are **direction input, not training data and not
  published output.** They never ship in a deliverable.
- Keep the source + URL + access date in `reference-board.json`
  (attribution). For search-sourced images, prefer explicitly
  licensable sources (Wikimedia Commons, Flickr CC, Unsplash/Pexels)
  when the reference is load-bearing; for pure direction (a palette
  screenshot), attribution-of-source is enough.
- **Don't scrape other artists' work into a library** — a reference
  board is a working document with attribution, not a dataset.
- Character/subject references of real people: user-supplied or
  generated only (no face-scraping).

## QC of the board (before V3)

- [ ] 4–12 references, each with purpose + contributes
- [ ] Every spec field the board should inform (palette, lighting,
      composition, medium) has at least one reference
- [ ] Sources attributed; licensing acceptable for direction use
- [ ] The board would let a stranger reconstruct the intended look
      without seeing the final image

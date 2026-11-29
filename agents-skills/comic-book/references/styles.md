# Comic style library

The five supported styles: the prompt style block (prepended verbatim to
every panel prompt), the deterministic post-pass, and the page format.
A style is **prompt block + post-pass + format** — the prompt gets the
GPU half of the look, the post-pass guarantees the deterministic half.

Calibration note: the 4-color, manga, and GN blocks were tested on
Qwen-Image-2.1 in the R10 builds (2026-11). **4-color superhero and
gritty-90s are new (2026-11-29) — uncalibrated.** The M1 smoke run is
the calibration: record what the GPU actually does with each block
(ink weight, palette behavior, anatomy) in the calibration notes below
and tune the block from the evidence, not from taste.

## 1. 4-color (classic offset print)

| | |
|---|---|
| **Look** | Classic offset print: limited palette, CMYK dot screens at 15/75/0/45° |
| **Post-pass** | `comic_style.py cmyk --colors 5` (flat art) or `--colors 16` (painterly); `--ink-layers STEM` for print separations |
| **Format** | `us` (1650×2550 trim @300 DPI) |

**Prompt style block:**

```
Classic 4-color comic art, limited palette of bold flat colors,
clean inky linework, simple cel shading, halftone-ready flat areas,
offset-print aesthetic, no text, no lettering, no speech balloons,
no SFX words — clean art only.
```

## 2. 4-color superhero (60s–70s variant)

| | |
|---|---|
| **Look** | 60s–70s superhero: bold primaries (red/blue/yellow + heavy blacks), heroic poses, halftone action shading, dynamic camera angles |
| **Post-pass** | `comic_style.py cmyk --colors 5 --palette primaries` — snaps the palette to the bold-primaries set (paper, near-black, primary red/blue/yellow, skin, dark red, dark blue) before the halftone separation |
| **Format** | `us` (1650×2550 trim @300 DPI) |

**Prompt style block:**

```
1960s-70s superhero comic art, bold primary colors (red, blue,
yellow), heavy black inks, heroic dynamic poses, dramatic action
angles, halftone action shading, strong silhouettes, offset-print
aesthetic, no text, no lettering, no speech balloons, no SFX words
— clean art only.
```

**Calibration notes** (fill in from the M1 run): _pending — ink
weight vs the 4-color block, whether the primaries preset reads bold
enough after separation, action-angle behavior on Qwen-Image-2.1._

## 3. Gritty-90s GN (1990s Image Comics era)

| | |
|---|---|
| **Look** | 1990s Image Comics era: dark gritty noir, heavy black inks, desaturated muted palette, dramatic chiaroscuro lighting, realistic anatomy, high contrast |
| **Post-pass** | `comic_style.py gritty90s` — desaturated LUT + punchy S-curve contrast, **no halftone** (`--sat 0.55 --contrast 0.4` defaults; the deterministic half of the look is guaranteed by this pass regardless of the GPU output) |
| **Format** | `gn` (1988×3075 trim @300 DPI) |

**Prompt style block:**

```
1990s Image Comics era graphic novel art, dark gritty noir, heavy
black inks, desaturated muted color palette, dramatic chiaroscuro
lighting, realistic anatomy, high contrast, detailed crosshatch
shading, no text, no lettering, no speech balloons, no SFX words —
clean art only.
```

**Calibration notes** (fill in from the M1 run): _pending — whether
the GPU output is desaturated enough before the LUT (if the model
ignores "desaturated", raise `--sat` toward 0.7), ink weight, whether
"crosshatch" reads or fights the painterly base._

## 4. Manga (B&W screentone)

| | |
|---|---|
| **Look** | B&W line art + halftone screentone |
| **Post-pass** | `comic_style.py manga` (screentone) or `manga --lines-only --threshold 128` (pure line art) |
| **Format** | `manga` (B5 2155×3043 trim @300 DPI) — **right-to-left reading order** (pass panels in reading order, top-right first) |

**Prompt style block:**

```
Manga comic art, clean black ink line art on white, confident
line weights, screentone-ready shading, expressive faces, dynamic
speed lines where the action calls for them, no color, no text,
no lettering, no speech balloons, no SFX words — clean art only.
```

## 5. Graphic novel (full color, cinematic)

| | |
|---|---|
| **Look** | Full color, cinematic, single grade |
| **Post-pass** | `comic_style.py gn --grade warm|cool` (warm is the default for most GNs) |
| **Format** | `gn` (1988×3075 trim @300 DPI) |

**Prompt style block:**

```
Modern graphic novel art, full color, cinematic lighting, detailed
realistic rendering, consistent color palette, painterly detail,
no text, no lettering, no speech balloons, no SFX words — clean
art only.
```

## Shared rules (all styles)

- **The no-text clause is in every block** — Qwen-Image renders text
  when you're not careful (the comic-book gotcha). The vision QC
  checks for leaked lettering per panel; a leak = regenerate with a
  stronger clause.
- **The block is prepended verbatim** to the panel prompt, before the
  composition/character description (the art-director prompt
  translation order: style first).
- **Style + format are locked per project** (the visual bible). A
  project is one style — mixing styles within a project is a new
  project.
- **The post-pass is deterministic and cheap** — it runs locally per
  panel after the style QC, before page composition. If the GPU output
  is close but not quite the style, the post-pass is the first lever
  (tune `--sat`/`--contrast`/`--colors`), not a re-generation.

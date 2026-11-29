#!/usr/bin/env python3
"""comic_style.py — deterministic style post-passes for comic panels.

Modes:
  cmyk   Limited-palette + true CMYK halftone separation (simulated 4-color
         print: K/C/M/Y dot screens at classic angles, multiply-composited).
         Default is an exact color round-trip (relative components + pure
         inks); --spot-inks switches to traditional spot-ink tints (lossy).
  manga  B&W halftone screentone (classic manga shading) or pure line art.
  gn     Full color + optional simple grade (warm/cool) for graphic novels.
  gritty90s  1990s Image Comics era: desaturated muted palette + punchy
         S-curve contrast, no halftone (the deterministic half of the
         gritty-90s GN style; the GPU half is the style block prompt).

Designed for agent use: flags, no prompts, JSON result line on stdout,
non-zero exit on error. Requires Pillow (pip3 install --user pillow).

Examples:
  comic_style.py cmyk  -i panel.png -o panel_4c.png
  comic_style.py cmyk  -i panel.png -o panel_4c.png --ink-layers
  comic_style.py cmyk  -i panel.png -o panel_hero.png --palette primaries
  comic_style.py manga -i panel.png -o panel_bw.png
  comic_style.py manga -i panel.png -o panel_bw.png --lines-only
  comic_style.py gn    -i panel.png -o panel_grade.png --grade warm
  comic_style.py gritty90s -i panel.png -o panel_90s.png
"""

import argparse
import json
import math
import sys
import time

try:
    from PIL import Image, ImageChops, ImageEnhance, ImageMath
except ImportError:
    print(json.dumps({"ok": False, "error": "Pillow not installed — pip3 install --user pillow"}))
    sys.exit(2)

# Bold-primaries palette for the 4-color superhero variant (60s–70s
# superhero: bold primaries, heavy blacks, skin + paper kept distinct).
# The cmyk pass with --palette primaries snaps each quantized palette
# color to the nearest of these before halftone separation.
PRIMARIES = [
    (255, 255, 255),  # paper
    (24, 24, 30),      # near-black
    (222, 32, 36),     # primary red
    (28, 72, 178),     # primary blue
    (250, 204, 24),    # primary yellow
    (235, 188, 148),   # skin
    (138, 22, 28),     # dark red
    (16, 42, 96),      # dark blue
]


def _remap_primaries(img: Image.Image, n: int) -> Image.Image:
    """Quantize to n colors, then snap each palette color to the nearest
    bold primary (perceptual proxy: squared RGB distance)."""
    q = img.quantize(colors=n)
    pal = q.getpalette()[:n * 3]
    new = []
    for i in range(0, n * 3, 3):
        c = tuple(pal[i:i + 3])
        best = min(PRIMARIES,
                   key=lambda t: (t[0] - c[0]) ** 2 + (t[1] - c[1]) ** 2
                   + (t[2] - c[2]) ** 2)
        new.extend(best)
    q.putpalette(new)
    return q.convert("RGB")

# Pure process inks for the exact round-trip model (each absorbs exactly
# one channel). Spot-ink sRGB approximations for the authentic (lossy)
# traditional-print look with --spot-inks.
INK_C = (0, 255, 255)
INK_M = (255, 0, 255)
INK_Y = (255, 255, 0)
INK_K = (0, 0, 0)
SPOT_C = (0, 174, 239)
SPOT_M = (236, 0, 140)
SPOT_Y = (255, 242, 0)
# Screen angles (degrees) — classic offset-printing rotation set
ANGLE_C, ANGLE_M, ANGLE_Y, ANGLE_K = 15, 75, 0, 45


def _rel_component(chan: Image.Image, maxc: Image.Image) -> Image.Image:
    """Relative component (max-chan)/max as 0-255.

    Divides by (m+1) instead of m to keep the division safe at m=0 (those
    pixels are K=255 anyway); the resulting round-trip error is
    (m-r)/(m+1) < 1 gray level — sub-LSB.
    """
    return ImageMath.unsafe_eval(
        'convert((m - c) * 255.0 / (m + 1), "L")', m=maxc, c=chan)


def _halftone_mask(density: Image.Image, pitch: int, angle: float, scale: int = 1) -> Image.Image:
    """Render a dot-screen mask for a density map (L image, 0=none 255=full ink).

    `scale=1` (default, print quality): the dot grid is built at 2x
    resolution with hard-edge dots, then box-downsampled — area averaging
    conserves ink exactly (a 1x hard-edge grid quantizes dot coverage to
    multiples of one grid pixel, biasing midtones by 10-15%) and
    anti-aliases the dot edges. `scale=2/4`: fast drafts — mask at 1/scale
    resolution, LANCZOS upscaled (coarser dots, approximate ink).

    Area-corrected radius (r = sqrt(v/pi)) so coverage is linear in density;
    distances are evaluated at pixel centers against the nearest dot center;
    rotation uses a margin canvas (rotated bounding box + center-crop) so no
    mask corners are clipped.
    """
    w, h = density.size
    sqrt = math.sqrt
    ss = 2 if scale == 1 else 1
    res = ss / scale  # mask pixels per full-res pixel
    mw, mh = max(1, int(round(w * res))), max(1, int(round(h * res)))
    pw = max(2, int(round(pitch * res)))  # dot pitch in mask pixels

    # Rotate with margin: build the dot grid on the target's ROTATED
    # bounding box, then rotate + center-crop. A plain rotate(expand=False)
    # clips the mask's corners (17% of the mask at 45°) because the rotated
    # square does not cover the axis-aligned box.
    rad = math.radians(angle % 360)
    ca, sa = abs(math.cos(rad)), abs(math.sin(rad))
    cw = int(mw * ca + mh * sa) + 1
    ch = int(mw * sa + mh * ca) + 1
    cols = (cw + pw - 1) // pw
    rows = (ch + pw - 1) // pw
    # Sample density at the dot centers. The mask is rotated by +angle
    # below, so a dot at canvas position q appears at R(q) and must carry
    # the density at its FINAL position R(q) - o (o = crop offset). Rotating
    # the density by the INVERSE angle on the same margin canvas gives
    # exactly that: Dm(q) = D(R(q) - o). (Sampling the unrotated density
    # instead leaves the mask rotated relative to the art — invisible on
    # uniform fills, wrong on real images.)
    dens_small = density.resize((mw, mh), Image.BILINEAR)
    dc = Image.new("L", (cw, ch), 0)
    dc.paste(dens_small, ((cw - mw) // 2, (ch - mh) // 2))
    dc = dc.rotate(-angle, resample=Image.BILINEAR, expand=False)
    dpx = dc.load()
    cell = [[0.0] * cols for _ in range(rows)]
    for cy in range(rows):
        fy = min(ch - 1, cy * pw + pw // 2)
        row = cell[cy]
        for cx in range(cols):
            fx = min(cw - 1, cx * pw + pw // 2)
            row[cx] = 0.5642 * sqrt(dpx[fx, fy] / 255.0)  # 1/sqrt(pi)

    # Per-column: distance^2 to the nearest dot center (dot centers on
    # pixel centers), plus the owning cell index (clamped; the clamped
    # center is the distance ref).
    dx2, cx2 = [], []
    for x in range(cw):
        fx = (x - pw // 2) / pw
        cx = round(fx)
        cx = 0 if cx < 0 else (cols - 1 if cx >= cols else cx)
        dx = abs(fx - cx)
        dx2.append(dx * dx)
        cx2.append(cx)

    out = bytearray(cw * ch)
    for y in range(ch):
        fy = (y - pw // 2) / pw
        cy = round(fy)
        cy = 0 if cy < 0 else (rows - 1 if cy >= rows else cy)
        dy = abs(fy - cy)
        dy2 = dy * dy
        row0 = cell[cy]
        base = y * cw
        for x in range(cw):
            # hard-edge dots: ink is conserved within pixel quantization and
            # the 1-px steps ARE the halftone texture at print resolution
            # (a feather proportional to dot size eats 25-30% of the ink)
            if dx2[x] + dy2 < row0[cx2[x]] * row0[cx2[x]]:
                out[base + x] = 255

    mask = Image.frombytes("L", (cw, ch), bytes(out))
    if angle % 360:
        # NEAREST on the binary mask = exact geometric rotation with zero
        # ink distortion (bilinear smears small dots and fills dot gaps)
        mask = mask.rotate(angle, resample=Image.NEAREST, expand=False)
        x0 = (mask.size[0] - mw) // 2
        y0 = (mask.size[1] - mh) // 2
        mask = mask.crop((x0, y0, x0 + mw, y0 + mh))
    if res > 1:
        # box downsample = area averaging: ink conserved exactly, and the
        # 2x hard-edge dots become properly anti-aliased at full resolution
        return mask.resize((w, h), Image.BOX)
    if res < 1:
        return mask.resize((w, h), Image.LANCZOS)
    return mask


def _comp(channel: Image.Image, k: Image.Image) -> Image.Image:
    """Absolute (uncompensated) CMYK component: clamp(255 - channel - k).

    Used only for the --spot-inks traditional look: subtractive mixing is
    lossy, so the composite does not round-trip the source (up to ~22% per
    channel off).
    """
    return ImageChops.invert(ImageChops.add(channel, k))


def _do_cmyk(args) -> dict:
    img = Image.open(args.input).convert("RGB")
    if args.palette == "primaries":
        img = _remap_primaries(img, args.colors)
    elif args.colors > 1:
        # Flatten to a limited palette so flat art stays flat after separation
        img = img.quantize(colors=args.colors).convert("RGB")

    r, g, b = img.split()
    maxc = ImageChops.lighter(ImageChops.lighter(r, g), b)
    k = ImageChops.invert(maxc)
    if args.spot_inks:
        # Traditional spot-ink look (lossy round-trip, authentic tints)
        comps = {
            "c": (_comp(r, k), ANGLE_C, SPOT_C),
            "m": (_comp(g, k), ANGLE_M, SPOT_M),
            "y": (_comp(b, k), ANGLE_Y, SPOT_Y),
            "k": (k, ANGLE_K, INK_K),
        }
    else:
        # Exact round-trip: relative components + pure inks. Multiply
        # compositing reproduces the source within 1 gray level per pixel:
        #   R_out = 255(1-k)(1-c) = m(1+r)/(m+1) ≈ r
        comps = {
            "c": (_rel_component(r, maxc), ANGLE_C, INK_C),
            "m": (_rel_component(g, maxc), ANGLE_M, INK_M),
            "y": (_rel_component(b, maxc), ANGLE_Y, INK_Y),
            "k": (k, ANGLE_K, INK_K),
        }

    canvas = Image.new("RGB", img.size, (255, 255, 255))
    for name in ("k", "c", "m", "y"):  # print order
        density, angle, ink = comps[name]
        if density.getextrema() == (0, 0):
            continue
        mask = _halftone_mask(density, args.dot_size, angle, scale=args.scale)
        layer = Image.composite(Image.new("RGB", img.size, ink),
                                Image.new("RGB", img.size, (255, 255, 255)), mask)
        canvas = ImageChops.multiply(canvas, layer)
        if args.ink_layers:
            mask.save(args.ink_layers.replace(".png", f"_{name}.png")
                      if args.ink_layers.endswith(".png") else f"{args.ink_layers}_{name}.png")

    canvas.save(args.output)
    return {"mode": "cmyk", "input": args.input, "output": args.output, "size": list(img.size),
            "colors": args.colors, "dot_size": args.dot_size,
            "spot_inks": args.spot_inks, "palette": args.palette,
            "ink_layers": bool(args.ink_layers)}


def _do_manga(args) -> dict:
    img = Image.open(args.input).convert("L")
    if args.lines_only:
        out = img.point(lambda v: 0 if v < args.threshold else 255)
        out.save(args.output)
        return {"mode": "manga", "input": args.input, "output": args.output, "size": list(img.size),
                "lines_only": True, "threshold": args.threshold}
    density = ImageChops.invert(img)  # dark = more ink
    mask = _halftone_mask(density, args.dot_size, 45, scale=args.scale)
    mask.save(args.output)
    return {"mode": "manga", "input": args.input, "output": args.output, "size": list(img.size),
            "dot_size": args.dot_size}


def _do_gn(args) -> dict:
    img = Image.open(args.input).convert("RGB")
    if args.grade in ("warm", "cool"):
        r, g, b = img.split()
        if args.grade == "warm":
            r = r.point(lambda v: min(255, int(v * 1.06)))
            b = b.point(lambda v: int(v * 0.94))
        else:
            r = r.point(lambda v: int(v * 0.94))
            b = b.point(lambda v: min(255, int(v * 1.06)))
        img = Image.merge("RGB", (r, g, b))
    img = ImageEnhance.Color(img).enhance(1.08)
    img = ImageEnhance.Contrast(img).enhance(1.05)
    img.save(args.output)
    return {"mode": "gn", "input": args.input, "output": args.output, "size": list(img.size),
            "grade": args.grade}


def _do_gritty90s(args) -> dict:
    """1990s Image Comics era grade: desaturate toward luma, then a punchy
    S-curve (shadows down, highlights up). No halftone — the grit comes
    from the inks (GPU style block) + this grade."""
    img = Image.open(args.input).convert("RGB")
    if args.sat > 0:
        luma = img.convert("L").convert("RGB")
        img = ImageChops.blend(img, luma, args.sat)
    if args.contrast > 0:
        k = args.contrast
        lut = []
        for v in range(256):
            if v <= 128:
                out = 128.0 * (v / 128.0) ** (1.0 + k)
            else:
                t = (v - 128) / 127.0
                out = 128.0 + 127.0 * (t ** (1.0 - k))
            lut.append(min(255, max(0, int(round(out)))))
        r, g, b = img.split()
        img = Image.merge("RGB", (r.point(lut), g.point(lut), b.point(lut)))
    img.save(args.output)
    return {"mode": "gritty90s", "input": args.input, "output": args.output,
            "size": list(img.size), "sat": args.sat, "contrast": args.contrast}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="mode", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-i", "--input", required=True)
    common.add_argument("-o", "--output", required=True)

    pc = sub.add_parser("cmyk", parents=[common], help="4-color CMYK halftone separation")
    pc.add_argument("--colors", type=int, default=5, help="palette size before separation (default 5)")
    pc.add_argument("--palette", default="auto", choices=["auto", "primaries"],
                    help="auto=no remap; primaries=snap palette to bold 60s–70s superhero primaries")
    pc.add_argument("--dot-size", type=int, default=6, help="halftone dot pitch in px (default 6)")
    pc.add_argument("--scale", type=int, default=1, choices=[1, 2, 4],
                    help="mask resolution: 1=print quality (2x supersampled), 2/4=fast draft")
    pc.add_argument("--spot-inks", action="store_true",
                    help="traditional spot-ink tints (lossy round-trip); default is exact color round-trip")
    pc.add_argument("--ink-layers", metavar="STEM", help="also write C/M/Y/K masks to STEM_{c,m,y,k}.png")
    pc.set_defaults(func=_do_cmyk)

    pm = sub.add_parser("manga", parents=[common], help="B&W halftone screentone / line art")
    pm.add_argument("--dot-size", type=int, default=5, help="screentone dot pitch in px (default 5)")
    pm.add_argument("--scale", type=int, default=1, choices=[1, 2, 4],
                    help="mask resolution: 1=print quality (2x supersampled), 2/4=fast draft")
    pm.add_argument("--lines-only", action="store_true", help="pure B&W line art (threshold)")
    pm.add_argument("--threshold", type=int, default=128, help="lines-only threshold (default 128)")
    pm.set_defaults(func=_do_manga)

    pg = sub.add_parser("gn", parents=[common], help="full color + grade")
    pg.add_argument("--grade", default="none", choices=["none", "warm", "cool"])
    pg.set_defaults(func=_do_gn)

    p9 = sub.add_parser("gritty90s", parents=[common],
                        help="1990s Image-era grade: desaturate + S-curve, no halftone")
    p9.add_argument("--sat", type=float, default=0.55, help="desaturation 0.0–1.0 (default 0.55)")
    p9.add_argument("--contrast", type=float, default=0.4, help="S-curve strength 0.0–1.0 (default 0.4)")
    p9.set_defaults(func=_do_gritty90s)

    args = p.parse_args()
    t0 = time.time()
    try:
        result = args.func(args)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    result.update({"ok": True, "elapsed_s": round(time.time() - t0, 1)})
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""comic_page.py — compose panel images into a print-ready comic page.

Grid layout with margins, gutters, optional panel borders, and bleed.
Emits a layout JSON report (panel coordinates in full-res page pixels)
that comic_text.py uses for balloon/SFX placement.

Export mode (--export) assembles finished page images into a PDF
(300 DPI) or a CBZ archive (mimetype + page-NNN.png, in order).

Page formats (trim size @300 DPI):
  us     5.5 x 8.5 in      = 1650 x 2550 px, bleed 0.125 in (38 px)
  manga  B5 182 x 257 mm   = 2155 x 3043 px, bleed 3 mm (35 px)
  gn     6.625 x 10.25 in  = 1988 x 3075 px, bleed 0.125 in (38 px)

Designed for agent use: flags, no prompts, JSON result line on stdout,
non-zero exit on error. Requires Pillow.

Examples:
  comic_page.py -o page1.png --format us --panels p1.png p2.png p3.png p4.png
  comic_page.py -o page1.png --format manga --panels a.png b.png --cols 1
  comic_page.py -o splash.png --format gn --panels splash.png   # single-panel page
  comic_page.py --export book.pdf --pages page1.png page2.png page3.png
  comic_page.py --export book.cbz --pages page1.png page2.png page3.png
"""

import argparse
import json
import math
import os
import sys
import zipfile

try:
    from PIL import Image, ImageDraw
except ImportError:
    print(json.dumps({"ok": False, "error": "Pillow not installed — pip3 install --user pillow"}))
    sys.exit(2)

# (trim_w, trim_h, bleed) in px @300 DPI
FORMATS = {
    "us": (1650, 2550, 38),
    "manga": (2155, 3043, 35),
    "gn": (1988, 3075, 38),
}


def _crop_to_aspect(img: Image.Image, tw: int, th: int):
    """Center-crop img to target aspect (tw/th). Returns (cropped, (sx, sy, sw, sh))."""
    ta = tw / th
    ia = img.width / img.height
    if ia > ta:
        sw = int(img.height * ta)
        sh = img.height
        sx = (img.width - sw) // 2
        sy = 0
    else:
        sw = img.width
        sh = int(img.width / ta)
        sx = 0
        sy = (img.height - sh) // 2
    return img.crop((sx, sy, sx + sw, sy + sh)), (sx, sy, sw, sh)


def _export(paths, out) -> dict:
    """Assemble finished page images into a PDF (300 DPI) or CBZ."""
    ext = os.path.splitext(out)[1].lower()
    if ext not in (".pdf", ".cbz"):
        raise ValueError("--export must end in .pdf or .cbz")
    for p in paths:
        if not os.path.isfile(p):
            raise ValueError(f"page not found: {p}")
    if ext == ".pdf":
        imgs = [Image.open(p).convert("RGB") for p in paths]
        imgs[0].save(out, save_all=True, append_images=imgs[1:],
                     resolution=300.0)
        return {"mode": "export", "format": "pdf", "output": out,
                "pages": len(paths), "size_bytes": os.path.getsize(out),
                "ok": True}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        zi = zipfile.ZipInfo("mimetype")
        zi.compress_type = zipfile.ZIP_STORED  # CBZ spec: stored, first entry
        z.writestr(zi, "application/vnd.comicbook+zip")
        for i, p in enumerate(paths):
            with open(p, "rb") as f:
                data = f.read()
            z.writestr(f"page-{i + 1:03d}.png", data)
    return {"mode": "export", "format": "cbz", "output": out,
            "pages": len(paths), "size_bytes": os.path.getsize(out),
            "ok": True}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-o", "--output", help="compose mode: page output path")
    p.add_argument("--format", choices=sorted(FORMATS), dest="fmt",
                   help="compose mode: page format")
    p.add_argument("--panels", nargs="+", help="compose mode: panel image paths (row-major order)")
    p.add_argument("--export", metavar="PATH", help="export mode: assemble --pages into PATH (.pdf/.cbz)")
    p.add_argument("--pages", nargs="+", help="export mode: finished page images, in order")
    p.add_argument("--cols", type=int, help="grid columns (default: 1 if 1 panel, 2 if <=4, else 3)")
    p.add_argument("--rows", type=int, help="grid rows (default: auto from panel count)")
    p.add_argument("--margin", type=int, default=45, help="page margin in px (default 45 = 0.15 in)")
    p.add_argument("--gutter", type=int, default=24, help="gutter between panels in px (default 24 = 0.08 in)")
    p.add_argument("--border", type=int, default=0, help="panel frame line width in px (default 0)")
    p.add_argument("--border-color", default="black")
    p.add_argument("--bg", default="white", help="page background color (default white)")
    p.add_argument("--layout-json", metavar="PATH", help="write layout report to PATH")
    p.add_argument("--no-bleed", action="store_true", help="output trim size only (no bleed)")
    args = p.parse_args()

    if args.export:
        if not args.pages:
            print(json.dumps({"ok": False, "error": "--export requires --pages"}))
            return 1
        try:
            result = _export(args.pages, args.export)
        except Exception as exc:
            print(json.dumps({"ok": False, "error": str(exc)}))
            return 1
        print(json.dumps(result))
        return 0

    if not (args.output and args.fmt and args.panels):
        print(json.dumps({"ok": False, "error": "compose mode requires -o, --format, --panels "
                                                "(or use --export --pages)"}))
        return 1

    trim_w, trim_h, bleed = FORMATS[args.fmt]
    bleed = 0 if args.no_bleed else bleed
    page_w, page_h = trim_w + 2 * bleed, trim_h + 2 * bleed

    n = len(args.panels)
    cols = args.cols or (1 if n == 1 else 2 if n <= 4 else 3)
    if cols < 1 or cols > n:
        print(json.dumps({"ok": False, "error": f"--cols must be 1..{n}"}))
        return 1
    rows = args.rows or -(-n // cols)
    if cols * rows < n:
        print(json.dumps({"ok": False, "error": f"grid {cols}x{rows} holds {cols * rows} < {n} panels"}))
        return 1

    gw = trim_w - 2 * args.margin
    gh = trim_h - 2 * args.margin
    if gw <= 0 or gh <= 0:
        print(json.dumps({"ok": False, "error": "margins larger than trim size"}))
        return 1
    cell_w = (gw - (cols - 1) * args.gutter) / cols
    cell_h = (gh - (rows - 1) * args.gutter) / rows

    page = Image.new("RGB", (page_w, page_h), args.bg)
    draw = ImageDraw.Draw(page)
    layout = {"format": args.fmt, "trim": [trim_w, trim_h], "bleed": bleed,
              "page": {"w": page_w, "h": page_h}, "grid": {"cols": cols, "rows": rows},
              "margin": args.margin, "gutter": args.gutter, "panels": []}

    for i, path in enumerate(args.panels):
        r, c = divmod(i, cols)
        x = int(bleed + args.margin + c * (cell_w + args.gutter))
        y = int(bleed + args.margin + r * (cell_h + args.gutter))
        cw, ch = int(round(cell_w)), int(round(cell_h))
        try:
            panel = Image.open(path).convert("RGB")
        except Exception as exc:
            print(json.dumps({"ok": False, "error": f"panel {i} ({path}): {exc}"}))
            return 1
        cropped, (sx, sy, sw, sh) = _crop_to_aspect(panel, cw, ch)
        page.paste(cropped.resize((cw, ch), Image.LANCZOS), (x, y))
        if args.border > 0:
            draw.rectangle([x, y, x + cw - 1, y + ch - 1], outline=args.border_color, width=args.border)
        layout["panels"].append({
            "index": i, "file": path, "x": x, "y": y, "w": cw, "h": ch,
            "crop": {"sx": sx, "sy": sy, "sw": sw, "sh": sh},
        })

    page.save(args.output)
    if args.layout_json:
        with open(args.layout_json, "w") as f:
            json.dump(layout, f, indent=1)

    print(json.dumps({"ok": True, "output": args.output, "size": [page_w, page_h],
                      "format": args.fmt, "panels": n, "grid": f"{cols}x{rows}",
                      "layout_json": args.layout_json}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

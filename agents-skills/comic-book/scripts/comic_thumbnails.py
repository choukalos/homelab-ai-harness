#!/usr/bin/env python3
"""comic_thumbnails.py — deterministic thumbnail pages for the storyboard gate.

Renders page-layout thumbnails: panel boxes + beat text + notes, at exact
page aspect, NO art. This is the cheap artifact the user approves BEFORE
any panel generation (the Q7 storyboard gate — the film storyboard
pattern applied to comics). Page-at-a-time: no page N+1 panel spend
before page N is approved.

PIL-only, no GPU. Flags, no prompts, JSON result line on stdout,
non-zero exit on error.

Spec JSON:
  {
    "format": "us",
    "title": "The Last Signal",
    "pages": [
      {"id": "P1", "title": "First Contact", "cols": 3, "rows": 2,
       "panels": [
         {"beat": "Aria logs the anomaly", "note": "wide, low angle"},
         {"beat": "The pattern repeats", "note": "close on scope"},
         ...
       ]}
    ]
  }

cols/rows default like comic_page.py (1 if 1 panel, 2 if <=4, else 3;
rows auto). Panel order is row-major reading order (manga: pass panels
in reading order, top-right first — note it in the spec).

Usage:
  comic_thumbnails.py --spec spec.json --out-dir thumbs/
Output: thumbs/P1.png, thumbs/P2.png, ... + JSON result on stdout.
"""

import argparse
import json
import os
import re
import sys

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    print(json.dumps({"ok": False, "error": "Pillow not installed — pip3 install --user pillow"}))
    sys.exit(2)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comic_page import FORMATS  # single source of truth for page sizes

HEADER_H = 90      # header band (project + page title)
MARGIN = 45        # same as comic_page.py default
GUTTER = 24        # same as comic_page.py default
BOX_FILL = (240, 240, 240)
INK = (20, 20, 20)
FAINT = (110, 110, 110)
BORDER = 3


def _font(size: int):
    return ImageFont.load_default(size=size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int):
    """Word-wrap text to max_w pixels; returns list of lines."""
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= max_w or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _fit_text(draw, text, font_sizes, max_w, max_h, line_gap=4):
    """Pick the largest font size whose wrapped text fits the box.
    Returns (font, lines) — clipped at the smallest size if still too big."""
    for size in font_sizes:
        f = _font(size)
        lines = _wrap(draw, text, f, max_w)
        h = len(lines) * (size + line_gap)
        if h <= max_h:
            return f, lines
    f = _font(font_sizes[-1])
    return f, _wrap(draw, text, f, max_w)


def _render_page(page: dict, fmt: str, project_title: str):
    trim_w, trim_h, _ = FORMATS[fmt]
    img = Image.new("RGB", (trim_w, trim_h), "white")
    d = ImageDraw.Draw(img)

    # header band
    d.text((MARGIN, 24), project_title or "", font=_font(34), fill=INK)
    page_label = (f"{page.get('id', '?')} — {page.get('title', '')}").strip(" —")
    d.text((MARGIN, 62), page_label, font=_font(22), fill=FAINT)
    d.line([(MARGIN, HEADER_H - 8), (trim_w - MARGIN, HEADER_H - 8)],
           fill=INK, width=2)

    panels = page.get("panels", [])
    n = len(panels)
    if n == 0:
        raise ValueError(f"page {page.get('id')}: no panels")
    cols = page.get("cols") or (1 if n == 1 else 2 if n <= 4 else 3)
    if cols < 1 or cols > n:
        raise ValueError(f"page {page.get('id')}: cols {cols} out of range for {n} panels")
    rows = page.get("rows") or -(-n // cols)
    if cols * rows < n:
        raise ValueError(f"page {page.get('id')}: grid {cols}x{rows} holds "
                         f"{cols * rows} < {n} panels")

    gw = trim_w - 2 * MARGIN
    gh = trim_h - MARGIN - (HEADER_H - 8) - MARGIN
    cell_w = (gw - (cols - 1) * GUTTER) / cols
    cell_h = (gh - (rows - 1) * GUTTER) / rows

    for i, spec in enumerate(panels[:cols * rows]):
        r, c = divmod(i, cols)
        x = int(MARGIN + c * (cell_w + GUTTER))
        y = int(HEADER_H - 8 + MARGIN + r * (cell_h + GUTTER))
        w, h = int(round(cell_w)), int(round(cell_h))
        d.rectangle([x, y, x + w - 1, y + h - 1], fill=BOX_FILL,
                    outline=INK, width=BORDER)

        # reading-order number (top-left)
        d.text((x + 10, y + 8), str(i + 1), font=_font(30), fill=INK)

        # beat text (wrapped, font-shrunk to fit)
        beat = spec.get("beat", "")
        max_w = w - 24
        max_h = h - 60 - (40 if spec.get("note") else 0)
        f, lines = _fit_text(d, beat, (28, 24, 20, 18), max_w, max_h)
        ty = y + 48
        for ln in lines:
            d.text((x + 12, ty), ln, font=f, fill=INK)
            ty += f.size + 4

        # note (bottom, faint)
        if spec.get("note"):
            nf = _font(18)
            note = spec["note"]
            if d.textlength(note, font=nf) > max_w:
                note = _wrap(d, note, nf, max_w)[0] + "…"
            d.text((x + 12, y + h - 30), note, font=nf, fill=FAINT)
    return img


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--spec", required=True, help="thumbnail spec JSON")
    p.add_argument("--out-dir", required=True, help="directory for the page PNGs")
    args = p.parse_args()

    try:
        with open(args.spec) as f:
            spec = json.load(f)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"spec: {exc}"}))
        return 1

    fmt = spec.get("format", "us")
    if fmt not in FORMATS:
        print(json.dumps({"ok": False, "error": f"unknown format {fmt!r} "
                                                f"(one of {sorted(FORMATS)})"}))
        return 1
    os.makedirs(args.out_dir, exist_ok=True)

    outputs = []
    try:
        for page in spec.get("pages", []):
            img = _render_page(page, fmt, spec.get("title", ""))
            pid = re.sub(r"[^A-Za-z0-9_-]", "_", str(page.get("id", "page")))
            out = os.path.join(args.out_dir, f"{pid}.png")
            img.save(out)
            outputs.append(out)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc),
                          "written": outputs}))
        return 1

    print(json.dumps({"ok": True, "format": fmt, "pages": len(outputs),
                      "outputs": outputs}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

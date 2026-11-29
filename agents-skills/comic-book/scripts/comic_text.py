#!/usr/bin/env python3
"""comic_text.py — overlay comic text (balloons, thoughts, captions, SFX) on a page.

The generative model NEVER renders dialogue — this script is the only text
path. All text is deterministic PIL drawing over clean art.

Spec JSON (see --spec):
{
  "items": [
    {"kind": "speech", "text": "Hello!", "x": 100, "y": 80, "w": 420, "h": 170,
     "tail": [320, 420], "font_size": 30},
    {"kind": "thought", "text": "...hmm.", "x": 900, "y": 100, "w": 380, "h": 160,
     "tail": [800, 400]},
    {"kind": "caption", "text": "New York, 1985.", "x": 60, "y": 60, "w": 500, "h": 90,
     "border": true},
    {"kind": "sfx", "text": "KRAKOOM!", "x": 400, "y": 900, "font_size": 120,
     "fill": "#FFD400", "rotate": -8}
  ]
}

Coordinates are page pixels (x,y = top-left of the item's box). speech/thought
boxes are the balloon ellipse bounds; tail is the point the balloon points at.
sfx x,y is the top-left of the rendered (rotated) text layer.

Designed for agent use: flags, no prompts, JSON result line on stdout,
non-zero exit on error. Requires Pillow.
"""

import argparse
import json
import math
import os
import sys

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    print(json.dumps({"ok": False, "error": "Pillow not installed — pip3 install --user pillow"}))
    sys.exit(2)

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    path = FONT_BOLD if bold else FONT_REG
    return ImageFont.truetype(path, size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int):
    words = text.split()
    lines, cur = [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _center_text(draw, text, font, box, color=(0, 0, 0)):
    x0, y0, x1, y1 = box
    lines = _wrap(draw, text, font, x1 - x0 - 24)
    lh = font.size * 1.25
    total = lh * len(lines)
    y = y0 + (y1 - y0 - total) / 2
    for ln in lines:
        tw = draw.textlength(ln, font=font)
        draw.text(((x0 + x1 - tw) / 2, y), ln, font=font, fill=color)
        y += lh


def _ellipse_edge(cx, cy, rx, ry, tx, ty):
    """Point on the ellipse boundary in the direction of (tx, ty)."""
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return (cx, cy)
    t = 1.0 / math.sqrt((dx / rx) ** 2 + (dy / ry) ** 2)
    return (cx + t * dx, cy + t * dy)


def _draw_speech(draw, item, font):
    x0, y0, x1, y1 = item["x"], item["y"], item["x"] + item["w"], item["y"] + item["h"]
    cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    tail = item.get("tail")
    if tail:
        tx, ty = tail
        e = _ellipse_edge(cx, cy, rx, ry, tx, ty)
        # two edge points straddling the tail direction
        ang = math.atan2(ty - cy, tx - cx)
        pts = []
        for da in (-0.35, 0.35):
            a = ang + da
            pts.append(_ellipse_edge(cx, cy, rx, ry,
                                     cx + math.cos(a), cy + math.sin(a)))
        poly = [pts[0], pts[1], (tx, ty)]
        draw.polygon(poly, fill="white", outline="black", width=3)
        draw.ellipse([x0, y0, x1, y1], fill="white")  # hide inner tail edge
    draw.ellipse([x0, y0, x1, y1], outline="black", width=3)
    _center_text(draw, item["text"], font, (x0 + 12, y0 + 10, x1 - 12, y1 - 10))


def _draw_thought(draw, item, font):
    x0, y0, x1, y1 = item["x"], item["y"], item["x"] + item["w"], item["y"] + item["h"]
    cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    bumps = []
    for t in (0.15, 0.35, 0.5, 0.65, 0.85):
        a = math.pi * (1 + t)  # top arc
        bumps.append((cx + math.cos(a) * rx * 0.92, cy + math.sin(a) * ry * 0.92, ry * 0.34))
        a2 = math.pi * (t)     # bottom arc
        bumps.append((cx + math.cos(a2) * rx * 0.92, cy + math.sin(a2) * ry * 0.92, ry * 0.30))
    circles = [(cx, cy, max(rx, ry) * 0.98)] + bumps
    tail = item.get("tail")
    if tail:
        tx, ty = tail
        d = math.hypot(tx - cx, ty - cy)
        for f, r in ((0.55, ry * 0.30), (0.8, ry * 0.20), (1.0, ry * 0.12)):
            circles.append((cx + (tx - cx) * f, cy + (ty - cy) * f, r))
    for (px, py, r) in circles:
        draw.ellipse([px - r, py - r, px + r, py + r], outline="black", width=3)
    for (px, py, r) in circles:
        draw.ellipse([px - r, py - r, px + r, py + r], fill="white")
    _center_text(draw, item["text"], font, (x0 + 16, y0 + 12, x1 - 16, y1 - 12))


def _draw_caption(draw, item, font):
    x0, y0, x1, y1 = item["x"], item["y"], item["x"] + item["w"], item["y"] + item["h"]
    draw.rectangle([x0, y0, x1, y1], fill="white")
    if item.get("border", True):
        draw.rectangle([x0, y0, x1, y1], outline="black", width=2)
    _center_text(draw, item["text"], font, (x0 + 10, y0 + 6, x1 - 10, y1 - 6))


def _draw_sfx(page: Image.Image, item):
    size = item.get("font_size", 100)
    font = _font(size)
    text = item["text"]
    tmp = Image.new("RGBA", (8, 8))
    tdraw = ImageDraw.Draw(tmp)
    tw = int(tdraw.textlength(text, font=font)) + 8
    th = int(size * 1.4) + 8
    shear = int(size * 0.25)  # italic slant
    layer = Image.new("RGBA", (tw + shear, th), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    fill = item.get("fill", "#FFD400")
    # heavy outline: 8-direction black pass
    for dx in (-3, 0, 3):
        for dy in (-3, 0, 3):
            ld.text((shear + 4 + dx, 4 + dy), text, font=font, fill=(0, 0, 0, 255))
    ld.text((shear + 4, 4), text, font=font, fill=fill + "FF" if len(fill) == 7 else fill)
    # italic shear
    layer = layer.transform(layer.size, Image.AFFINE, (1, -0.22, 0, 0, 1, 0),
                            resample=Image.BICUBIC)
    rotate = item.get("rotate", 0)
    if rotate:
        layer = layer.rotate(-rotate, resample=Image.BICUBIC, expand=True)
    x, y = item.get("x", 0), item.get("y", 0)
    page.alpha_composite(layer, (x, y))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-i", "--input", required=True, help="page image")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--spec", required=True, help="text spec JSON (see module docstring)")
    args = p.parse_args()

    try:
        with open(args.spec) as f:
            spec = json.load(f)
        items = spec.get("items", [])
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"spec: {exc}"}))
        return 1

    page = Image.open(args.input).convert("RGBA")
    draw = ImageDraw.Draw(page)
    pw, ph = page.size
    done = []
    for i, item in enumerate(items):
        kind = item.get("kind", "speech")
        size = item.get("font_size", 30)
        font = _font(size)
        # clamp box to page bounds (warn via result)
        if kind in ("speech", "thought", "caption"):
            if item["x"] < 0 or item["y"] < 0 or item["x"] + item["w"] > pw or item["y"] + item["h"] > ph:
                print(json.dumps({"ok": False,
                                  "error": f"item {i} ({kind}) out of page bounds {pw}x{ph}"}))
                return 1
        if kind == "speech":
            _draw_speech(draw, item, font)
        elif kind == "thought":
            _draw_thought(draw, item, font)
        elif kind == "caption":
            _draw_caption(draw, item, font)
        elif kind == "sfx":
            _draw_sfx(page, item)
        else:
            print(json.dumps({"ok": False, "error": f"item {i}: unknown kind {kind!r}"}))
            return 1
        done.append(kind)

    page.convert("RGB").save(args.output)
    print(json.dumps({"ok": True, "output": args.output, "items": len(done), "kinds": done}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

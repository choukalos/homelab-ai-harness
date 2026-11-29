#!/usr/bin/env python3
"""meme_make.py — deterministic meme text overlay (PIL only, no GPU).

Modes:
  classic  Top/bottom caption in the classic meme style (bold white text,
           black outline, auto-sized to the image width). The stock
           substitute for Impact is DejaVuSans-Bold; pass --font for a real
           Impact .ttf if you have one.
  caption  Single caption with an optional translucent background box —
           for AI-scene memes (media_generate_image art + this overlay).

Text is ALWAYS overlaid deterministically — never asked of the image model
(generative lettering is warped; this is exact).

Examples:
  meme_make.py classic -i dog.png -o meme.png --top "WHEN THE BUILD PASSES" --bottom "ON THE FIRST TRY"
  meme_make.py caption -i scene.png -o scene_meme.png --text "this is fine" --position bottom --bg 0.5
"""

import argparse
import json
import sys
import time

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    print(json.dumps({"ok": False, "error": "Pillow not installed — pip3 install --user pillow"}))
    sys.exit(2)

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]


def _font(size: int, path: str | None) -> ImageFont.FreeTypeFont:
    for p in ([path] if path else FONT_CANDIDATES):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    raise RuntimeError(f"no usable bold font (tried {path or FONT_CANDIDATES})")


def _fit(text: str, width: int, max_size: int, font_path: str | None) -> ImageFont.FreeTypeFont:
    """Largest font that fits `text` on one line within `width` px."""
    size = max_size
    while size > 10:
        f = _font(size, font_path)
        bbox = f.getbbox(text)
        if bbox[2] - bbox[0] <= width * 0.92:
            return f
        size -= 2
    return _font(10, font_path)


def _draw_outlined(draw, xy, text, font, fill=(255, 255, 255, 255),
                   outline=(0, 0, 0, 255), width=3):
    x, y = xy
    for dx in range(-width, width + 1):
        for dy in range(-width, width + 1):
            if dx * dx + dy * dy <= width * width:
                draw.text((x + dx, y + dy), text, font=font, fill=outline, anchor="mm")
    draw.text((x, y), text, font=font, fill=fill, anchor="mm")


def _do_classic(args) -> dict:
    img = Image.open(args.input).convert("RGB")
    w, h = img.size
    d = ImageDraw.Draw(img, "RGBA")
    max_size = max(16, h // 8)
    results = {}
    if args.top:
        f = _fit(args.top, w, max_size, args.font)
        bbox = f.getbbox(args.top)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        _draw_outlined(d, (w // 2, int(th * 0.6) + 4), args.top, f,
                       width=max(2, int(max_size / 12)))
        results["top"] = {"text": args.top, "font_size": f.size}
    if args.bottom:
        f = _fit(args.bottom, w, max_size, args.font)
        bbox = f.getbbox(args.bottom)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        _draw_outlined(d, (w // 2, h - int(th * 0.6) - 4), args.bottom, f,
                       width=max(2, int(max_size / 12)))
        results["bottom"] = {"text": args.bottom, "font_size": f.size}
    img.save(args.output)
    return {"mode": "classic", "input": args.input, "output": args.output,
            "size": [w, h], "texts": results}


def _do_caption(args) -> dict:
    img = Image.open(args.input).convert("RGBA")
    w, h = img.size
    d = ImageDraw.Draw(img, "RGBA")
    max_size = max(16, min(w, h) // 10)
    f = _fit(args.text, w, max_size, args.font)
    bbox = f.getbbox(args.text)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad = max(6, int(th * 0.35))
    if args.position == "top":
        cy = int(th * 0.5) + pad
    elif args.position == "center":
        cy = h // 2
    else:  # bottom
        cy = h - int(th * 0.5) - pad
    cx = w // 2
    if args.bg > 0:
        box = (cx - tw // 2 - pad, cy - th // 2 - pad // 2,
               cx + tw // 2 + pad, cy + th // 2 + pad // 2)
        d.rounded_rectangle(box, radius=pad // 2,
                            fill=(0, 0, 0, int(args.bg * 255)))
    d.text((cx, cy), args.text, font=f, fill=(255, 255, 255, 255), anchor="mm")
    img.convert("RGB").save(args.output)
    return {"mode": "caption", "input": args.input, "output": args.output,
            "size": [w, h], "text": args.text, "position": args.position,
            "font_size": f.size}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="mode", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-i", "--input", required=True)
    common.add_argument("-o", "--output", required=True)
    common.add_argument("--font", help="path to a .ttf (e.g. Impact); default auto-detects a bold sans")

    pc = sub.add_parser("classic", parents=[common], help="top/bottom meme captions")
    pc.add_argument("--top", default="")
    pc.add_argument("--bottom", default="")
    pc.set_defaults(func=_do_classic)

    pk = sub.add_parser("caption", parents=[common], help="single caption (AI-scene memes)")
    pk.add_argument("--text", required=True)
    pk.add_argument("--position", default="bottom", choices=["top", "center", "bottom"])
    pk.add_argument("--bg", type=float, default=0.0, help="background box opacity 0..1 (0 = none)")
    pk.set_defaults(func=_do_caption)

    args = p.parse_args()
    if args.mode == "classic" and not (args.top or args.bottom):
        print(json.dumps({"ok": False, "error": "classic needs --top and/or --bottom"}))
        return 1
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

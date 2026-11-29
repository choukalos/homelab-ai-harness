#!/usr/bin/env python3
"""test_comic_tools.py — synthetic-image tests for the comic-book local core.

Generates placeholder panels (no GPU), exercises comic_style / comic_page /
comic_text, and asserts on output properties. Run:  python3 tests/test_comic_tools.py
Exits non-zero on any failure.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import statistics

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
PY = sys.executable

PASS, FAIL = [], []


def run(name, cmd, check_fn):
    t0 = time.time()
    proc = subprocess.run([PY, cmd[0]] + cmd[1:], capture_output=True, text=True)
    elapsed = time.time() - t0
    try:
        result = json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception:
        result = {"ok": False, "error": f"no JSON result. stdout={proc.stdout[-300:]!r} stderr={proc.stderr[-300:]!r}"}
    ok = proc.returncode == 0 and result.get("ok") is True
    if ok:
        try:
            check_fn(result)
        except AssertionError as exc:
            ok = False
            result["check_failed"] = str(exc)
    (PASS if ok else FAIL).append(name)
    print(f"{'PASS' if ok else 'FAIL'} {name} ({elapsed:.1f}s)"
          + ("" if ok else " " + json.dumps(result)[:400]))


def make_panels(tmp, n=4, size=(800, 600)):
    paths = []
    for i in range(n):
        img = Image.new("RGB", size, (30 + i * 40, 120 + i * 20, 200 - i * 30))
        d = ImageDraw.Draw(img)
        d.ellipse([size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4],
                  fill=(255 - i * 50, 200, 100 + i * 30))
        d.rectangle([0, 0, size[0] // 3, size[1] // 2], fill=(20, 20, 20 + i * 40))
        d.line([0, size[1] // 2, size[0], size[1] // 3], fill=(255, 255, 0), width=8)
        # paper-white region (bottom-right) so the white-preservation check
        # has something to verify
        d.rectangle([size[0] // 2, size[1] // 2, size[0], size[1]], fill=(255, 255, 255))
        p = os.path.join(tmp, f"panel{i}.png")
        img.save(p)
        paths.append(p)
    return paths


def check_cmyk(result):
    out = result["output"]
    im = Image.open(out)
    assert im.size == (800, 600), f"size {im.size}"
    assert os.path.exists(os.path.join(os.path.dirname(out), "ink_k.png")), "no K layer"
    # antialiased dot edges make raw pixel counts high — the meaningful check
    # is that dot density encodes the source color: a strong blur of the
    # halftone output must approximate the source image.
    from PIL import ImageFilter
    src = Image.open(result["input"]).filter(ImageFilter.GaussianBlur(20)).convert("RGB")
    outb = im.filter(ImageFilter.GaussianBlur(20)).convert("RGB")
    diff = sum(abs(a[i] - b[i]) for a, b in zip(src.getdata(), outb.getdata())
               for i in range(3)) / (800 * 600 * 3)
    assert diff < 50, f"halftone does not reconstruct source (mean channel diff {diff:.1f})"
    # paper-white preservation: the output's white fraction (whole image)
    # must match the source's — halftone must not eat or create paper white
    def white_frac(p):
        px = list(Image.open(p).convert("RGB").get_flattened_data())
        return sum(1 for c in px if min(c) > 200) / len(px)
    ws, wo = white_frac(result["input"]), white_frac(out)
    assert ws > 0.1, f"test panel has no white region ({ws:.2f})"
    assert abs(wo - ws) < 0.1, f"paper white not preserved (src {ws:.2f} vs out {wo:.2f})"


def check_manga(result):
    im = Image.open(result["output"]).convert("RGB")
    assert im.size == (800, 600), f"size {im.size}"
    px = list(im.getdata())[:20000]
    diff = max(abs(c[0] - c[1]) + abs(c[1] - c[2]) for c in px)
    assert diff < 30, f"not grayscale: {diff}"
    g = Image.open(result["output"]).convert("L")
    std = statistics.pstdev(list(g.crop((100, 100, 400, 400)).getdata()))
    assert std > 20, f"no dot texture (std {std})"


def check_manga_lines(result):
    colors = Image.open(result["output"]).convert("L").getcolors()
    assert colors is not None and len(colors) == 2, f"not 1-bit: {len(colors or [])} colors"


def check_page(result):
    im = Image.open(result["output"])
    assert im.size == (1650 + 76, 2550 + 76), f"US page size {im.size}"
    lj = json.load(open(result["layout_json"]))
    assert len(lj["panels"]) == 4, f"{len(lj['panels'])} panels"
    for p in lj["panels"]:
        assert 0 <= p["x"] and p["x"] + p["w"] <= 1726, f"panel x out of bounds: {p}"
        assert 0 <= p["y"] and p["y"] + p["h"] <= 2626, f"panel y out of bounds: {p}"


def check_splash(result):
    im = Image.open(result["output"])
    assert im.size == (1988 + 76, 3075 + 76), f"GN splash size {im.size}"


def check_text(result, page_path):
    a = Image.open(page_path).convert("RGB")
    b = Image.open(result["output"]).convert("RGB")
    assert a.size == b.size, "size changed"
    diff = sum(1 for pa, pb in zip(a.getdata(), b.getdata()) if pa != pb)
    assert diff > 5000, f"too few pixels changed: {diff}"


def check_gn(result):
    im = Image.open(result["output"]).convert("RGB")
    sample = list(im.getdata())[:5000]
    rmean = sum(c[0] for c in sample) / len(sample)
    bmean = sum(c[2] for c in sample) / len(sample)
    assert rmean > bmean, f"warm grade not warmer: r={rmean} b={bmean}"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        panels = make_panels(tmp)
        S = os.path.join(SCRIPTS, "comic_style.py")
        P = os.path.join(SCRIPTS, "comic_page.py")
        T = os.path.join(SCRIPTS, "comic_text.py")

        out = os.path.join(tmp, "cmyk.png")
        run("t1_cmyk", [S, "cmyk", "-i", panels[0], "-o", out,
                        "--ink-layers", os.path.join(tmp, "ink")], check_cmyk)

        out = os.path.join(tmp, "manga.png")
        run("t2_manga", [S, "manga", "-i", panels[1], "-o", out], check_manga)
        out = os.path.join(tmp, "manga_lines.png")
        run("t2b_manga_lines", [S, "manga", "-i", panels[1], "-o", out,
                                "--lines-only"], check_manga_lines)

        page = os.path.join(tmp, "page.png")
        layout = os.path.join(tmp, "layout.json")
        run("t3_page", [P, "-o", page, "--format", "us", "--panels", *panels,
                        "--layout-json", layout], check_page)
        splash = os.path.join(tmp, "page_splash.png")
        run("t3b_page_splash", [P, "-o", splash, "--format", "gn",
                                "--panels", panels[0]], check_splash)

        spec = os.path.join(tmp, "spec.json")
        json.dump({"items": [
            {"kind": "speech", "text": "Watch out for the falling piano!",
             "x": 100, "y": 100, "w": 460, "h": 180, "tail": [330, 500], "font_size": 28},
            {"kind": "thought", "text": "This is going to be a long day.",
             "x": 900, "y": 120, "w": 420, "h": 170, "tail": [820, 480]},
            {"kind": "caption", "text": "New York, 1985.", "x": 60, "y": 2300,
             "w": 520, "h": 100},
            {"kind": "sfx", "text": "KRAKOOM!", "x": 500, "y": 1500, "font_size": 110,
             "fill": "#FFD400", "rotate": -8},
        ]}, open(spec, "w"))
        out = os.path.join(tmp, "page_text.png")
        run("t4_text", [T, "-i", page, "-o", out, "--spec", spec],
            lambda r: check_text(r, page))
        bad = os.path.join(tmp, "spec_bad.json")
        json.dump({"items": [{"kind": "speech", "text": "x", "x": -500, "y": 0,
                              "w": 100, "h": 100}]}, open(bad, "w"))
        proc = subprocess.run([PY, T, "-i", page, "-o", os.path.join(tmp, "never.png"),
                               "--spec", bad], capture_output=True, text=True)
        ok = proc.returncode != 0 and "bounds" in proc.stdout
        (PASS if ok else FAIL).append("t4b_text_bounds")
        print(f"{'PASS' if ok else 'FAIL'} t4b_text_bounds"
              + ("" if ok else f" {proc.stdout[:150]}"))

        out = os.path.join(tmp, "gn.png")
        # neutral panel so the warm-grade assertion (r > b) is meaningful
        neutral = os.path.join(tmp, "neutral.png")
        nimg = Image.new("RGB", (800, 600), (128, 128, 128))
        nd = ImageDraw.Draw(nimg)
        nd.ellipse([200, 150, 600, 450], fill=(180, 180, 180))
        nd.rectangle([50, 400, 350, 550], fill=(90, 90, 90))
        nimg.save(neutral)
        run("t5_gn", [S, "gn", "-i", neutral, "-o", out, "--grade", "warm"],
            check_gn)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("failed:", ", ".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

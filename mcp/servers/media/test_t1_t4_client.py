#!/usr/bin/env python3
"""T1–T4 client-layer acceptance — live test against matrix :8189.

Exercises the NEW mcp_media client methods end-to-end (matrix-side pipeline
behavior was committed in media-pipeline 982427a + verified by matrix; this
verifies the thor client layer + the live service):

  T1 montage_image:   4 local PNGs -> 2x2 labeled grid (auto-upload per entry)
                      + 1-image clean error
  T2 upscale_image:   1280x720 local PNG -> a2 @1080 (longest side, aspect
                      preserved) + bad-pipeline clean error
  T3 separate_stems:  30 s generated song -> vocals/accompaniment (+six_stems
                      variant) + bad-model clean error
  T4 music cap:       /health music_max_duration_s == 240; duration=300 ->
                      clean 400 naming the cap; duration=240 -> ~240 s file
                      (THE audit the handoff left unrun); duration=30 -> ~30 s

Run:  python3 test_t1_t4_client.py [pipeline_url]
Default URL: http://192.168.4.55:8189
GPU cost: ~1 a2 upscale (~1 min) + 2x30 s music (~2 min) + 2 stem jobs on 30 s
audio (~2-4 min) + one 240 s ACE-Step generation (several min).
"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import media_pipeline_client as m  # noqa: E402

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None

URL = sys.argv[1] if len(sys.argv) > 1 else "http://192.168.4.55:8189"
p = m.MediaPipelineClient(URL)
ok = 0
fail = 0
TMP = tempfile.mkdtemp(prefix="t1t4_")
CLIENT = "thor-verify/t1t4"


def check(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name} {detail}")
    else:
        fail += 1
        print(f"  FAIL {name} {detail}")


def expect_error(name, fn, needle):
    try:
        fn()
        check(name, False, "expected an error, got success")
    except Exception as exc:
        check(name, needle.lower() in str(exc).lower(), f"({str(exc)[:120]})")


def make_panels(n=4, size=(1280, 720)):
    if Image is None:
        raise SystemExit("Pillow required: pip3 install --user pillow")
    paths = []
    for i in range(n):
        img = Image.new("RGB", size, (40 + i * 50, 120 + i * 20, 200 - i * 30))
        d = ImageDraw.Draw(img)
        d.ellipse([size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4],
                  fill=(255 - i * 50, 200, 100 + i * 30))
        d.rectangle([0, 0, size[0] // 3, size[1] // 2], fill=(20, 20, 20 + i * 40))
        d.text((20, 20), f"panel {i}", fill=(255, 255, 0))
        path = os.path.join(TMP, f"panel{i}.png")
        img.save(path)
        paths.append(path)
    return paths


print(f"== T1–T4 client acceptance vs {URL} ==")
t0 = time.time()

# ---- health / cap surface -------------------------------------------------
h = p.health()
check("T4 health music_max_duration_s", h.get("music_max_duration_s") == 240,
      f"(got {h.get('music_max_duration_s')})")
feats = h.get("features", [])
check("T4 health features", all(f in feats for f in
                                ("montage-image", "upscale-image", "separate-stems")),
      f"({feats[-4:]})")

# ---- T1 montage_image -----------------------------------------------------
print("\n-- T1 montage_image --")
panels = make_panels(4)
t = time.time()
res = p.montage_image(panels, client=CLIENT)
check("T1 grid result", isinstance(res, dict) and res.get("cells") == 4
      and res.get("grid") == "2x2" and res.get("image"), f"({time.time()-t:.0f}s) {res}")
if res.get("image"):
    info = p.info(res["image"])
    # gutter is added per cell (right + bottom), per the matrix-verified
    # two-cell result (968x274 = 2x480 + 2x4, 270 + 4)
    check("T1 grid dims", info.get("width") == 480 * 2 + 4 * 2
          and info.get("height") == 270 * 2 + 4 * 2,
          f"(got {info.get('width')}x{info.get('height')})")
expect_error("T1 1-image error", lambda: p.montage_image([panels[0]], client=CLIENT),
             "2..36")

# ---- T2 upscale_image -----------------------------------------------------
print("\n-- T2 upscale_image --")
t = time.time()
res = p.upscale_image(panels[0], pipeline="a2", resolution=1080, client=CLIENT)
check("T2 upscale result", isinstance(res, dict) and res.get("image")
      and res.get("width") and res.get("height"), f"({time.time()-t:.0f}s) {res}")
if res.get("image"):
    longest = max(res["width"], res["height"])
    aspect_in = 1280 / 720
    aspect_out = res["width"] / res["height"] if res["height"] else 0
    check("T2 longest side >= 1080", longest >= 1080, f"(got {res['width']}x{res['height']})")
    check("T2 aspect preserved", abs(aspect_out - aspect_in) / aspect_in < 0.03,
          f"(in {aspect_in:.3f} out {aspect_out:.3f})")
expect_error("T2 bad pipeline error",
             lambda: p.upscale_image(panels[0], pipeline="x", client=CLIENT),
             "a2")

# ---- T3 separate_stems (needs a short song first) --------------------------
print("\n-- T3 separate_stems --")
t = time.time()
song30 = p.generate_music("upbeat indie folk, acoustic guitar, warm male vocal",
                          duration=30, client=CLIENT + "/song30")
check("T3 prereq 30s song", isinstance(song30, str) and song30.startswith("/"),
      f"({time.time()-t:.0f}s) {song30}")
if isinstance(song30, str):
    info30 = p.info(song30)
    check("T4 audit 30s honored", abs(info30.get("duration_s", 0) - 30) <= 1.5,
          f"(got {info30.get('duration_s')}s)")
    t = time.time()
    res = p.separate_stems(song30, client=CLIENT + "/stems2")
    check("T3 two-stem result", isinstance(res, dict) and res.get("vocals")
          and res.get("accompaniment"), f"({time.time()-t:.0f}s) {res}")
    if res.get("vocals"):
        vi = p.info(res["vocals"])
        check("T3 vocals duration ~30s", abs(vi.get("duration_s", 0) - 30) <= 2,
              f"(got {vi.get('duration_s')}s)")
    t = time.time()
    res6 = p.separate_stems(song30, six_stems=True, client=CLIENT + "/stems6")
    check("T3 six-stem result", isinstance(res6, dict) and all(
        k in res6 for k in ("vocals", "drums", "bass", "other")),
        f"({time.time()-t:.0f}s) {res6}")
expect_error("T3 bad model error",
             lambda: p.separate_stems(song30, model="bogus", client=CLIENT),
             "htdemucs")

# ---- T4 duration cap: the audit -------------------------------------------
print("\n-- T4 ACE-Step duration audit --")
expect_error("T4 300s rejected",
             lambda: p.generate_music("test", duration=300, client=CLIENT + "/cap"),
             "exceeds")
t = time.time()
print("  submitting 240s generation (the long pole) ...", flush=True)
song240 = p.generate_music("melodic electronic, synth arps, soft drums, female vocal, "
                           "build and release dynamics", duration=240,
                           client=CLIENT + "/audit240")
elapsed = time.time() - t
check("T4 240s accepted", isinstance(song240, str) and song240.startswith("/"),
      f"({elapsed:.0f}s queue+gen) {song240}")
if isinstance(song240, str):
    i240 = p.info(song240)
    check("T4 audit 240s honored", abs(i240.get("duration_s", 0) - 240) <= 3,
          f"(got {i240.get('duration_s')}s, gen took {elapsed:.0f}s)")

print(f"\n== {ok} passed, {fail} failed ({time.time()-t0:.0f}s total) ==")
sys.exit(1 if fail else 0)

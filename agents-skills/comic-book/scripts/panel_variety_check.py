#!/usr/bin/env python3
"""panel_variety_check.py — deterministic page/panel variety QC for the comic-book skill.

Catches the failure class that got the M1 "static saints comic" rejected
(2026-11-30): near-identical CONSECUTIVE pages (P3/P4 — face close-up + chip,
running, edge-hang) while the visually distinct P1 (setup cityscape) and P5
(bright cathedral ending) must NOT be flagged. Deterministic, stdlib + PIL
only, no GPU — runs locally on the composed pages or the per-panel art.

Scope (calibrated to the failure class "near-identical consecutive pages"):
  --pages:        adjacent pages in the order given (pass them in reading
                  order: P1 P2 ... P5).
  --panels-dir:   (a) within each page group, all panel pairs;
                  (b) between adjacent page groups (P1xP2, P2xP3, ...),
                  all cross-panel pairs.
  Non-adjacent pages (e.g. P1 vs P5) are never compared: the P1/P5
  setup-vs-ending pair is distinct by design and out of scope for the
  repetition check. (This scope is REQUIRED for the proof to hold: on the
  M1 artifact the P1-1 vs P5-3 panel pair measures cosine 0.8102 / hamming
  19 and dominates every P3-x/P4-x pair on both signals, so an all-pairs
  scope would flag P1/P5 for any threshold that catches P3/P4.)

Signals (per spec):
  - cosine: downscale to grayscale 128x128, flatten (16384-dim), L2-normalize,
    cosine similarity.
  - dHash: downscale to 9x8 grayscale, bit per row = gray(x) > gray(x+1)
    (64-bit perceptual hash), Hamming distance 0..64.
  - FLAG = cosine > COSINE_T AND hamming < HAMMING_T.

Thresholds:
  The spec baseline for literal pixel near-duplicates is cosine > 0.93 AND
  hamming < 10 (still available via --cosine-threshold/--hamming-threshold).
  On the M1 artifact the P3/P4 repetition is beat-level, not pixel-level:
  page P3 vs P4 measures cosine 0.5723 / hamming 28 and the closest P3-x/P4-x
  panel pair measures 0.6950 / 25. The gate values below were calibrated on
  the rejected artifact (per the task's "tune thresholds until both hold"):
    pages:   cosine > 0.52 AND hamming < 30  -> flags exactly P3/P4
    panels:  cosine > 0.60 AND hamming < 26  -> flags the P3/P4 panel pairs,
            the genuinely similar P4/P5-4 face/chip close-ups, and the
            within-page near-duplicates (e.g. P2-4/P2-5, cosine 0.9693).

Inputs (either or both):
  --pages P1.png P2.png ...        composed pages (label = basename stem)
  --panels-dir DIR                 dir of P1..P5 subdirs of panel PNGs
                                   (label = panel stem, e.g. P3-2; group =
                                   the stem minus the trailing -<n>)

Output (stdout): {"flagged_pairs": [[a, b, cosine, hamming], ...],
                  "verdict": "PASS"|"FAIL"}
Exit: 0 = PASS (no flagged pair), 1 = FAIL (at least one flagged pair),
2 = usage/IO error. Per-pair detail goes to stderr.
"""
import argparse
import glob
import json
import math
import os
import re
import sys

# Calibrated gate values (see module docstring). Spec baseline for literal
# pixel near-duplicates: cosine 0.93 / hamming 10.
COSINE_T_PAGES = 0.52
HAMMING_T_PAGES = 30
COSINE_T_PANELS = 0.60
HAMMING_T_PANELS = 26
VEC_SIZE = (128, 128)
DHASH_SIZE = (9, 8)


def log(msg):
    print(f"[panel_variety] {msg}", file=sys.stderr)


def die(msg, code=2):
    print(f"[panel_variety] ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def load_vector(path):
    """Grayscale 128x128, flattened, L2-normalized (list of floats)."""
    from PIL import Image
    try:
        with Image.open(path) as im:
            raw = im.convert("L").resize(VEC_SIZE, Image.LANCZOS).tobytes()
    except Exception as e:
        die(f"cannot read image {path}: {e}")
    vec = [float(b) for b in raw]
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return vec  # all-black: cosine 0 vs anything (no false flag)
    return [v / norm for v in vec]


def load_dhash(path):
    """dHash 9x8 -> 64-bit int (per row: bit = gray(x) > gray(x+1))."""
    from PIL import Image
    try:
        with Image.open(path) as im:
            raw = im.convert("L").resize(DHASH_SIZE, Image.LANCZOS).tobytes()
    except Exception as e:
        die(f"cannot read image {path}: {e}")
    h = 0
    for r in range(8):
        row = raw[r * 9:(r + 1) * 9]
        for c in range(8):
            h = (h << 1) | (1 if row[c] > row[c + 1] else 0)
    return h


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b))  # inputs are L2-normalized


def hamming(a, b):
    return (a ^ b).bit_count()


def feats_of(items):
    return [(label, load_vector(path), load_dhash(path)) for label, path in items]


def eval_pair(feats, i, j, ct, ht, tag):
    """Score one pair; log to stderr; return flagged entry or None."""
    la, va, ha = feats[i]
    lb, vb, hb = feats[j]
    cos = cosine(va, vb)
    ham = hamming(ha, hb)
    if cos > ct and ham < ht:
        log(f"{tag}: FLAG {la} vs {lb} — cosine {cos:.4f} > {ct}, "
            f"hamming {ham} < {ht}")
        return [la, lb, round(cos, 4), ham]
    log(f"{tag}: ok   {la} vs {lb} — cosine {cos:.4f}, hamming {ham}")
    return None


def collect_pages(paths):
    items = []
    for p in paths:
        if not os.path.isfile(p):
            die(f"page not found: {p}")
        label = os.path.splitext(os.path.basename(p))[0]
        items.append((label, p))
    return items


def group_key(g):
    m = re.match(r"^(.*?)(\d+)$", g)
    return (0, m.group(1), int(m.group(2))) if m else (1, g, 0)


def collect_panels(dirpath):
    """Dir of page-group subdirs of panel PNGs -> list of groups (sorted).

    Each group is a list of (label, path) sorted by panel label.
    """
    if not os.path.isdir(dirpath):
        die(f"panels dir not found: {dirpath}")
    groups = {}
    for sub in os.listdir(dirpath):
        subd = os.path.join(dirpath, sub)
        if not os.path.isdir(subd):
            continue
        for p in glob.glob(os.path.join(subd, "*.png")):
            label = os.path.splitext(os.path.basename(p))[0]
            groups.setdefault(sub, []).append((label, p))
    if not groups:
        die(f"no panel PNGs found under {dirpath}")
    ordered = []
    for g in sorted(groups, key=group_key):
        items = sorted(groups[g], key=lambda t: t[0])
        ordered.append(items)
    return ordered


def check_pages(items, ct, ht):
    """Adjacent pages in the given (reading) order."""
    if len(items) < 2:
        log("pages: fewer than 2 pages — nothing to compare")
        return []
    feats = feats_of(items)
    flagged = []
    for i in range(len(feats) - 1):
        entry = eval_pair(feats, i, i + 1, ct, ht, "pages")
        if entry:
            flagged.append(entry)
    return flagged


def check_panels(groups, ct, ht):
    """Within-group pairs + all cross pairs between adjacent groups."""
    total = sum(len(g) for g in groups)
    if total < 2:
        log("panels: fewer than 2 panels — nothing to compare")
        return []
    # flatten with per-group offsets
    feats = []
    offsets = []
    for g in groups:
        offsets.append(len(feats))
        feats.extend(g)
    f = feats_of(feats)
    flagged = []
    # (a) within each group
    for gi, g in enumerate(groups):
        off = offsets[gi]
        for i in range(len(g)):
            for j in range(i + 1, len(g)):
                entry = eval_pair(f, off + i, off + j, ct, ht, "panels")
                if entry:
                    flagged.append(entry)
    # (b) cross pairs between adjacent groups
    for gi in range(len(groups) - 1):
        off_a, off_b = offsets[gi], offsets[gi + 1]
        for i in range(len(groups[gi])):
            for j in range(len(groups[gi + 1])):
                entry = eval_pair(f, off_a + i, off_b + j, ct, ht, "panels")
                if entry:
                    flagged.append(entry)
    return flagged


def main():
    ap = argparse.ArgumentParser(
        description="Deterministic comic page/panel variety check "
                    "(consecutive-page scope; FLAG = cosine > T AND dHash "
                    "hamming < H; calibrated gates: pages 0.52/30, "
                    "panels 0.60/26; spec baseline 0.93/10).")
    ap.add_argument("--pages", nargs="*", default=[], metavar="PNG",
                    help="composed page PNGs in reading order "
                         "(P1.png P2.png ... P5.png)")
    ap.add_argument("--panels-dir", default=None, metavar="DIR",
                    help="dir containing P1..P5 subdirs of panel PNGs")
    ap.add_argument("--cosine-threshold", type=float, default=None,
                    help="flag when cosine similarity exceeds this "
                         "(default: 0.52 for pages, 0.60 for panels; "
                         "spec baseline 0.93)")
    ap.add_argument("--hamming-threshold", type=int, default=None,
                    help="flag when dHash Hamming distance is below this "
                         "(default: 30 for pages, 26 for panels; "
                         "spec baseline 10)")
    args = ap.parse_args()

    if not args.pages and not args.panels_dir:
        ap.error("provide --pages and/or --panels-dir")

    flagged = []
    if args.pages:
        ct = (args.cosine_threshold if args.cosine_threshold is not None
              else COSINE_T_PAGES)
        ht = (args.hamming_threshold if args.hamming_threshold is not None
              else HAMMING_T_PAGES)
        flagged += check_pages(collect_pages(args.pages), ct, ht)
    if args.panels_dir:
        ct = (args.cosine_threshold if args.cosine_threshold is not None
              else COSINE_T_PANELS)
        ht = (args.hamming_threshold if args.hamming_threshold is not None
              else HAMMING_T_PANELS)
        flagged += check_panels(collect_panels(args.panels_dir), ct, ht)

    verdict = "FAIL" if flagged else "PASS"
    print(json.dumps({"flagged_pairs": flagged, "verdict": verdict}))
    log(f"verdict: {verdict} ({len(flagged)} flagged pair(s))")
    sys.exit(1 if flagged else 0)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""final_qc_check.py — deterministic final-video QC for the media-film skill (P6).

Catches the two failure classes that got the M3 "static saints action" cut
rejected (2026-11-30): a near-black final ~2 s tail, and a duration that
drifted from plan. Everything here is deterministic (ffmpeg-on-matrix +
PIL mean luminance) — no LLM in the loop. The 9-cell montage grid is still
produced for the agent's vision pass (composition / action framing, e.g.
"last shot's action squeezed into the top-left corner" — not machine-checkable).

Checks (top-level booleans: true = PASS = no defect):
  black_head   first frame mean luminance >= NEAR_BLACK_MEAN
  black_tail   last frame AND the frame at duration-1.5 s both >= NEAR_BLACK_MEAN
  duration_ok  |actual - --expected-duration| <= 10% (skipped = pass when absent)

Matrix usage — ffmpeg-only endpoints only (safe to run while generative GPU
jobs are in flight; NEVER submit /shots /images /music /audio):
  POST /upload         sync file copy of the thor-local input -> media_jobs/uploads
  POST /montage        job, n=9 label=true -> grid PNG + timestamps
  POST /extract_frame  job, positions=[first,last] + time=dur-1.5
  GET  /jobs/{id}      poll to terminal
  GET  /files/{name}   fetch artifacts (name relative to media_jobs/)

Duration discovery: the pipeline clamps the last even-spaced frame 100 ms
before the end (README clamp note), so actual duration = montage
timestamps[-1] + 0.1.

Stdlib + PIL only. Exit code 1 on any FAIL, 0 on all-pass.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

NEAR_BLACK_MEAN = 12.0  # 0..255 scale, i.e. 12/255 of full scale
TAIL_PROBE_S = 1.5      # probe point inside the final ~2 s window
CLAMP_S = 0.1           # pipeline clamps the last frame 100 ms before the end
DUR_TOL = 0.10          # duration tolerance (fraction of expected)
POLL_S = 4.0
JOB_TIMEOUT_S = 900.0
HTTP_TRIES = 4

BASE_JOB_DIR_MARKER = "media_jobs/"


def log(msg):
    print(f"[final_qc] {msg}", file=sys.stderr)


class QCFatal(Exception):
    pass


# --------------------------------------------------------------------- HTTP
def _request(method, url, data=None, headers=None, timeout=120):
    req = urllib.request.Request(url, data=data, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def http(method, url, data=None, headers=None, timeout=120):
    """Retry wrapper (media-film R2 pattern): 4 attempts on transport / 5xx.
    503 queue-full -> sleep retry_after_seconds and retry (stop-spin rule:
    we only ever have 3 small ffmpeg jobs in flight). 4xx -> QCFatal."""
    last = None
    for i in range(HTTP_TRIES):
        try:
            return _request(method, url, data, headers, timeout)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            if e.code == 503:
                try:
                    ra = json.loads(body).get("retry_after_seconds", 30)
                except Exception:
                    ra = 30
                log(f"503 queue full, retry_after={ra}s (attempt {i+1}/{HTTP_TRIES})")
                time.sleep(min(float(ra), 120))
                last = f"HTTP 503: {body[:300]}"
                continue
            if 500 <= e.code < 600:
                last = f"HTTP {e.code}: {body[:300]}"
                time.sleep(5 * (i + 1))
                continue
            raise QCFatal(f"HTTP {e.code} from {url}: {body[:2000]}")
        except Exception as e:  # URLError / timeout / reset
            last = repr(e)
            time.sleep(5 * (i + 1))
    raise QCFatal(f"{method} {url} failed after {HTTP_TRIES} attempts: {last}")


def http_json(method, url, payload=None, timeout=120):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    _, body = http(method, url, data, headers, timeout)
    return json.loads(body.decode("utf-8", "replace"))


def upload_local(base, path):
    """POST /upload (multipart) -> GPU-host media_jobs path (sync, not a job)."""
    boundary = "----finalqc" + uuid.uuid4().hex
    fname = os.path.basename(path)
    with open(path, "rb") as f:
        fdata = f.read()
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
            f"filename=\"{fname}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
            ).encode() + fdata + f"\r\n--{boundary}--\r\n".encode()
    _, resp = http("POST", base + "/upload", body,
                   {"Content-Type": f"multipart/form-data; boundary={boundary}"},
                   timeout=300)
    out = json.loads(resp.decode("utf-8", "replace"))
    p = out.get("path")
    if not p:
        raise QCFatal(f"/upload returned no path: {out}")
    return p


def submit_job(base, endpoint, payload, client_tag):
    """POST a job endpoint -> job_id (non-blocking submit; we poll ourselves)."""
    payload = dict(payload)
    payload["client"] = client_tag
    out = http_json("POST", base + endpoint, payload)
    jid = out.get("job_id")
    if not jid:
        raise QCFatal(f"POST {endpoint} returned no job_id: {out}")
    log(f"submitted {endpoint} job {jid}")
    return jid


def wait_job(base, jid, timeout=JOB_TIMEOUT_S):
    """Poll GET /jobs/{id} to terminal -> output dict."""
    t0 = time.time()
    while True:
        j = http_json("GET", f"{base}/jobs/{jid}", timeout=30)
        st = j.get("status")
        if st == "done":
            return j.get("output") or {}
        if st in ("error", "timeout", "killed"):
            raise QCFatal(f"job {jid} {st}: {j.get('error')}")
        if time.time() - t0 > timeout:
            raise QCFatal(f"job {jid} still {st} after {timeout:.0f}s")
        time.sleep(POLL_S)


def fetch_file(base, host_path, dest):
    """GET /files/{name} (name relative to media_jobs/) -> write to dest."""
    if BASE_JOB_DIR_MARKER in host_path:
        name = host_path.split(BASE_JOB_DIR_MARKER, 1)[1]
    else:
        name = os.path.basename(host_path)
    url = base + "/files/" + urllib.parse.quote(name)
    _, body = http("GET", url, timeout=120)
    with open(dest, "wb") as f:
        f.write(body)
    log(f"fetched {name} -> {dest}")
    return dest


# --------------------------------------------------------------------- QC
def mean_luminance(png_path):
    """Mean 0..255 luminance via PIL (L channel, exact over raw samples)."""
    from PIL import Image
    with Image.open(png_path) as im:
        raw = im.convert("L").tobytes()
    return sum(raw) / len(raw)


def main():
    ap = argparse.ArgumentParser(
        description="Deterministic final-video QC (black head/tail + duration + montage).")
    ap.add_argument("--video", required=True,
                    help="thor-local video path (auto-uploaded to matrix) or GPU-host path")
    ap.add_argument("--expected-duration", type=float, default=None,
                    help="planned duration in seconds; FAIL if actual differs by more than 10%%")
    ap.add_argument("--matrix", default="http://192.168.4.55:8189",
                    help="media-pipeline base URL (default %(default)s)")
    ap.add_argument("--out", default="/tmp/final_qc",
                    help="local dir for fetched frames + montage (default %(default)s)")
    args = ap.parse_args()

    base = args.matrix.rstrip("/")
    os.makedirs(args.out, exist_ok=True)
    basename = os.path.splitext(os.path.basename(args.video))[0]
    montage_path = os.path.join(args.out, f"{basename}.qc_montage.png")
    head_path = os.path.join(args.out, f"{basename}.qc_head.png")
    last_path = os.path.join(args.out, f"{basename}.qc_last.png")
    tail15_path = os.path.join(args.out, f"{basename}.qc_tail_1p5s.png")

    # 1) input: thor-local file -> /upload; anything else passes through as a
    #    GPU-host path (the pipeline 400s cleanly if it can't resolve it).
    if os.path.isfile(args.video):
        log(f"uploading local video {args.video}")
        source = upload_local(base, args.video)
    else:
        source = args.video
    log(f"source on matrix: {source}")

    checks = []

    def record(name, ok, detail):
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        log(f"{name}: {'PASS' if ok else 'FAIL'} — {detail}")

    # 2) montage n=9 label=true -> grid PNG + timestamps (duration source).
    out_m = wait_job(base, submit_job(base, "/montage",
                                      {"source": source, "n": 9, "label": True},
                                      "media-film/final_qc"))
    ts = out_m.get("timestamps") or []
    if not ts:
        raise QCFatal(f"montage job returned no timestamps: {out_m}")
    actual_dur = round(ts[-1] + CLAMP_S, 3)  # last frame clamped 100 ms before end
    fetch_file(base, out_m["image"], montage_path)

    # 3) frames: first + last (one positions job), then the dur-1.5 s probe.
    out_f = wait_job(base, submit_job(base, "/extract_frame",
                                      {"source": source, "positions": ["first", "last"]},
                                      "media-film/final_qc"))
    frames = out_f.get("frames") or []
    if len(frames) != 2:
        raise QCFatal(f"expected 2 frames from positions job, got {frames}")
    fetch_file(base, frames[0], head_path)
    fetch_file(base, frames[1], last_path)

    tail15_time = max(0.0, actual_dur - TAIL_PROBE_S)
    if tail15_time > 0.0:
        out_t = wait_job(base, submit_job(base, "/extract_frame",
                                          {"source": source, "time": round(tail15_time, 3)},
                                          "media-film/final_qc"))
        tframes = out_t.get("frames") or []
        if not tframes:
            raise QCFatal(f"no frame at t={tail15_time:.3f}: {out_t}")
        fetch_file(base, tframes[0], tail15_path)
        tail15_lum = mean_luminance(tail15_path)
    else:
        tail15_lum = None  # video shorter than the probe window; head/last cover it

    # 4) deterministic checks.
    head_lum = mean_luminance(head_path)
    last_lum = mean_luminance(last_path)

    head_ok = head_lum >= NEAR_BLACK_MEAN
    head_detail = (f"first frame mean luminance {head_lum:.1f}/255 "
                   f">= {NEAR_BLACK_MEAN:.0f} near-black threshold" if head_ok else
                   f"first frame mean luminance {head_lum:.1f}/255 "
                   f"< {NEAR_BLACK_MEAN:.0f} near-black threshold")
    record("black_head", head_ok, head_detail)

    if tail15_lum is None:
        tail_ok = last_lum >= NEAR_BLACK_MEAN
        tail_detail = (f"video shorter than {TAIL_PROBE_S}s — last frame mean "
                       f"{last_lum:.1f}/255 only")
    else:
        tail_ok = (last_lum >= NEAR_BLACK_MEAN) and (tail15_lum >= NEAR_BLACK_MEAN)
        tail_detail = (f"last frame mean {last_lum:.1f}/255, frame at "
                       f"{tail15_time:.2f}s mean {tail15_lum:.1f}/255 "
                       f"(near-black < {NEAR_BLACK_MEAN:.0f})")
    if not tail_ok:
        tail_detail += " — final ~2 s near-black"
    record("black_tail", tail_ok, tail_detail)

    if args.expected_duration is not None:
        diff_pct = abs(actual_dur - args.expected_duration) / args.expected_duration
        dur_ok = diff_pct <= DUR_TOL
        record("duration", dur_ok,
               f"actual {actual_dur:.2f}s vs expected {args.expected_duration:.2f}s "
               f"(diff {diff_pct*100:.1f}% {'<=' if dur_ok else '>'} {DUR_TOL*100:.0f}%)")
    else:
        dur_ok = True
        record("duration", True,
               f"actual {actual_dur:.2f}s (no --expected-duration given — skipped)")

    verdict = {
        "video": args.video,
        "matrix": base,
        "duration_actual_s": actual_dur,
        "black_head": head_ok,
        "black_tail": tail_ok,
        "duration_ok": dur_ok,
        "montage_path": montage_path,
        "frames": {"head": head_path, "last": last_path,
                   "tail_1p5s": tail15_path if tail15_lum is not None else None},
        "luminance": {"head": round(head_lum, 2), "last": round(last_lum, 2),
                      "tail_1p5s": round(tail15_lum, 2) if tail15_lum is not None else None},
        "checks": checks,
    }
    print(json.dumps(verdict, indent=2))
    sys.exit(0 if all(c["pass"] for c in checks) else 1)


if __name__ == "__main__":
    try:
        main()
    except QCFatal as e:
        print(json.dumps({"error": str(e)}), file=sys.stderr)
        sys.exit(2)

#!/usr/bin/env python3
"""validate_album.py — deterministic validator for album-production projects.

Usage:
  validate_album.py all <project-dir>
  validate_album.py project <project-dir>
  validate_album.py identity <project-dir>
  validate_album.py tracks <project-dir>
  validate_album.py briefs <project-dir>
  validate_album.py provenance <project-dir>

Checks (machine-decidable only — the LLM does the creative work):
  project     — project.json present, slug pattern, kind == album
  identity    — album identity spec: required fields, bpm_range sane,
                energy curve values in 1..10
  tracks      — tracklist: order/positions, id pattern, brief files
                exist, bpm within the identity range, energy in 1..10,
                transition_in present, energy-curve length matches
  briefs      — per-track briefs: required fields, genre matches the
                identity, bpm in range, duration <= the ACE-Step cap
                (240 s), instrumentation subset of the identity
                (extras = warning), vocal consistency with the identity
  provenance  — one entry per track (take/seed/prompt/qc/file), artwork
                record, library path

stdout: JSON {ok, errors, warnings, checks, sections}
Exit: 0 when no errors (warnings allowed), 1 on any error.
"""

import json
import os
import re
import sys

SLUG_RE = re.compile(r"^[a-z0-9_]{1,64}$")
TRACK_ID_RE = re.compile(r"^\d{2}-[a-z0-9_]+$")
QC_VERDICTS = {"PASS", "FAIL", "ACCEPTED-WITH-NOTE"}
ACE_STEP_CAP_S = 240  # music_max_duration_s — the pipeline enforces it too


class Ctx:
    """Loaded album project state shared by the check sections."""

    def __init__(self, root):
        self.root = root
        self.errors = []
        self.warnings = []
        self.checks = 0
        self.project = None
        self.identity = None
        self.tracklist = None
        self.tracks = []          # tracklist entries in order
        self.briefs = {}          # track id -> brief dict
        self.provenance = None
        self._load()

    def err(self, section, msg):
        self.errors.append("[%s] %s" % (section, msg))

    def warn(self, section, msg):
        self.warnings.append("[%s] %s" % (section, msg))

    def tick(self, n=1):
        self.checks += n

    # ---- loading ------------------------------------------------------

    def _load(self):
        self.project = self._json("project.json")
        self.identity = self._json("album-identity.json")
        self.tracklist = self._json("tracklist.json")
        if isinstance(self.tracklist, dict):
            order = self.tracklist.get("order", [])
            by_id = {t.get("id"): t for t in self.tracklist.get("tracks", [])
                     if isinstance(t, dict)}
            self.tracks = [by_id[sid] for sid in order if sid in by_id]
            for sid, brief in by_id.items():
                bpath = brief.get("brief", "")
                data = self._json(bpath) if bpath else None
                if isinstance(data, dict):
                    self.briefs[sid] = data
        self.provenance = self._json("provenance.json")

    def _json(self, path):
        if not path or not os.path.isfile(os.path.join(self.root, path)):
            return None
        try:
            with open(os.path.join(self.root, path)) as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            self.err("load", "invalid JSON: %s" % path)
            return None

    # ---- helpers ------------------------------------------------------

    def bpm_range(self):
        ident = self.identity or {}
        rng = ident.get("bpm_range")
        if (isinstance(rng, list) and len(rng) == 2
                and all(isinstance(x, (int, float)) for x in rng)):
            return rng[0], rng[1]
        return None

    def identity_instruments(self):
        ident = self.identity or {}
        inst = ident.get("instrumentation")
        return [str(x) for x in inst] if isinstance(inst, list) else []

    def identity_vocal(self):
        ident = self.identity or {}
        v = ident.get("vocal_character")
        return str(v).strip() if v else ""


# ---- sections ----------------------------------------------------------

def check_project(ctx):
    p = ctx.project
    if p is None:
        ctx.err("project", "project.json missing or invalid")
        return
    ctx.tick()
    slug = p.get("slug", "")
    if not SLUG_RE.match(slug or ""):
        ctx.err("project", "slug %r fails ^[a-z0-9_]{1,64}$" % slug)
    kind = p.get("kind", "")
    if not kind:
        ctx.warn("project", "kind missing")
    elif kind != "album":
        ctx.err("project", "kind %r — album projects must have kind=album"
                % kind)
    if not p.get("status"):
        ctx.warn("project", "status missing")


def check_identity(ctx):
    ident = ctx.identity
    if ident is None:
        ctx.err("identity", "album-identity.json missing or invalid")
        return
    ctx.tick()
    for field in ("id", "version", "title", "artist", "genre", "production"):
        if not ident.get(field):
            ctx.err("identity", "missing %r" % field)
    inst = ident.get("instrumentation")
    if not isinstance(inst, list) or not inst:
        ctx.err("identity", "instrumentation must be a non-empty list")
    if not str(ident.get("vocal_character") or "").strip():
        ctx.warn("identity", "vocal_character missing (instrumental album? "
                 "state it explicitly)")
    rng = ident.get("bpm_range")
    if (isinstance(rng, list) and len(rng) == 2
            and all(isinstance(x, (int, float)) for x in rng)):
        if rng[0] >= rng[1]:
            ctx.err("identity", "bpm_range %r: low must be < high" % rng)
    else:
        ctx.err("identity", "bpm_range must be [low, high] numbers")
    curve = ident.get("energy_curve")
    if isinstance(curve, list):
        for i, v in enumerate(curve):
            if not isinstance(v, (int, float)) or not 1 <= v <= 10:
                ctx.err("identity", "energy_curve[%d] = %r (must be 1..10)"
                        % (i, v))
    elif curve is not None:
        ctx.err("identity", "energy_curve must be a list")


def check_tracks(ctx):
    tl = ctx.tracklist
    if tl is None:
        ctx.err("tracks", "tracklist.json missing or invalid")
        return
    order = tl.get("order", [])
    tracks = tl.get("tracks", [])
    if not order:
        ctx.err("tracks", "tracklist.order is empty")
        return
    by_id = {t.get("id"): t for t in tracks if isinstance(t, dict)}
    for i, sid in enumerate(order):
        ctx.tick()
        if sid not in by_id:
            ctx.err("tracks", "order lists %r with no track entry" % sid)
            continue
        t = by_id[sid]
        if not TRACK_ID_RE.match(sid or ""):
            ctx.err("tracks", "%r: id fails NN-<slug> pattern" % sid)
        for field in ("title", "key", "transition_in"):
            if not str(t.get(field) or "").strip():
                ctx.err("tracks", "%s: missing %r" % (sid, field))
        pos = t.get("position")
        if pos != i + 1:
            ctx.err("tracks", "%s: position %r != %d (must be sequential "
                  "from 1)" % (sid, pos, i + 1))
        if not t.get("brief"):
            ctx.err("tracks", "%s: missing brief path" % sid)
        elif not os.path.isfile(os.path.join(ctx.root, t["brief"])):
            ctx.err("tracks", "%s: brief file missing: %s" % (sid, t["brief"]))
        e = t.get("energy")
        if not isinstance(e, (int, float)) or not 1 <= e <= 10:
            ctx.err("tracks", "%s: energy %r (must be 1..10)" % (sid, e))
        bpm = t.get("bpm")
        rng = ctx.bpm_range()
        if isinstance(bpm, (int, float)) and rng and not rng[0] <= bpm <= rng[1]:
            ctx.err("tracks", "%s: bpm %s outside identity range %s"
                    % (sid, bpm, rng))
    # energy curve length (informational — the curve is the album's arc)
    curve = (ctx.identity or {}).get("energy_curve")
    if isinstance(curve, list) and len(curve) != len(order):
        ctx.warn("tracks", "identity energy_curve has %d values, tracklist "
               "has %d tracks" % (len(curve), len(order)))


def check_briefs(ctx):
    ident = ctx.identity
    if not ctx.briefs:
        if ctx.tracklist:
            ctx.warn("briefs", "no track briefs loaded")
        return
    rng = ctx.bpm_range()
    inst = ctx.identity_instruments()
    vocal = ctx.identity_vocal()
    for sid, brief in ctx.briefs.items():
        ctx.tick()
        for field in ("id", "title", "position", "genre", "mood", "bpm",
                      "structure", "duration_s", "transition_in"):
            if brief.get(field) in (None, ""):
                ctx.err("briefs", "%s: missing %r" % (sid, field))
        if brief.get("id") != sid:
            ctx.err("briefs", "%s: brief id %r != track id" % (sid,
                                                               brief.get("id")))
        g = str(brief.get("genre") or "")
        ig = str((ident or {}).get("genre") or "")
        if g and ig and g != ig:
            ctx.err("briefs", "%s: genre %r != identity genre %r"
                    % (sid, g, ig))
        bpm = brief.get("bpm")
        if isinstance(bpm, (int, float)) and rng and \
                not rng[0] <= bpm <= rng[1]:
            ctx.err("briefs", "%s: bpm %s outside identity range %s"
                    % (sid, bpm, rng))
        dur = brief.get("duration_s")
        if isinstance(dur, (int, float)):
            if dur > ACE_STEP_CAP_S:
                sections = str(brief.get("sections") or "").strip()
                if sections:
                    ctx.warn("briefs", "%s: duration_s %s exceeds the "
                           "ACE-Step cap (%d s) — sectioned plan: verify "
                           "each generation block is <= the cap" %
                           (sid, dur, ACE_STEP_CAP_S))
                else:
                    ctx.err("briefs", "%s: duration_s %s exceeds the "
                          "ACE-Step cap (%d s) — split into sections "
                          "(carry a 'sections' note) or shorten" %
                          (sid, dur, ACE_STEP_CAP_S))
            elif dur <= 0:
                ctx.err("briefs", "%s: duration_s %s not positive"
                        % (sid, dur))
        bi = brief.get("instrumentation")
        if isinstance(bi, list) and inst:
            extras = [x for x in bi if str(x) not in inst]
            if extras:
                ctx.warn("briefs", "%s: instrumentation not in identity: %s "
                       "(deliberate? note it in the identity)" % (sid, extras))
        bv = str(brief.get("vocal") or "").strip()
        if vocal and not bv:
            ctx.err("briefs", "%s: identity has a vocal_character but the "
                    "brief has no vocal line" % sid)
        if not vocal and bv and bv.lower() != "none":
            ctx.err("briefs", "%s: identity is instrumental but the brief "
                    "has vocals (%r)" % (sid, bv))


def check_provenance(ctx):
    prov = ctx.provenance
    if prov is None:
        ctx.warn("provenance", "provenance.json missing (cataloged at "
                 "packaging — expected before the album is done)")
        return
    ctx.tick()
    entries = prov.get("tracks", [])
    if not isinstance(entries, list):
        ctx.err("provenance", "tracks must be a list")
        return
    seen = set()
    for e in entries:
        eid = e.get("id")
        if not eid:
            ctx.err("provenance", "track entry without id: %r" % e)
            continue
        ctx.tick()
        if eid in seen:
            ctx.err("provenance", "duplicate track entry %r" % eid)
        seen.add(eid)
        take = e.get("take")
        if not isinstance(take, int) or take < 1:
            ctx.err("provenance", "%s: take %r (must be an int >= 1)"
                    % (eid, take))
        if not isinstance(e.get("seed"), int):
            ctx.err("provenance", "%s: seed missing/not an int" % eid)
        if not str(e.get("prompt") or "").strip():
            ctx.err("provenance", "%s: prompt missing (reproducibility)"
                    % eid)
        qc = e.get("qc")
        if qc not in QC_VERDICTS:
            ctx.err("provenance", "%s: qc %r not in %s"
                    % (eid, qc, sorted(QC_VERDICTS)))
        if not str(e.get("file") or "").strip():
            ctx.err("provenance", "%s: file missing" % eid)
    tl_ids = set()
    if ctx.tracklist:
        tl_ids = set(ctx.tracklist.get("order", []))
    missing = tl_ids - seen
    if missing:
        ctx.err("provenance", "tracks missing from provenance: %s"
                % sorted(missing))
    art = prov.get("artwork")
    if not (isinstance(art, dict) and art.get("file") and art.get("spec")):
        ctx.err("provenance", "artwork record missing (file + spec)")
    if not str(prov.get("library_path") or "").strip():
        ctx.warn("provenance", "library_path missing (not cataloged yet?)")


SECTIONS = {
    "project": check_project,
    "identity": check_identity,
    "tracks": check_tracks,
    "briefs": check_briefs,
    "provenance": check_provenance,
}


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in set(SECTIONS) | {"all"}:
        print(json.dumps({"ok": False,
                          "error": "usage: validate_album.py "
                                   "all|project|identity|tracks|briefs|"
                                   "provenance <project-dir>"}))
        return 1
    section, root = sys.argv[1], sys.argv[2]
    if not os.path.isdir(root):
        print(json.dumps({"ok": False, "error": "not a directory: %s" % root}))
        return 1
    ctx = Ctx(root)
    run = list(SECTIONS) if section == "all" else [section]
    for name in run:
        SECTIONS[name](ctx)
    ok = not ctx.errors
    print(json.dumps({
        "ok": ok,
        "errors": ctx.errors,
        "warnings": ctx.warnings,
        "checks": ctx.checks,
        "sections": run,
    }, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""validate_story.py — deterministic validator for story-studio projects.

Usage:
  validate_story.py all <project-dir>
  validate_story.py project <project-dir>
  validate_story.py bible <project-dir>
  validate_story.py scenes <project-dir>
  validate_story.py continuity <project-dir>

Checks (machine-decidable only — the LLM does the qualitative review):
  project     — project.json present, slug pattern, kind/status sane
  bible       — canon/characters/locations/relationships/timeline/threads
                structure + referential integrity
  scenes      — scene-spec structure, required fields, referential
                integrity, "every scene changes something", timeline
                duplicates (warning)
  continuity  — the knowledge ledger: a character may only act on canon
                facts they were revealed (assumed_knowledge + character
                knowledge vs canon revealed_to), thread payoff ordering,
                superseded-fact citations

stdout: JSON {ok, errors, warnings, checks, sections}
Exit: 0 when no errors (warnings allowed), 1 on any error.
"""

import json
import os
import re
import sys

SCENE_ID_RE = re.compile(r"^(?:CH|S)\d{2,}(?:E\d{2,})?-SC\d{2,}$")
SLUG_RE = re.compile(r"^[a-z0-9_]{1,64}$")
KNOWN_KINDS = {"film", "comic", "song", "album", "art", "story",
               "presentation"}
THREAD_STATUSES = {"open", "closed", "deferred"}


class Ctx:
    """Loaded project state shared by the check sections."""

    def __init__(self, root):
        self.root = root
        self.errors = []
        self.warnings = []
        self.checks = 0
        self.canon = []
        self.canon_by_id = {}
        self.characters = {}
        self.locations = []
        self.relationships = []
        self.timeline = []
        self.threads = []
        self.scene_order = []
        self.scenes = {}
        self.has_scenes_dir = os.path.isdir(
            os.path.join(root, "scenes"))
        self._load()

    def err(self, section, msg):
        self.errors.append("[%s] %s" % (section, msg))

    def warn(self, section, msg):
        self.warnings.append("[%s] %s" % (section, msg))

    def tick(self, n=1):
        self.checks += n

    # ---- loading ------------------------------------------------------

    def _load(self):
        bible = os.path.join(self.root, "story-bible")
        if not os.path.isdir(bible):
            return
        self.canon = self._load_json(os.path.join(bible, "canon.json"), [])
        for c in self.canon:
            if isinstance(c, dict) and c.get("id"):
                self.canon_by_id[c["id"]] = c
        cdir = os.path.join(bible, "characters")
        if os.path.isdir(cdir):
            for fn in sorted(os.listdir(cdir)):
                if not fn.endswith(".json"):
                    continue
                data = self._load_json(os.path.join(cdir, fn), None)
                if isinstance(data, dict):
                    self.characters[data.get("id", fn[:-5])] = data
        self.locations = self._load_json(
            os.path.join(bible, "locations.json"), [])
        self.relationships = self._load_json(
            os.path.join(bible, "relationships.json"), [])
        self.timeline = self._load_json(
            os.path.join(bible, "timeline.json"), [])
        self.threads = self._load_json(
            os.path.join(bible, "threads.json"), [])
        sdir = os.path.join(self.root, "scenes")
        if os.path.isdir(sdir):
            idx = self._load_json(os.path.join(sdir, "index.json"), None)
            if isinstance(idx, dict):
                self.scene_order = [s for s in idx.get("order", [])
                                    if isinstance(s, str)]
            for fn in sorted(os.listdir(sdir)):
                if fn.endswith(".json") and fn != "index.json":
                    data = self._load_json(os.path.join(sdir, fn), None)
                    if isinstance(data, dict):
                        self.scenes[fn[:-5]] = data

    def _load_json(self, path, default):
        if not os.path.isfile(path):
            return default
        try:
            with open(path) as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            self.err("load", "invalid JSON: %s" % os.path.relpath(path,
                                                                   self.root))
            return default

    # ---- helpers ------------------------------------------------------

    def char_ids(self):
        return set(self.characters)

    def loc_ids(self):
        return {l.get("id") for l in self.locations if isinstance(l, dict)}

    def scene_ids(self):
        return set(self.scene_order) | set(self.scenes)

    def scene_index(self, sid):
        try:
            return self.scene_order.index(sid)
        except ValueError:
            return None


# ---- sections ----------------------------------------------------------

def check_project(ctx):
    p = os.path.join(ctx.root, "project.json")
    data = ctx._load_json(p, None)
    if data is None:
        ctx.err("project", "project.json missing or invalid")
        return
    ctx.tick()
    slug = data.get("slug", "")
    if not SLUG_RE.match(slug or ""):
        ctx.err("project", "slug %r fails ^[a-z0-9_]{1,64}$" % slug)
    kind = data.get("kind", "")
    if not kind:
        ctx.warn("project", "kind missing")
    elif kind not in KNOWN_KINDS:
        ctx.warn("project", "unknown kind %r" % kind)
    if not data.get("status"):
        ctx.warn("project", "status missing")


def check_bible(ctx):
    # canon
    seen = set()
    for c in ctx.canon:
        cid = c.get("id")
        if not cid:
            ctx.err("bible", "canon fact without id: %r" % c.get("fact"))
            continue
        ctx.tick()
        if cid in seen:
            ctx.err("bible", "duplicate canon id %r" % cid)
        seen.add(cid)
        rt = c.get("revealed_to")
        if not isinstance(rt, list) or not rt:
            ctx.err("bible", "canon %s: revealed_to must be a non-empty list"
                    % cid)
            continue
        for who in rt:
            if who != "audience" and who not in ctx.char_ids():
                ctx.err("bible", "canon %s: revealed_to %r is not a "
                      "character" % (cid, who))
        if not any(who != "audience" for who in rt):
            ctx.warn("bible", "canon %s: revealed only to audience" % cid)
        if c.get("revealed_in") and not ctx.has_scenes_dir:
            ctx.warn("bible", "canon %s: revealed_in %s but no scenes/ "
                  "yet" % (cid, c["revealed_in"]))
        if c.get("superseded_by") and \
                c["superseded_by"] not in ctx.canon_by_id:
            ctx.err("bible", "canon %s: superseded_by %r unknown"
                    % (cid, c["superseded_by"]))
    # characters
    for cid, ch in ctx.characters.items():
        ctx.tick()
        for field in ("id", "name", "role", "wants", "needs", "fears",
                      "wound", "secret", "voice"):
            if not ch.get(field):
                ctx.err("bible", "character %s: missing %r" % (cid, field))
        arc = ch.get("arc")
        if not (isinstance(arc, dict) and arc.get("start")
                and arc.get("end")):
            ctx.err("bible", "character %s: arc.start/arc.end missing" % cid)
        kn = ch.get("knowledge", [])
        if not isinstance(kn, list):
            ctx.err("bible", "character %s: knowledge must be a list" % cid)
            continue
        for fid in kn:
            if fid not in ctx.canon_by_id:
                ctx.err("bible", "character %s: knowledge cites unknown "
                      "canon id %r" % (cid, fid))
        st = ch.get("state") or {}
        if st.get("location") and st["location"] not in ctx.loc_ids():
            ctx.err("bible", "character %s: state.location %r unknown"
                    % (cid, st["location"]))
    # locations
    lseen = set()
    for l in ctx.locations:
        lid = l.get("id")
        if not lid:
            ctx.err("bible", "location without id: %r" % l)
            continue
        ctx.tick()
        if lid in lseen:
            ctx.err("bible", "duplicate location id %r" % lid)
        lseen.add(lid)
    # relationships
    for r in ctx.relationships:
        for end in ("from", "to"):
            if r.get(end) not in ctx.char_ids():
                ctx.err("bible", "relationship %s->%s: unknown character"
                        % (r.get("from"), r.get("to")))
        ctx.tick()
    # timeline
    tseen = set()
    for e in ctx.timeline:
        eid = e.get("id")
        if not eid:
            ctx.err("bible", "timeline event without id: %r" % e.get("event"))
            continue
        ctx.tick()
        if eid in tseen:
            ctx.err("bible", "duplicate timeline id %r" % eid)
        tseen.add(eid)
        sid = e.get("scene_id")
        if sid and ctx.has_scenes_dir and sid not in ctx.scene_ids():
            ctx.err("bible", "timeline %s: unknown scene_id %r" % (eid, sid))
        for p in e.get("participants", []):
            if p not in ctx.char_ids():
                ctx.err("bible", "timeline %s: unknown participant %r"
                        % (eid, p))
    # threads
    tseen = set()
    for t in ctx.threads:
        tid = t.get("id")
        if not tid:
            ctx.err("bible", "thread without id: %r" % t.get("thread"))
            continue
        ctx.tick()
        if tid in tseen:
            ctx.err("bible", "duplicate thread id %r" % tid)
        tseen.add(tid)
        status = t.get("status")
        if status not in THREAD_STATUSES:
            ctx.err("bible", "thread %s: status %r not in %s"
                    % (tid, status, sorted(THREAD_STATUSES)))
        opened = t.get("opened")
        if opened and ctx.has_scenes_dir and \
                opened not in ctx.scene_ids():
            ctx.err("bible", "thread %s: opened scene %r unknown"
                    % (tid, opened))
        if status == "closed":
            payoff = t.get("payoff")
            if not payoff:
                ctx.err("bible", "thread %s: closed without payoff" % tid)
            elif ctx.has_scenes_dir and payoff not in ctx.scene_ids():
                ctx.err("bible", "thread %s: payoff scene %r unknown"
                        % (tid, payoff))


def check_scenes(ctx):
    if not ctx.has_scenes_dir:
        ctx.warn("scenes", "no scenes/ directory — scene checks skipped")
        return
    idx_path = os.path.join(ctx.root, "scenes", "index.json")
    if not os.path.isfile(idx_path):
        ctx.err("scenes", "scenes/index.json missing")
        return
    # order <-> files
    for sid in ctx.scene_order:
        ctx.tick()
        if sid not in ctx.scenes:
            ctx.err("scenes", "index lists %s but no file" % sid)
    for sid in ctx.scenes:
        if sid not in ctx.scene_order:
            ctx.err("scenes", "scene file %s not in index order" % sid)
    # chapters
    idx = ctx._load_json(idx_path, {})
    for ch in idx.get("chapters", []):
        for sid in ch.get("scenes", []):
            if sid not in ctx.scene_ids():
                ctx.err("scenes", "chapter %s lists unknown scene %r"
                        % (ch.get("id"), sid))
    # per-scene
    timeline_seen = {}
    for sid in ctx.scene_order:
        sc = ctx.scenes.get(sid)
        if not sc:
            continue
        ctx.tick()
        if sc.get("id") != sid:
            ctx.err("scenes", "%s: id field %r != filename" % (sid,
                                                                sc.get("id")))
        if not SCENE_ID_RE.match(sid):
            ctx.err("scenes", "%s: id fails CH<NN>-SC<NN> pattern" % sid)
        for field in ("title", "pov", "objective", "conflict",
                      "turning_point", "outcome"):
            if not str(sc.get(field) or "").strip():
                ctx.err("scenes", "%s: missing %r" % (sid, field))
        purpose = sc.get("purpose") or {}
        for field in ("plot", "character", "theme"):
            if not str(purpose.get(field) or "").strip():
                ctx.err("scenes", "%s: purpose.%s missing" % (sid, field))
        if not str(sc.get("emotional_start") or "").strip() or \
                not str(sc.get("emotional_end") or "").strip():
            ctx.err("scenes", "%s: emotional_start/end missing" % sid)
        pov = sc.get("pov")
        if pov and pov != "audience" and pov not in ctx.char_ids():
            ctx.err("scenes", "%s: pov %r not in bible" % (sid, pov))
        cont = sc.get("continuity") or {}
        if not str(cont.get("location") or "").strip():
            ctx.err("scenes", "%s: continuity.location missing" % sid)
        elif cont["location"] not in ctx.loc_ids():
            ctx.err("scenes", "%s: continuity.location %r unknown"
                    % (sid, cont["location"]))
        if not str(cont.get("timeline") or "").strip():
            ctx.err("scenes", "%s: continuity.timeline missing" % sid)
        chars = cont.get("characters")
        if not isinstance(chars, list) or not chars:
            ctx.err("scenes", "%s: continuity.characters missing/empty"
                    % sid)
        else:
            for c in chars:
                if c not in ctx.char_ids():
                    ctx.err("scenes", "%s: character %r not in bible"
                            % (sid, c))
        # the rule: every scene changes something
        estart = str(sc.get("emotional_start") or "").strip().lower()
        eend = str(sc.get("emotional_end") or "").strip().lower()
        turn = str(sc.get("turning_point") or "").strip()
        outcome = str(sc.get("outcome") or "").strip()
        if not outcome or (estart == eend and not turn):
            ctx.err("scenes", "%s: changes nothing (outcome empty, or "
                  "same emotional start/end with no turning point)" % sid)
        # timeline duplicates
        tl = cont.get("timeline")
        if tl:
            if tl in timeline_seen and not sc.get("parallel"):
                ctx.warn("scenes", "timeline %r shared by %s and %s "
                      "(mark parallel:true if intended)"
                      % (tl, timeline_seen[tl], sid))
            else:
                timeline_seen.setdefault(tl, sid)
    # assumed_knowledge (knowledge ledger, scene side)
    for sid in ctx.scene_order:
        sc = ctx.scenes.get(sid) or {}
        ak = sc.get("assumed_knowledge") or {}
        if not isinstance(ak, dict):
            ctx.err("scenes", "%s: assumed_knowledge must be an object"
                    % sid)
            continue
        for who, facts in ak.items():
            if who not in ctx.char_ids():
                ctx.err("scenes", "%s: assumed_knowledge for unknown "
                      "character %r" % (sid, who))
                continue
            for fid in facts:
                ctx.tick()
                fact = ctx.canon_by_id.get(fid)
                if not fact:
                    ctx.err("scenes", "%s: assumed_knowledge cites unknown "
                          "canon id %r" % (sid, fid))
                    continue
                if fact.get("superseded_by"):
                    ctx.err("scenes", "%s: %s relies on superseded fact %s"
                            % (sid, who, fid))
                    continue
                if who not in (fact.get("revealed_to") or []):
                    ctx.err("scenes", "%s: %s relies on fact %s they were "
                          "never revealed (knowledge leak)"
                            % (sid, who, fid))


def check_continuity(ctx):
    if not ctx.characters:
        ctx.warn("continuity", "no characters loaded — skipped")
        return
    # character knowledge vs canon revealed_to
    for cid, ch in ctx.characters.items():
        for fid in ch.get("knowledge", []):
            fact = ctx.canon_by_id.get(fid)
            if not fact:
                continue  # reported by the bible section
            ctx.tick()
            if cid not in (fact.get("revealed_to") or []):
                ctx.err("continuity", "character %s lists knowledge %s "
                      "but is not in its revealed_to" % (cid, fid))
    # thread payoff ordering
    for t in ctx.threads:
        if t.get("status") != "closed" or not t.get("payoff"):
            continue
        opened_i = ctx.scene_index(t.get("opened"))
        payoff_i = ctx.scene_index(t.get("payoff"))
        if opened_i is not None and payoff_i is not None and \
                payoff_i < opened_i:
            ctx.err("continuity", "thread %s: payoff %s precedes opened "
                  "%s" % (t.get("id"), t.get("payoff"), t.get("opened")))
        ctx.tick()
    # open threads (informational)
    for t in ctx.threads:
        if t.get("status") == "open":
            ctx.warn("continuity", "thread %s still open: %s"
                    % (t.get("id"), t.get("thread")))


SECTIONS = {
    "project": check_project,
    "bible": check_bible,
    "scenes": check_scenes,
    "continuity": check_continuity,
}


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in set(SECTIONS) | {"all"}:
        print(json.dumps({"ok": False,
                          "error": "usage: validate_story.py "
                                   "all|project|bible|scenes|continuity "
                                   "<project-dir>"}))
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

#!/usr/bin/env python3
"""Standalone tests for remote proposal file+DB lifecycle synchronization.

Run: python3 skills/runner/tests/test_proposal_lifecycle.py
No live MySQL or repository proposal files are touched.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, RUNNER_ROOT)
import proposals  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(name, condition, detail=""):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS: {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  FAIL: {name}" + (f" — {detail}" if detail else ""))


def payload(slug="tier2-remote-test"):
    return {
        "slug": slug,
        "title": "Remote proposal test",
        "what": "Exercise the remote lifecycle",
        "why": "Deterministic regression coverage",
        "risk": "Rollback by dismissing the proposal",
        "evaluation": "Before/after endpoint checks",
        "prediction": "The Markdown and MySQL statuses agree",
        "evidence": ["test:remote-proposal"],
        "target_files": ["docs/operations/example.md"],
        "tier": 2,
    }


def row(slug, status="open"):
    return {
        "slug": slug,
        "title": "Remote proposal test",
        "evidence": ["test:remote-proposal"],
        "target_files": ["docs/operations/example.md"],
        "status": status,
        "created_at": "2026-12-24T00:00:00+00:00",
        "reviewed_at": None,
    }


def install_store(store):
    def fake_get(slug):
        value = store.get(slug)
        return dict(value) if value else None

    def fake_insert(slug, title, evidence, target_files, **kwargs):
        if slug not in store:
            store[slug] = row(slug, "open")
            store[slug]["title"] = title
            store[slug]["evidence"] = list(evidence)
            store[slug]["target_files"] = list(target_files)
            store[slug]["created_at"] = kwargs.get("created_at")
        return True

    return fake_get, fake_insert


def active_files(root):
    return sorted(path for path in Path(root).glob("*.md") if path.name != "README.md")


def main():
    print("== create + idempotency ==")
    with tempfile.TemporaryDirectory(prefix="proposal-lifecycle-") as tmp:
        store = {}
        fake_get, fake_insert = install_store(store)
        with mock.patch.dict(os.environ, {"PROPOSALS_DIR": tmp}), \
             mock.patch.object(proposals, "get", fake_get), \
             mock.patch.object(proposals, "insert", fake_insert), \
             mock.patch.object(proposals, "_DB_AVAILABLE", True):
            first = proposals.create_remote(**payload())
            files = active_files(tmp)
            check("create returns created=true", first["created"] is True)
            check("create writes one Markdown file", len(files) == 1, str(files))
            text = files[0].read_text(encoding="utf-8") if files else ""
            check("Markdown has real newlines and open status",
                  "- status: open" in text and "\n## Eval\n" in text)
            check("MySQL row is open", store["tier2-remote-test"]["status"] == "open")
            second = proposals.create_remote(**payload())
            check("repeat create is idempotent", second["created"] is False)
            check("repeat create does not duplicate file", len(active_files(tmp)) == 1)
            try:
                changed = payload()
                changed["title"] = "Conflicting title"
                proposals.create_remote(**changed)
                check("conflicting create rejected", False)
            except proposals.ProposalStateError:
                check("conflicting create rejected", True)
            try:
                changed = payload()
                changed["what"] = "A different proposal body"
                proposals.create_remote(**changed)
                check("conflicting content rejected", False)
            except proposals.ProposalStateError:
                check("conflicting content rejected", True)

    print("== validation + DB failure compensation ==")
    with tempfile.TemporaryDirectory(prefix="proposal-validation-") as tmp:
        with mock.patch.dict(os.environ, {"PROPOSALS_DIR": tmp}), \
             mock.patch.object(proposals, "get", lambda slug: None), \
             mock.patch.object(proposals, "_DB_AVAILABLE", True):
            try:
                proposals.create_remote(**{**payload("Bad slug"), "slug": "Bad slug"})
                check("unsafe slug rejected", False)
            except proposals.ProposalValidationError:
                check("unsafe slug rejected", True)
            try:
                proposals.create_remote(**{**payload(), "target_files": ["../outside.md"]})
                check("unsafe target file rejected", False)
            except proposals.ProposalValidationError:
                check("unsafe target file rejected", True)
            try:
                proposals.create_remote(**{**payload(), "what": "bad\n- status: applied"})
                check("metadata injection rejected", False)
            except proposals.ProposalValidationError:
                check("metadata injection rejected", True)
            check("validation writes no files", not active_files(tmp))
        with mock.patch.dict(os.environ, {"PROPOSALS_DIR": tmp}), \
             mock.patch.object(proposals, "get", lambda slug: None), \
             mock.patch.object(proposals, "insert", lambda *args, **kwargs: False), \
             mock.patch.object(proposals, "_DB_AVAILABLE", True):
            try:
                proposals.create_remote(**payload("tier2-db-failure"))
                check("DB failure surfaced", False)
            except proposals.ProposalsUnavailable:
                check("DB failure surfaced", True)
            check("DB failure removes new Markdown", not active_files(tmp))

    # If INSERT committed but the follow-up read fails, retain both halves;
    # deleting the file would create the opposite drift.
    with tempfile.TemporaryDirectory(prefix="proposal-read-failure-") as tmp:
        store = {}
        fake_get, fake_insert = install_store(store)
        get_calls = {"count": 0}

        def fail_second_get(slug):
            get_calls["count"] += 1
            if get_calls["count"] == 1:
                return None
            raise proposals.ProposalsUnavailable("simulated read failure")

        with mock.patch.dict(os.environ, {"PROPOSALS_DIR": tmp}), \
             mock.patch.object(proposals, "get", fail_second_get), \
             mock.patch.object(proposals, "insert", fake_insert), \
             mock.patch.object(proposals, "_DB_AVAILABLE", True):
            try:
                proposals.create_remote(**payload("tier2-read-failure"))
                check("post-insert read failure surfaced", False)
            except proposals.ProposalsUnavailable:
                check("post-insert read failure surfaced", True)
            check("post-insert read failure retains Markdown", len(active_files(tmp)) == 1)
            check("post-insert read failure retains DB row",
                  "tier2-read-failure" in store)

    # An ambiguous insert failure must not delete the Markdown after the DB
    # row may have committed. Reconciliation retains both halves and reports
    # a conflict for manual drift review.
    with tempfile.TemporaryDirectory(prefix="proposal-ambiguous-insert-") as tmp:
        store = {}
        fake_get, _ = install_store(store)

        def ambiguous_insert(slug, title, evidence, target_files, **kwargs):
            store[slug] = row(slug, "open")
            store[slug]["title"] = title
            store[slug]["evidence"] = list(evidence)
            store[slug]["target_files"] = list(target_files)
            raise proposals.ProposalsUnavailable("simulated ambiguous commit")

        with mock.patch.dict(os.environ, {"PROPOSALS_DIR": tmp}), \
             mock.patch.object(proposals, "get", fake_get), \
             mock.patch.object(proposals, "insert", ambiguous_insert), \
             mock.patch.object(proposals, "_DB_AVAILABLE", True):
            try:
                proposals.create_remote(**payload("tier2-ambiguous-insert"))
                check("ambiguous insert failure surfaced", False)
            except proposals.ProposalStateError:
                check("ambiguous insert failure surfaced", True)
            check("ambiguous insert retains Markdown", len(active_files(tmp)) == 1)
            check("ambiguous insert retains reconciled DB row",
                  "tier2-ambiguous-insert" in store)

    print("== synchronized transitions ==")
    with tempfile.TemporaryDirectory(prefix="proposal-transition-") as tmp:
        store = {}
        fake_get, fake_insert = install_store(store)
        with mock.patch.dict(os.environ, {"PROPOSALS_DIR": tmp}), \
             mock.patch.object(proposals, "get", fake_get), \
             mock.patch.object(proposals, "insert", fake_insert), \
             mock.patch.object(proposals, "_DB_AVAILABLE", True):
            proposals.create_remote(**payload("tier2-transition"))

            def update(slug, new_status, expected_status, reviewed_at):
                current = store[slug]
                if current["status"] != expected_status:
                    return False
                current["status"] = new_status
                current["reviewed_at"] = reviewed_at
                return True

            with mock.patch.object(proposals, "_update_status", update), \
                 mock.patch.object(proposals, "refresh_counts", lambda: {}):
                accepted = proposals.transition_synced("tier2-transition", "accepted")
                path = active_files(tmp)[0]
                check("accepted transition returns updated row",
                      accepted["status"] == "accepted")
                check("accepted updates Markdown status",
                      "- status: accepted" in path.read_text(encoding="utf-8"))
                check("accepted remains active", path.parent == Path(tmp))
                applied = proposals.transition_synced("tier2-transition", "applied")
                archived = Path(tmp) / "archive" / path.name
                archived_text = archived.read_text(encoding="utf-8") if archived.exists() else ""
                check("applied transition returns updated row",
                      applied["status"] == "applied")
                check("applied moves Markdown to archive", archived.exists() and not path.exists())
                check("applied adds applied/reviewed evidence",
                      "## Applied" in archived_text and "- applied:" in archived_text
                      and "- reviewed:" in archived_text)

    # If the DB commits but the client sees an error, keep the already-written
    # Markdown and report the ambiguity instead of creating file/DB drift.
    with tempfile.TemporaryDirectory(prefix="proposal-ambiguous-transition-") as tmp:
        store = {}
        fake_get, fake_insert = install_store(store)
        with mock.patch.dict(os.environ, {"PROPOSALS_DIR": tmp}), \
             mock.patch.object(proposals, "get", fake_get), \
             mock.patch.object(proposals, "insert", fake_insert), \
             mock.patch.object(proposals, "_DB_AVAILABLE", True):
            proposals.create_remote(**payload("tier2-ambiguous-transition"))
            path = active_files(tmp)[0]

            def ambiguous_update(slug, new_status, expected_status, reviewed_at):
                store[slug]["status"] = new_status
                store[slug]["reviewed_at"] = reviewed_at
                raise proposals.ProposalsUnavailable("simulated commit ambiguity")

            with mock.patch.object(proposals, "_update_status", ambiguous_update):
                try:
                    proposals.transition_synced("tier2-ambiguous-transition", "accepted")
                    check("ambiguous transition failure surfaced", False)
                except proposals.ProposalStateError:
                    check("ambiguous transition failure surfaced", True)
            check("ambiguous transition retains Markdown status",
                  "- status: accepted" in path.read_text(encoding="utf-8"))
            check("ambiguous transition retains reconciled DB status",
                  store["tier2-ambiguous-transition"]["status"] == "accepted")

    print("== rollback + drift controls ==")
    with tempfile.TemporaryDirectory(prefix="proposal-rollback-") as tmp:
        store = {}
        fake_get, fake_insert = install_store(store)
        with mock.patch.dict(os.environ, {"PROPOSALS_DIR": tmp}), \
             mock.patch.object(proposals, "get", fake_get), \
             mock.patch.object(proposals, "insert", fake_insert), \
             mock.patch.object(proposals, "_DB_AVAILABLE", True):
            proposals.create_remote(**payload("tier2-rollback"))
            path = active_files(tmp)[0]
            original = path.read_text(encoding="utf-8")
            with mock.patch.object(proposals, "_update_status", lambda *args: False), \
                 mock.patch.object(proposals, "refresh_counts", lambda: {}):
                result = proposals.transition_synced("tier2-rollback", "accepted")
            check("lost DB update returns None", result is None)
            check("lost DB update restores Markdown", path.read_text(encoding="utf-8") == original)
            check("lost DB update leaves active file", path.exists())

            def fail_update(*args):
                raise proposals.ProposalsUnavailable("simulated update failure")

            with mock.patch.object(proposals, "_update_status", fail_update):
                try:
                    proposals.transition_synced("tier2-rollback", "accepted")
                    check("failed DB update surfaced", False)
                except proposals.ProposalsUnavailable:
                    check("failed DB update surfaced", True)
            check("failed DB update restores Markdown",
                  path.read_text(encoding="utf-8") == original)

            # A pre-existing archive destination must survive a failed move.
            archive = Path(tmp) / "archive"
            archive.mkdir()
            destination = archive / path.name
            destination.write_text("sentinel", encoding="utf-8")
            with mock.patch.object(proposals, "_update_status", lambda *args: True), \
                 mock.patch.object(proposals, "refresh_counts", lambda: {}):
                try:
                    proposals.transition_synced("tier2-rollback", "dismissed")
                    check("archive collision rejected", False)
                except proposals.ProposalStateError:
                    check("archive collision rejected", True)
            check("archive collision preserves destination",
                  destination.read_text(encoding="utf-8") == "sentinel")
            check("archive collision preserves active file", path.exists())

            # A DB row without its Markdown half cannot be transitioned.
            store["tier2-missing-file"] = row("tier2-missing-file")
            with mock.patch.object(proposals, "_update_status", lambda *args: True):
                try:
                    proposals.transition_synced("tier2-missing-file", "accepted")
                    check("missing Markdown rejected", False)
                except proposals.ProposalStateError:
                    check("missing Markdown rejected", True)

    print(f"\n{PASS} passed, {FAIL} failed")
    if FAILURES:
        print("Failures: " + ", ".join(FAILURES))
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())

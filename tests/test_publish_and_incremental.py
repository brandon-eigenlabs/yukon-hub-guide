#!/usr/bin/env python3
"""Tests for what build_edition_staging.py refuses to build from, for its publish script, and for
the re-annotation cases the first suite left unpinned. The shared helpers are in test_scripts.py."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import test_scripts as T

bes = T.bes

OTHER_EDITION = "d" * 64
# Root may write a read-only file and read an unreadable one: the cases that need either are passed over as root.
AS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0
SIGNER = "ed25519:" + "1" * 64
REANNOTATED_LINE = re.compile(r"^Re-annotated (\d+) unchanged file\(s\) because ", re.M)
REFRESHED_LINE = re.compile(r"^--refresh-annotations: (\d+) unchanged file\(s\) are annotated again only because of this flag", re.M)

# What `commons publish --json` prints for one signed statement, and for a dry run.
COMMITTED = (
    '{"committed":true,"did":["append 1 statement(s) to ' + SIGNER + "'s log in one journal record\"],"
    '"operation":"' + "7" * 64 + '","statements":[{"kind":"describes","prev":"' + "4" * 64 + '","seq":28,'
    '"signer":"' + SIGNER + '","statement":"' + "5" * 64 + '","ts_signer_declared":"2026-12-15T00:00:00Z"}]}\n'
)
DRY_RUN = (
    '{"committed":false,"dry_run":true,"note":"dry run: nothing was written","statements":[{"kind":"edition",'
    '"signed_bytes":1255,"signed_bytes_limit":65536,"seq":29,"statement":"' + "6" * 64 + '"}]}\n'
)


def build(staging: Path, drafts: Path, *extra: str, tag: str = "edition-001", challenge: str = "eigenlabs/demo") -> tuple[int, str, str]:
    """Run the builder. Returns its exit status, stdout and stderr."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = bes.main(
            [
                "--staging-dir", str(staging), "--collection", T.COLLECTION_ID, "--challenge", challenge,
                "--tag", tag, "--captured-at", "2026-12-15T00:00:00Z", "--out-drafts", str(drafts), *extra,
            ]
        )
    return rc, out.getvalue(), err.getvalue()


def said(err: str, *kinds: str) -> list[str]:
    """The lines of stderr that begin with one of these words. (The test trees always get a `note:` or two.)"""
    return [line for line in err.splitlines() if line.startswith(tuple(kind + ":" for kind in kinds))]


def snapshot(*roots: Path) -> dict[str, bytes | None]:
    """Every file under the given directories with its bytes, and every directory, to show a run wrote nothing."""
    seen: dict[str, bytes | None] = {}
    for root in roots:
        seen[str(root)] = None if root.is_dir() else b"(absent)"
        for p in sorted(root.rglob("*")) if root.is_dir() else []:
            seen[str(p)] = p.read_bytes() if p.is_file() else None
    return seen


def unblock_later(fifo: Path, seconds: float = 5) -> threading.Timer:
    """Open a pipe for writing after a while: a read of it that should never have begun then ends, and the test
    fails instead of waiting for ever."""

    def unblock() -> None:
        with contextlib.suppress(OSError):
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))

    timer = threading.Timer(seconds, unblock)
    timer.daemon = True
    timer.start()
    return timer


def links(body: dict, rel_ending: str) -> list[str]:
    """The digests a `describes` body links to under a relation, in order."""
    return [lnk["content"] for lnk in body["links"] if lnk["rel"].endswith(rel_ending) and "content" in lnk]


def append(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as fh:
        fh.write(text)


def read_plan(drafts: Path) -> dict:
    return json.loads((drafts / "publish-plan.json").read_text(encoding="utf-8"))


class Editions:
    """A staging tree and the editions built from it, each into its own drafts directory."""

    def __init__(self, case: unittest.TestCase, root: Path) -> None:
        self.case, self.root, self.staging, self.n = case, root, root / "staging", 0
        self.out = self.err = ""
        self.drafts = root

    def build(self, *extra: str, prev_inventory: Path | None = None) -> tuple[dict, dict[str, dict]]:
        """Build the next edition, from the inventory the last build left unless another is given."""
        self.n += 1
        tag = f"edition-{self.n:03d}"
        args = list(extra)
        if self.n > 1:
            saved = self.root / f"{tag}-prev-inventory.json"
            saved.write_bytes((self.staging / "inventory.json").read_bytes())
            args = ["--prev-edition", OTHER_EDITION, "--prev-inventory", str(prev_inventory or saved), *args]
        self.drafts = self.root / tag
        rc, self.out, self.err = build(self.staging, self.drafts, *args, tag=tag)
        self.case.assertEqual(rc, 0, self.err)
        return read_plan(self.drafts), T.read_drafts(self.drafts)

    def printed_count(self) -> int | None:
        """The number in the builder's `Re-annotated N unchanged file(s)` line, or None when it printed none."""
        found = REANNOTATED_LINE.findall(self.out)
        self.case.assertLessEqual(len(found), 1, self.out)
        self.case.assertEqual(len(found), self.out.count("Re-annotated"), self.out)
        return int(found[0]) if found else None


class OutDraftsTests(unittest.TestCase):
    """A drafts directory in which a step was signed is not built into again (incremental-2, hubs-3, docs-3)."""

    def test_part_signed_drafts_directory_is_refused_before_anything_is_written(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging, drafts = root / "staging", root / "drafts"
            T.populate_minimal_staging(staging)
            self.assertEqual(build(staging, drafts)[0], 0)
            receipts = drafts / "receipts"
            first_plan = (drafts / "publish-plan.json").read_bytes()

            # The dry run of the edition, and any other output that reports no commit, sign nothing:
            # the staging tree may be corrected and built again into the same directory.
            T.write_text(receipts / "preflight-edition.json", DRY_RUN)
            append(staging / "papers" / "Demo2026.md", "Teh theorem.\n")
            rc, _out, err = build(staging, drafts)
            self.assertEqual((rc, said(err, "error", "warning")), (0, []), err)
            second_plan = (drafts / "publish-plan.json").read_bytes()
            self.assertNotEqual(first_plan, second_plan)
            # The preflight file is the one receipt that is never looked at, whatever it holds.
            T.write_text(receipts / "preflight-edition.json", COMMITTED)
            T.write_text(receipts / "edition.json", DRY_RUN)
            T.write_text(receipts / "authored-0001-0123456789ab.partial", "")
            T.write_text(receipts / "describes-001-COMMONS.md.partial", '{"committed":tr')
            T.write_text(receipts / "notes.txt", COMMITTED)
            T.write_text(drafts / "edition.receipt.json", COMMITTED)
            append(staging / "papers" / "Demo2026.md", "Adn its corollary.\n")
            rc, _out, err = build(staging, drafts)
            self.assertEqual((rc, said(err, "error", "warning")), (0, []), err)
            third_plan = (drafts / "publish-plan.json").read_bytes()
            self.assertNotEqual(second_plan, third_plan)
            (drafts / "edition.receipt.json").unlink()

            # One committed step, and the typo is fixed. Every form of receipt the script keeps counts. The receipt of
            # a step before the edition's says how to finish the edition; the edition step's, under each name the
            # script keeps it by, says never to sign that edition again.
            append(staging / "papers" / "Demo2026.md", "The theorem.\n")
            step = "describes-001-COMMONS.md"
            for name, text in (
                (step + ".json", COMMITTED),
                (step + ".partial", COMMITTED),
                ("describes-002-0123456789ab.json", COMMITTED),
                ("edition.json", COMMITTED.replace('"committed":true', '"committed": true')),
                ("edition.partial", "{\n  \"committed\" : true,\n  \"statements\": []\n}\n"),
                ("edition-0123456789ab.json", COMMITTED),
                ("edition-0123456789ab.partial", COMMITTED),
            ):
                with self.subTest(receipt=name):
                    kept = (receipts / name).read_bytes() if (receipts / name).exists() else None
                    (receipts / name).write_text(text, encoding="utf-8")
                    before = snapshot(staging, drafts)
                    rc, out, err = build(staging, drafts)
                    self.assertEqual(rc, 2, err)
                    self.assertEqual(out, "")
                    self.assertEqual(err.count("\n"), 1, err)
                    self.assertIn("Nothing was written.", err)
                    if name.startswith("edition"):
                        self.assertTrue(
                            err.startswith(
                                f"error: the edition in {drafts} is signed: {receipts} holds the receipt of its "
                                f"edition statement ({name})."
                            ),
                            err,
                        )
                        self.assertIn(
                            "Never sign that edition again: a build of it run with a new --out-drafts directory or a "
                            "new receipts folder would sign a second edition statement with the same predecessor and "
                            "fork the collection. Put a correction in the next edition: build it into a new "
                            "--out-drafts directory with --prev-edition and --prev-inventory.",
                            err,
                        )
                        self.assertNotIn("To finish that edition", err)
                        self.assertNotIn("To build again", err)
                    else:
                        self.assertTrue(
                            err.startswith(
                                f"error: part of {drafts} is signed: {receipts} holds the receipt of a committed step "
                                f"({name})."
                            ),
                            err,
                        )
                        self.assertIn(
                            "To finish that edition, run its own publish-commands.sh again with the same receipts "
                            f"folder, {receipts}: it skips what is signed.",
                            err,
                        )
                        self.assertIn("Check the store for an existing approval", err)
                        self.assertNotIn("Never sign", err)
                    self.assertEqual(snapshot(staging, drafts), before)
                    if kept is None:
                        (receipts / name).unlink()
                    else:
                        (receipts / name).write_bytes(kept)

            # Two or three of them: the first is named and the rest are counted.
            (receipts / "authored-0003-ba9876543210.json").write_text(COMMITTED, encoding="utf-8")
            (receipts / (step + ".json")).write_text(COMMITTED, encoding="utf-8")
            rc, _out, err = build(staging, drafts)
            self.assertEqual(rc, 2, err)
            self.assertIn("a committed step (authored-0003-ba9876543210.json and 1 more).", err)
            (receipts / "describes-002-0123456789ab.json").write_text(COMMITTED, encoding="utf-8")
            rc, _out, err = build(staging, drafts)
            self.assertEqual(rc, 2, err)
            self.assertIn("a committed step (authored-0003-ba9876543210.json and 2 more).", err)
            # Once the edition step is signed too, the refusal is about the edition, whatever else is signed.
            (receipts / "edition.json").write_text(COMMITTED, encoding="utf-8")
            rc, _out, err = build(staging, drafts)
            self.assertEqual(rc, 2, err)
            self.assertIn("its edition statement (edition.json). Nothing was written. Never sign", err)
            (receipts / "authored-0003-ba9876543210.json").unlink()
            (receipts / "describes-002-0123456789ab.json").unlink()
            (receipts / "edition.json").write_text(DRY_RUN, encoding="utf-8")
            # A receipt with bytes that are not UTF-8 is read all the same, and so is a .partial one cut inside a
            # character: what it says about the commit is plain ASCII.
            (receipts / (step + ".json")).unlink()
            for name, data in (
                ("edition.json", b'\xff\n{"committed": true}\n'),
                ("edition.partial", '{"committed": true, "note": "a \u00b7'.encode("utf-8")[:-1]),
            ):
                with self.subTest(receipt=name):
                    kept = (receipts / name).read_bytes() if (receipts / name).exists() else None
                    (receipts / name).write_bytes(data)
                    rc, _out, err = build(staging, drafts)
                    self.assertEqual(rc, 2, err)
                    self.assertIn(f"holds the receipt of its edition statement ({name}).", err)
                    if kept is None:
                        (receipts / name).unlink()
                    else:
                        (receipts / name).write_bytes(kept)
            (receipts / (step + ".json")).write_text(COMMITTED, encoding="utf-8")

            # The refusal comes first, with status 2, also when the staged tree has an error of its own.
            T.write_text(staging / "README.md", "Broken [link](does-not-exist.md).\n")
            before = snapshot(staging, drafts)
            rc, _out, err = build(staging, drafts)
            self.assertEqual(rc, 2, err)
            self.assertNotIn("validation error", err)
            self.assertEqual(said(err, "note"), [])
            self.assertEqual(snapshot(staging, drafts), before)
            T.write_text(staging / "README.md", "# Demo Challenge Hub\n\nSee [COMMONS](COMMONS.md).\n")

            # A receipt that cannot be read might be one: also refused. So is what is not a file: a folder, and a
            # pipe, which is not read, since the read would wait for ever.
            (receipts / (step + ".json")).unlink()
            odd = receipts / "authored-0002-ba9876543210.json"
            for make in (odd.mkdir, lambda: os.mkfifo(odd)):
                make()
                timer = unblock_later(odd) if not odd.is_dir() else None
                before = snapshot(staging, drafts)
                rc, _out, err = build(staging, drafts)
                if timer:
                    timer.cancel()
                self.assertEqual(rc, 2, err)
                self.assertEqual(err.count("\n"), 1, err)
                self.assertEqual(
                    err,
                    f"error: {odd} is not a file, so this script cannot tell whether a step of {drafts} is signed. "
                    "Nothing was written. Restore the original receipts and check the signing store before resuming. Signing a competing edition can fork the collection.\n",
                )
                self.assertEqual(snapshot(staging, drafts), before)
                odd.rmdir() if odd.is_dir() else odd.unlink()
            odd.symlink_to(root / "no-such-receipt.json")
            rc, _out, err = build(staging, drafts)
            self.assertEqual(rc, 2, err)
            self.assertTrue(err.startswith(f"error: {odd} cannot be read (No such file or directory)"), err)
            self.assertIn("can fork the collection", err)
            odd.unlink()
            # So is a receipts directory that cannot be listed.
            before = snapshot(staging, drafts)
            with mock.patch.object(Path, "iterdir", side_effect=PermissionError(13, "Permission denied")):
                rc, _out, err = build(staging, drafts)
            self.assertEqual(rc, 2, err)
            self.assertEqual(err.count("\n"), 1, err)
            self.assertTrue(err.startswith(f"error: {receipts} cannot be read (Permission denied)"), err)
            self.assertEqual(snapshot(staging, drafts), before)

            # A file or a link in the place of the receipts folder: publish-commands.sh could keep no receipt there.
            for make in (lambda p: p.write_text("not a folder\n", encoding="utf-8"), lambda p: p.symlink_to(root / "nowhere")):
                with self.subTest(receipts=make):
                    elsewhere = drafts.with_name("drafts-odd")
                    shutil.copytree(drafts, elsewhere, symlinks=True)
                    shutil.rmtree(elsewhere / "receipts")
                    make(elsewhere / "receipts")
                    before = snapshot(staging, elsewhere)
                    rc, _out, err = build(staging, elsewhere)
                    self.assertEqual(rc, 2, err)
                    self.assertEqual(
                        err,
                        f"error: {elsewhere / 'receipts'} is not a folder, so publish-commands.sh could keep no receipt "
                        f"there, and this script cannot tell whether a step of {elsewhere} is signed. Nothing was written. "
                        "Restore the original receipts and check the signing store before resuming. Signing a competing edition can fork the collection.\n",
                    )
                    self.assertEqual(snapshot(staging, elsewhere), before)
                    shutil.rmtree(elsewhere)

            # The same staging tree builds into a new directory, and into the old one once no receipt is committed.
            (receipts / (step + ".json")).write_text(COMMITTED, encoding="utf-8")
            self.assertEqual(build(staging, root / "drafts-b")[0], 0)
            self.assertEqual(build(staging, drafts)[0], 2)
            (receipts / (step + ".json")).unlink()
            self.assertEqual(build(staging, drafts)[0], 0)
            self.assertNotEqual((drafts / "publish-plan.json").read_bytes(), third_plan)
            self.assertEqual((drafts / "edition.json").read_bytes(), (root / "drafts-b" / "edition.json").read_bytes())

    def test_stopped_build_says_that_the_script_in_out_drafts_is_an_earlier_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging, drafts = root / "staging", root / "drafts"
            T.populate_minimal_staging(staging)
            good_readme = (staging / "README.md").read_text(encoding="utf-8")
            T.write_text(staging / "README.md", "Broken [link](does-not-exist.md).\n")

            def earlier(err: str) -> list[str]:
                return [line for line in err.splitlines() if "earlier build" in line]

            # Nothing to say when the directory holds no script yet.
            rc, _out, err = build(staging, drafts)
            self.assertEqual(rc, 1)
            self.assertEqual(said(err, "validation error"), ["validation error: README.md: broken relative link 'does-not-exist.md'"])
            self.assertEqual(earlier(err), [])
            self.assertFalse(drafts.exists())

            T.write_text(staging / "README.md", good_readme)
            rc, _out, err = build(staging, drafts)
            self.assertEqual((rc, earlier(err)), (0, []), err)
            script = drafts / "publish-commands.sh"

            # A validation error: the earlier drafts and script stay, and one more line says what they are.
            T.write_text(staging / "README.md", "Broken [link](does-not-exist.md).\n")
            before = snapshot(staging, drafts)
            rc, out, err = build(staging, drafts)
            self.assertEqual(rc, 1)
            self.assertEqual(out, "")
            self.assertEqual(snapshot(staging, drafts), before)
            self.assertEqual(len(said(err, "validation error")), 1, err)
            self.assertEqual(len(earlier(err)), 1, err)
            note = earlier(err)[0]
            self.assertEqual(err.splitlines()[-1], note)
            self.assertTrue(note.startswith(f"note: {script} and the drafts beside it come from an earlier build"), note)
            self.assertIn("they no longer match the staging tree", note)
            self.assertIn("Do not run that script.", note)
            self.assertIn("run this builder again", note)
            T.write_text(staging / "README.md", good_readme)

            # An edition too large to sign stops later, after the graph and the inventory were rewritten.
            append(staging / "COMMONS.md", "\nRevised.\n")
            drafts_before = snapshot(drafts)
            with mock.patch.object(bes, "SIGNED_STRING_LIMIT", 700):
                rc, _out, err = build(staging, drafts)
            self.assertEqual(rc, 1)
            self.assertEqual(len(said(err, "error")), 1, err)
            self.assertIn("error: the edition statement would be at least", err)
            self.assertEqual(earlier(err), [note])
            self.assertEqual(snapshot(drafts), drafts_before)

            # An empty staging directory.
            empty = root / "empty"
            empty.mkdir()
            rc, _out, err = build(empty, drafts)
            self.assertEqual(rc, 1)
            self.assertIn("error: no files found in staging directory", err)
            self.assertEqual(earlier(err), [note])
            self.assertEqual(snapshot(drafts), drafts_before)

            # A refused argument is not a stopped build: the tree was not looked at.
            rc, _out, err = build(staging, drafts, challenge="eigenlabs/demo challenge")
            self.assertEqual(rc, 2)
            self.assertEqual(earlier(err), [])
            self.assertEqual(snapshot(drafts), drafts_before)

            # The next build that succeeds replaces the script, and says nothing about an earlier one.
            rc, _out, err = build(staging, drafts)
            self.assertEqual((rc, earlier(err)), (0, []), err)
            self.assertNotEqual(snapshot(drafts), drafts_before)


class PreviousInventoryTests(unittest.TestCase):
    """--prev-inventory is checked before it is used, and its absence is pointed out (incremental-5, incremental-14)."""

    def test_previous_inventory_is_validated_before_use(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            T.populate_minimal_staging(staging)
            self.assertEqual(build(staging, root / "edition-001")[0], 0)
            good = json.loads((staging / "inventory.json").read_text(encoding="utf-8"))
            append(staging / "papers" / "Demo2026.md", "See also Theorem 2.\n")
            cases = 0

            def attempt(content: Any, *fragments: str) -> str:
                """Build edition 002 from this file as the previous inventory. It must be refused, in one line."""
                nonlocal cases
                cases += 1
                prev, drafts = root / f"prev-{cases:02d}.json", root / f"refused-{cases:02d}"
                if isinstance(content, bytes):
                    prev.write_bytes(content)
                elif content is not None:
                    prev.write_text(json.dumps(content), encoding="utf-8")
                before = snapshot(staging)
                rc, out, err = build(staging, drafts, "--prev-edition", OTHER_EDITION, "--prev-inventory", str(prev), tag="edition-002")
                self.assertEqual(rc, 2, f"case {cases}: {err}")
                self.assertEqual(out, "")
                self.assertEqual(err.count("\n"), 1, err)
                self.assertNotIn("Traceback", err)
                self.assertTrue(err.startswith(f"error: --prev-inventory {prev}"), err)
                self.assertIn("Pass the inventory.json of the edition named by --prev-edition", err)
                for fragment in fragments:
                    self.assertIn(fragment, err)
                self.assertFalse(drafts.exists(), "a refused build made its drafts directory")
                self.assertEqual(snapshot(staging), before)
                return err

            def changed(**keys: Any) -> dict:
                return {**good, **keys}

            def rows(*new: Any) -> dict:
                return changed(files=[*good["files"][:1], *new])

            row = good["files"][1]
            attempt(None, "cannot be read (No such file or directory)")
            (root / "prev-02.json").mkdir()
            attempt(None, "cannot be read")
            attempt(b"", "is empty")
            attempt(b" \n", "is empty")
            attempt(b"\xff\xfe{}", "is not UTF-8 text")
            attempt(b"fatal: path 'inventory.json' does not exist in 'wiki-001'\n", "is not JSON")
            attempt(json.dumps(good).encode("utf-8")[:-40], "is not JSON")
            attempt(b"[" * 100000, "is not JSON")
            attempt([good], "is not a JSON object")
            attempt("inventory", "is not a JSON object")
            # An empty object, and what a hub signed before this guide's layout: no schema.
            err = attempt({}, "does not have the schema yukon-commons-inventory/1 (it declares none)")
            self.assertIn("leave --prev-inventory out: every file is then published again", err)
            attempt({"collection": T.COLLECTION_ID, "tag": "v0.8.0", "snapshot": "2026-12-15T15:19:00Z", "files": good["files"]}, "it declares none")
            attempt(changed(schema="yukon-commons-inventory/2"), 'it declares "yukon-commons-inventory/2"')
            attempt(changed(schema="yukon-commons-frontier/1"), 'it declares "yukon-commons-frontier/1"')
            attempt(changed(schema=None), "it declares null")
            attempt(changed(collection="c" * 64), f'is the inventory of collection "{"c" * 64}", not of --collection {T.COLLECTION_ID}')
            attempt({k: v for k, v in good.items() if k != "collection"}, "is the inventory of collection null")
            attempt({k: v for k, v in good.items() if k != "files"}, 'has no list of files under "files"')
            attempt(changed(files=None), 'has no list of files under "files"')
            attempt(changed(files={row["path"]: row["content"]}), 'has no list of files under "files"')
            attempt(changed(files=[]), 'has no list of files under "files"')
            attempt(rows("COMMONS.md"), 'files[1] is not an object with a text "path"')
            attempt(rows({"content": row["content"]}), 'files[1] is not an object with a text "path"')
            attempt(rows({**row, "path": 5}), 'files[1] is not an object with a text "path"')
            attempt(rows({**row, "path": ""}), 'files[1] is not an object with a text "path"')
            for bad in (None, 7, "", "sha256:abc", "md5:" + "0" * 64, "sha256:" + "A" * 64, row["content"] + "\n", row["content"][7:]):
                attempt(rows({**row, "content": bad}), f'files[1] ("{row["path"]}") has no "content" of the form sha256:<64 hex digits>')
            attempt(rows({k: v for k, v in row.items() if k != "content"}), 'has no "content" of the form')
            attempt(rows(row, {**row, "content": "sha256:" + "0" * 64}), f'lists "{row["path"]}" twice (the second time as files[2])')
            self.assertEqual(cases, 35)

            def accepted(content: Any, name: str, tag: str = "edition-002") -> tuple[dict, str]:
                prev, drafts = root / f"{name}.json", root / name
                # Not the builder's own spacing and key order: the file is taken as its bytes are.
                prev.write_text(json.dumps(content, separators=(",", ":")), encoding="utf-8")
                rc, _out, err = build(staging, drafts, "--prev-edition", OTHER_EDITION, "--prev-inventory", str(prev), tag=tag)
                self.assertEqual(rc, 0, err)
                self.assertEqual(said(err, "error"), [])
                plan = read_plan(drafts)
                # The new inventory supersedes the file that was passed: the digest of its bytes, not of its content.
                self.assertEqual(plan["publish_blobs"][-1]["path"], "inventory.json")
                self.assertEqual(plan["publish_blobs"][-1]["supersedes"], bes.sha256_bytes(prev.read_bytes()))
                return plan, err

            # The inventory the builder wrote is taken as before.
            plan, err = accepted(good, "accepted-whole")
            self.assertEqual(said(err, "warning"), [])
            self.assertEqual([f["path"] for f in plan["publish_blobs"]], ["data/semantic-graph.jsonld", "papers/Demo2026.md", "inventory.json"])
            self.assertEqual(plan["publish_blobs"][1]["supersedes"], good["files"][-1]["content"])
            self.assertEqual(plan["reannotated"], [{"path": "concepts/example.md", "because": ["papers/Demo2026.md"]}])
            # A row needs its path and its digest, nothing more, and may carry keys this script does not know.
            bare = changed(files=[{"path": f["path"], "content": f["content"], "x-note": 1} for f in good["files"]], extra={"a": 1})
            bare_plan, err = accepted(bare, "accepted-bare")
            self.assertEqual(said(err, "warning"), [])
            self.assertEqual([f["path"] for f in bare_plan["publish_blobs"]], [f["path"] for f in plan["publish_blobs"]])
            self.assertEqual(bare_plan["skipped_unchanged"], plan["skipped_unchanged"])

            # The same tag as the one being built is most likely this build's own inventory: say so, and go on.
            _plan, err = accepted(good, "accepted-same-tag", tag="edition-001")
            warnings = said(err, "warning")
            self.assertEqual(len(warnings), 1, err)
            self.assertTrue(warnings[0].startswith(f"warning: --prev-inventory {root / 'accepted-same-tag.json'} carries the tag 'edition-001', which is the tag being built."), err)
            self.assertIn("It has to be the inventory of the edition named by --prev-edition", warnings[0])
            _plan, err = accepted(changed(tag=7), "accepted-odd-tag")
            self.assertEqual(said(err, "warning"), [])

    def test_previous_edition_without_its_inventory_is_pointed_out(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            T.populate_minimal_staging(staging)

            def warnings(*extra: str) -> tuple[list[str], dict]:
                drafts = root / f"drafts-{len(list(root.iterdir()))}"
                rc, _out, err = build(staging, drafts, *extra)
                self.assertEqual(rc, 0, err)
                return said(err, "warning"), read_plan(drafts)

            # A first edition, with the collection as its predecessor or with none named: nothing to say.
            self.assertEqual(warnings()[0], [])
            found, plan = warnings("--prev-edition", T.COLLECTION_ID)
            self.assertEqual(found, [])
            everything = len(plan["publish_blobs"])
            self.assertEqual(everything, 8)

            # The predecessor with its inventory: only what changed is published, and it supersedes.
            prev = root / "prev.json"
            prev.write_bytes((staging / "inventory.json").read_bytes())
            append(staging / "COMMONS.md", "\nRevised.\n")
            found, plan = warnings("--prev-edition", OTHER_EDITION, "--prev-inventory", str(prev), "--tag", "edition-002")
            self.assertEqual(found, [])
            self.assertEqual(len(plan["skipped_unchanged"]), 5)
            self.assertEqual([f["path"] for f in plan["publish_blobs"] if "supersedes" in f], ["COMMONS.md", "data/semantic-graph.jsonld", "inventory.json"])

            # The predecessor alone: the build goes on as before, and says what that costs.
            found, plan = warnings("--prev-edition", OTHER_EDITION, "--tag", "edition-002")
            self.assertEqual(len(found), 1, found)
            self.assertTrue(found[0].startswith("warning: --prev-edition is given without --prev-inventory"), found[0])
            self.assertIn("every file will be published again, and none will supersede its earlier version", found[0])
            self.assertIn("an inventory.json with the schema yukon-commons-inventory/1", found[0])
            self.assertIn("pass it as --prev-inventory", found[0])
            self.assertEqual(plan["prev_edition"], OTHER_EDITION)
            self.assertEqual(plan["skipped_unchanged"], [])
            self.assertEqual(len(plan["publish_blobs"]), everything)
            self.assertEqual([f["path"] for f in plan["publish_blobs"] if "supersedes" in f], [])
            self.assertEqual(len(plan["describes_drafts"]), everything - 1)

    def test_empty_prev_edition_is_refused_instead_of_branching_from_genesis(self) -> None:
        """docs/05 passes --prev-edition "${PREV_EDITION_ID}". An unset variable makes that an empty string,
        which must not be read as the genesis default: that is yukon-hub-guide#44 by another road, and the
        edition it builds is signed and never becomes current. Leaving the flag out still asks for genesis."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            T.populate_minimal_staging(staging)

            # Out altogether: the collection is the predecessor, as edition-001 wants.
            drafts = root / "drafts-absent"
            self.assertEqual(build(staging, drafts)[0], 0)
            self.assertEqual(read_plan(drafts)["prev_edition"], T.COLLECTION_ID)

            # The build wrote staging/inventory.json; keep it as a previous inventory to pass alongside.
            prev = root / "prev.json"
            prev.write_bytes((staging / "inventory.json").read_bytes())

            # Empty: refused, with nothing built, whether or not an inventory comes with it.
            for extra in ([], ["--prev-inventory", str(prev)]):
                drafts = root / f"drafts-empty-{len(extra)}"
                rc, out, err = build(staging, drafts, "--prev-edition", "", *extra)
                self.assertEqual(rc, 2, out)
                self.assertIn("error: --prev-edition must be 64 lowercase hex characters:", err)
                self.assertFalse((drafts / "edition.json").exists())


class ChallengeTests(unittest.TestCase):
    """--challenge goes into every logical ID as it is, so it has to fit there (graph-7)."""

    def test_challenge_is_segments_of_unreserved_characters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            T.populate_linked_staging(staging)
            before = snapshot(staging)
            refused = (
                "eigenlabs/demo challenge", "", " ", "/", "/eigenlabs", "eigenlabs/", "eigenlabs//demo", "eigenlabs/demo\n",
                "eigenlabs:demo", "eigenlabs/démo", "eigenlabs/demo%20x", "eigenlabs/demo#1", "eigenlabs/demo?x", "a\\b",
                'a"b', "a<b>", "eigenlabs/demo\tx", "eigenlabs/demo　", "eigenlabs/demo!", "eigenlabs/(demo)", "a,b", "a+b",
            )
            for n, challenge in enumerate(refused):
                with self.subTest(challenge=challenge):
                    rc, out, err = build(staging, root / f"refused-{n}", challenge=challenge)
                    self.assertEqual(rc, 2, err)
                    self.assertEqual(out, "")
                    self.assertEqual(len(err.splitlines()), 1, err)
                    self.assertTrue(err.startswith(f"error: --challenge {challenge!r} is not a Yukon challenge slug"), err)
                    self.assertIn("ASCII letters and digits, '-', '.', '_' and '~'", err)
                    self.assertFalse((root / f"refused-{n}").exists())
                    self.assertEqual(snapshot(staging), before)

            # The slugs of the hubs that exist, and every unreserved character.
            accepted = (
                "eigenlabs/demo", "eigenlabs/shrincspl-us/full", "eigenlabs/hermite-svp-pareto-v3", "eigenlabs/consensus-fast",
                "eigenlabs/binary-field-discrete-log", "proximity-prize/proximity-prize", "demo", "A.b_c~d-9/Z0",
            )
            for n, challenge in enumerate(accepted):
                with self.subTest(challenge=challenge):
                    for path in (staging / "data").glob("*.json"):
                        doc = json.loads(path.read_text())
                        doc["challenge"] = challenge
                        path.write_text(json.dumps(doc))
                    rc, _out, err = build(staging, root / f"accepted-{n}", challenge=challenge)
                    self.assertEqual(rc, 0, err)
                    graph = json.loads((staging / "data" / "semantic-graph.jsonld").read_text(encoding="utf-8"))
                    logical = {
                        value["@id"]
                        for node in graph["@graph"]
                        for values in node.values()
                        if isinstance(values, list)
                        for value in values
                        if isinstance(value, dict) and value.get("@id", "").startswith("urn:rc:yukon:")
                    }
                    self.assertIn(f"urn:rc:yukon:{challenge}:paper:Knuth%201997", logical)
                    self.assertEqual([iri for iri in logical if bes.IRI_UNSAFE_RE.search(iri)], [])


class RefreshAnnotationsTests(unittest.TestCase):
    """publish-plan.json and stdout say when --refresh-annotations was used and what it added (incremental-13)."""

    def test_plan_and_stdout_record_the_refresh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ed = Editions(self, Path(tmp))
            T.populate_minimal_staging(ed.staging)
            concept, paper = "concepts/example.md", "papers/Demo2026.md"

            # On a first edition every file is new: the flag adds nothing, and the builder says so.
            plan, drafts = ed.build("--refresh-annotations")
            self.assertIs(plan["refresh_annotations"], True)
            self.assertEqual(REFRESHED_LINE.findall(ed.out), ["0"])
            self.assertIsNone(ed.printed_count())

            # Without the flag the plan says false and no such line is printed.
            append(ed.staging / paper, "See also Theorem 2.\n")
            plan, drafts = ed.build()
            self.assertIs(plan["refresh_annotations"], False)
            self.assertNotIn("--refresh-annotations", ed.out)
            self.assertEqual(ed.printed_count(), 1)
            self.assertEqual(set(drafts), {paper, "data/semantic-graph.jsonld", concept})

            # With it, every file is annotated. `reannotated` still lists only the page whose link moved,
            # and the other unchanged files are counted on a line of their own.
            append(ed.staging / paper, "And Theorem 3.\n")
            plan, drafts = ed.build("--refresh-annotations")
            inventory = json.loads((ed.staging / "inventory.json").read_text(encoding="utf-8"))
            self.assertIs(plan["refresh_annotations"], True)
            self.assertEqual(set(drafts), {f["path"] for f in inventory["files"]})
            self.assertEqual(plan["reannotated"], [{"path": concept, "because": [paper]}])
            self.assertEqual(ed.printed_count(), 1)
            unchanged = set(plan["skipped_unchanged"])
            self.assertEqual(unchanged, {"COMMONS.md", "README.md", concept, "data/frontier.json", "overview/00-contract-and-thresholds.md"})
            self.assertEqual(REFRESHED_LINE.findall(ed.out), [str(len(unchanged) - 1)])
            changed = {f["path"] for f in plan["publish_blobs"]} - {"inventory.json"}
            self.assertEqual(len(drafts), len(changed) + len(plan["reannotated"]) + int(REFRESHED_LINE.findall(ed.out)[0]))
            self.assertIn('("refresh_annotations" is true in publish-plan.json)', ed.out)

            # Nothing moved: the flag alone accounts for every unchanged file.
            T.write_text(ed.staging / "COMMONS.md", "# COMMONS.md: Demo Challenge\n\nRevised contract.\n")
            plan, drafts = ed.build("--refresh-annotations")
            self.assertEqual(plan["reannotated"], [])
            self.assertIsNone(ed.printed_count())
            self.assertEqual(REFRESHED_LINE.findall(ed.out), [str(len(plan["skipped_unchanged"]))])
            self.assertEqual(len(plan["skipped_unchanged"]), 5)


# The warning commons gives an edition whose predecessor is not the resource's current edition. It holds a
# bracket of its own, so a test of it is also a test that the script's grep does not stop at the first one.
WARNING = (
    "predecessor " + OTHER_EDITION + " is not an authorized edition of " + T.COLLECTION_ID + " in this store "
    "(not held): this edition will not be current for a reader holding the same evidence. members[0] is kept. "
    "The resource's current edition is " + "e" * 64
)

FAKE_COMMONS = r'''
"""Stands in for `commons publish` in the test of publish-commands.sh: signs nothing, reads no key.
Like commons, it keeps the bytes of a `--content` file in blobs/sha256/."""
import hashlib
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
store = Path.cwd()
if args[0] == "verify":
    current = os.getenv("FAKE_CURRENT", args[1])
    if os.getenv("FAKE_ADVANCE") and (store / "statements").exists():
        current = os.environ["FAKE_ADVANCE"]
    view = {"resource": args[1], "current": current}
    if "FAKE_INVENTORY" in os.environ:
        view["membership"] = {"members": [{"by": "content", "member_role": "inventory",
                                            "member": os.environ["FAKE_INVENTORY"]}]}
    print(os.getenv("FAKE_VERIFY_REPORT", json.dumps({"resource_view": view})))
    sys.exit(int(os.getenv("FAKE_VERIFY_EXIT", "0")))
calls = store / "fake-commons.calls"
subject = next(args[i + 1] for i, arg in enumerate(args) if arg in ("--draft", "--content"))
dry = "--dry-run" in args
# FAKE_WARNING: the text of the warning this fake gives, so the test module stays its one authority.
WARNING = os.environ.get("FAKE_WARNING", "a warning")
with calls.open("a", encoding="utf-8") as fh:
    fh.write(("dry-run " if dry else "publish ") + subject + "\n")
if dry:
    # FAKE_DRY_RUN: "sized" answers as commons 9acf988 and later do, "unsized" as v1.0.0-rc.1 does
    # (no signed_bytes), "refused" as either does for an edition over the limit.
    # "refused-cut" is "refused" without the line feed at the end of the answer.
    # "warned" is accepted with the warning for an approval ID used as the predecessor.
    # "warned-lines" is the same answer written across several lines, as a wrapper that reformats it would.
    # "empty-warnings" carries an array holding only a space, which is no warning at all.
    answer = os.environ.get("FAKE_DRY_RUN", "sized")
    if answer in ("refused", "refused-cut"):
        said = json.dumps({"class": "operational", "committed": False, "exit": 2, "peer_text": "operational: size limit (size limit 65536)", "title": "refused: size limit"}, separators=(",", ":"))
        sys.stdout.write(said if answer == "refused-cut" else said + "\n")
        sys.exit(2)
    # The pinned CLI writes sizes on the edition statement, warnings on the envelope.
    edition = {"kind": "edition"}
    body = {"committed": False, "dry_run": True, "statements": [edition]}
    if answer != "unsized":
        size = int(os.environ.get("FAKE_SIGNED_BYTES", "1255"))
        edition.update(signed_bytes=size, signed_bytes_limit=65536)
        if answer == "top-level":
            body.update(edition)
            del body["statements"]
        elif answer == "split":
            body["signed_bytes_limit"] = edition.pop("signed_bytes_limit")
        elif answer == "conflicting":
            body.update(signed_bytes=1, signed_bytes_limit=65536)
        elif answer == "bad-type":
            edition["signed_bytes"] = str(size)
        elif answer == "partial":
            del edition["signed_bytes_limit"]
    if answer in ("warned", "warned-lines"):
        body["warnings"] = [WARNING]
    if answer == "empty-warnings":
        body["warnings"] = []
    if answer == "warned-lines":
        print(json.dumps(body, indent=1))
    elif answer == "empty-warnings":
        # The same empty array, written with a space in it: "warnings": [ ].
        print(json.dumps(body, separators=(",", ":")).replace('"warnings":[]', '"warnings": [ ]'))
    else:
        print(json.dumps(body, separators=(",", ":")))
    sys.exit(0)
# FAKE_REFUSE: a step whose draft or content path has this in it is refused, and nothing is signed.
# FAKE_REFUSE_HOW: "cut" ends the answer without its line feed and exits 4; "stderr" answers on stderr only, exit 3.
refuse = os.environ.get("FAKE_REFUSE")
if refuse and refuse in subject:
    answer = json.dumps({"class": "reader policy", "committed": False, "exit": 2, "title": "refused: fake"}, separators=(",", ":"))
    how = os.environ.get("FAKE_REFUSE_HOW", "")
    if how == "stderr":
        print("refused: fake", file=sys.stderr)
        sys.exit(3)
    if how == "cut":
        sys.stdout.write(answer)
        sys.exit(4)
    print(answer)
    sys.exit(2)
if "--content" in args:
    data = Path(subject).read_bytes()
    blobs = store / "blobs" / "sha256"
    blobs.mkdir(parents=True, exist_ok=True)
    (blobs / hashlib.sha256(data).hexdigest()).write_bytes(data)
number = len(calls.read_text(encoding="utf-8").splitlines())
statement = hashlib.sha256(f"{number} {subject}".encode("utf-8")).hexdigest()
log = store / "statements" / "ed25519-fake"
log.mkdir(parents=True, exist_ok=True)
(log / statement).write_text("{}", encoding="utf-8")
signed = {"committed": True, "statements": [{"kind": "fake", "statement": statement}]}
if os.environ.get("FAKE_WARN") and os.environ["FAKE_WARN"] in subject:
    signed["warnings"] = [WARNING]
if os.environ.get("FAKE_TRUNCATE"):
    print("{")
    sys.exit(0)
print(json.dumps(signed, separators=(",", ":")))
'''


class PublishScriptTests(unittest.TestCase):
    """publish-commands.sh resumes without signing a finished step again (incremental-4)."""

    def test_script_says_what_a_second_run_can_and_cannot_promise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            T.populate_minimal_staging(root / "staging")
            self.assertEqual(build(root / "staging", root / "drafts")[0], 0)
            script = (root / "drafts" / "publish-commands.sh").read_text(encoding="utf-8")
            comments = " ".join(line.lstrip("# ") for line in script.splitlines() if line.startswith("#"))
            self.assertIn("a finished step is skipped by its receipt and is not signed again", comments)
            self.assertIn("The one step that was running when the script was cut off", comments)
            self.assertIn("can be signed a second time: the store then holds two identical statements", comments)
            self.assertIn("`commons fsck` and `commons verify` accept", comments)
            self.assertIn("Do not run build_edition_staging.py again with this directory as --out-drafts", comments)
            self.assertNotIn("nothing is signed twice", script.lower())
            doc = " ".join((bes.generate_publish_script.__doc__ or "").split())
            self.assertIn("a finished step is not signed again", doc)
            self.assertIn("can still be signed a second time", doc)
            self.assertIn("two identical statements", doc)
            self.assertNotIn("nothing is signed twice", doc)

    def test_preflight_after_a_refusal_and_without_a_reported_size(self) -> None:
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            staging, drafts, store = root / "staging", root / "drafts", root / "store"
            T.populate_minimal_staging(staging)
            self.assertEqual(build(staging, drafts)[0], 0)
            plan = read_plan(drafts)
            T.write_text(store / "rc-store", '{"layout":"rc-store/1"}\n')
            T.write_text(root / "fake_commons.py", FAKE_COMMONS)
            fake = root / "fake-commons"
            fake.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(root / "fake_commons.py"))} "$@"\n', encoding="utf-8")
            os.chmod(fake, 0o755)
            script = drafts / "publish-commands.sh"
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "COMMONS": str(fake), "COMMONS_KEY": "the-fake-reads-no-key"}

            def run(answer: str) -> subprocess.CompletedProcess:
                return subprocess.run(
                    [bash, str(script)], cwd=store, env={**env, "FAKE_DRY_RUN": answer}, capture_output=True, text=True
                )

            # commons refuses the dry run: the script says so, shows the answer, and signs nothing.
            done = run("refused")
            self.assertEqual((done.returncode, done.stdout), (1, ""))
            self.assertIn("error: commons refused the dry run of the edition statement, so nothing was signed.", done.stderr)
            self.assertIn('"title":"refused: size limit"', done.stderr)
            self.assertFalse((store / "statements").exists())
            calls = (store / "fake-commons.calls").read_text(encoding="utf-8").splitlines()
            self.assertEqual(calls, [f"dry-run {drafts / 'edition.json'}"])
            # An answer without its line feed still ends its line.
            done = run("refused-cut")
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertTrue(done.stderr.endswith('"title":"refused: size limit"}\n'), done.stderr)

            if not AS_ROOT:
                # The shell cannot write the answer of the dry run: commons is not run, and nothing is said of a refusal.
                preflight = drafts / "receipts" / "preflight-edition.json"
                preflight.write_bytes(b"")
                os.chmod(preflight, 0o444)
                done = run("sized")
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertIn(f"error: cannot write {preflight}, so commons was not run", done.stderr)
                self.assertNotIn("refused the dry run", done.stderr)
                self.assertEqual(len((store / "fake-commons.calls").read_text(encoding="utf-8").splitlines()), 2)
                preflight.unlink()

            # A commons that does not report the size (v1.0.0-rc.1): the script goes on and says what it could not check.
            done = run("unsized")
            self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
            lines = done.stdout.splitlines()
            self.assertEqual(
                lines[:2],
                [
                    "preflight ok: commons accepted the dry run. It does not report the size (commons 9acf988 and later do);",
                    f"the builder counted at least {plan['estimated_edition_bytes']} of 65536 signed bytes for a bare-key signer.",
                ],
            )
            steps = len(plan["publish_blobs"]) + len(plan["describes_drafts"]) + 1
            self.assertEqual(sum(1 for line in lines if line.startswith("done ")), steps)
            self.assertTrue(lines[-1].startswith("approval statement: "))
            self.assertEqual(len(list((store / "statements" / "ed25519-fake").iterdir())), steps)

    def test_margin_and_a_step_that_commons_refuses(self) -> None:
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            staging, drafts, store = root / "staging", root / "drafts", root / "store"
            T.populate_minimal_staging(staging)
            self.assertEqual(build(staging, drafts)[0], 0)
            plan = read_plan(drafts)
            T.write_text(store / "rc-store", '{"layout":"rc-store/1"}\n')
            T.write_text(root / "fake_commons.py", FAKE_COMMONS)
            fake = root / "fake-commons"
            fake.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(root / "fake_commons.py"))} "$@"\n', encoding="utf-8")
            os.chmod(fake, 0o755)
            script = drafts / "publish-commands.sh"
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "COMMONS": str(fake), "COMMONS_KEY": "the-fake-reads-no-key"}

            def run(**more: str) -> subprocess.CompletedProcess:
                return subprocess.run([bash, str(script)], cwd=store, env={**env, **more}, capture_output=True, text=True)

            # 16 bytes stay clear of the limit: an edition of 65,521 signed bytes is refused before anything is signed.
            done = run(FAKE_SIGNED_BYTES="65521")
            self.assertEqual((done.returncode, done.stdout), (1, ""))
            self.assertIn("error: the edition statement would be 65521 of 65536 signed bytes.", done.stderr)
            self.assertFalse((store / "statements").exists())

            # 65,520 passes. Then commons refuses the edition step: the script says so, shows the answer and stops.
            edition = next(
                line.split()[1] for line in script.read_text(encoding="utf-8").splitlines() if line.startswith("run_step edition-")
            )

            def stopped(status: int) -> str:
                return f"error: commons stopped at {edition} with exit status {status}. Its stdout follows; its stderr, if any, is above."

            answer = '{"class":"reader policy","committed":false,"exit":2,"title":"refused: fake"}'
            again = "Run this script again once the cause is fixed: the steps that are done are skipped."
            done = run(FAKE_SIGNED_BYTES="65520", FAKE_REFUSE="edition.json")
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertEqual(done.stdout.splitlines()[0], "preflight ok: the edition statement is 65520 of 65536 signed bytes")
            self.assertEqual(done.stderr.splitlines(), [stopped(2), answer, again])
            steps = len(plan["publish_blobs"]) + len(plan["describes_drafts"])
            self.assertEqual(sum(1 for line in done.stdout.splitlines() if line.startswith("done ")), steps)
            self.assertFalse((drafts / "receipts" / "edition.json").exists())

            # An answer without a line feed at its end stays on a line of its own; an answer on stderr only is above.
            done = run(FAKE_SIGNED_BYTES="65520", FAKE_REFUSE="edition.json", FAKE_REFUSE_HOW="cut")
            self.assertEqual((done.returncode, done.stderr.splitlines()), (4, [stopped(4), answer, again]), done.stderr)
            done = run(FAKE_SIGNED_BYTES="65520", FAKE_REFUSE="edition.json", FAKE_REFUSE_HOW="stderr")
            self.assertEqual((done.returncode, done.stderr.splitlines()), (3, ["refused: fake", stopped(3), again]), done.stderr)

            # A folder where a receipt goes would be passed over as no receipt, and its step signed on every run:
            # the script stops before commons is run at all.
            calls = store / "fake-commons.calls"
            before = calls.read_text(encoding="utf-8").splitlines()

            def not_a_file(receipt: Path) -> str:
                return (
                    f"error: {receipt} is not a file, so nothing was signed. If it is a folder, or a link to one, that "
                    "holds a .partial file of this step, an earlier run moved the step's receipt there: put that file "
                    f"at {receipt} in its place. If not, remove {receipt}. Then run this script again."
                )

            for name in (f"{edition}.partial", sorted(p.name for p in (drafts / "receipts").glob("authored-*.json"))[0]):
                receipt = drafts / "receipts" / name
                kept = receipt.read_bytes()
                receipt.unlink()
                receipt.mkdir()
                done = run(FAKE_SIGNED_BYTES="65520")
                self.assertEqual((done.returncode, done.stdout), (1, ""), name)
                self.assertEqual(done.stderr.splitlines(), [not_a_file(receipt)])
                self.assertEqual(calls.read_text(encoding="utf-8").splitlines(), before, name)
                receipt.rmdir()
                receipt.write_bytes(kept)

            # A link to nothing, a link to a folder and a pipe are no receipts either, and a receipt that cannot be
            # read would be taken for none: the script stops before commons is run at all, and says what to do.
            # Its advice moves no receipt away: a receipt moved away is a step signed again.
            name = sorted(p.name for p in (drafts / "receipts").glob("authored-*.json"))[0]
            receipt = drafts / "receipts" / name
            kept = receipt.read_bytes()
            folder = root / "a-folder"
            folder.mkdir()
            shut = root / "shut"

            def link_to(target: Path) -> str:
                return (
                    f"error: {receipt} is a link to {target}, which this script cannot open: it is missing, or a folder "
                    "on the way to it cannot be entered. Nothing was signed. If the step was signed in an earlier run, "
                    "put its receipt where the link points, or fix the permissions of the folders on the way; if not, "
                    "remove the link. Then run this script again."
                )

            cases = [
                (lambda: receipt.symlink_to(root / "no-such-receipt.json"), link_to(root / "no-such-receipt.json")),
                (lambda: receipt.symlink_to(folder), not_a_file(receipt)),
                (lambda: os.mkfifo(receipt), not_a_file(receipt)),
            ]
            if not AS_ROOT:
                cases.append((
                    lambda: (receipt.write_bytes(kept), os.chmod(receipt, 0)),
                    f"error: {receipt} cannot be read, so nothing was signed: make it readable and run this script "
                    "again.",
                ))
                # The receipt is there, in a folder the script cannot enter: the link is not said to be to nothing.
                cases.append((
                    lambda: (shut.mkdir(), (shut / name).write_bytes(kept), receipt.symlink_to(shut / name), os.chmod(shut, 0o600)),
                    link_to(shut / name),
                ))
            for make, said in cases:
                receipt.unlink()
                make()
                done = run(FAKE_SIGNED_BYTES="65520")
                if shut.exists():
                    os.chmod(shut, 0o700)
                    shutil.rmtree(shut)
                self.assertEqual((done.returncode, done.stdout, done.stderr.splitlines()), (1, "", [said]), said)
                self.assertEqual(calls.read_text(encoding="utf-8").splitlines(), before, said)
                self.assertFalse((drafts / "receipts" / ".lock").exists(), said)
            receipt.unlink()

            # What is in the receipts folder where no receipt of this script goes is not looked at.
            receipts = drafts / "receipts"
            (receipts / "notes").mkdir()
            os.mkfifo(receipts / "a-pipe.json")
            (receipts / "old-edition.json").symlink_to(root / "no-such-receipt.json")
            # The answer of the dry run is no receipt, but a pipe there would keep the script waiting for ever.
            (receipts / "preflight-edition.json").unlink()
            os.mkfifo(receipts / "preflight-edition.json")
            done = run(FAKE_SIGNED_BYTES="65520")
            self.assertEqual(
                (done.returncode, done.stdout, done.stderr.splitlines()),
                (1, "", [f"error: {receipts / 'preflight-edition.json'} is not a file, so nothing was signed: remove it "
                         "and run this script again."]),
            )
            (receipts / "preflight-edition.json").unlink()
            if not AS_ROOT:
                # A receipts folder that can be entered but not listed changes nothing: the script lists nothing.
                receipt.write_bytes(kept)
                os.chmod(receipt, 0)
                os.chmod(receipts, 0o300)
                done = run(FAKE_SIGNED_BYTES="65520")
                os.chmod(receipts, 0o755)
                self.assertEqual(
                    (done.returncode, done.stdout, done.stderr.splitlines()),
                    (1, "", [f"error: {receipt} cannot be read, so nothing was signed: make it readable and run this "
                             "script again."]),
                )
                receipt.unlink()
            self.assertEqual(calls.read_text(encoding="utf-8").splitlines(), before)

            # One run at a time: while the lock is there, another run signs nothing.
            (receipts / ".lock").mkdir()
            done = run(FAKE_SIGNED_BYTES="65520")
            self.assertEqual(
                (done.returncode, done.stdout, done.stderr.splitlines()),
                (1, "", [f"error: {receipts / '.lock'} is there: another run of this script is signing, or one was "
                         "killed before it could remove it. Nothing was signed. If no other run is going on, remove "
                         f"{receipts / '.lock'} and run this script again."]),
            )
            self.assertTrue((receipts / ".lock").is_dir())
            (receipts / ".lock").rmdir()
            if not AS_ROOT:
                # A receipts folder the script cannot write in: it cannot take the lock, and says why.
                os.chmod(receipts, 0o555)
                done = run(FAKE_SIGNED_BYTES="65520")
                os.chmod(receipts, 0o755)
                self.assertEqual(
                    (done.returncode, done.stdout, done.stderr.splitlines()),
                    (1, "", [f"error: cannot write in {receipts}, so nothing was signed: make it a folder this script "
                             "can write in, or set RECEIPTS to one, and run this script again"]),
                )
                self.assertFalse((receipts / ".lock").exists())
            self.assertEqual(calls.read_text(encoding="utf-8").splitlines(), before)

            # commons that cannot be run did not refuse anything.
            for commons in (root / "no-such-commons", root / "fake_commons.py", root, "no-such-commons"):
                done = run(FAKE_SIGNED_BYTES="65520", COMMONS=str(commons))
                self.assertEqual(
                    (done.returncode, done.stdout, done.stderr.splitlines()),
                    (1, "", [f"error: cannot run {commons} (not found, or not a program), so nothing was signed: set "
                             "COMMONS to the commons program, or put commons on PATH."]),
                )
            self.assertEqual(calls.read_text(encoding="utf-8").splitlines(), before)
            # A link to a receipt is a receipt: its step is skipped below.
            linked = root / "linked-receipt.json"
            linked.write_bytes(kept)
            receipt.symlink_to(linked)

            if not AS_ROOT:
                # The shell cannot write the step's output: commons is not run, and the script does not say it was.
                partial = drafts / "receipts" / f"{edition}.partial"
                partial.write_bytes(b"")
                os.chmod(partial, 0o444)
                done = run(FAKE_SIGNED_BYTES="65520")
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIn(f"error: cannot write {partial}, so commons was not run", done.stderr)
                self.assertNotIn("commons stopped", done.stderr)
                self.assertEqual(calls.read_text(encoding="utf-8").splitlines(), before + [f"dry-run {drafts / 'edition.json'}"])
                partial.unlink()

            # Run again once the cause is gone: what was done is skipped, and the edition is signed.
            done = run()
            self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
            lines = done.stdout.splitlines()
            self.assertEqual(sum(1 for line in lines if line.startswith("skip ")), steps)
            self.assertIn(f"skip {receipt.stem} (already published)", lines)
            self.assertIn(f"done {edition}", lines)
            self.assertEqual(len(list((store / "statements" / "ed25519-fake").iterdir())), steps + 1)

    def test_a_warned_dry_run_stops_the_run_before_anything_is_signed(self) -> None:
        """commons accepts an approval ID as predecessor: exit 0, with the
        reason in `warnings`. Signed, it is never current, and no later step and no check of the store says so.
        The dry run already holds that answer, so the script stops there, with nothing signed to undo."""
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            staging, drafts, store = root / "staging", root / "drafts", root / "store"
            T.populate_minimal_staging(staging)
            self.assertEqual(build(staging, drafts)[0], 0)
            plan = read_plan(drafts)
            T.write_text(store / "rc-store", '{"layout":"rc-store/1"}\n')
            T.write_text(root / "fake_commons.py", FAKE_COMMONS)
            fake = root / "fake-commons"
            fake.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(root / "fake_commons.py"))} "$@"\n', encoding="utf-8")
            os.chmod(fake, 0o755)
            script = drafts / "publish-commands.sh"
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "COMMONS": str(fake),
                "COMMONS_KEY": "the-fake-reads-no-key", "FAKE_WARNING": WARNING,
            }

            def run(**more: str) -> subprocess.CompletedProcess:
                return subprocess.run([bash, str(script)], cwd=store, env={**env, **more}, capture_output=True, text=True)

            # Show the warning, keep the full receipt on disk, and distinguish a fresh run from a retry.
            done = run(FAKE_DRY_RUN="warned")
            self.assertEqual((done.returncode, done.stdout), (1, ""))
            self.assertIn(WARNING, done.stderr)
            self.assertNotIn("signed_bytes", done.stderr)
            self.assertIn("resource_view.current", done.stderr)
            self.assertIn("Build the drafts again", done.stderr)
            self.assertFalse((store / "statements").exists())
            self.assertEqual(
                (store / "fake-commons.calls").read_text(encoding="utf-8").splitlines(),
                [f"dry-run {drafts / 'edition.json'}"],
            )
            # It is the warning that stopped it, not the size: the same answer reports a size well under the limit.
            preflight = json.loads((drafts / "receipts" / "preflight-edition.json").read_text(encoding="utf-8"))
            self.assertEqual((preflight["committed"], preflight["dry_run"], preflight["warnings"]), (False, True, [WARNING]))
            statement = preflight["statements"][0]
            self.assertLess(statement["signed_bytes"] + 16, statement["signed_bytes_limit"])

            # The same answer written across several lines is the same answer: a receipt is read whole.
            done = run(FAKE_DRY_RUN="warned-lines")
            self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)
            self.assertIn("error: nothing was signed.", done.stderr)
            self.assertFalse((store / "statements").exists())

            # An array holding only a space is no warning: a clean run is not stopped by the layout of one.
            done = run(FAKE_DRY_RUN="empty-warnings")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(done.stderr, "")
            self.assertIn('"warnings": [ ]', (drafts / "receipts" / "preflight-edition.json").read_text(encoding="utf-8"))
            steps = len(plan["publish_blobs"]) + len(plan["describes_drafts"]) + 1
            self.assertEqual(len(list((store / "statements" / "ed25519-fake").iterdir())), steps)
            for name in ("statements",):
                shutil.rmtree(store / name)
            for receipt in (drafts / "receipts").glob("*.json"):
                receipt.unlink()

            # Only the value 1 turns the stop off. 0 and an empty value stop, and a value the script does
            # not know is refused rather than read as 1: a wrapper exporting a false cannot sign by accident.
            for value in ("0", ""):
                done = run(FAKE_DRY_RUN="warned", COMMONS_ALLOW_WARNINGS=value)
                self.assertEqual((done.returncode, done.stdout), (1, ""), f"COMMONS_ALLOW_WARNINGS={value!r}")
                self.assertIn("error: nothing was signed.", done.stderr)
                self.assertFalse((store / "statements").exists(), f"COMMONS_ALLOW_WARNINGS={value!r}")
            for value in ("false", "no", "true", "2", "1 "):
                done = run(FAKE_DRY_RUN="warned", COMMONS_ALLOW_WARNINGS=value)
                self.assertEqual((done.returncode, done.stdout), (2, ""), f"COMMONS_ALLOW_WARNINGS={value!r}")
                self.assertIn("error: COMMONS_ALLOW_WARNINGS must be 1, 0 or unset", done.stderr)
                self.assertIn(f"[{value}]", done.stderr)
                self.assertFalse((store / "statements").exists(), f"COMMONS_ALLOW_WARNINGS={value!r}")

            # A previously allowed run may already have signed everything except the edition.
            done = run(FAKE_DRY_RUN="warned", COMMONS_ALLOW_WARNINGS="1", FAKE_REFUSE="edition.json")
            self.assertEqual(done.returncode, 2, done.stderr)
            signed = set((store / "statements" / "ed25519-fake").iterdir())
            self.assertEqual(len(signed), steps - 1)
            retry = run(FAKE_DRY_RUN="warned")
            self.assertEqual(retry.returncode, 1, retry.stderr)
            self.assertNotIn("nothing was signed", retry.stderr)
            self.assertNotIn("Build the drafts again", retry.stderr)
            self.assertIn("same drafts and receipts", retry.stderr)
            self.assertEqual(set((store / "statements" / "ed25519-fake").iterdir()), signed)

            # An operator who has read it can go on. Only the edition remains to sign.
            done = run(FAKE_DRY_RUN="warned", COMMONS_ALLOW_WARNINGS="1")
            self.assertEqual(done.returncode, 0, done.stderr)
            said = done.stderr.splitlines()
            self.assertIn(WARNING, said[1])
            self.assertEqual(said[2], "COMMONS_ALLOW_WARNINGS=1 is set: signing in spite of the warnings.")
            self.assertEqual(sum(1 for line in done.stdout.splitlines() if line.startswith("done ")), 1)
            self.assertEqual(len(list((store / "statements" / "ed25519-fake").iterdir())), steps)

    def test_a_signed_step_that_warns_is_reported_and_does_not_stop_the_run(self) -> None:
        """A warning on a step that is already signed cannot be refused away, so the script says what commons
        said and goes on. Before, every `warnings` array went to its receipt and was never shown."""
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            staging, drafts, store = root / "staging", root / "drafts", root / "store"
            T.populate_minimal_staging(staging)
            self.assertEqual(build(staging, drafts)[0], 0)
            plan = read_plan(drafts)
            T.write_text(store / "rc-store", '{"layout":"rc-store/1"}\n')
            T.write_text(root / "fake_commons.py", FAKE_COMMONS)
            fake = root / "fake-commons"
            fake.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(root / "fake_commons.py"))} "$@"\n', encoding="utf-8")
            os.chmod(fake, 0o755)
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "COMMONS": str(fake),
                "COMMONS_KEY": "the-fake-reads-no-key", "FAKE_WARNING": WARNING, "FAKE_WARN": "/COMMONS.md",
            }
            # The one step whose content path ends in /COMMONS.md. Its describes draft is 001-COMMONS.md.json,
            # which FAKE_WARN does not match, so exactly one step of the run warns.
            blob = next(b for b in plan["publish_blobs"] if b["path"] == "COMMONS.md")
            warned_step = "authored-0001-" + blob["content"][len("sha256:"):][:12]
            done = subprocess.run(
                [bash, str(drafts / "publish-commands.sh")], cwd=store, env=env, capture_output=True, text=True
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            said = done.stderr.splitlines()
            self.assertEqual(len(said), 2, done.stderr)
            self.assertEqual(said[0], f"warning: commons finished {warned_step} with warnings. Its answer follows.")
            self.assertIn(WARNING, said[1])
            # The step is done: its receipt is in place, with the warning kept in it, and the run went to the end.
            steps = len(plan["publish_blobs"]) + len(plan["describes_drafts"]) + 1
            self.assertEqual(sum(1 for line in done.stdout.splitlines() if line.startswith("done ")), steps)
            self.assertEqual(len(list((store / "statements" / "ed25519-fake").iterdir())), steps)
            receipt = json.loads((drafts / "receipts" / f"{warned_step}.json").read_text(encoding="utf-8"))
            self.assertEqual(receipt["warnings"], [WARNING])

    def test_a_staged_path_reaches_commons_as_written(self) -> None:
        """The script names a staged file in quotes: a `$(...)`, a backquote, a `$` or a quote in its path is
        neither run nor expanded. Before, `concepts/a$(touch INJECTED).md` ran `touch INJECTED`."""
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            staging, drafts, store = root / "staging", root / "drafts", root / "store"
            T.populate_minimal_staging(staging)
            odd = [
                "concepts/a$(touch INJECTED).md", "concepts/b`touch INJECTED`.md", "concepts/c$x.md",
                'concepts/d".md', "concepts/e'f.md", "concepts/g\\h.md", "concepts/i j;touch INJECTED.md",
            ]
            for i, rel in enumerate(odd):
                T.write_text(staging / rel, f"---\nid: odd-{i}\ntitle: Odd {i}\n---\n# Odd {i}\n")
            # The inventory's schema allows none of these names, so the builder stops on each (docs/03 §4). The
            # script quotes a path all the same: with that check set aside, the names reach it.
            rc, _out, err = build(staging, drafts)
            self.assertEqual((rc, len(said(err, "validation error"))), (1, len(odd)), err)
            self.assertTrue(all("inventory.json does not match schemas/inventory.schema.json: $.files[" in line for line in said(err, "validation error")), err)
            with mock.patch.object(bes.hub_data, "file_findings", return_value=([], None)):
                rc, _out, err = build(staging, drafts)
            self.assertEqual((rc, said(err, "error", "validation error")), (0, []), err)
            plan = read_plan(drafts)
            self.assertEqual(sorted(item["path"] for item in plan["publish_blobs"] if item["path"] in odd), sorted(odd))
            T.write_text(store / "rc-store", '{"layout":"rc-store/1"}\n')
            T.write_text(root / "fake_commons.py", FAKE_COMMONS)
            fake = root / "fake-commons"
            fake.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(root / "fake_commons.py"))} "$@"\n', encoding="utf-8")
            os.chmod(fake, 0o755)
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "COMMONS": str(fake), "COMMONS_KEY": "the-fake-reads-no-key"}
            done = subprocess.run([bash, str(drafts / "publish-commands.sh")], cwd=store, env=env, capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
            self.assertEqual(sorted(p.name for p in store.iterdir()), ["blobs", "fake-commons.calls", "rc-store", "statements"])
            self.assertFalse((root / "INJECTED").exists())
            calls = (store / "fake-commons.calls").read_text(encoding="utf-8").splitlines()
            for rel in odd:
                self.assertIn(f"publish {staging / rel}", calls)

    def test_step_that_finished_while_the_shell_was_stopped_is_not_signed_again(self) -> None:
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            staging, drafts, store = root / "staging", root / "drafts", root / "store"
            T.populate_minimal_staging(staging)
            self.assertEqual(build(staging, drafts)[0], 0)
            plan = read_plan(drafts)
            T.write_text(store / "rc-store", '{"layout":"rc-store/1"}\n')
            T.write_text(root / "fake_commons.py", FAKE_COMMONS)
            fake = root / "fake-commons"
            fake.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(root / "fake_commons.py"))} "$@"\n', encoding="utf-8")
            os.chmod(fake, 0o755)
            script = drafts / "publish-commands.sh"
            receipts = drafts / "receipts"
            steps = [line.split()[1] for line in script.read_text(encoding="utf-8").splitlines() if line.startswith("run_step ")]
            self.assertEqual(len(steps), len(plan["publish_blobs"]) + len(plan["describes_drafts"]) + 1)
            self.assertEqual(len(set(steps)), len(steps))
            self.assertRegex(steps[-1], r"^edition-[0-9a-f]{12}$")
            authored = [step for step in steps if step.startswith("authored-")]
            describes = [step for step in steps if step.startswith("describes-")]
            self.assertEqual((len(authored), len(describes)), (8, 7))
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "COMMONS": str(fake), "COMMONS_KEY": "the-fake-reads-no-key"}

            def publish() -> list[str]:
                done = subprocess.run([bash, str(script)], cwd=store, env=env, capture_output=True, text=True)
                self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
                return done.stdout.splitlines()

            def calls() -> list[str]:
                return (store / "fake-commons.calls").read_text(encoding="utf-8").splitlines()

            def signed() -> int:
                return len(list((store / "statements" / "ed25519-fake").iterdir()))

            def kept() -> dict[str, bytes]:
                return {p.name: p.read_bytes() for p in sorted(receipts.iterdir())}

            # A whole run, then a second one that has nothing to do.
            lines = publish()
            self.assertEqual(lines[0], "preflight ok: the edition statement is 1255 of 65536 signed bytes")
            self.assertEqual(lines[1:-1], [f"done {step}" for step in steps])
            first = kept()
            # The edition's receipt is kept at edition.json as well, where docs/05 reads the approval ID.
            self.assertEqual(sorted(first), sorted([f"{step}.json" for step in steps] + ["edition.json", "preflight-edition.json"]))
            self.assertEqual(first["edition.json"], first[f"{steps[-1]}.json"])
            approval = json.loads(first["edition.json"])["statements"][0]["statement"]
            self.assertEqual(lines[-1], f"approval statement: {approval}")
            self.assertEqual((len(calls()), signed()), (len(steps) + 1, len(steps)))
            lines = publish()
            self.assertEqual(lines[:-1], [f"skip {step} (already published)" for step in steps])
            self.assertEqual((len(calls()), signed(), kept()), (len(steps) + 1, len(steps), first))

            # The shell was stopped after commons had finished a step and before the receipt was put in
            # place: the step's whole output is there as <step>.partial. One authored step, one
            # describes step and the edition step are left like that.
            left = [authored[2], describes[1], steps[-1]]
            for step in left:
                (receipts / f"{step}.json").rename(receipts / f"{step}.partial")
            lines = publish()
            adopted = "(finished in an earlier run; its receipt was put in place)"
            self.assertEqual(
                lines[:-1],
                [f"skip {step} {adopted}" if step in left else f"skip {step} (already published)" for step in steps],
            )
            self.assertEqual(lines[-1], f"approval statement: {approval}")
            # Nothing was signed, not even previewed, and the receipts are where a finished run leaves them.
            self.assertEqual((len(calls()), signed(), kept()), (len(steps) + 1, len(steps), first))

            # A committed receipt from another store needs reconciliation before retrying.
            missing = receipts / f"{describes[5]}.json"
            elsewhere = '{"committed":true,"statements":[{"kind":"fake","statement":"' + "9" * 64 + '"}]}\n'
            missing.write_text(elsewhere)
            blocked = subprocess.run([bash, str(script)], cwd=store, env=env, capture_output=True, text=True)
            self.assertEqual(blocked.returncode, 1, blocked.stderr)
            self.assertIn(str(missing), blocked.stderr)
            self.assertEqual((len(calls()), signed()), (len(steps) + 1, len(steps)))
            missing.write_bytes(first[missing.name])

            # Empty interrupted output or a dry run may be retried.
            again = {authored[0]: "", describes[0]: DRY_RUN}
            for step, text in again.items():
                (receipts / f"{step}.json").unlink()
                (receipts / f"{step}.partial").write_text(text, encoding="utf-8")
            lines = publish()
            self.assertEqual(
                lines[:-1], [f"done {step}" if step in again else f"skip {step} (already published)" for step in steps]
            )
            self.assertEqual((len(calls()), signed()), (len(steps) + 1 + 2, len(steps) + 2))
            self.assertEqual(sorted(kept()), sorted(first))
            self.assertEqual([call.split()[0] for call in calls()[-2:]], ["publish"] * 2)

            # The builder does not build into this directory again: its edition is signed, and is never signed again.
            before = snapshot(staging, drafts)
            rc, _out, err = build(staging, drafts)
            self.assertEqual(rc, 2, err)
            self.assertTrue(
                err.startswith(
                    f"error: the edition in {drafts} is signed: {receipts} holds the receipt of its edition statement "
                    f"({steps[-1]}.json). Nothing was written. Never sign that edition again"
                ),
                err,
            )
            self.assertEqual(snapshot(staging, drafts), before)


class RelationAndRoleRuleTests(unittest.TestCase):
    """Re-annotation cases that a deliberate break of the rule used to pass (incremental-6 to incremental-11)."""

    def test_edited_or_added_relation_target_gets_a_new_annotation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ed = Editions(self, Path(tmp))
            T.populate_minimal_staging(ed.staging)
            concept, overview, waits, later = "concepts/example.md", "overview/00-contract-and-thresholds.md", "leads/waits.md", "concepts/later.md"
            T.write_text(ed.staging / waits, f"---\nid: waits\nrelations:\n  - {{ rel: extends, target: {later} }}\n---\n# Waits\n")
            plan, drafts = ed.build()
            first = {f["path"]: f["content"] for f in plan["publish_blobs"]}
            self.assertEqual(links(drafts[concept], "/bounds"), [first[overview]])
            self.assertEqual(links(drafts[waits], "/extends"), [])

            # Only the target of the concept's `bounds` relation changes, and the lead's target appears.
            append(ed.staging / overview, "\nRevised threshold.\n")
            T.write_text(ed.staging / later, "# Later\n")
            plan, drafts = ed.build()
            changed = {f["path"]: f["content"] for f in plan["publish_blobs"]}
            self.assertNotIn(concept, changed)
            self.assertNotIn(waits, changed)
            self.assertNotEqual(changed[overview], first[overview])
            self.assertEqual(plan["reannotated"], [{"path": concept, "because": [overview]}, {"path": waits, "because": [later]}])
            self.assertEqual(links(drafts[concept], "/bounds"), [changed[overview]])
            self.assertEqual(links(drafts[waits], "/extends"), [changed[later]])
            self.assertEqual(drafts[concept]["about"]["content"], first[concept])
            self.assertEqual(ed.printed_count(), 2)

    def test_relation_target_that_was_a_data_file_by_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ed = Editions(self, Path(tmp))
            T.populate_minimal_staging(ed.staging)
            tracks, frontier = "leads/tracks.md", "data/frontier.json"
            T.write_text(ed.staging / tracks, "---\nid: tracks\nrelations:\n  - { rel: bounds, target: frontier }\n---\n# Tracks\n")
            plan, drafts = ed.build()
            first = {f["path"]: f["content"] for f in plan["publish_blobs"]}
            self.assertEqual(links(drafts[tracks], "/bounds"), [first[frontier]])

            # The data file goes away. It is no page, and the lead named it by its file name, not its path.
            (ed.staging / frontier).unlink()
            plan, drafts = ed.build()
            self.assertEqual(plan["reannotated"], [{"path": tracks, "because": [frontier]}])
            self.assertEqual(links(drafts[tracks], "/bounds"), [])
            self.assertEqual(
                [(row["reference"], row["problem"]) for row in plan["references"]["unresolved"] if row["page"] == tracks],
                [("frontier", "no-such-page")],
            )
            self.assertEqual(ed.printed_count(), 1)

    def test_path_target_that_went_away_and_that_the_page_itself_answers_to(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ed = Editions(self, Path(tmp))
            T.populate_minimal_staging(ed.staging)
            at_path, page = "leads/first.md", "leads/self.md"
            T.write_text(ed.staging / at_path, "---\nid: first\n---\n# First\n")
            T.write_text(ed.staging / page, f"---\nid: {at_path}\nrelations:\n  - {{ rel: extends, target: {at_path} }}\n---\n# Self\n")
            plan, drafts = ed.build()
            first = {f["path"]: f["content"] for f in plan["publish_blobs"]}
            self.assertEqual(links(drafts[page], "/extends"), [first[at_path]])
            self.assertEqual(plan["references"]["self"], [])

            # The file at the path goes away. The string is now the page's own id, so the entry is no link.
            (ed.staging / at_path).unlink()
            plan, drafts = ed.build()
            self.assertEqual(plan["reannotated"], [{"path": page, "because": [at_path]}])
            self.assertEqual(links(drafts[page], "/extends"), [])
            self.assertEqual(plan["references"]["self"], [{"field": "relations", "page": page, "reference": at_path}])
            self.assertEqual(ed.printed_count(), 1)

    def test_previous_inventory_without_roles_counts_a_file_for_every_kind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ed = Editions(self, root)
            T.populate_minimal_staging(ed.staging)
            concept, note, citing = "concepts/example.md", "papers/knuth-taocp.md", "leads/sorting.md"
            T.write_text(ed.staging / note, "---\nid: Knuth1997\n---\n# The Art of Computer Programming\n")
            T.write_text(ed.staging / citing, "---\nid: sorting\ncites: [Knuth1997]\n---\n# Sorting\n")
            plan, drafts = ed.build()
            self.assertEqual(len(links(drafts[citing], "/cites")), 1)
            with_roles = root / "with-roles.json"
            with_roles.write_bytes((ed.staging / "inventory.json").read_bytes())
            inventory = json.loads(with_roles.read_text(encoding="utf-8"))
            self.assertEqual({row["role"] for row in inventory["files"] if row["path"] == note}, {"paper-note"})
            for row in inventory["files"]:
                del row["role"]
            without_roles = root / "without-roles.json"
            without_roles.write_text(json.dumps(inventory), encoding="utf-8")

            # The paper note stops answering to its key: the lead's citation now names no staged file.
            T.write_text(ed.staging / note, "---\nid: Knuth1997a\n---\n# The Art of Computer Programming\n")

            # A row without a role could have been anything. So the edited file counts as a paper note
            # for the lead's citation, and as a case study for the concept's unresolved submission.
            plan, drafts = ed.build(prev_inventory=without_roles)
            self.assertEqual(plan["reannotated"], [{"path": path, "because": [note]} for path in (concept, citing)])
            self.assertEqual(links(drafts[citing], "/cites"), [])
            self.assertEqual(ed.printed_count(), 2)

            # With the role the inventory records, the same edit is that of a paper note only.
            plan, drafts = ed.build(prev_inventory=with_roles)
            self.assertEqual(plan["reannotated"], [{"path": citing, "because": [note]}])
            self.assertEqual(links(drafts[citing], "/cites"), [])
            self.assertNotIn(concept, drafts)
            self.assertEqual(ed.printed_count(), 1)

    def test_because_lists_every_file_that_moved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ed = Editions(self, Path(tmp))
            T.populate_minimal_staging(ed.staging)
            page, a, b = "concepts/pair.md", "papers/a.md", "papers/b.md"
            T.write_text(ed.staging / a, "---\nid: A2020\n---\n# A\n")
            T.write_text(ed.staging / b, "---\nid: B2020\n---\n# B\n")
            T.write_text(ed.staging / page, "---\nid: pair\ncites: [B2020, A2020]\n---\n# Pair\n")
            ed.build()
            append(ed.staging / a, "Second version.\n")
            append(ed.staging / b, "Second version.\n")
            plan, drafts = ed.build()
            changed = {f["path"]: f["content"] for f in plan["publish_blobs"]}
            self.assertEqual(plan["reannotated"], [{"path": page, "because": [a, b]}])
            self.assertEqual(links(drafts[page], "/cites"), [changed[b], changed[a]])
            self.assertEqual(ed.printed_count(), 1)

    def test_printed_count_is_the_number_of_reannotated_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ed = Editions(self, Path(tmp))
            T.populate_linked_staging(ed.staging)
            plan, drafts = ed.build()
            self.assertEqual(plan["reannotated"], [])
            self.assertIsNone(ed.printed_count())

            # Two pages cite the paper note that changes; four drafts are written.
            append(ed.staging / "papers" / "Demo2026.md", "See also Theorem 2.\n")
            plan, drafts = ed.build()
            self.assertEqual([row["path"] for row in plan["reannotated"]], ["concepts/example.md", "leads/example-lead.md"])
            self.assertEqual(len(drafts), 4)
            self.assertEqual(ed.printed_count(), 2)
            self.assertIn('(see "reannotated" in publish-plan.json)', ed.out)

            # A new file that nothing links to: drafts are written, no page is annotated again, and the
            # line is not printed.
            T.write_text(ed.staging / "overview" / "01-notes.md", "---\nid: notes\n---\n# Notes\n")
            plan, drafts = ed.build()
            self.assertEqual(plan["reannotated"], [])
            self.assertEqual(set(drafts), {"overview/01-notes.md", "data/semantic-graph.jsonld"})
            self.assertIsNone(ed.printed_count())

            # The count is of the listed files whatever else is drafted, also under --refresh-annotations.
            append(ed.staging / "concepts" / "example.md", "\nMore.\n")
            plan, drafts = ed.build("--refresh-annotations")
            self.assertEqual(
                plan["reannotated"],
                [{"path": path, "because": ["concepts/example.md"]} for path in ("leads/example-lead.md", "submissions/12345678.md")],
            )
            self.assertGreater(len(drafts), 4)
            self.assertEqual(ed.printed_count(), 2)


if __name__ == "__main__":
    unittest.main()

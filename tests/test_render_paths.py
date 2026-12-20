"""render_wiki_tree.py writes the reading tree into --out and nowhere else (guide issue #38).

--out may not be the store, be inside it or hold it, or be in any other store, however the path is spelled,
and a --store or --out that cannot be resolved, such as a path through a link loop, is refused. No file of
the tree is written through a link, inventory.json included, a file already in --out is replaced, not
written through, even a hard link, and --clean removes a link in --out without following it. The layout
docs/05 describes, with the hub clone, the `wiki` worktree and work/ side by side, still renders.
The calls here name the inventory by its digest, so no commons binary is needed; --pin takes the same paths.

The shared helpers are test_scripts's, imported as a module so that its test classes run once.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_scripts as T


def snapshot(top: Path) -> dict[str, tuple]:
    """Everything under `top`, links not followed: each file's bytes, each link's target, each folder."""
    seen: dict[str, tuple] = {}
    for dirpath, dirnames, filenames in os.walk(top):
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            rel = p.relative_to(top).as_posix()
            if p.is_symlink():
                seen[rel] = ("link", os.readlink(p))
            elif p.is_dir():
                seen[rel] = ("folder",)
            else:
                seen[rel] = ("file", p.read_bytes())
    return seen


def case_insensitive(folder: Path) -> bool:
    """Whether the file system that holds `folder` takes two names that differ only by letter case for one."""
    probe = folder / "Case-Probe"
    probe.write_text("")
    try:
        return (folder / "case-probe").exists()
    finally:
        probe.unlink()


class RenderPathTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # docs/05 Prerequisite 4, one level down: the hub clone, the `wiki` worktree and work/ side by side.
        self.top = Path(tmp.name) / "hubs"
        self.work = self.top / "work"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            _staging, _drafts, store, self.inv = T.build_store(self.work)
        self.hub = self.top / "demo-commons-hub"
        store.rename(self.hub)
        (self.hub / ".git").mkdir()
        self.wiki = self.top / "wiki"
        self.wiki.mkdir()
        (self.wiki / ".git").write_text("gitdir: ../demo-commons-hub/.git/worktrees/wiki\n")  # as `git worktree add` leaves it

    def link(self, target: Path | str, name: Path) -> None:
        try:
            os.symlink(target, name)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"cannot make a link here: {exc}")

    def render(self, out: Path | str, clean: bool = False, store: Path | str | None = None, inventory: str | None = None) -> tuple[int, str]:
        """Run the renderer. Returns its exit status and what it wrote to stderr."""
        args = ["--store", str(store or self.hub), "--inventory-digest", inventory or self.inv, "--out", str(out)]
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = T.rwt.main(args + (["--clean"] if clean else []))
        return rc, err.getvalue()

    def assert_rendered(self, out: Path) -> None:
        """`out` holds the edition's tree and nothing else, and none of it is a link."""
        self.assertEqual(T.vhw.audit_hub(self.hub, inventory_digest=self.inv, wiki_dir=out), [])
        self.assertEqual([rel for rel, entry in snapshot(out).items() if entry[0] == "link"], [])

    def test_an_out_that_overlaps_the_store_is_refused_before_anything_is_changed(self) -> None:
        h = self.hub
        self.link(h / "statements", self.top / "link-to-statements")
        self.link(self.top, self.work / "link-to-the-top")
        self.link(h, self.work / "link-to-the-clone")
        cases = [
            # (what --out is, --out, --clean, what the refusal says)
            ("the store", h, True, "is the store"),
            ("the store, without --clean", h, False, "is the store"),
            ("statements/", h / "statements", True, "is inside the store"),
            ("statements/, without --clean", h / "statements", False, "is inside the store"),
            ("a signer's log", h / "statements" / T.SIGNER_DIR, True, "is inside the store"),
            ("blobs/", h / "blobs", True, "is inside the store"),
            ("blobs/sha256/", h / "blobs" / "sha256", True, "is inside the store"),
            ("a folder in the clone's .git", h / ".git" / "wiki-out", True, "is inside the store"),
            ("a folder not made yet, in the store", h / "wiki-out" / "deeper", False, "is inside the store"),
            ("the folder that holds the clone", self.top, True, "holds the store"),
            ("the folder that holds the clone, without --clean", self.top, False, "holds the store"),
            ("the folder above that", self.top.parent, True, "holds the store"),
            ("the store, as `.` with a trailing slash", f"{h}/./", True, "is the store"),
            ("statements/ written with `..`", f"{self.work}/../{h.name}/blobs/../statements", True, "is inside the store"),
            ("statements/ with a trailing slash", f"{h / 'statements'}/", True, "is inside the store"),
            ("the store through a link", self.work / "link-to-the-clone", True, "is the store"),
            ("statements/ through a link", self.top / "link-to-statements", True, "is inside the store"),
            ("a folder not made yet, through a link to statements/", self.top / "link-to-statements" / "new", False, "is inside the store"),
            ("the folder that holds the clone, through a link", self.work / "link-to-the-top", True, "holds the store"),
        ]
        before = snapshot(self.top)
        for what, out, clean, said in cases:
            with self.subTest(what):
                rc, err = self.render(out, clean=clean)
                self.assertEqual(rc, 2, err)
                self.assertIn(said, err)
                self.assertIn("Nothing was written or deleted", err)
                self.assertEqual(snapshot(self.top), before)

        # The check comes before the inventory is read: an inventory the store does not hold is not reached.
        rc, err = self.render(h / "statements", clean=True, inventory="sha256:" + "0" * 64)
        self.assertEqual(rc, 2, err)
        self.assertIn("is inside the store", err)
        # The same store named another way is still the store.
        rc, err = self.render(self.top / "link-to-statements" / "..", clean=True, store=f"{self.work}/../{h.name}/")
        self.assertEqual(rc, 2, err)
        self.assertIn("is the store", err)
        self.assertEqual(snapshot(self.top), before)

    def test_a_store_named_through_a_link_is_the_same_store(self) -> None:
        linked = self.work / "link-to-the-clone"
        self.link(self.hub, linked)
        before = snapshot(self.top)
        for what, out, said in (
            ("statements/", self.hub / "statements", "is inside the store"),
            ("the folder that holds the clone", self.top, "holds the store"),
            ("the same link", linked, "is the store"),
        ):
            with self.subTest(what):
                rc, err = self.render(out, clean=True, store=linked)
                self.assertEqual(rc, 2, err)
                self.assertIn(said, err)
                self.assertEqual(snapshot(self.top), before)
        rc, err = self.render(self.work / "wiki-out", clean=True, store=linked)
        self.assertEqual(rc, 0, err)
        self.assert_rendered(self.work / "wiki-out")

    def test_a_path_through_a_link_loop_is_refused(self) -> None:
        # At a link loop, resolve() on Python 3.12 and older gives up and folds a `..` after the loop away by
        # name, which can leave a link in the path; the folders above that link are then not the real ones.
        # Python 3.13 and later resolve these paths, and the store checks refuse them.
        elsewhere = self.top.parent / "elsewhere"  # beside the folder that holds the clone, not inside it
        elsewhere.mkdir()
        for folder in (self.work, elsewhere):
            self.link(folder / "loop-b", folder / "loop-a")
            self.link(folder / "loop-a", folder / "loop-b")
        self.link("../demo-commons-hub/statements", self.work / "to-statements")
        self.link(self.hub, elsewhere / "to-the-clone")
        resolves_past_a_loop = sys.version_info >= (3, 13)
        before = snapshot(self.top.parent)
        for what, out, store, said in (
            ("--out through a loop, `..` and a link to statements/", f"{self.work}/loop-a/../to-statements", None,
             "is inside the store" if resolves_past_a_loop else "cannot resolve --out"),
            ("--store through a loop, `..` and a link to the clone; --out holds the clone", self.top,
             f"{elsewhere}/loop-a/../to-the-clone",
             "holds the store" if resolves_past_a_loop else "cannot resolve --store"),
            ("--out inside a loop", self.work / "loop-a" / "wiki-out", None, "cannot resolve --out"),
            ("--store that is a loop", self.work / "wiki-out", self.work / "loop-a", "cannot resolve --store"),
        ):
            with self.subTest(what):
                rc, err = self.render(out, clean=True, store=store)
                self.assertEqual(rc, 2, err)
                self.assertIn(said, err)
                self.assertIn("Nothing was written or deleted", err)
                self.assertEqual(snapshot(self.top.parent), before)

    def test_letter_case_does_not_hide_the_store(self) -> None:
        upper_statements = self.top / self.hub.name.upper() / "statements"
        upper_top = self.top.parent / self.top.name.upper()
        insensitive = case_insensitive(self.top)
        before, store_before = snapshot(self.top), snapshot(self.hub)
        if insensitive:
            for out, said in ((upper_statements, "is inside the store"), (upper_top, "holds the store")):
                with self.subTest(out=out.name):
                    rc, err = self.render(out, clean=True)
                    self.assertEqual(rc, 2, err)
                    self.assertIn(said, err)
                    self.assertEqual(snapshot(self.top), before)
        else:
            # On a case-sensitive file system these are other folders, beside the store, and the tree renders there.
            for out in (upper_statements, upper_top):
                with self.subTest(out=out.name):
                    rc, err = self.render(out, clean=True)
                    self.assertEqual(rc, 0, err)
                    self.assert_rendered(out)
                    self.assertEqual(snapshot(self.hub), store_before)

    def test_an_out_that_is_not_a_folder_is_refused(self) -> None:
        a_file = self.work / "a-file"
        a_file.write_text("not a folder\n")
        self.link(self.work / "loop-b", self.work / "loop-a")
        self.link(self.work / "loop-a", self.work / "loop-b")
        before = snapshot(self.top)
        for what, out, said in (
            ("a file", a_file, "is not a folder"),
            ("a folder inside a file", a_file / "wiki-out", "cannot be made"),
            ("a link loop", self.work / "loop-a", "cannot resolve --out"),
        ):
            with self.subTest(what):
                rc, err = self.render(out, clean=True)
                self.assertEqual(rc, 2, err)
                self.assertIn(said, err)
                self.assertEqual(snapshot(self.top), before)

    def test_an_out_below_a_folder_that_cannot_be_searched_is_an_error_not_a_traceback(self) -> None:
        locked = self.work / "locked"
        locked.mkdir()
        os.chmod(locked, 0o600)
        self.addCleanup(os.chmod, locked, 0o700)
        if os.access(locked, os.X_OK):
            self.skipTest("this user can search any folder")
        for clean in (False, True):
            with self.subTest(clean=clean):
                rc, err = self.render(locked / "sub" / "wiki-out", clean=clean)
                self.assertEqual(rc, 1, err)
                self.assertIn("Permission denied", err)
                self.assertIn("Nothing was written.", err)

    def test_an_out_in_any_other_store_is_refused(self) -> None:
        other = self.top / "other-hub"
        T.write_text(other / "rc-store", '{"layout":"rc-store/1"}\n')
        T.write_text(other / "statements" / T.SIGNER_DIR / ("a" * 64), "a statement\n")
        T.write_text(other / "blobs" / "sha256" / ("b" * 64), "a blob\n")
        self.link(other / "statements", self.work / "link-to-other-statements")
        looks = self.work / "looks-like-a-store"
        (looks / "statements").mkdir(parents=True)
        inside = f"is inside the store {other.resolve()}, which holds an rc-store file"
        before = snapshot(self.top)
        for what, out, clean, said in (
            ("a folder that holds rc-store", other, False, "holds an rc-store file, so it is a store"),
            ("statements/ of another store", other / "statements", True, inside),
            ("statements/ of another store, without --clean", other / "statements", False, inside),
            ("a signer's log in another store", other / "statements" / T.SIGNER_DIR, True, inside),
            ("blobs/sha256/ of another store", other / "blobs" / "sha256", True, inside),
            ("a folder not made yet, in another store", other / "wiki-out" / "deeper", False, inside),
            ("statements/ of another store, through a link", self.work / "link-to-other-statements", True, inside),
            ("a folder that holds statements/, with --clean", looks, True, "holds blobs/ or statements/"),
        ):
            with self.subTest(what):
                rc, err = self.render(out, clean=clean)
                self.assertEqual(rc, 2, err)
                self.assertIn(said, err)
                self.assertEqual(snapshot(self.top), before)

        # Only a file named rc-store marks a store: a folder of that name above --out does not.
        (self.work / "rc-store").mkdir()
        rc, err = self.render(self.work / "wiki-out", clean=True)
        self.assertEqual(rc, 0, err)
        self.assert_rendered(self.work / "wiki-out")

    def test_clean_removes_a_link_without_following_it(self) -> None:
        out = self.work / "wiki-out"
        outside = self.top / "outside"
        T.write_text(outside / "folder" / "keep.md", "kept\n")
        T.write_text(outside / "file.md", "kept\n")
        T.write_text(out / ".git" / "HEAD", "ref: refs/heads/wiki\n")
        T.write_text(out / "real-folder" / "page.md", "stale\n")
        self.link(outside / "folder", out / "linked-folder")
        self.link(outside / "folder", out / "real-folder" / "linked-folder")
        self.link(outside / "file.md", out / "linked-file.md")
        self.link(outside / "file.md", out / "README.md")  # where a file of the tree goes
        self.link(outside / "folder", out / "concepts")  # where a folder of the tree goes
        self.link(outside / "missing", out / "dangling")
        kept = snapshot(outside)

        rc, err = self.render(out, clean=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual(snapshot(outside), kept)
        self.assertEqual((out / ".git" / "HEAD").read_text(), "ref: refs/heads/wiki\n")
        self.assertFalse(os.path.lexists(out / "dangling"))
        self.assert_rendered(out)

    def test_inventory_json_is_written_through_no_link(self) -> None:
        out = self.work / "wiki-out"
        out.mkdir()
        outside = self.top / "outside.json"
        outside.write_text('{"mine": true}\n')
        for what, target in (
            ("a file outside --out", outside),
            ("a file inside --out", "notes.md"),
            ("a file that does not exist", self.top / "missing.json"),  # nor is it made: the snapshot would show it
        ):
            with self.subTest(what):
                for p in out.iterdir():
                    p.unlink()
                (out / "notes.md").write_text("notes\n")
                self.link(target, out / "inventory.json")
                before = snapshot(self.top)
                rc, err = self.render(out)
                self.assertEqual(rc, 1, err)
                self.assertIn("inventory.json is a link", err)
                self.assertIn("Nothing was written.", err)
                self.assertEqual(snapshot(self.top), before)

        # --clean removes the link, not what it points to, and the tree renders.
        rc, err = self.render(out, clean=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual(outside.read_text(), '{"mine": true}\n')
        self.assert_rendered(out)

    def test_member_files_are_written_through_no_link_either(self) -> None:
        outside = self.top / "outside"
        T.write_text(outside / "folder" / "keep.md", "kept\n")
        T.write_text(outside / "file.md", "kept\n")
        cases = [
            ("a link at a page", "README.md", lambda p: self.link(outside / "file.md", p), "is a link"),
            ("a link at a page, to a file inside --out", "README.md", lambda p: self.link("COMMONS.md", p), "is a link"),
            ("a link at a folder on the way", "concepts", lambda p: self.link(outside / "folder", p), "is a link"),
            ("a file where a folder goes", "concepts", lambda p: p.write_text("x\n"), "is not a folder"),
            ("a folder where a page goes", "README.md", lambda p: p.mkdir(), "is not a file"),
        ]
        for i, (what, name, make, said) in enumerate(cases):
            with self.subTest(what):
                out = self.work / f"wiki-out-{i}"
                out.mkdir()
                (out / "COMMONS.md").write_text("an earlier render\n")
                make(out / name)
                before = snapshot(self.top)
                rc, err = self.render(out)
                self.assertEqual(rc, 1, err)
                self.assertIn(said, err)
                self.assertIn("Nothing was written.", err)
                self.assertEqual(snapshot(self.top), before)  # inventory.json was not written first, as it was before #38

                rc, err = self.render(out, clean=True)
                self.assertEqual(rc, 0, err)
                self.assert_rendered(out)
        self.assertEqual((outside / "file.md").read_text(), "kept\n")
        self.assertEqual(sorted(p.name for p in (outside / "folder").iterdir()), ["keep.md"])

    def test_a_file_already_in_out_is_replaced_not_written_through(self) -> None:
        out = self.work / "wiki-out"
        rc, err = self.render(out, clean=True)
        self.assertEqual(rc, 0, err)
        umask = os.umask(0)
        os.umask(umask)
        self.assertEqual(stat.S_IMODE((out / "README.md").stat().st_mode), 0o666 & ~umask)  # as open() makes a file

        # A hard link to a store blob at a name of the tree: README.md to the inventory's blob, and
        # inventory.json to README.md's blob. Writing through either would change the store.
        blobs = self.hub / "blobs" / "sha256"
        linked = {
            "README.md": blobs / self.inv.split(":", 1)[1],
            "inventory.json": blobs / hashlib.sha256((out / "README.md").read_bytes()).hexdigest(),
        }
        for name, blob in linked.items():
            (out / name).unlink()
            try:
                os.link(blob, out / name)
            except OSError as exc:
                self.skipTest(f"cannot make a hard link here: {exc}")
        os.chmod(out / "COMMONS.md", 0o600)
        store_before = snapshot(self.hub)

        rc, err = self.render(out)  # without --clean, so the hard links are still there when the tree is written
        self.assertEqual(rc, 0, err)
        self.assertEqual(snapshot(self.hub), store_before)
        for name, blob in linked.items():
            self.assertFalse(os.path.samefile(out / name, blob), name)
        self.assertEqual(stat.S_IMODE((out / "COMMONS.md").stat().st_mode), 0o600)  # a file replaced keeps its mode
        self.assert_rendered(out)

    def test_a_failed_write_leaves_no_temporary_file(self) -> None:
        out = self.work / "wiki-out"
        with mock.patch.object(T.rwt.os, "replace", side_effect=OSError(28, "No space left on device")):
            rc, err = self.render(out, clean=True)
        self.assertEqual(rc, 1, err)
        self.assertIn("No space left on device", err)
        self.assertEqual([p.name for p in out.rglob("*")], [])

        rc, err = self.render(out, clean=True)
        self.assertEqual(rc, 0, err)
        self.assert_rendered(out)

    def test_the_layout_docs05_describes_renders(self) -> None:
        T.write_text(self.work / "wiki-out" / "stale.md", "from the last edition\n")
        store_before = snapshot(self.hub)
        cwd = os.getcwd()
        os.chdir(self.hub)  # docs/05 runs the renderer from the hub clone, with --store .
        try:
            for out, clean in (
                ("../work/wiki-out", True),
                ("../work/wiki-out", False),
                ("../wiki", True),
                ("../work/wiki-out-new/not-made-yet", False),
            ):
                with self.subTest(out=out, clean=clean):
                    rc, err = self.render(out, clean=clean, store=".")
                    self.assertEqual(rc, 0, err)
                    self.assert_rendered(self.hub / out)
        finally:
            os.chdir(cwd)
        self.assertFalse((self.work / "wiki-out" / "stale.md").exists())
        self.assertEqual((self.wiki / ".git").read_text(), "gitdir: ../demo-commons-hub/.git/worktrees/wiki\n")
        self.assertEqual(snapshot(self.hub), store_before)


if __name__ == "__main__":
    unittest.main()

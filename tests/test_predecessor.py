"""Validate the current publication inputs before writing any drafts."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_contributed as C
import test_scripts as T


class PredecessorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stage = self.root / "staging"
        T.write_text(self.stage / "README.md", "# Hub")
        T.write_text(self.stage / "data/frontier.csv", "score\n12\n")

    def build(self, name, *args):
        rc, err = T.run_builder(self.stage, self.root / name, *args)
        self.assertEqual(rc, 0, err)
        return json.loads((self.root / name / "publish-plan.json").read_bytes())

    def test_verify_failure_keeps_the_reason(self):
        for stdout, stderr, reason in (
            (b'{"causes":[{"state":"contested"}],"resource_view":{"membership":"omit-me"}}', b"", "contested"),
            (b'{"status":"no statement held"}', b"", "no statement held"),
            (b'{"title":"Cannot verify","detail":"missing store"}', b"", "missing store"),
            (b'{"detail":"omit-me"}', b"first line\nlast line\n", "last line"),
            (b"invalid JSON", b"", "exited 3"),
        ):
            with self.subTest(reason=reason), mock.patch.object(T.hi.subprocess, "run") as run:
                run.return_value = mock.Mock(returncode=3, stdout=stdout, stderr=stderr)
                with self.assertRaises(T.hi.InventoryError) as error:
                    T.hi.run_commons_report(self.root, T.COLLECTION_ID, "commons")
                self.assertIn(reason, str(error.exception))
                self.assertNotIn("omit-me", str(error.exception))
                self.assertFalse(str(error.exception).endswith(": "))

    def test_predecessor_binding(self):
        collection, edition, digest = T.COLLECTION_ID, "d" * 64, "sha256:" + "e" * 64
        view = {"resource": collection, "current": edition,
                "membership": {"members": [{"by": "content", "member": digest, "member_role": "inventory"}]}}
        with mock.patch.object(T.hi, "run_commons_report", return_value={"resource_view": view}):
            T.bes.verify_predecessor(self.root, collection, edition, digest)
            for prev, inv in ((edition, "sha256:" + "f" * 64), ("b" * 64, digest)):
                with self.assertRaises(T.bes.ArgumentError) as error:
                    T.bes.verify_predecessor(self.root, collection, prev, inv)
                for value in ((edition, prev) if prev != edition else (digest, inv)):
                    self.assertIn(value, str(error.exception))

    def test_current_required_without_inventory(self):
        collection, current = T.COLLECTION_ID, "e" * 64
        store = self.root / "store"
        C.hub_genesis(store)
        report = {"resource_view": {"resource": collection, "current": current}}
        with mock.patch.object(T.hi, "run_commons_report", return_value=report):
            for extra in ((), ("--prev-edition", "b" * 64)):
                rc, err = T.run_builder(self.stage, self.root / "out", "--store", str(store), *extra)
                self.assertEqual(rc, 2, err)
                self.assertIn("resource_view.current", err)
                self.assertFalse((self.root / "out").exists())
                self.assertFalse((self.stage / "inventory.json").exists())
            self.assertTrue(self.build("good", "--store", str(store), "--prev-edition", current)["predecessor_checked"])

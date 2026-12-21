"""Terms and predecessor checks before signing."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_data_schemas as D
import test_negatives as N
import test_scripts as T


class PublicationTerms(unittest.TestCase):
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

    def test_defaults_and_partial_options(self):
        for idx, args in enumerate(((), ("--licence-prose", "MIT"), ("--licence-data", "CC0-1.0"),
                                    ("--redistribution", "permitted"))):
            rows = {r["path"]: r for r in self.build(str(idx), *args)["publish_blobs"]}
            self.assertEqual(rows["README.md"]["licence"], "MIT" if idx == 1 else "NOASSERTION")
            self.assertEqual(rows["inventory.json"]["licence"], "CC0-1.0" if idx == 2 else "NOASSERTION")
            self.assertEqual(rows["README.md"]["redistribution"], "permitted" if idx == 3 else "restricted")
            self.assertEqual(rows["data/frontier.csv"]["shelf_life_days"], 7)

    def test_overrides_and_headers(self):
        T.write_text(self.stage / "README.md", "---\nlicence: MIT\n---\n# Hub")
        rc, err = T.run_builder(self.stage, self.root / "bad")
        self.assertEqual(rc, 1)
        self.assertIn("--allow-page-licences", err)
        self.build("ok", "--allow-page-licences")
        docs = D.samples()
        N.populate_negatives_staging(self.stage)
        D.staged(self.root, docs)
        for p in (self.stage / "data").glob("*.json"):
            p.write_bytes(D.raw(dict(json.loads(p.read_bytes()), licence="MIT")))
        rc, err = T.run_builder(self.stage, self.root / "bad")
        self.assertEqual(rc, 1)
        self.assertEqual(err.count("differs from planned"), 6, err)
        self.assertFalse((self.root / "bad").exists())

    def test_same_bytes_new_terms(self):
        self.build("first")
        old = self.root / "previous"
        old.write_bytes((self.stage / "inventory.json").read_bytes())
        args = ("--prev-inventory", str(old), "--prev-edition", "d" * 64)
        self.assertEqual(self.build("same", *args)["amendments"], {})
        for idx, options in enumerate((("--shelf-life-days", "365"), ("--licence-prose", "MIT"),
                                       ("--redistribution", "permitted"), ("--attribution", "Updated"))):
            plan = self.build(str(idx), *args, *options)
            paths = set(plan["amendments"])
            self.assertEqual(paths, [{"data/frontier.csv"}, {"README.md"},
                                    {"data/frontier.csv", "README.md", "data/semantic-graph.jsonld"}, {"data/frontier.csv", "README.md", "data/semantic-graph.jsonld"}][idx])
            self.assertFalse(paths.intersection(plan["skipped_unchanged"]))
            for item in plan["publish_blobs"]:
                if item["path"] in paths:
                    self.assertNotIn("supersedes", item)
        script = (self.root / "0/publish-commands.sh").read_text()
        self.assertIn("--replication protocol --shelf-life-days 365", script)
        self.assertFalse(plan["predecessor_checked"])

    def test_predecessor_binding(self):
        collection, edition, digest = T.COLLECTION_ID, "d" * 64, "sha256:" + "e" * 64
        view = {"resource": collection, "current": edition,
                "membership": {"members": [{"by": "content", "member": digest, "member_role": "inventory"}]}}
        with mock.patch.object(T.hi, "run_commons_report", return_value={"resource_view": view}):
            T.bes.verify_predecessor(self.root, collection, edition, digest)
            for prev, inv in ((edition, "sha256:" + "f" * 64), ("b" * 64, digest)):
                with self.assertRaises(T.bes.ArgumentError):
                    T.bes.verify_predecessor(self.root, collection, prev, inv)

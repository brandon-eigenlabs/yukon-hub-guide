"""Terms and predecessor checks before signing."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_contributed as C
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

    def test_verified_identity_amends_across_workers(self):
        store = self.root / "store"
        identity = "a" * 64
        C.hub_genesis(store, [{"identity": identity}])
        digest = "sha256:" + T.sha256_hex((self.stage / "README.md").read_bytes())
        reports = {}

        def claim(signer, amends=(), **placement):
            body = {"content": {"digest": digest}, "x_identity_v1": {"amends": list(amends)}}
            sid = C.write_statement(store, signer, "authored", body, **placement)
            f = store / "statements" / signer.replace(":", "-", 1) / sid
            st = json.loads(f.read_bytes())
            st.update(rc="rc/2", crit=["x_identity_v1"], x_actor_v1={"identity": identity})
            f.write_text(json.dumps(st))
            reports[sid] = dict(statement=sid, signer=signer, kind="authored", status="valid",
                                counted="counted", line="chained", actor=dict(identity=identity, state="eligible"))
            return sid

        first = claim(T.SIGNER)
        second = claim(C.CONTRIBUTOR, [first])
        old = self.root / "previous"
        self.build("initial")
        old.write_bytes((self.stage / "inventory.json").read_bytes())
        args = ("--store", str(store), "--prev-edition", "d" * 64, "--prev-inventory", str(old),
                "--licence-prose", "MIT")
        with mock.patch.object(T.bes, "verify_predecessor"), mock.patch.object(
            T.hi, "run_commons_report", side_effect=lambda store, sid, binary: reports[sid]
        ):
            plan = self.build("update", *args)
            self.assertEqual(plan["amendments"]["README.md"], {identity: second})
            reports[second]["actor"]["state"] = "denied"
            rc, err = T.run_builder(self.stage, self.root / "denied", *args)
            self.assertEqual(rc, 1, err)
            self.assertIn("cannot amend", err)
            reports[second]["actor"]["state"] = "eligible"
            other = claim(T.SIGNER)
            rc, err = T.run_builder(self.stage, self.root / "fork", *args)
            self.assertEqual(rc, 1, err)
            self.assertIn("concurrent identity claims", err)
            # Neither a detached nor a chained retraction resolves these
            # concurrent claims. The next amendment must name both.
            C.write_statement(store, T.SIGNER, "retracts", {"of": other}, seq=99)
            rc, err = T.run_builder(self.stage, self.root / "detached", *args)
            self.assertEqual(rc, 1, err)
            self.assertIn("concurrent identity claims", err)
            recall = C.write_statement(store, T.SIGNER, "retracts", {"of": other}, after=other)
            rc, err = T.run_builder(self.stage, self.root / "retracted", *args)
            self.assertEqual(rc, 1, err)
            self.assertIn("concurrent identity claims", err)
            resolved = claim(T.SIGNER, [second, other], after=recall)
            claim(T.SIGNER, seq=100, after=resolved)
            plan = self.build("clean", *args)
            self.assertEqual(plan["amendments"]["README.md"], {identity: resolved})
            C.write_statement(store, T.SIGNER, "retracts", {"of": resolved}, after=resolved)
            plan = self.build("still-current", *args)
            self.assertEqual(plan["amendments"]["README.md"], {identity: resolved})

    def test_raw_envelope_cannot_claim_a_controller_identity(self):
        store = self.root / "store"
        identity, digest = "b" * 64, "sha256:" + "e" * 64
        C.hub_genesis(store, [{"identity": identity}])
        sid = C.write_statement(store, C.CONTRIBUTOR, "authored", {"content": {"digest": digest}})
        f = store / "statements" / C.CONTRIBUTOR.replace(":", "-", 1) / sid
        st = json.loads(f.read_bytes())
        st["x_actor_v1"] = {"identity": identity}
        f.write_text(json.dumps(st))
        view = T.bes.read_store(store, T.COLLECTION_ID)
        self.assertNotIn(sid, view.actors)
        self.assertEqual(T.bes.claims_for_hub(view, store, digest), ({C.CONTRIBUTOR}, {}))

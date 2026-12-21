"""Publication contracts beyond per-file schema validation."""
import json
import tempfile
import unittest
from pathlib import Path

import test_data_schemas as D
import test_negatives as N
import test_scripts as T
import hub_data as hd


class CaptureTests(unittest.TestCase):
    def test_raw_numbers_do_not_round_to_integers(self):
        for path, rows in ((hd.FRONTIER_PATH, "accepted_submissions"), (hd.SUBMISSIONS_PATH, "nodes")):
            doc = D.samples()[path]
            doc[rows][0]["metrics_exact"] = {"score": "TOKEN"}
            for token in ("1.0000000000000001", "9007199254740991.1", "1e-400", "1.5", "1.0", '"1.5"'):
                raw = json.dumps(doc).replace('"TOKEN"', token).encode()
                for strict in (True, False):
                    found, _ = hd.file_findings(path, raw, strict)
                    self.assertEqual(bool(found), token not in ("1.0", '"1.5"'), (token, found))

    def test_status_and_promotion(self):
        for status in ("received", "validating", "review", "cancelled", "failed", "rejected", "accepted", "baseline"):
            doc = D.frontier()
            doc["accepted_submissions"][0].update(status=status, promotion_status="failed")
            raw = D.raw(doc)
            found, _ = hd.file_findings(hd.FRONTIER_PATH, raw, True)
            self.assertEqual(bool(found), status not in ("accepted", "baseline"), found)
            self.assertFalse(hd.file_findings(hd.FRONTIER_PATH, raw)[0])
            lineage = T.lineage(D.UID)
            lineage["nodes"][0]["status"] = status
            self.assertFalse(hd.file_findings(hd.SUBMISSIONS_PATH, D.raw(lineage), True)[0])

    def test_missing_lead_catalogue(self):
        files = N.negatives_files()
        files.pop(hd.LEADS_PATH)
        self.assertIn("lead references not checked", N.edition(files)[1])
        self.assertIn("data/leads.json", N.edition(files, strict=True)[0][0][1])

    def test_headers_and_family(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            staging = root / "staging"
            N.populate_negatives_staging(staging)
            D.staged(root, D.samples())
            docs = list((staging / "data").glob("*.json"))
            self.assertEqual(len(docs), 6)
            for p in docs:
                doc = json.loads(p.read_bytes())
                p.write_bytes(D.raw(dict(doc, challenge="another/family")))
                rc, err = T.run_builder(staging, root / "out")
                self.assertEqual(rc, 1)
                self.assertIn(f'{p.name}: challenge "another/family"', err)
                p.write_bytes(D.raw(doc))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            doc = D.frontier()
            first = doc["tracks"][0]["benchmark_id"]
            doc["tracks"].append({"name": "second", "benchmark_id": "second-id"})
            staging = D.staged(root, {hd.FRONTIER_PATH: doc})
            args = ["--family-benchmark", first]
            self.assertEqual(T.run_builder(staging, root / "out", *args)[0], 1)
            args += ["--family-benchmark", "second-id"]
            rc, err = T.run_builder(staging, root / "out", *args)
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads((staging / "inventory.json").read_bytes())["family_benchmarks"],
                             sorted([first, "second-id"]))

    def test_platform_index(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            staging = root / "staging"
            T.write_text(staging / "briefs/one.md", "---\ncites: [Absent]\n---\n# Brief")
            T.write_text(staging / hd.PRIORITIES_PATH, json.dumps({
                "schema": "yukon-commons-priorities/1", "scope": "platform",
                "captured_at": "2026-12-15T00:00:00Z",
                "ranked": [{"challenge": "one/a", "rank": 1}],
                "not_accepting": [{"challenge": "two/b"}],
            }))
            rc, err = T.run_builder(staging, root / "out", "--guide")
            self.assertEqual(rc, 0, err)
            inv = json.loads((staging / "inventory.json").read_bytes())
            self.assertEqual(inv["scope"], "platform")
            roles = {r["path"]: r["role"] for r in inv["files"]}
            self.assertEqual(roles[hd.PRIORITIES_PATH], "priorities-data")
            self.assertEqual(roles["briefs/one.md"], "report")
            self.assertIn("urn:rc:yukon:platform:", (staging / "data/semantic-graph.jsonld").read_text())

"""A stale snapshot can have the same leader, row count and submission IDs."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare_captures.py"


class CaptureComparison(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a, self.b = self.root / "a.json", self.root / "b.json"
        self.data = {
            "benchmark": {"id": "t", "name": "example/case/full", "status": "open",
                          "sourceRef": "old", "currentBestScore": 42},
            "submissions": [
                {"id": "a", "benchmarkId": "t", "status": "accepted", "officialScore": 42,
                 "promotionStatus": "promoted", "note": "PRIVATE_SENTINEL"},
                {"id": "b", "benchmarkId": "t", "status": "validating",
                 "officialScore": None, "promotionStatus": None},
            ],
        }
        self.a.write_text(json.dumps(self.data), encoding="utf-8")

    def check(self, new, code, *, path=None):
        if path is None:
            raw = new if isinstance(new, str) else json.dumps(new, sort_keys=True)
            self.b.write_text(raw, encoding="utf-8")
            path = self.b
        original = self.a.read_bytes()
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(self.a), str(path)],
            cwd=self.root, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(self.a.read_bytes(), original)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn("PRIVATE_SENTINEL", result.stdout + result.stderr)
        self.assertNotIn(str(self.root), result.stdout + result.stderr)
        if code == 2:
            self.assertEqual(result.stdout, "")
            self.assertIn("Cannot compare", result.stderr)
            return
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_order_and_empty_listings(self):
        new = copy.deepcopy(self.data)
        new["submissions"].reverse()
        self.assertEqual(self.check(new, 0), {
            "benchmark_changed": False, "added": 0, "removed": 0, "changed": 0,
        })
        new["submissions"] = []
        self.assertEqual(self.check(new, 1)["removed"], 2)
        self.a.write_text(json.dumps(new), encoding="utf-8")
        self.check(new, 0)

    def test_equal_best_and_equal_count(self):
        row = self.data["submissions"][1]
        row.update(status="rejected", officialScore=42)
        delta = self.check(self.data, 1)
        self.assertEqual(delta, {
            "benchmark_changed": False, "added": 0, "removed": 0, "changed": 1,
        })
        row["id"] = "c"
        self.assertEqual(self.check(self.data, 1), {
            "benchmark_changed": False, "added": 1, "removed": 1, "changed": 0,
        })

    def test_benchmark_and_row_changes_are_separate(self):
        for key, value in (("sourceRef", "new"), ("status", "closed"), ("closesAt", None)):
            new = copy.deepcopy(self.data)
            new["benchmark"][key] = value
            self.assertTrue(self.check(new, 1)["benchmark_changed"])
        for key, value in (("promotionStatus", "superseded"), ("scorePublishedAt", "later"),
                           ("note", "updated"), ("officialMetrics", {"verified": True})):
            new = copy.deepcopy(self.data)
            new["submissions"][0][key] = value
            self.assertEqual(self.check(new, 1)["changed"], 1)

    def test_exact_numbers_and_types(self):
        original = json.dumps(self.data)
        for first, second in (("9007199254740992", "9007199254740993"),
                              ("1.00000000000000001", "1.00000000000000002"),
                              ("42", '"42"'), ("1", "true"), ("42", "42.0")):
            self.a.write_text(original.replace("42", first), encoding="utf-8")
            self.check(original.replace("42", second), 1)

    def test_malformed_incomplete_and_mixed_inputs(self):
        raw = json.dumps(self.data)
        for value in ("", "[]", "null", "{", '{"benchmark": {}}', raw.replace("42", "NaN"),
                      raw.replace('"id": "b"', '"id": "a"'),
                      raw.replace('"id": "b"', '"id": "  "'),
                      raw.replace('"id": "b"', '"id": 2'),
                      raw.replace('"status": "accepted"', '"status": null'),
                      raw.replace('"benchmarkId": "t"', '"benchmarkId": "z"'),
                      raw.replace('"t"', '"different"'),
                      raw.replace('"id": "b"', '"id": "a", "id": "b"'),
                      dict(self.data, nextCursor="another page")):
            self.check(value, 2)
        self.check(None, 2, path=self.a)
        self.check(None, 2, path=self.root)
        self.check(None, 2, path=self.root / "missing")
        self.b.write_bytes(b"\xff")
        self.check(None, 2, path=self.b)

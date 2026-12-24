"""A stale snapshot can have the same leader, row count and submission IDs."""
import copy
import json
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
            [sys.executable, str(SCRIPT), "--", str(self.a), str(path)],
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
            "before_count": 2, "after_count": 2, "benchmark_changed": False, "added": 0, "removed": 0, "changed": 0,
        })
        new["submissions"] = []
        self.assertEqual(self.check(new, 1)["removed"], 2)
        self.a.write_text(json.dumps(new), encoding="utf-8")
        self.assertEqual(self.check(new, 0)["after_count"], 0)

    def test_equal_best_and_equal_count(self):
        row = self.data["submissions"][1]
        row.update(status="rejected", officialScore=42)
        delta = self.check(self.data, 1)
        self.assertEqual(delta, {
            "before_count": 2, "after_count": 2, "benchmark_changed": False, "added": 0, "removed": 0, "changed": 1,
        })
        row["id"] = "c"
        self.assertEqual(self.check(self.data, 1), {
            "before_count": 2, "after_count": 2, "benchmark_changed": False, "added": 1, "removed": 1, "changed": 0,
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
                              ("42", '"42"'), ("1", "true"), ("42", "42.0"),
                              ("0", "false"), ("1e2", "100"), ("42", '["number", "42"]')):
            self.a.write_text(original.replace("42", first), encoding="utf-8")
            self.check(original.replace("42", second), 1)

    def test_malformed_incomplete_and_mixed_inputs(self):
        raw = json.dumps(self.data)
        for value in ("", "[]", "null", "{", '{"benchmark": {}}', raw.replace("42", "NaN"),
                      raw.replace("42", "Infinity"), raw.replace("42", "-Infinity"),
                      "\ufeff" + raw, raw.replace('"id": "b"', '"id": "b "'),
                      raw.replace('"status": "accepted"', '"status": " accepted"'),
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

    def test_worked_example_in_the_guide(self):
        guide = (SCRIPT.parents[1] / "docs" / "maintainer-feedback.md").read_text(encoding="utf-8")
        section = guide.split("#### Try a rejected tie with synthetic data", 1)[1].split("\n#### ", 1)[0]
        before, after, expected = re.findall(r"```json\n(.*?)\n```", section, re.S)
        self.a.write_text(before, encoding="utf-8")
        self.assertEqual(self.check(after, 1), json.loads(expected))

    def test_nested_order_and_bad_first_input(self):
        metrics = self.data["submissions"][0]["metrics"] = {"samples": [1, 2]}
        self.a.write_text(json.dumps(self.data), encoding="utf-8")
        metrics["samples"].reverse()
        self.assertEqual(self.check(self.data, 1)["changed"], 1)
        self.a.write_text("{}", encoding="utf-8")
        self.check(self.data, 2)

    def test_private_arguments_are_never_echoed(self):
        private = "PRIVATE_SENTINEL"
        for args in ([], ["-h"], ["--h"], ["--help"], ["--", "-h", private],
                     [str(self.a), private], ["--", str(self.a)],
                     ["--", str(self.a), str(self.b), private]):
            result = subprocess.run(
                [sys.executable, str(SCRIPT), *args],
                cwd=self.root, capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)
            self.assertIn("Cannot compare", result.stderr)
            self.assertNotIn(str(self.root), result.stderr)
            self.assertNotIn(private, result.stderr)
        self.b = self.root / "- private listing"
        self.check(self.data, 0)
        self.b.unlink()
        self.b.hardlink_to(self.a)
        self.check(None, 2, path=self.b)
        self.b.unlink()
        self.b.symlink_to(self.a)
        self.check(None, 2, path=self.b)

    def test_bad_fields_containers_and_depth(self):
        for field in ("id", "status", "name"):
            for value in (None, " name ", []):
                new = copy.deepcopy(self.data)
                new["benchmark"][field] = value
                self.check(new, 2)
        for patch_data in ({"benchmark": []}, {"submissions": {}},
                           {"submissions": [None]}, {"submissions": [{"id": "a"}]}):
            self.check(dict(self.data, **patch_data), 2)
        envelope = json.dumps(self.data).replace('"PRIVATE_SENTINEL"', 'DEPTH')
        def nested(n):
            return envelope.replace("DEPTH", "[" * n + "0" + "]" * n)
        self.assertEqual(self.check(nested(4), 1)["changed"], 1)
        # The root, submission list and row occupy three of the 64 levels.
        self.assertEqual(self.check(nested(61), 1)["changed"], 1)
        self.check(nested(62), 2)
        self.check(nested(10000), 2)

    def test_nested_objects_in_the_first_benchmark(self):
        for levels, code in ((62, 1), (63, 2)):
            value = 1
            for _ in range(levels):
                value = {"field": value}
            before = copy.deepcopy(self.data)
            before["benchmark"]["detail"] = value
            self.a.write_text(json.dumps(before), encoding="utf-8")
            self.check(self.data, code)

    def test_separator_and_absolute_paths_for_existing_files(self):
        self.b.write_bytes(self.a.read_bytes())
        for args in (["?", str(self.a), str(self.b)], ["--", self.a.name, self.b.name],
                     ["--", str(self.a), self.b.name], ["--", self.a.name, str(self.b)]):
            result = subprocess.run(
                [sys.executable, str(SCRIPT), *args], cwd=self.root,
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)
            self.assertIn("Cannot compare", result.stderr)
            self.assertNotIn(str(self.root), result.stderr)

    def test_reversing_the_capture_order(self):
        short = copy.deepcopy(self.data)
        short["submissions"].pop()
        forward = self.check(short, 1)
        self.a.write_text(json.dumps(short), encoding="utf-8")
        reverse = self.check(self.data, 1)
        self.assertEqual((forward["added"], forward["removed"]), (0, 1))
        self.assertEqual((reverse["added"], reverse["removed"]), (1, 0))

    def test_read_and_write_errors(self):
        main = runpy.run_path(str(SCRIPT))["main"]
        args = ["--", str(self.a), str(self.b)]
        self.b.write_bytes(self.a.read_bytes())
        for error in (OSError, RecursionError, MemoryError, OverflowError):
            with patch.object(Path, "read_text", side_effect=error("PRIVATE_SENTINEL")), \
                    patch("os.write") as write:
                self.assertEqual(main(args), 2)
                self.assertEqual(write.call_args.args[0], 2)
                self.assertNotIn(b"PRIVATE_SENTINEL", write.call_args.args[1])
        with patch("os.write", side_effect=BrokenPipeError):
            self.assertEqual(main(args), 2)
        for written in (0, 3):
            with patch("os.write", return_value=written):
                self.assertEqual(main(args), 2)

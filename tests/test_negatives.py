#!/usr/bin/env python3
"""Tests for the negative results of an edition (docs/03 §4.3): the two schemas, the checks in
hub_negatives.py, and how the builder and the auditor use them.

The shared helpers are test_scripts's, imported as a module so that its test classes run once.
"""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import json
import re
import tempfile
import sys
import subprocess
import unittest
from pathlib import Path
from typing import Any, Callable
from unittest import mock

import test_scripts as T

import hub_negatives as hn  # noqa: E402  (test_scripts put scripts/ on the path)
import submission_credits as sc  # noqa: E402

bes = T.bes

ROW_A = "aaaaaaaa-0000-4000-8000-000000000001"  # rejected at intake
ROW_B = "bbbbbbbb-0000-4000-8000-000000000002"  # verified, not better than the best
ROW_C = "cccccccc-0000-4000-8000-000000000003"  # still validating
AUDIT_SCHEMA = json.loads((T.ROOT / "schemas" / "audit-report.schema.json").read_text(encoding="utf-8"))
RULES = {
    "negatives-class-count-mismatch", "negatives-class-without-page", "negatives-file-missing", "negatives-id-duplicate",
    "negatives-index-missing-class", "negatives-json-invalid", "negatives-page-status-mismatch", "negatives-path-missing",
    "negatives-register-gap", "negatives-register-mismatch", "negatives-schema-invalid", "negatives-schema-unknown",
    "negatives-status-unsupported", "negatives-undecided-on-page",
}
LEADS_PATH = "data/leads.json"


def unaccepted() -> dict[str, Any]:
    return {
        "schema": "yukon-commons-unaccepted/1",
        "challenge": "eigenlabs/demo",
        "captured_at": "2026-12-15T00:00:00Z",
        "licence": "CC0-1.0",
        "rights_notice": "Facts extracted from public Yukon records.",
        "source": "The public listing, yukon submissions eigenlabs/demo --all --json, at the snapshot.",
        "submission_url_template": "https://example.org/submissions/{submission_id}",
        "classes": [
            {
                "id": "packaging", "title": "Turned away at intake", "rule": "rejected; the reason says the archive is empty",
                "page": "negatives/outcome-packaging.md", "status": "unaccepted-lead", "rows": 1,
            },
            {
                "id": "below-best", "title": "Verified, and not better than the best", "rule": "rejected with official metrics",
                "page": "negatives/outcome-below-best.md", "status": "refuted-negative", "rows": 1,
            },
            {"id": "in-flight", "title": "Not decided yet", "rule": "validating or review", "page": None, "status": None, "rows": 1},
        ],
        "rows": [
            {
                "submission_id": ROW_A, "track": "dim-64", "status": "rejected", "outcome_class": "packaging",
                "reason": "The archive is empty.", "created_at": "2026-12-10T00:00:00Z", "outcome_at": "2026-12-10T00:05:00Z",
                "claimed": None,
            },
            {
                "submission_id": ROW_B, "track": "dim-64", "status": "rejected", "outcome_class": "below-best",
                "reason": "The verified score did not improve the current best.", "created_at": "2026-12-11T00:00:00Z",
                "outcome_at": "2026-12-11T03:00:00Z", "run_url": "https://github.com/example/demo/actions/runs/1",
                "claimed": {"W_exact": "14098232919935093277"}, "official": {"W_exact": "14098232919935093277", "radius": "1843/5856"},
                "best_at_submission": {"W_exact": "14098232919935093276"}, "claim_beats_best": False,
                "accepted_sibling": None, "sibling_relation": None,
            },
            {
                "submission_id": ROW_C, "track": "dim-64", "status": "validating", "outcome_class": "in-flight",
                "reason": None, "created_at": "2026-12-14T00:00:00Z", "outcome_at": None,
            },
        ],
    }


def register() -> dict[str, Any]:
    def entry(**fields: Any) -> dict[str, Any]:
        base = {"revisit_if": None, "leads": [], "cites": [], "submissions": []}
        return base | fields

    return {
        "schema": "yukon-commons-negatives/1",
        "challenge": "eigenlabs/demo",
        "as_of": "2026-12-15",
        "licence": "CC0-1.0",
        "negatives": [
            entry(
                id="example-dead-end", title="Why the example route costs too much", kind="resource-bound",
                page="negatives/example-dead-end.md", status="refuted-negative",
                claim_ruled_out="That the example route fits the budget.", cites=["Demo2026"], leads=["example-lead"],
            ),
            entry(
                id="example-lead-limit", title="One variant of the example lead", kind="lead-limit", page="leads/example-lead.md",
                status="active-lead", claim_ruled_out="That the plain variant fits.", revisit_if="A cheaper encoding.",
                leads=["example-lead"],
            ),
            entry(
                id="outcome-packaging", title="Turned away at intake", kind="outcome-class", page="negatives/outcome-packaging.md",
                status="unaccepted-lead", claim_ruled_out="That these archives were complete.", outcome_class="packaging", rows=1,
            ),
            entry(
                id="outcome-below-best", title="Verified, and not better than the best", kind="outcome-class",
                page="negatives/outcome-below-best.md", status="refuted-negative",
                claim_ruled_out="That these scores beat the best when they were verified.", outcome_class="below-best", rows=1,
            ),
        ],
    }


def leads(*states: tuple[str, str]) -> dict[str, Any]:
    """data/leads.json with one lead per (id, state)."""
    return {
        "schema": "yukon-commons-leads/1", "challenge": "eigenlabs/demo", "as_of": "2026-12-15", "licence": "CC0-1.0",
        "leads": [
            {
                "id": lead, "title": "Example lead", "state": state, "hypothesis": "A cheaper encoding fits.",
                "test_protocol": "Run the encoder on the track.", "proof_or_resource_obligation": "A bound on its size.",
                "stop_criteria": "Two days without a smaller count.", "cites": [], "submissions": [], "concepts": [],
            }
            for lead, state in states
        ],
    }


def rows_per_line(doc: dict[str, Any]) -> bytes:
    """`doc` as JSON with one row per line, the layout docs/03 §4.3 asks for."""
    head = json.dumps({k: v for k, v in doc.items() if k != "rows"}, indent=2)
    rows = ",\n".join("    " + json.dumps(row) for row in doc["rows"])
    return (head[:-2] + ',\n  "rows": [\n' + rows + "\n  ]\n}\n").encode("utf-8")


INDEX = """[Home](../README.md) · [Evidence](../COMMONS.md)

# Negative results and unaccepted submissions

Rows name no one.

| Class | Rows | Status |
| --- | ---: | --- |
| [Turned away at intake](outcome-packaging.md) | 1 | `unaccepted-lead` |
| [Verified, and not better than the best](outcome-below-best.md#rows) | 1 | `refuted-negative` |

The hub's own: [the example route](example-dead-end.md). Data: [rows](../data/unaccepted.json), [register](../data/negatives.json).
"""


def outcome_page(class_id: str, title: str, status: str) -> str:
    return f"""---
id: outcome-{class_id}
title: "{title}"
role: negative-result
status: {status}
relations:
  - {{ rel: derives-from, target: data/unaccepted.json }}
---

[All negative results](README.md)

# {title}

**Claim ruled out.** See the rows in [the data](../data/unaccepted.json).
"""


def negatives_files() -> dict[str, bytes]:
    """The negative-results files of the fixture, as an edition holds them."""
    return {
        hn.UNACCEPTED_PATH: rows_per_line(unaccepted()),
        hn.REGISTER_PATH: (json.dumps(register(), indent=2) + "\n").encode("utf-8"),
        hn.INDEX_PATH: INDEX.encode("utf-8"),
        "negatives/outcome-packaging.md": outcome_page("packaging", "Turned away at intake", "unaccepted-lead").encode("utf-8"),
        "negatives/outcome-below-best.md": outcome_page("below-best", "Verified, and not better than the best", "refuted-negative").encode("utf-8"),
        "negatives/example-dead-end.md": b"""---
id: example-dead-end
title: "Why the example route costs too much"
role: negative-result
status: refuted-negative
cites: [Demo2026]
relations:
  - { rel: refutes, target: leads/example-lead.md }
---

# Why the example route costs too much

**Claim ruled out.** That the example route fits the budget.
""",
        "leads/example-lead.md": b"""---
id: example-lead
title: "Example Lead"
role: lead
status: active-lead
relations:
  - { rel: motivates, target: concepts/example.md }
---

# Example Lead

The plain variant does not fit; see [the register](../data/negatives.json).
""",
    }


def populate_negatives_staging(staging: Path, files: dict[str, bytes] | None = None) -> None:
    """The minimal staging tree plus the negative results of one edition."""
    T.populate_minimal_staging(staging)
    for rel, raw in (negatives_files() if files is None else files).items():
        (staging / rel).parent.mkdir(parents=True, exist_ok=True)
        (staging / rel).write_bytes(raw)


def edition(
    files: dict[str, bytes], others: tuple[str, ...] = ("README.md", "COMMONS.md", "concepts/example.md"), strict: bool = False
) -> tuple[list[hn.Finding], str]:
    """Run the checks on an edition that holds `files` and a few other pages: as the auditor does, or as the builder does."""
    paths = set(files) | set(others)
    return hn.check(paths, files.get, strict=strict)


def build(staging: Path, drafts: Path, *extra: str, tag: str = "edition-001") -> tuple[int, str, str]:
    """Run the builder on a staging tree. Returns its exit status, stdout and stderr."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = bes.main([
            "--staging-dir", str(staging), "--collection", T.COLLECTION_ID, "--challenge", "eigenlabs/demo",
            "--tag", tag, "--captured-at", "2026-12-15T00:00:00Z", "--out-drafts", str(drafts), *extra,
        ])
    return rc, out.getvalue(), err.getvalue()


def json_of(doc: Any) -> bytes:
    return (json.dumps(doc) + "\n").encode("utf-8")



def listing() -> dict[str, Any]:
    return {"submissions": [
        {"id": ROW_C, "status": "validating", "solverUsername": None, "coauthors": []},
        {"id": ROW_A, "status": "rejected", "solverUsername": "Solver-One", "coauthors": ["Two", "3rd"],
         "solverAccountId": "private", "note": "private", "solverProfileUrl": "private"},
        {"id": ROW_B, "status": "rejected", "solverUsername": "Two", "coauthors": []},
        {"id": "another", "status": "accepted"},
    ]}


class CreditTests(unittest.TestCase):
    def test_join_and_roles(self) -> None:
        source = listing()["submissions"]
        doc = sc.project(unaccepted(), [{"submissions": source[:1]}, {"submissions": source[1:]}])
        self.assertEqual(doc["rows"][0], {
            "submission_id": ROW_A, "status": "rejected", "submitted_by": "Solver-One", "coauthors": ["Two", "3rd"],
        })
        self.assertIsNone(doc["rows"][2]["submitted_by"])
        self.assertNotIn("private", sc.render(doc))
        self.assertEqual(json.loads(sc.render(doc)), doc)
        self.assertEqual(len([line for line in sc.render(doc).splitlines() if "submission_id" in line]), 3)
        self.assertEqual(T.schema_errors(hn.load_schema(hn.CREDITS_PATH), doc), [])

    def test_failure_and_cancellation(self) -> None:
        for status in ("failed", "cancelled"):
            source, data = listing(), unaccepted()
            source["submissions"][1]["status"] = data["rows"][0]["status"] = status
            doc = sc.project(data, [source])
            self.assertEqual(doc["rows"][0]["submitted_by"], "Solver-One")
            self.assertEqual(doc["rows"][0]["coauthors"], ["Two", "3rd"])

    def test_no_guessing_or_free_text(self) -> None:
        for value in ["person@example.org", "A B", {"username": "private"}, 5, "", "A"*40, "A\n", "\nA", "A\r\n", "A\r", "A\\n", "A|B", ROW_A, None]:
            for key in ["solverUsername", "coauthors"]:
                if value is None and key == "solverUsername":
                    continue
                src = listing()
                src["submissions"][1][key] = [value] if key == "coauthors" else value
                with self.subTest(value=value, key=key), self.assertRaises(ValueError):
                    sc.project(unaccepted(), [src])

    def test_empty_or_inconsistent_sources(self) -> None:
        outcomes = unaccepted()
        outcomes["rows"] = []
        outcomes["classes"] = []
        empty = sc.project(outcomes, [{"submissions": []}])
        self.assertEqual(json.loads(sc.render(empty))["rows"], [])
        outcomes = unaccepted()
        outcomes["rows"][0]["benchmark_id"] = "benchmark-A"
        source = listing()
        source["submissions"][1]["benchmarkId"] = "benchmark-B"
        with self.assertRaisesRegex(ValueError, "benchmark"):
            sc.project(outcomes, [source])
        source["submissions"][1]["benchmarkId"] = "benchmark-A"
        self.assertEqual(len(sc.project(outcomes, [source])["rows"]), 3)
        outcomes["rows"].append(outcomes["rows"][0])
        with self.assertRaises(ValueError):
            sc.project(outcomes, [source])

    def test_credit_schema_rejects_trailing_newlines_in_both_validators(self) -> None:
        schema = hn.load_schema(hn.CREDITS_PATH)
        for key, value in (("submission_id", ROW_A + "\n"), ("submitted_by", "A\n"), ("coauthors", ["B\n"])):
            doc = sc.project(unaccepted(), [listing()])
            doc["rows"][0][key] = value
            with self.subTest(field=key):
                self.assertTrue(hn.schema_problems(schema, doc))
                self.assertTrue(T.schema_errors(schema, doc))

    def test_orphan_or_unknown_credit_schema(self) -> None:
        doc = sc.project(unaccepted(), [listing()])
        files = {hn.CREDITS_PATH: rows_per_line(doc)}
        for strict in [True, False]:
            errors, _ = hn.check(files, files.get, strict)
            self.assertEqual({rule for rule, _, _ in errors}, {"negatives-file-missing"})
            self.assertEqual({detail["path"] for _, _, detail in errors},
                             {hn.UNACCEPTED_PATH, hn.REGISTER_PATH, hn.INDEX_PATH})
        files.update(negatives_files())
        files[hn.CREDITS_PATH] = rows_per_line(dict(doc, schema="unsupported"))
        self.assertEqual([rule for rule, _, _ in hn.check(files, files.get, True)[0]], ["negatives-schema-unknown"])
        errors, summary = hn.check(files, files.get, False)
        self.assertFalse(errors)
        self.assertIn("not checked", summary)
        self.assertIn(hn.CREDITS_PATH, summary)

    def test_listing_drift(self) -> None:
        for mutate in [
            lambda r: r[0].update(coauthors=None), lambda r: r[0].update(coauthors="Two"),
            lambda r: r[0].pop("coauthors"), lambda r: r[1].pop("solverUsername"),
            lambda r: r[0].update(id=ROW_C[:8]), lambda r: r[0].update(status="failed"),
            lambda r: r.append({**r[1], "id": ROW_A.upper()}), lambda r: r.pop(0),
            lambda r: r.append({**r[0], "id": "unknown"}),
        ]:
            data = listing()
            mutate(data["submissions"])
            with self.assertRaises(ValueError):
                sc.project(unaccepted(), [data])

    def test_companion_join_for_builder_and_audit(self) -> None:
        for strict in [False, True]:
            files = negatives_files()
            self.assertFalse(hn.check(files, files.get, strict)[0])
            for change, rule in [
                (lambda doc: doc["rows"].pop(), "negatives-register-mismatch"),
                (lambda doc: doc["rows"][0].update(status="failed"), "negatives-register-mismatch"),
                (lambda doc: doc["rows"][0].update(submission_id=ROW_A[:8]), "negatives-schema-invalid"),
                (lambda doc: doc["rows"][0].update(solverAccountId="private"), "negatives-schema-invalid"),
                (lambda doc: doc["rows"].append(doc["rows"][0]), "negatives-id-duplicate"),
                (lambda doc: doc.update(challenge="other"), "negatives-register-mismatch"),
                (lambda doc: doc.update(captured_at="2026-12-17T00:00:00Z"), "negatives-register-mismatch"),
                (lambda doc: doc.update(licence="NOASSERTION"), "negatives-register-mismatch"),
                (lambda doc: doc.update(rights_notice="Other rights notice"), "negatives-register-mismatch"),
                (lambda doc: doc["rows"].reverse(), None),
                (lambda doc: doc["rows"][0].update(submission_id=ROW_A.upper()), None),
            ]:
                doc = sc.project(unaccepted(), [listing()])
                change(doc)
                files[hn.CREDITS_PATH] = rows_per_line(doc)
                found, summary = hn.check(files, files.get, strict)
                self.assertEqual([r for r, _, _ in found], [rule] if rule else [])
                if not rule:
                    self.assertIn(hn.CREDITS_PATH, summary)

    def test_command_rejects_changed_credit_and_duplicate_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outcomes, source, credits = (root / k for k in ("unaccepted.json", "listing.json", "credits.json"))
            outcomes.write_bytes(rows_per_line(unaccepted()))
            source.write_bytes(json_of(listing()))
            cmd = [sys.executable, str(T.ROOT / "scripts" / "submission_credits.py"), "--unaccepted", str(outcomes), "--listing", str(source)]
            result = subprocess.run(cmd, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(b"private", result.stdout)
            credits.write_bytes(result.stdout)
            cmd += ["--check", str(credits)]
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            credits.write_bytes(result.stdout.replace(b"Solver-One", b"Solver-Other"))
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 1)
            split = listing()["submissions"]
            second = root / "second.json"
            source.write_bytes(json_of({"submissions": split[:1]}))
            second.write_bytes(json_of({"submissions": split[1:]}))
            cmd += ["--listing", str(second)]
            data = json.loads(result.stdout)
            data["rows"][0]["submission_id"] = ROW_A.upper()
            data["rows"].reverse()
            credits.write_bytes(rows_per_line(data))
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            data["rows"][-1]["coauthors"].reverse()
            credits.write_bytes(rows_per_line(data))
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 1)
            data["rows"].append({**data["rows"][-1], "submission_id": ROW_A})
            for malformed in (rows_per_line(data), b"{}", b'{"sensitive_example":1,"sensitive_example":2}'):
                credits.write_bytes(malformed)
                bad = subprocess.run(cmd, capture_output=True)
                self.assertEqual(bad.returncode, 2)
                self.assertNotIn(b"sensitive_example", bad.stdout + bad.stderr)
            source.write_bytes(b'{"private": 1, "private": 2}')
            result = subprocess.run(cmd, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(b"private", result.stderr)
            self.assertFalse(result.stdout)


class SchemaTests(unittest.TestCase):
    """The two schemas, read by the test suite's validator and by the one the scripts use."""

    def load(self, path: str) -> dict[str, Any]:
        return hn.load_schema(path)

    def both(self, path: str, doc: dict[str, Any]) -> tuple[list[str], list[str]]:
        return T.schema_errors(self.load(path), doc), hn.schema_problems(self.load(path), doc) + hn.not_integers(doc)

    def test_the_examples_fit(self) -> None:
        self.assertEqual(self.both(hn.UNACCEPTED_PATH, unaccepted()), ([], []))
        self.assertEqual(self.both(hn.REGISTER_PATH, register()), ([], []))
        # The schemas follow the guide's other schemas: their own $id, a `schema` constant and closed objects.
        for path, name in hn.SCHEMA_FILES.items():
            schema = self.load(path)
            self.assertEqual(schema["$id"], f"https://github.com/brandon-eigenlabs/yukon-hub-guide/schemas/{name}")
            self.assertEqual(schema["properties"]["schema"]["const"], "yukon-commons-" + name.split(".")[0] + "/1")
            self.assertIs(schema["additionalProperties"], False)
        # Every version a file may declare is read with the schema file of that version.
        for path, versions in hn.SCHEMAS.items():
            for declared in versions:
                self.assertEqual(hn.load_schema(path, declared)["properties"]["schema"]["const"], declared)
        # What a capture records beyond the listing: the run log's label and excerpt, the time to the outcome,
        # and whether the note has a section about failure.
        doc = unaccepted()
        doc["run_logs_source"] = "The public run logs, read at the capture of 2026-12-15T00:00:00Z."
        doc["source_url_template"] = "https://example.org/tree/{source_commit}"
        doc["rows"][1].update(
            failure_label="timeout", failure_excerpt="Error: the step ran past its limit of 30 minutes.", minutes_to_outcome=180,
            note_has_failure_analysis=True,
        )
        doc["rows"][2].update(minutes_to_outcome=None, note_has_failure_analysis=None)
        self.assertEqual(self.both(hn.UNACCEPTED_PATH, doc), ([], []))
        # A result reported elsewhere, a limit inside an unaccepted lead, and a page in a subfolder.
        doc = register()
        doc["negatives"] += [
            {
                "id": "reported-discussion-1", "title": "A route reported as too slow", "kind": "reported", "page": hn.INDEX_PATH,
                "status": "unaccepted-lead", "claim_ruled_out": "That the route finishes in time, as the report says.",
                "revisit_if": None, "leads": [], "cites": [], "submissions": [], "url": "https://example.org/discussions/1",
            },
            dict(doc["negatives"][1], id="example-lead-limit-two", status="unaccepted-lead"),
            dict(doc["negatives"][0], id="example-dead-end-old", page="negatives/older/example-dead-end.md"),
        ]
        self.assertEqual(self.both(hn.REGISTER_PATH, doc), ([], []))

    def test_what_each_schema_refuses(self) -> None:
        def row(index: int, **change: Any) -> Callable[[dict[str, Any]], None]:
            return lambda doc: doc["rows"][index].update(change)

        def drop(index: int, *names: str) -> Callable[[dict[str, Any]], None]:
            return lambda doc: [doc["rows"][index].pop(name) for name in names]

        for name, change in (
            ("an accepted row", row(0, status="accepted")),
            ("an undecided row with an outcome time", row(2, outcome_at="2026-12-15T00:00:00Z")),
            ("a decided row without one", row(0, outcome_at=None)),
            ("a sibling without its relation", row(1, accepted_sibling=ROW_A)),
            ("a relation without its sibling", row(1, sibling_relation="accepted-earlier", accepted_sibling=None)),
            ("a failure label without a run", row(0, failure_label="timeout")),
            ("an exact value as a float", row(1, official={"W_exact": 1.5})),
            ("an integer past 2^53 - 1", row(1, claimed={"W_exact": 2**53})),
            ("an exact string that is not a number", row(1, claimed={"W_exact": "1e5"})),
            ("a title longer than 100 characters", row(0, title="x" * 101)),
            ("a row without a track", drop(0, "track")),
            ("a row with a field of its own", row(0, timeout_ms=3)),
            ("a class without a page that has a status", lambda doc: doc["classes"][2].update(status="unaccepted-lead")),
            ("a class with a page and no status", lambda doc: doc["classes"][0].update(status=None)),
            ("a class with no rows", lambda doc: doc["classes"][0].update(rows=0)),
            ("a class page outside negatives/", lambda doc: doc["classes"][0].update(page="leads/x.md")),
            ("a row that names its solver", row(0, solver="solver-one")),
            ("a row that names coauthors", row(0, coauthors=["solver-two"])),
            ("a link template without the submission", lambda doc: doc.update(submission_url_template="https://example.org/submissions/")),
            ("a source template without the commit", lambda doc: doc.update(source_url_template="https://example.org/tree/")),
            ("an excerpt without its label", row(1, failure_excerpt="Error: out of memory.")),
            ("an excerpt without its run", row(0, failure_label=None, failure_excerpt="Error: out of memory.")),
            ("an excerpt of more than 500 characters", row(1, failure_label="timeout", failure_excerpt="x" * 501)),
            ("time to an outcome that has not come", row(2, minutes_to_outcome=5)),
            ("a negative time to the outcome", row(0, minutes_to_outcome=-1)),
            ("a failure-analysis mark that is text", row(0, note_has_failure_analysis="yes")),
            ("the old name of the logs source", lambda doc: doc.update(failure_labels_source="The run logs.")),
        ):
            doc = unaccepted()
            change(doc)
            tests, scripts = self.both(hn.UNACCEPTED_PATH, doc)
            self.assertTrue(tests and scripts, (name, tests, scripts))

        for name, change in (
            ("a dead end of the hub's own that is not refuted", lambda doc: doc["negatives"][0].update(status="unaccepted-lead")),
            ("a lead limit that is not about a lead page", lambda doc: doc["negatives"][1].update(page="negatives/example-dead-end.md")),
            ("a lead limit with a closed state", lambda doc: doc["negatives"][1].update(status="refuted-negative")),
            ("a lead limit that names no lead", lambda doc: doc["negatives"][1].update(leads=[])),
            ("an outcome class without its class", lambda doc: doc["negatives"][2].pop("outcome_class")),
            ("an outcome class without its count", lambda doc: doc["negatives"][2].update(rows=None)),
            ("an outcome class with a lead's state", lambda doc: doc["negatives"][2].update(status="active-lead")),
            ("a kind the schema does not list", lambda doc: doc["negatives"][0].update(kind="platform-failure")),
            ("a reported result without its source", lambda doc: doc["negatives"][0].update(kind="reported", status="unaccepted-lead")),
            (
                "a reported result marked refuted",
                lambda doc: doc["negatives"][0].update(kind="reported", url="https://example.org/discussions/1"),
            ),
            ("a reported result on a lead page", lambda doc: doc["negatives"][1].update(kind="reported", url="https://example.org/d/1")),
        ):
            doc = register()
            change(doc)
            tests, scripts = self.both(hn.REGISTER_PATH, doc)
            self.assertTrue(tests and scripts, (name, tests, scripts))

        # Exact values: a safe integer, a decimal string or a fraction; a platform without submission pages has no template.
        doc = unaccepted()
        doc["rows"][1]["claimed"] = {"W_exact": 12, "score": "12.5", "radius": "1843/5856"}
        del doc["submission_url_template"]
        self.assertEqual(self.both(hn.UNACCEPTED_PATH, doc), ([], []))

    def test_the_scripts_check_formats_and_integers(self) -> None:
        schema = self.load(hn.UNACCEPTED_PATH)
        for change, said in (
            ({"created_at": "2026-13-01T00:00:00Z"}, "is not a date-time"),
            ({"created_at": "2026-12-10 00:00:00"}, "is not a date-time"),
            ({"run_url": "not a link"}, "is not a uri"),
        ):
            doc = unaccepted()
            doc["rows"][0].update(change)
            problems = hn.schema_problems(schema, doc)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn(said, problems[0])
        # RFC 3339 allows a lower-case t and z, and offsets from -23:59 to +23:59.
        for value in ("2026-12-10t00:00:00z", "2026-12-10T05:30:00+05:30", "2026-12-10T00:00:00-23:59"):
            doc = unaccepted()
            doc["rows"][0]["created_at"] = value
            self.assertEqual(hn.schema_problems(schema, doc), [], value)
        for value in ("2026-12-10T00:00:00+24:00", "2026-12-10T00:00:00-05:60", "2026-12-10T00:00:00+99:99"):
            doc = unaccepted()
            doc["rows"][0]["created_at"] = value
            self.assertEqual(hn.schema_problems(schema, doc), [f'$.rows[0].created_at: "{value}" is not a date-time'])
        # A pattern's `$` is the end of the string: an id cannot end in a line feed.
        doc = unaccepted()
        doc["classes"][0]["id"] = "packaging\n"
        problems = hn.schema_problems(schema, doc)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("does not match", problems[0])
        # A URL template whose expressions are not all well formed.
        doc = unaccepted()
        doc["submission_url_template"] = "https://example.org/submissions/{submission_id}/{ bad}"
        problems = hn.schema_problems(schema, doc)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("is not a uri-template", problems[0])
        # A float anywhere is reported, also where the schema takes any value.
        self.assertEqual(len(hn.not_integers({"a": [1, 2.0, {"b": 3}], "c": True, "d": 2**53})), 2)
        with self.assertRaises(ValueError):
            hn.schema_problems({"uniqueItems": True}, [])


class CheckTests(unittest.TestCase):
    """hub_negatives.check: one rule per kind of problem, and none for a complete edition."""

    def test_a_complete_edition_has_no_finding(self) -> None:
        found, summary = edition(negatives_files())
        self.assertEqual(found, [])
        self.assertEqual(
            summary,
            "data/unaccepted.json (3 rows in 3 classes), data/negatives.json (4 entries), negatives/README.md checked",
        )
        # A row in `review` is undecided too, and may sit in the class without a page.
        files = negatives_files()
        doc = unaccepted()
        doc["rows"][2]["status"] = "review"
        files[hn.UNACCEPTED_PATH] = rows_per_line(doc)
        self.assertEqual(edition(files)[0], [])
        # A label and an excerpt, with `run_logs_source` saying what they were read from.
        files = negatives_files()
        doc = unaccepted()
        doc["run_logs_source"] = "The public run logs, read at the capture of 2026-12-15T00:00:00Z."
        doc["rows"][1].update(failure_label="timeout", failure_excerpt="Error: the step ran past its limit of 30 minutes.")
        files[hn.UNACCEPTED_PATH] = rows_per_line(doc)
        self.assertEqual(edition(files)[0], [])
        # Results reported elsewhere, linked from the index, from a dead end of the hub's own, or from a page of
        # their own that is `unaccepted-lead`.
        files = negatives_files()
        doc = register()
        doc["negatives"] += [
            {
                "id": f"reported-discussion-{n}", "title": "A route reported as too slow", "kind": "reported", "page": page,
                "status": "unaccepted-lead", "claim_ruled_out": "That the route finishes in time, as the report says.",
                "revisit_if": None, "leads": [], "cites": [], "submissions": [], "url": f"https://example.org/discussions/{n}",
            }
            for n, page in enumerate((hn.INDEX_PATH, "negatives/example-dead-end.md", "negatives/reported-elsewhere.md"))
        ]
        files[hn.REGISTER_PATH] = json_of(doc)
        files["negatives/reported-elsewhere.md"] = b"---\nid: reported-elsewhere\nstatus: unaccepted-lead\n---\n# Reported elsewhere\n"
        self.assertEqual(edition(files)[0], [])
        # A frontier row that shares only the first 8 characters with a row is another submission; a beginning shorter
        # than 8 characters names none.
        files = negatives_files()
        files["data/frontier.json"] = json_of({
            "schema": "yukon-commons-frontier/1",
            "accepted_submissions": [{"submission_id": ROW_A[:9] + "1111-4000-8000-000000000009"}, {"submission_id": ROW_A[:4]}],
        })
        self.assertEqual(edition(files)[0], [])

    def test_an_edition_without_the_files_fails_nothing(self) -> None:
        files = {p: raw for p, raw in negatives_files().items() if p not in (hn.UNACCEPTED_PATH, hn.REGISTER_PATH)}
        found, summary = edition(files)
        self.assertEqual(found, [])
        self.assertTrue(summary.startswith("not checked: the edition has no data/unaccepted.json, data/negatives.json or data/submission-credits.json"))

    def test_each_rule(self) -> None:
        def with_unaccepted(change: Callable[[dict[str, Any]], None]) -> Callable[[dict[str, bytes]], None]:
            def apply(files: dict[str, bytes]) -> None:
                doc = unaccepted()
                change(doc)
                files[hn.UNACCEPTED_PATH] = rows_per_line(doc)
            return apply

        def with_register(change: Callable[[dict[str, Any]], None]) -> Callable[[dict[str, bytes]], None]:
            def apply(files: dict[str, bytes]) -> None:
                doc = register()
                change(doc)
                files[hn.REGISTER_PATH] = json_of(doc)
            return apply

        def both(*changes: Callable[[dict[str, bytes]], None]) -> Callable[[dict[str, bytes]], None]:
            return lambda files: [change(files) for change in changes]

        def no_page_for_packaging(doc: dict[str, Any]) -> None:
            doc["classes"][0].update(page=None, status=None)

        def undecided_with_packaging(doc: dict[str, Any]) -> None:
            doc["rows"][2]["outcome_class"] = "packaging"
            doc["classes"][0]["rows"] = 2
            doc["classes"].pop(2)

        def reported_on_its_own_page(doc: dict[str, Any]) -> None:
            doc["negatives"].append({
                "id": "reported-discussion-1", "title": "A route reported as too slow", "kind": "reported",
                "page": "negatives/reported-elsewhere.md", "status": "unaccepted-lead",
                "claim_ruled_out": "That the route finishes in time, as the report says.", "revisit_if": None,
                "leads": [], "cites": [], "submissions": [], "url": "https://example.org/discussions/1",
            })

        def nested(files: dict[str, bytes]) -> None:
            # A reason nested deeper than Python's recursion limit: one finding, not a traceback.
            files[hn.UNACCEPTED_PATH] = rows_per_line(unaccepted()).replace(
                b'"The archive is empty."', b"[" * 3000 + b"]" * 3000, 1
            )

        cases: list[tuple[str, Callable[[dict[str, bytes]], None], str, int]] = [
            ("the register without the listing", lambda files: files.pop(hn.UNACCEPTED_PATH), "negatives-file-missing", 1),
            ("the listing without the register", lambda files: files.pop(hn.REGISTER_PATH), "negatives-file-missing", 1),
            ("the data without the index", lambda files: files.pop(hn.INDEX_PATH), "negatives-file-missing", 1),
            ("JSON with a repeated key", lambda files: files.update({hn.REGISTER_PATH: b'{"schema": 1, "schema": 2}'}), "negatives-json-invalid", 1),
            ("bytes that are not JSON", lambda files: files.update({hn.UNACCEPTED_PATH: b"rows: none"}), "negatives-json-invalid", 1),
            ("JSON nested too deeply to be checked", nested, "negatives-json-invalid", 1),
            # Read as the other data files are (hub_inventory.load_json_unique): RFC 8259 has no NaN, and an integer longer
            # than Python converts stopped the auditor.
            ("NaN, which is not JSON", with_unaccepted(lambda doc: doc["rows"][0].update(claimed=float("nan"))), "negatives-json-invalid", 1),
            (
                "an integer longer than Python converts",
                lambda files: files.update({hn.UNACCEPTED_PATH: files[hn.UNACCEPTED_PATH].replace(b'"claimed": null', b'"claimed": ' + b"1" * 5000, 1)}),
                "negatives-json-invalid", 1,
            ),
            ("a row Yukon accepted", with_unaccepted(lambda doc: doc["rows"][0].update(status="accepted")), "negatives-schema-invalid", 1),
            ("a float in the register", with_register(lambda doc: doc["negatives"][2].update(rows=1.0)), "negatives-schema-invalid", 1),
            (
                "a label and an excerpt without run_logs_source",
                with_unaccepted(lambda doc: doc["rows"][1].update(failure_label="timeout", failure_excerpt="Error: the step ran past its limit.")),
                "negatives-schema-invalid", 1,
            ),
            (
                "a submission listed twice",
                both(
                    with_unaccepted(lambda doc: (doc["rows"].append(dict(doc["rows"][0], submission_id=ROW_A.upper())), doc["classes"][0].update(rows=2))),
                    with_register(lambda doc: doc["negatives"][2].update(rows=2)),
                ),
                "negatives-id-duplicate", 1,
            ),
            (
                "two register entries with one id",
                with_register(lambda doc: doc["negatives"][1].update(id="example-dead-end")),
                "negatives-id-duplicate", 1,
            ),
            (
                "two register entries for one class",
                with_register(lambda doc: doc["negatives"].append(dict(doc["negatives"][2], id="outcome-packaging-again"))),
                "negatives-id-duplicate", 1,
            ),
            (
                "a row in a class nobody declared",
                with_unaccepted(lambda doc: (doc["rows"].append(dict(doc["rows"][2], submission_id=ROW_C[:-1] + "9", outcome_class="queued")))),
                "negatives-class-without-page", 1,
            ),
            (
                "a decided row in a class without a page",
                both(
                    with_unaccepted(no_page_for_packaging),
                    with_register(lambda doc: doc["negatives"].pop(2)),
                    lambda files: files.pop("negatives/outcome-packaging.md"),
                ),
                "negatives-class-without-page", 1,
            ),
            (
                "a class count that is wrong",
                both(with_unaccepted(lambda doc: doc["classes"][0].update(rows=2)), with_register(lambda doc: doc["negatives"][2].update(rows=2))),
                "negatives-class-count-mismatch", 1,
            ),
            ("a class page the edition lacks", lambda files: files.pop("negatives/outcome-below-best.md"), "negatives-path-missing", 2),
            (
                "a case study the edition lacks",
                with_unaccepted(lambda doc: doc["rows"][1].update(case_study="submissions/bbbbbbbb.md")),
                "negatives-path-missing", 1,
            ),
            (
                "an index that does not link a class page",
                lambda files: files.update({hn.INDEX_PATH: INDEX.replace("(outcome-below-best.md#rows)", "(../data/unaccepted.json)").encode("utf-8")}),
                "negatives-index-missing-class", 1,
            ),
            (
                "a page under negatives/ that the register leaves out",
                lambda files: files.update({"negatives/another.md": b"# Another\n"}),
                "negatives-register-gap", 1,
            ),
            (
                "a class with a page and no register entry",
                with_register(lambda doc: doc["negatives"].pop(3)),
                "negatives-register-gap", 2,
            ),
            (
                "a register entry that disagrees with its class",
                with_register(lambda doc: doc["negatives"][3].update(status="unaccepted-lead")),
                "negatives-register-mismatch", 1,
            ),
            (
                "a register entry for a class nobody declared",
                with_register(lambda doc: doc["negatives"].append(dict(doc["negatives"][3], id="outcome-queued", outcome_class="queued"))),
                "negatives-register-mismatch", 1,
            ),
            ("a row that data/frontier.json lists too", lambda files: files.update({
                "data/frontier.json": json_of({"schema": "yukon-commons-frontier/1", "accepted_submissions": [{"submission_id": ROW_A}]}),
            }), "negatives-id-duplicate", 1),
            ("a row that data/frontier.json lists by the first 8 characters of its ID", lambda files: files.update({
                "data/frontier.json": json_of({"schema": "yukon-commons-frontier/1", "accepted_submissions": [{"submission_id": ROW_A[:8]}]}),
            }), "negatives-id-duplicate", 1),
            (
                "a row that gives the first 8 characters of an ID data/frontier.json lists",
                both(
                    with_unaccepted(lambda doc: doc["rows"][0].update(submission_id=ROW_A[:8])),
                    lambda files: files.update({
                        "data/frontier.json": json_of({"schema": "yukon-commons-frontier/1", "accepted_submissions": [{"submission_id": ROW_A}]}),
                    }),
                ),
                "negatives-id-duplicate", 1,
            ),
            (
                "two classes on one page",
                both(
                    with_unaccepted(lambda doc: doc["classes"][1].update(page="negatives/outcome-packaging.md", status="unaccepted-lead")),
                    with_register(lambda doc: doc["negatives"][3].update(page="negatives/outcome-packaging.md", status="unaccepted-lead")),
                    lambda files: files.pop("negatives/outcome-below-best.md"),
                ),
                "negatives-id-duplicate", 1,
            ),
            ("leads that data/leads.json does not list", lambda files: files.update({LEADS_PATH: json_of(leads())}), "negatives-register-mismatch", 1),
            (
                "a lead limit that does not keep its lead's state",
                lambda files: files.update({LEADS_PATH: json_of(leads(("example-lead", "proof-obligation")))}),
                "negatives-register-mismatch", 1,
            ),
            (
                "a refuted class with a row that carries no official value",
                with_unaccepted(lambda doc: doc["rows"][1].update(official=None)),
                "negatives-status-unsupported", 1,
            ),
            (
                "an undecided row in a class with a page",
                both(with_unaccepted(undecided_with_packaging), with_register(lambda doc: doc["negatives"][2].update(rows=2))),
                "negatives-undecided-on-page", 1,
            ),
            (
                "a class page whose status is not its class's",
                lambda files: files.update({
                    "negatives/outcome-below-best.md": outcome_page("below-best", "Verified, and not better than the best", "unaccepted-lead").encode("utf-8"),
                }),
                "negatives-page-status-mismatch", 1,
            ),
            (
                "a dead end whose page gives no status",
                lambda files: files.update({
                    "negatives/example-dead-end.md": files["negatives/example-dead-end.md"].replace(b"status: refuted-negative\n", b""),
                }),
                "negatives-page-status-mismatch", 1,
            ),
            (
                "a lead page whose status is not its limit's",
                lambda files: files.update({
                    "leads/example-lead.md": files["leads/example-lead.md"].replace(b"status: active-lead", b"status: proof-obligation"),
                }),
                "negatives-page-status-mismatch", 1,
            ),
            (
                "a page that only links a reported result, and calls it refuted",
                both(
                    with_register(reported_on_its_own_page),
                    lambda files: files.update({
                        "negatives/reported-elsewhere.md": b"---\nid: reported-elsewhere\nstatus: refuted-negative\n---\n# Reported elsewhere\n",
                    }),
                ),
                "negatives-page-status-mismatch", 1,
            ),
        ]
        strict_cases = [
            (
                "a file of another format at a reserved path",
                lambda files: files.update({hn.REGISTER_PATH: json_of({"schema": "example-hub-register/1", "entries": []})}),
                "negatives-schema-unknown", 1,
            ),
        ]
        seen: set[str] = set()
        for strict, group in ((False, cases), (True, strict_cases)):
            for name, change, rule, times in group:
                files = negatives_files()
                change(files)
                found, _summary = edition(files, strict=strict)
                self.assertEqual([r for r, _m, _d in found], [rule] * times, (name, found))
                for _rule, message, detail in found:
                    self.assertIn(detail["path"], set(files) | {hn.UNACCEPTED_PATH, hn.REGISTER_PATH, hn.INDEX_PATH}, name)
                    self.assertIn(detail["path"], message, name)
                    self.assertLessEqual(set(detail), {"path", "count", "expected", "actual"}, name)
                seen.add(rule)
        self.assertEqual(seen, RULES, "every rule has a case here")

    def test_a_file_whose_schema_the_guide_does_not_read(self) -> None:
        # Signed before the paths were reserved, or under a version this guide does not know: the auditor says so and
        # checks nothing else of it. The builder and the command line refuse it (strict).
        for declared in ("example-hub-register/1", "yukon-commons-negatives/2"):
            files = {hn.REGISTER_PATH: json_of({"schema": declared, "entries": []})}
            found, summary = edition(files)
            self.assertEqual(found, [])
            self.assertEqual(summary, f'not checked: this guide does not read the schema of data/negatives.json (schema "{declared}")')
            found, _summary = edition(files, strict=True)
            self.assertEqual([rule for rule, _m, _d in found], ["negatives-schema-unknown"])
        # With the other file in a format the guide reads, that one is checked and the other is named.
        files = negatives_files()
        files[hn.REGISTER_PATH] = json_of({"schema": "example-hub-register/1", "entries": []})
        found, summary = edition(files)
        self.assertEqual(found, [])
        self.assertTrue(summary.endswith('not checked, since this guide does not read its schema: data/negatives.json (schema "example-hub-register/1")'), summary)

    def test_the_index_is_read_as_markdown(self) -> None:
        # A link in a fenced block is not a link; a reference definition is; an anchor is dropped.
        text = "```\n[x](outcome-a.md)\n```\n[y][b] and [z](./outcome-c.md#top)\n\n[b]: outcome-b.md\n![img](outcome-d.md)\n"
        self.assertEqual(hn.markdown_links(text, hn.INDEX_PATH), {"negatives/outcome-b.md", "negatives/outcome-c.md"})
        # HTML links, brackets in the link text and percent-encoded targets are links.
        text = '<a href="outcome-e.md">E</a>, [the [F] class](outcome-f.md) and [G](outcome%2Dg.md)\n'
        self.assertEqual(
            hn.markdown_links(text, hn.INDEX_PATH), {"negatives/outcome-e.md", "negatives/outcome-f.md", "negatives/outcome-g.md"}
        )
        # Code is not: inline code, an indented block, and a fence that only its own character closes.
        text = "`[h](outcome-h.md)`\n\n    [i](outcome-i.md)\n\n```\n~~~\n[j](outcome-j.md)\n```\n- item\n\n    [k](outcome-k.md)\n"
        self.assertEqual(hn.markdown_links(text, hn.INDEX_PATH), {"negatives/outcome-k.md"})
        # Nor is a link inside an HTML comment, on one line or several, or after a comment that is never closed;
        # comment marks inside code are code.
        text = "<!-- [l](outcome-l.md) -->\n<!--\n[m](outcome-m.md)\n-->\n`<!--` [n](outcome-n.md) `-->`\n[o](outcome-o.md)\n<!-- [p](outcome-p.md)\n"
        self.assertEqual(hn.markdown_links(text, hn.INDEX_PATH), {"negatives/outcome-n.md", "negatives/outcome-o.md"})

    def test_the_status_a_page_declares(self) -> None:
        for raw, status in (
            (b"---\nid: a\nstatus: refuted-negative\n---\n# A\n", "refuted-negative"),
            (b"---\nstatus: 'unaccepted-lead'\n---\n", "unaccepted-lead"),
            (b"---\r\nstatus: active-lead\r\n---\r\n", "active-lead"),
            (b"---\nid: a\n---\nstatus: refuted-negative\n", None),
            (b"# No frontmatter\nstatus: refuted-negative\n", None),
        ):
            self.assertEqual(hn.frontmatter_status(raw), status, raw)

    def test_the_command_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            populate_negatives_staging(root)

            def run(*args: str) -> tuple[int, str, str]:
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    rc = hn.main(list(args))
                return rc, out.getvalue(), err.getvalue()

            rc, out, err = run("--staging-dir", str(root))
            self.assertEqual(rc, 0)
            self.assertIn(f"warning: {hn.CREDITS_PATH} is absent", err)
            self.assertEqual(
                out, "Negative results: data/unaccepted.json (3 rows in 3 classes), data/negatives.json (4 entries), negatives/README.md checked.\n"
            )
            (root / hn.INDEX_PATH).unlink()
            (root / "data" / "negatives.json").write_text(json.dumps({"schema": "example-hub-register/1"}), encoding="utf-8")
            rc, out, err = run("--staging-dir", str(root))
            self.assertEqual((rc, out), (1, "Negative results: 2 problem(s); sign nothing.\n"))
            self.assertEqual(
                [line.split(" [")[-1] for line in err.splitlines()], ["negatives-schema-unknown]", "negatives-file-missing]"]
            )
            self.assertTrue(all(line.startswith("validation error: ") for line in err.splitlines()), err)
            self.assertEqual(run("--staging-dir", str(root / "absent"))[0], 2)
            # Data nested deeper than the checks can follow is one problem on one line, not a traceback.
            populate_negatives_staging(root)
            (root / hn.UNACCEPTED_PATH).write_bytes(
                rows_per_line(unaccepted()).replace(b'"The archive is empty."', b"[" * 3000 + b"]" * 3000, 1)
            )
            rc, out, err = run("--staging-dir", str(root))
            self.assertEqual((rc, out), (1, "Negative results: 1 problem(s); sign nothing.\n"))
            self.assertEqual(len(err.splitlines()), 1, err)
            self.assertTrue(err.startswith("validation error: data/unaccepted.json ") and err.endswith(" [negatives-json-invalid]\n"), err)

    def test_the_check_reads_no_file_it_cannot_have(self) -> None:
        # The auditor passes None for a file the store does not hold; it reports that itself.
        files = negatives_files()
        found, summary = hn.check(set(files) | {"README.md"}, lambda p: None if p == hn.REGISTER_PATH else files.get(p))
        self.assertEqual(found, [])
        self.assertTrue(summary.endswith("not read, since the store does not hold it: data/negatives.json"), summary)


class BuildAndAuditTests(unittest.TestCase):
    """The builder checks before anything is signed; the auditor checks what was signed."""

    def audit(self, *args: str) -> dict[str, Any]:
        """Run the auditor with --json and without; both agree, and the report fits its schema."""
        rc, out, err = T.run_audit(*args, "--json")
        doc = json.loads(out)
        self.assertEqual(T.schema_errors(AUDIT_SCHEMA, doc), [])
        self.assertEqual(rc, 1 if doc["result"] == "fail" else 0)
        text_rc, _text_out, text_err = T.run_audit(*args)
        self.assertEqual((text_rc, text_err), (rc, err))
        return doc

    def test_credit_inventory_commands_and_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging, drafts = root / "staging", root / "drafts"
            populate_negatives_staging(staging)
            credits = sc.project(unaccepted(), [listing()])
            credits["rows"][0]["submission_id"] = credits["rows"][0]["submission_id"].upper()
            (staging / hn.CREDITS_PATH).write_bytes(rows_per_line(credits))
            rc, _, err = build(staging, drafts, "--licence-data", "CC0-1.0", "--redistribution", "permitted")
            self.assertEqual(rc, 0, err)
            files = json.loads((staging / "inventory.json").read_bytes())["files"]
            member, = [row for row in files if row["path"] == hn.CREDITS_PATH]
            self.assertEqual(
                (member["role"], member["type"], member["media_type"], member["licence"]),
                ("lineage-data", "dataset", "application/json", "CC0-1.0"),
            )
            commands = (drafts / "publish-commands.sh").read_text(encoding="utf-8").split("\n\n")
            step, = [s for s in commands if '--content "$STAGING"/data/submission-credits.json' in s]
            for flag in ("--kind authored", "--type dataset", "--media-type application/json", "--licence CC0-1.0",
                         "--replication protocol --shelf-life-days 7"):
                self.assertIn(flag, step)
            inv = T.populate_synthetic_store(root / "store", staging, drafts)
            report = self.audit("--store", str(root / "store"), "--inventory-digest", inv)
            self.assertEqual((report["result"], report["findings"]), ("pass", []))
            self.assertIn(hn.CREDITS_PATH, "\n".join(report["checked"]))

    def test_mismatched_companion_stops_build_and_fails_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging, drafts = root / "staging", root / "drafts"
            populate_negatives_staging(staging)
            credits = sc.project(unaccepted(), [listing()])
            credits["rows"][0]["status"] = "failed"
            (staging / hn.CREDITS_PATH).write_bytes(rows_per_line(credits))
            rc, _, err = build(staging, drafts)
            self.assertEqual(rc, 1, err)
            self.assertIn(hn.CREDITS_PATH, err)
            self.assertFalse(drafts.exists())
            # Simulate a store produced by a legacy writer without the cross-file check.
            with mock.patch.object(bes.hub_negatives, "check", return_value=([], "skipped")):
                self.assertEqual(build(staging, drafts)[0], 0)
            inv = T.populate_synthetic_store(root / "store", staging, drafts)
            report = self.audit("--store", str(root / "store"), "--inventory-digest", inv)
            finding, = report["findings"]
            self.assertEqual((finding["rule"], finding["scope"], finding["fails"]),
                             ("negatives-register-mismatch", "edition", True))
            self.assertEqual(finding["object"], {"kind": "path", "id": hn.CREDITS_PATH})

    def test_migration_and_dropped_credits_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            populate_negatives_staging(staging)
            cmd = [sys.executable, str(T.ROOT / "scripts" / "hub_negatives.py"), "--staging-dir", str(staging)]
            absent = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(absent.returncode, 0, absent.stderr)
            self.assertIn(f"warning: {hn.CREDITS_PATH} is absent", absent.stderr)
            credit = staging / hn.CREDITS_PATH
            credit.write_bytes(rows_per_line(sc.project(unaccepted(), [listing()])))
            added = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual((added.returncode, added.stderr), (0, ""))
            rc, _, err = build(staging, root / "drafts-001")
            self.assertEqual(rc, 0, err)
            self.assertNotIn(f"warning: {hn.CREDITS_PATH}", err)
            prev = root / "prev-inventory.json"
            prev.write_bytes((staging / "inventory.json").read_bytes())
            credit.unlink()
            rc, _, err = build(staging, root / "drafts-002", "--prev-edition", "d" * 64,
                               "--prev-inventory", str(prev), tag="edition-002")
            self.assertEqual(rc, 0, err)
            self.assertIn(f"warning: {hn.CREDITS_PATH} was present", err)

    def test_roles_and_a_clean_build(self) -> None:
        for rel, role in (
            (hn.UNACCEPTED_PATH, "lineage-data"), (hn.REGISTER_PATH, "leads-data"), (hn.INDEX_PATH, "guide"),
            ("negatives/outcome-packaging.md", "negative-result"), ("negatives/example-dead-end.md", "negative-result"),
        ):
            self.assertEqual(bes.classify_path(rel, {})[:3], (role, "dataset" if rel.endswith(".json") else "synthesis",
                                                              "application/json" if rel.endswith(".json") else "text/markdown"), rel)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            populate_negatives_staging(root / "staging")
            rc, out, err = build(root / "staging", root / "drafts")
            self.assertEqual(rc, 0, err)
            warnings = [line for line in err.splitlines() if line.startswith(("warning:", "validation error:"))]
            self.assertEqual(len(warnings), 1, err)
            self.assertIn(f"warning: {hn.CREDITS_PATH} is absent", warnings[0])
            self.assertIn(
                "Negative results: data/unaccepted.json (3 rows in 3 classes), data/negatives.json (4 entries), "
                "negatives/README.md checked.",
                out.splitlines(),
            )
            inventory = json.loads((root / "staging" / "inventory.json").read_text(encoding="utf-8"))
            roles = {row["path"]: row["role"] for row in inventory["files"]}
            self.assertEqual((roles[hn.UNACCEPTED_PATH], roles[hn.REGISTER_PATH], roles[hn.INDEX_PATH]), ("lineage-data", "leads-data", "guide"))
            # The listing is captured platform state: it gets the shelf life of the frontier and lineage data.
            steps = (root / "drafts" / "publish-commands.sh").read_text(encoding="utf-8").split("\n\n")
            step = next(step for step in steps if '--content "$STAGING"/data/unaccepted.json' in step)
            self.assertIn("--replication protocol --shelf-life-days 7", step)
            step = next(step for step in steps if '--content "$STAGING"/data/negatives.json' in step)
            self.assertNotIn("--shelf-life-days", step)

    def test_a_staged_problem_stops_the_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = negatives_files()
            doc = unaccepted()
            doc["classes"][0]["rows"] = 2
            files[hn.UNACCEPTED_PATH] = rows_per_line(doc)
            del files[hn.INDEX_PATH]
            populate_negatives_staging(root / "staging", files)
            # The outcome pages link the index, so give them nothing to break.
            for rel in ("negatives/outcome-packaging.md", "negatives/outcome-below-best.md"):
                page = root / "staging" / rel
                page.write_text(page.read_text(encoding="utf-8").replace("[All negative results](README.md)", "All negative results"), encoding="utf-8")
            rc, out, err = build(root / "staging", root / "drafts")
            self.assertEqual((rc, out), (1, ""))
            self.assertEqual(
                [line for line in err.splitlines() if line.startswith("validation error:")],
                [
                    "validation error: negatives/README.md is missing: data/unaccepted.json, data/negatives.json and "
                    "negatives/README.md come together (docs/03 §4.3)",
                    "validation error: data/unaccepted.json: class 'packaging' says `rows: 2`, and 1 row(s) are in it",
                    "validation error: data/negatives.json: entry 'outcome-packaging' disagrees with class 'packaging' of "
                    "data/unaccepted.json: rows 1 where the class has 2",
                ],
            )
            self.assertFalse((root / "drafts" / "publish-plan.json").exists())

    def test_one_cause_is_one_line(self) -> None:
        # A data file the builder itself refuses is not reported again by the negatives check.
        for name, raw, said in (
            ("not JSON", b"rows: none\n", "validation error: data/unaccepted.json: invalid JSON"),
            ("an integer past 2^53 - 1", None, "validation error: data/unaccepted.json.rows[1].claimed.W_exact: integer"),
        ):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                files = negatives_files()
                if raw is None:
                    doc = unaccepted()
                    doc["rows"][1]["claimed"] = {"W_exact": 2**53}
                    raw = rows_per_line(doc)
                files[hn.UNACCEPTED_PATH] = raw
                populate_negatives_staging(root / "staging", files)
                rc, _out, err = build(root / "staging", root / "drafts")
                lines = [line for line in err.splitlines() if line.startswith("validation error:")]
                self.assertEqual(rc, 1)
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith(said), lines)

    def test_the_builder_refuses_another_format_at_a_reserved_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = negatives_files()
            files[hn.REGISTER_PATH] = json_of({"schema": "example-hub-register/1", "entries": []})
            populate_negatives_staging(root / "staging", files)
            rc, _out, err = build(root / "staging", root / "drafts")
            self.assertEqual(rc, 1)
            self.assertEqual(
                [line for line in err.splitlines() if line.startswith("validation error:")],
                [
                    'validation error: data/negatives.json declares the schema "example-hub-register/1"; this path is reserved for '
                    "yukon-commons-negatives/1 (docs/03 §4.3), whatever builds the edition",
                ],
            )

    def test_the_builder_warns_when_a_hub_stops_publishing_them(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            populate_negatives_staging(staging)
            rc, _out, err = build(staging, root / "drafts-001")
            self.assertEqual(rc, 0, err)
            prev = root / "prev-inventory.json"
            prev.write_bytes((staging / "inventory.json").read_bytes())
            for rel in negatives_files():
                if not rel.startswith("leads/"):
                    (staging / rel).unlink()
            lead = staging / "leads" / "example-lead.md"
            lead.write_text(lead.read_text(encoding="utf-8").replace("see [the register](../data/negatives.json)", "see the register"), encoding="utf-8")
            rc, _out, err = build(staging, root / "drafts-002", "--prev-edition", "d" * 64, "--prev-inventory", str(prev), tag="edition-002")
            self.assertEqual(rc, 0, err)
            warned = [line for line in err.splitlines() if line.startswith("warning:") and "negative results" in line]
            self.assertEqual(len(warned), 1, err)
            self.assertIn("lists the negative results (data/unaccepted.json, data/negatives.json)", warned[0])

    def test_the_builder_says_when_the_files_are_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            T.populate_minimal_staging(root / "staging")
            rc, out, err = build(root / "staging", root / "drafts")
            self.assertEqual(rc, 0, err)
            self.assertIn(f"Negative results: not checked: {hn.NOT_ADOPTED}.", out.splitlines())
            # Nothing about them on stderr: an edition that has not adopted the files is not a mistake to warn of.
            self.assertNotIn("negatives", err)

    def test_unaccepted_rows_count_as_listed_submissions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = negatives_files()
            files["leads/example-lead.md"] = files["leads/example-lead.md"].replace(
                b"relations:", f"submissions: [{ROW_C}, dddddddd-0000-4000-8000-000000000004]\nrelations:".encode("utf-8")
            )
            populate_negatives_staging(root / "staging", files)
            rc, _out, err = build(root / "staging", root / "drafts")
            self.assertEqual(rc, 0, err)
            plan = json.loads((root / "drafts" / "publish-plan.json").read_text(encoding="utf-8"))
            ledger = {
                row["reference"]: row["in_ledger"] for row in plan["references"]["unresolved"]
                if row["problem"] == "no-case-study" and row["page"] == "leads/example-lead.md"
            }
            self.assertEqual(ledger, {ROW_C: [hn.UNACCEPTED_PATH], "dddddddd-0000-4000-8000-000000000004": []})
            # The concept page of the fixture cites a frontier row: two listed, one not.
            self.assertIn("listed in the frontier or lineage data: 2, not listed: 1", err)

    def test_the_auditor_checks_what_was_signed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            populate_negatives_staging(root / "staging")
            self.assertEqual(build(root / "staging", root / "drafts")[0], 0)
            inv = T.populate_synthetic_store(root / "store", root / "staging", root / "drafts")
            doc = self.audit("--store", str(root / "store"), "--inventory-digest", inv)
            self.assertEqual((doc["result"], doc["findings"]), ("pass", []))
            self.assertIn(
                "negatives: data/unaccepted.json (3 rows in 3 classes), data/negatives.json (4 entries), negatives/README.md checked",
                doc["checked"],
            )

    def test_the_auditor_reports_each_problem_as_an_edition_finding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = negatives_files()
            doc = unaccepted()
            doc["rows"][1]["case_study"] = "submissions/bbbbbbbb.md"
            files[hn.UNACCEPTED_PATH] = rows_per_line(doc)
            files[hn.INDEX_PATH] = INDEX.replace("(outcome-packaging.md)", "(../README.md)").encode("utf-8")
            populate_negatives_staging(root / "staging", files)
            # Signed by a builder without these checks, as every edition before them was.
            with mock.patch.object(bes.hub_negatives, "check", return_value=([], "skipped")):
                self.assertEqual(build(root / "staging", root / "drafts")[0], 0)
            inv = T.populate_synthetic_store(root / "store", root / "staging", root / "drafts")
            report = self.audit("--store", str(root / "store"), "--inventory-digest", inv)
            self.assertEqual(
                [(f["rule"], f["scope"], f["fails"], f["object"]) for f in report["findings"]],
                [
                    ("negatives-path-missing", "edition", True, {"kind": "path", "id": hn.UNACCEPTED_PATH}),
                    ("negatives-index-missing-class", "edition", True, {"kind": "path", "id": hn.INDEX_PATH}),
                ],
            )
            self.assertEqual(report["counts"]["by_rule"], {
                "negatives-index-missing-class": {"edition": 1}, "negatives-path-missing": {"edition": 1},
            })

    def test_the_auditor_does_not_check_a_format_it_does_not_read(self) -> None:
        # A hub signed its own format at a reserved path before the guide reserved it: that edition still passes.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            T.populate_minimal_staging(root / "staging")
            (root / "staging" / "data" / "negatives.json").write_bytes(json_of({"schema": "example-hub-register/1", "entries": []}))
            with mock.patch.object(bes.hub_negatives, "check", return_value=([], "skipped")):
                self.assertEqual(build(root / "staging", root / "drafts")[0], 0)
            inv = T.populate_synthetic_store(root / "store", root / "staging", root / "drafts")
            doc = self.audit("--store", str(root / "store"), "--inventory-digest", inv)
            self.assertEqual((doc["result"], doc["findings"]), ("pass", []))
            self.assertIn(
                'negatives: not checked: this guide does not read the schema of data/negatives.json (schema "example-hub-register/1")',
                doc["checked"],
            )

    def test_the_auditor_says_when_the_files_are_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()):
                _staging, _drafts, store, inv = T.build_store(Path(tmp))
            doc = self.audit("--store", str(store), "--inventory-digest", inv)
            self.assertEqual(doc["result"], "pass")
            self.assertIn(f"negatives: not checked: {hn.NOT_ADOPTED}", doc["checked"])
            _rc, out, _err = T.run_audit("--store", str(store), "--inventory-digest", inv)
            self.assertIn(f"checked: negatives: not checked: {hn.NOT_ADOPTED}", out.splitlines())


class CreditWorkflowTests(unittest.TestCase):
    def test_credit_changes_use_a_pull_request_on_each_surface(self) -> None:
        for name in (
            "AGENTS.md", "skills/yukon-commons-hub/SKILL.md", "docs/03-hub-standard.md",
            "docs/05-translation-pipeline.md", "docs/06-collaborator-workflow.md",
            "templates/wiki-starter/README.md.tmpl", "templates/wiki-starter/COMMONS.md.tmpl",
            "templates/hub-control-plane/README.md.tmpl", "templates/hub-control-plane/docs/ISSUE-AND-PR-PROCESS.md",
            "templates/hub-control-plane/.github/ISSUE_TEMPLATE/finding.yml",
            "templates/collaborator/solver-workplan-snippet.md",
        ):
            with self.subTest(name=name):
                text = (T.ROOT / name).read_text(encoding="utf-8")
                self.assertRegex(text, r"(?i)credit[^.\n]{0,120}pull request")
                self.assertIn("store branch", text)
                self.assertNotIn("CURATOR_" + "PRIVATE_CONTACT", text)
                self.assertNotRegex(text, r"private (?:channel|route)")

    def test_issue_routes_report_exposures_by_location_only(self) -> None:
        form = "templates/hub-control-plane/.github/ISSUE_TEMPLATE/finding.yml"
        for name in (
            form, "templates/hub-control-plane/README.md.tmpl",
            "templates/hub-control-plane/docs/ISSUE-AND-PR-PROCESS.md",
            "templates/wiki-starter/README.md.tmpl", "templates/wiki-starter/COMMONS.md.tmpl",
            "docs/06-collaborator-workflow.md", "docs/03-hub-standard.md",
        ):
            with self.subTest(name=name):
                text = (T.ROOT / name).read_text(encoding="utf-8")
                self.assertIn("report only the page or row and field. Never repeat the value.", text)
                self.assertNotIn("unrelated to personal details or credit", text)
        text = (T.ROOT / form).read_text(encoding="utf-8")
        self.assertIn("        - Sensitive material", text)
        self.assertEqual(text.count("For sensitive material, enter N/A."), 2)

    def test_credit_request_leaves_the_outcome_and_history_intact(self) -> None:
        text = (T.ROOT / "docs/03-hub-standard.md").read_text(encoding="utf-8")
        self.assertIn("Keep the outcome in scope when only the credit changes.", text)
        self.assertIn("can close the PR after applying", text)
        self.assertIn("Signed history stays intact.", text)

    @unittest.skipUnless(shutil.which("bash"), "requires bash")
    def test_documented_generation_and_read_only_check(self) -> None:
        guide = (T.ROOT / "docs/05-translation-pipeline.md").read_text(encoding="utf-8")
        section = guide.split("## Step 2 —", 1)[1].split("## Step 3 —", 1)[0]
        create, check = re.findall(r"```bash\n(.*?)\n```", section.split("### Public submission credits", 1)[1], re.S)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            work = root / "hub with spaces"
            stage = work / "staging"
            populate_negatives_staging(stage)
            src = work / "listing.json"
            src.write_bytes(json_of(listing()))
            target = stage / hn.CREDITS_PATH

            def execute(command: str, status: int) -> None:
                result = subprocess.run(
                    ["bash", "-c", command], cwd=root, capture_output=True, text=True,
                    env={"PATH": os.environ["PATH"], "W": str(work), "GUIDE": str(T.ROOT.resolve())},
                )
                self.assertEqual(result.returncode, status, result.stderr)

            execute(create, 0)
            original = target.read_bytes()
            execute(check, 0)
            changed = listing()
            changed["submissions"][1]["solverUsername"] = "Another"
            src.write_bytes(json_of(changed))
            execute(check, 1)
            self.assertEqual(original, target.read_bytes())
            src.write_bytes(b"{}")
            execute(create, 2)
            self.assertEqual(original, target.read_bytes())
            self.assertEqual(list(work.glob("credits.*")), [])

    @unittest.skipUnless(shutil.which("jq"), "requires jq")
    def test_solver_join_uses_uuid_and_status(self) -> None:
        text = (T.ROOT / "docs/06-collaborator-workflow.md").read_text(encoding="utf-8")
        prefix = "jq -r --slurpfile credits data/submission-credits.json '"
        query = text.split(prefix, 1)[1].split("' data/unaccepted.json", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            populate_negatives_staging(work)
            credits = sc.project(unaccepted(), [listing()])
            credits["rows"].reverse()
            for row in credits["rows"]:
                row["submission_id"] = row["submission_id"].upper()

            def compare():
                (work / hn.CREDITS_PATH).write_bytes(rows_per_line(credits))
                return subprocess.run(["jq", "-r", "--slurpfile", "credits", hn.CREDITS_PATH, query,
                                       hn.UNACCEPTED_PATH], cwd=work, text=True, capture_output=True)

            result = compare()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(ROW_A + "\trejected\tSolver-One\tTwo, 3rd", result.stdout.splitlines())
            self.assertEqual(len(result.stdout.splitlines()), 3)
            credits["rows"][0]["status"] = "failed"
            self.assertNotEqual(compare().returncode, 0)
            credits["rows"].pop(0)
            self.assertNotEqual(compare().returncode, 0)


class TemplateTests(unittest.TestCase):
    """The wiki-starter pages for negative results build as they are meant to."""

    def fill(self, name: str, values: dict[str, str]) -> str:
        text = (T.ROOT / "templates" / "wiki-starter" / name).read_text(encoding="utf-8")
        for key, value in values.items():
            text = text.replace("{{" + key + "}}", value)
        return re.sub(r"\{\{[^}]*\}\}", "x", text)

    def test_the_templates_build(self) -> None:
        outcome = self.fill(
            "negatives-outcome.md.tmpl",
            {"CLASS_ID": "packaging", "CLASS_TITLE": "Turned away at intake", "SUBMISSION_URL": "https://example.org/submissions/" + ROW_A},
        )
        meta, _body = bes.parse_frontmatter(outcome)
        self.assertEqual(meta.problems, [])
        self.assertEqual(
            (meta["id"], meta["role"], meta["status"], meta["submissions"], meta["relations"]),
            ("outcome-packaging", "negative-result", "unaccepted-lead", [], [{"rel": "derives-from", "target": "data/unaccepted.json"}]),
        )
        index = self.fill(
            "negatives-index.md.tmpl",
            {"CLASS_ID": "packaging", "SLUG": "example-dead-end", "LEAD_ID": "example-lead", "URL": "https://example.org/discussions/1"},
        )
        self.assertIn(hn.CREDITS_PATH, hn.markdown_links(index, hn.INDEX_PATH))
        self.assertIn("negatives/outcome-packaging.md", hn.markdown_links(index, hn.INDEX_PATH))
        # The template has one row of each table; the fixture has a second class with a page.
        index = index.replace("| x | `x` |\n", "| x | `x` |\n| [Verified, and not better than the best](outcome-below-best.md) | 1 | x | `refuted-negative` |\n", 1)
        self.assertIn("negatives/outcome-below-best.md", hn.markdown_links(index, hn.INDEX_PATH))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = negatives_files()
            files[hn.CREDITS_PATH] = rows_per_line(sc.project(unaccepted(), [listing()]))
            files[hn.INDEX_PATH] = index.encode("utf-8")
            files["negatives/outcome-packaging.md"] = outcome.encode("utf-8")
            populate_negatives_staging(root / "staging", files)
            # The index links the leads register, which every hub has (docs/03 §4), and the register's lead is in it.
            (root / "staging" / "data" / "leads.json").write_bytes(json_of(leads(("example-lead", "active-lead"))))
            rc, out, err = build(root / "staging", root / "drafts")
            self.assertEqual(rc, 0, err)
            self.assertEqual([line for line in err.splitlines() if line.startswith(("warning:", "validation error:"))], [])


if __name__ == "__main__":
    unittest.main()

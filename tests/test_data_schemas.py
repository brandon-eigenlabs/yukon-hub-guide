#!/usr/bin/env python3
"""Tests for the data files of an edition against their schemas (docs/03 §4, guide issues #21 and #27): the
checks in hub_data.py, how the builder and the auditor use them, and the Yukon values the schemas take.

The shared helpers are test_scripts's and test_negatives's, imported as modules so that their test classes run once.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable, Iterator
from unittest import mock

import test_negatives as N
import test_scripts as T

import hub_data as hd  # noqa: E402  (test_scripts put scripts/ on the path)
import hub_negatives as hn  # noqa: E402

bes = T.bes
UID = "12345678-0000-0000-0000-000000000000"  # the accepted submission of the minimal staging tree
INVENTORY_SCHEMA = "inventory.json does not match schemas/inventory.schema.json: "


def frontier() -> dict[str, Any]:
    """The data/frontier.json of the minimal staging tree."""
    with tempfile.TemporaryDirectory() as tmp:
        T.populate_minimal_staging(Path(tmp))
        return json.loads((Path(tmp) / hd.FRONTIER_PATH).read_text(encoding="utf-8"))


def samples() -> dict[str, Any]:
    """A data file of each kind that its schema accepts, from the suite's fixtures."""
    return {
        hd.FRONTIER_PATH: frontier(),
        hd.SUBMISSIONS_PATH: T.lineage(UID),
        hd.LEADS_PATH: N.leads(("example-lead", "active-lead")),
        hd.BIBLIOGRAPHY_PATH: T.bibliography("Demo2026", "Knuth1997"),
    }


# One change to each sample that its schema refuses, and the problem it is reported as.
BREAKS: dict[str, tuple[Callable[[dict[str, Any]], None], str]] = {
    hd.FRONTIER_PATH: (
        lambda doc: doc["accepted_submissions"][0].update(promotion_status="verifying"),
        '$.accepted_submissions[0].promotion_status: "verifying" is not one of',
    ),
    hd.SUBMISSIONS_PATH: (lambda doc: doc["nodes"][0].update(verified_parents="none"), "$.nodes[0].verified_parents: is a string, not array"),
    hd.LEADS_PATH: (lambda doc: doc["leads"][0].update(state="maybe"), '$.leads[0].state: "maybe" is not one of'),
    hd.BIBLIOGRAPHY_PATH: (lambda doc: doc["entries"][1].update(year=999), "$.entries[1].year: 999 is outside 1000 to 2100"),
}
LONG = b'{"schema": "yukon-commons-leads/1", "n": ' + b"1" * 5000 + b"}"  # an integer longer than Python converts


def raw(doc: Any) -> bytes:
    return doc if isinstance(doc, bytes) else (json.dumps(doc, indent=2) + "\n").encode("utf-8")


def staged(root: Path, docs: dict[str, Any]) -> Path:
    """The minimal staging tree with these data files written into it (a dict as JSON, bytes as they are)."""
    staging = root / "staging"
    T.populate_minimal_staging(staging)
    for rel, doc in docs.items():
        (staging / rel).parent.mkdir(parents=True, exist_ok=True)
        (staging / rel).write_bytes(raw(doc))
    return staging


def stopped_on(err: str) -> list[str]:
    return [line for line in err.splitlines() if line.startswith("validation error:")]


def with_constant(doc: dict[str, Any], name: str) -> bytes:
    """`doc` as JSON, with `NaN`, `Infinity` or `-Infinity` where the frontier keeps floats: Python reads it, RFC 8259 does not."""
    doc["accepted_submissions"][0]["metrics_float64"] = {"W": 1.5}
    return raw(doc).replace(b'"W": 1.5', b'"W": ' + name.encode("ascii"))


def schema_nodes(schema: Any, where: str = "#") -> Iterator[tuple[str, Any]]:
    """Every place in `schema` that hub_negatives.schema_problems may read as a schema, with where it is."""
    yield where, schema
    if not isinstance(schema, dict):
        return
    for name, sub in schema.get("properties", {}).items():
        yield from schema_nodes(sub, f"{where}/properties/{name}")
    for key in ("items", "if", "then"):
        if key in schema:
            yield from schema_nodes(schema[key], f"{where}/{key}")
    if isinstance(schema.get("additionalProperties"), dict):
        yield from schema_nodes(schema["additionalProperties"], f"{where}/additionalProperties")
    for key in ("oneOf", "allOf"):
        for idx, sub in enumerate(schema.get(key, [])):
            yield from schema_nodes(sub, f"{where}/{key}/{idx}")


class YukonValueTests(unittest.TestCase):
    """The schemas take every value the Yukon CLI (v2026.12.19-5) gives a hub to record (#27)."""

    def load(self, name: str) -> dict[str, Any]:
        return json.loads((T.ROOT / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))

    def both(self, schema: dict[str, Any], doc: Any) -> tuple[list[str], list[str]]:
        """What the suite's own validator and the scripts' reader find."""
        return T.schema_errors(schema, doc), hn.schema_problems(schema, doc)

    def test_received_queued_promoting_and_a_null_model_are_taken(self) -> None:
        for name, rows, doc in (("frontier", "accepted_submissions", frontier()), ("submissions", "nodes", T.lineage(UID))):
            schema, row = self.load(name), doc[rows][0]
            for change in (
                {"status": "received"}, {"promotion_status": "queued"}, {"promotion_status": "promoting"},
                {"model": None, "harness": None}, {"model": "a model", "harness": "a harness"},
            ):
                with self.subTest(name, change=change):
                    doc[rows][0] = row | change
                    self.assertEqual(self.both(schema, doc), ([], []))
            # The CLI shows `queued` as "verifying": the label is not a value. A model is text or null.
            for change in ({"promotion_status": "verifying"}, {"status": "verifying"}, {"model": 7}, {"harness": 7}):
                with self.subTest(name, change=change):
                    doc[rows][0] = row | change
                    suite, scripts = self.both(schema, doc)
                    self.assertEqual((len(suite), len(scripts)), (1, 1), (suite, scripts))

    def test_one_vocabulary_of_statuses(self) -> None:
        rows = self.load("unaccepted")["properties"]["rows"]["items"]
        statuses = rows["properties"]["status"]["enum"]
        undecided = next(r for r in rows["allOf"] if r["then"]["properties"].get("outcome_at") == {"type": "null"})
        decided = next(r for r in rows["allOf"] if r["then"]["properties"].get("outcome_at") == {"type": "string"})
        undecided, decided = undecided["if"]["properties"]["status"]["enum"], decided["if"]["properties"]["status"]["enum"]
        self.assertEqual(tuple(undecided), hn.UNDECIDED)
        self.assertEqual(hn.UNDECIDED, ("received", "validating", "review"))
        self.assertEqual(sorted(undecided + decided), sorted(statuses))
        # The frontier and the lineage take every status, `accepted` and `baseline` too, and one promotion vocabulary.
        for name, key in (("frontier", "accepted_submissions"), ("submissions", "nodes")):
            fields = self.load(name)["properties"][key]["items"]["properties"]
            self.assertEqual(sorted(fields["status"]["enum"]), sorted(statuses + ["accepted", "baseline"]), name)
            self.assertTrue({"queued", "promoting"} <= set(fields["promotion_status"]["enum"]), name)
            self.assertEqual((fields["model"], fields["harness"]), ({"type": ["string", "null"]},) * 2, name)

    def test_the_check_of_issue_27_passes(self) -> None:
        """The "How to check" of #27, which printed `received 1 ['negatives-schema-invalid']`."""
        printed = []
        for status in ("validating", "received"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                N.populate_negatives_staging(root)
                p = root / hn.UNACCEPTED_PATH
                p.write_text(re.sub(r'"status": ?"validating"', f'"status": "{status}"', p.read_text()), encoding="utf-8")
                listing = N.listing()
                listing["submissions"][0]["status"] = status
                credits = N.sc.project(json.loads(p.read_bytes()), [listing])
                (root / hn.CREDITS_PATH).write_text(N.sc.render(credits), encoding="utf-8")
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    rc = hn.main(["--staging-dir", str(root)])
                printed.append(f"{status} {rc} {[line.rsplit(' [', 1)[-1].rstrip(']') for line in err.getvalue().splitlines()]}")
        self.assertEqual(printed, ["validating 0 []", "received 0 []"])

    def test_a_received_row_is_undecided(self) -> None:
        doc = N.unaccepted()
        row = next(r for r in doc["rows"] if r["status"] == "validating")
        row["status"] = "received"
        files = N.negatives_files()
        files[hn.UNACCEPTED_PATH] = N.rows_per_line(doc)
        self.assertEqual(N.edition(files, strict=True)[0], [])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            N.populate_negatives_staging(root / "staging", files)
            rc, _out, err = N.build(root / "staging", root / "drafts")
            self.assertEqual((rc, stopped_on(err)), (0, []), err)
        # Like a validating row, it has no outcome time, and it is never on a class page.
        timed = dict(doc, rows=[r | {"outcome_at": "2026-12-14T01:00:00Z"} if r is row else r for r in doc["rows"]])
        files[hn.UNACCEPTED_PATH] = N.rows_per_line(timed)
        found = N.edition(files)[0]
        self.assertEqual([rule for rule, _message, _detail in found], ["negatives-schema-invalid"])
        self.assertIn("$.rows[2].outcome_at: is a string, not null", found[0][1])
        in_flight = next(c for c in doc["classes"] if c["id"] == row["outcome_class"])
        in_flight.update(page="negatives/outcome-in-flight.md", status="unaccepted-lead")
        files[hn.UNACCEPTED_PATH] = N.rows_per_line(doc)
        found = [message for rule, message, _detail in N.edition(files)[0] if rule == "negatives-undecided-on-page"]
        self.assertEqual(len(found), 1, found)
        self.assertIn(f"(first: {row['submission_id']}); a row that is still `received`, `validating` or in `review` is data only", found[0])
        # A decided row in a class without a page: the message names every undecided status.
        doc = N.unaccepted()
        doc["classes"][0].update(page=None, status=None)
        files = N.negatives_files()
        files[hn.UNACCEPTED_PATH] = N.rows_per_line(doc)
        files[hn.REGISTER_PATH] = N.json_of(N.register() | {"negatives": [e for e in N.register()["negatives"] if e["id"] != "outcome-packaging"]})
        del files["negatives/outcome-packaging.md"]
        self.assertEqual(
            [message for rule, message, _detail in N.edition(files)[0] if rule == "negatives-class-without-page"],
            [
                f"{hn.UNACCEPTED_PATH}: class 'packaging' has no page and holds 1 decided row(s) (first: {N.ROW_A}); "
                "only rows that are still `received`, `validating` or in `review` may be in a class without a page"
            ],
        )


class CheckTests(unittest.TestCase):
    """hub_data.check: one finding per problem, naming the file and the JSON path."""

    def check(self, docs: dict[str, Any], strict: bool = False) -> tuple[list[hn.Finding], str]:
        held = {rel: raw(doc) for rel, doc in docs.items()}
        return hd.check(held, held.get, strict=strict)

    def test_the_samples_pass(self) -> None:
        self.assertEqual(
            self.check(samples(), strict=True),
            ([], "data/frontier.json, data/submissions.json, data/leads.json, data/bibliography.json checked against their schemas"),
        )
        # Each schema file is the version its `schema` value names.
        for path, versions in hd.SCHEMAS.items():
            for declared, name in versions.items():
                schema = hd.load_schema(path, declared)
                self.assertEqual(schema["properties"]["schema"], {"const": declared}, name)
                self.assertIn(f"({declared})", schema["title"], name)
                self.assertIn("schema", schema["required"], name)

    def test_files_the_edition_does_not_have_fail_nothing(self) -> None:
        self.assertEqual(
            self.check({hd.FRONTIER_PATH: frontier(), "README.md": b"# Hub\n"}),
            ([], "data/frontier.json checked against its schema; not in the edition: data/submissions.json, data/leads.json, data/bibliography.json"),
        )
        self.assertEqual(
            self.check({}, strict=True),
            ([], "not in the edition: data/frontier.json, data/submissions.json, data/leads.json, data/bibliography.json"),
        )
        # A file the store does not hold is said, and the auditor reports it on its own.
        self.assertEqual(
            hd.check([hd.LEADS_PATH], lambda path: None)[1].split("; ")[-1],
            "not read, since the store does not hold it: data/leads.json",
        )

    def test_each_problem_is_one_finding(self) -> None:
        for path, (change, problem) in BREAKS.items():
            with self.subTest(path):
                doc = samples()[path]
                change(doc)
                found, said = self.check({path: doc}, strict=True)
                self.assertEqual([(rule, detail) for rule, _message, detail in found], [("data-schema-invalid", {"path": path})])
                self.assertTrue(found[0][1].startswith(f"{path} does not match schemas/{Path(path).stem}.schema.json: {problem}"), found)
                self.assertTrue(said.startswith(f"{path} checked against its schema"), said)
        # Every problem of a file, in the order the reader finds them.
        doc = samples()[hd.LEADS_PATH]
        del doc["licence"]
        doc["leads"][0]["cites"] = "Demo2026"
        doc["leads"].append({"id": "second"})
        found, _said = self.check({hd.LEADS_PATH: doc})
        problems = [message.split(": ", 1)[1] for _rule, message, _detail in found]
        self.assertEqual(problems[:2], ["$: has no 'licence'", "$.leads[0].cites: is a string, not array"])
        self.assertEqual(len(problems), 2 + 9, problems)  # the second lead has only one of its ten fields
        self.assertTrue(all(problem.startswith("$.leads[1]: has no ") for problem in problems[2:]), problems)

    def test_a_file_that_is_not_json_with_unique_keys_is_one_finding(self) -> None:
        for name, path, body, said in (
            ("not UTF-8", hd.LEADS_PATH, b'{"schema": "\xff"}', "data/leads.json is not UTF-8"),
            ("not JSON", hd.LEADS_PATH, b"leads: none\n", "data/leads.json is not valid JSON"),
            ("a repeated key", hd.LEADS_PATH, b'{"schema": "yukon-commons-leads/1", "schema": "x"}', "data/leads.json: duplicate JSON key 'schema'"),
            ("nested too deeply", hd.LEADS_PATH, b"[" * 2_000_000, "data/leads.json is nested too deeply to be read as JSON"),
            ("an integer longer than Python converts", hd.LEADS_PATH, LONG, "data/leads.json cannot be read as JSON: "),
            # RFC 8259 has no NaN or Infinity, though Python reads them, also where the schema takes any number.
            ("NaN", hd.FRONTIER_PATH, with_constant(frontier(), "NaN"), "data/frontier.json: NaN is not a JSON number (RFC 8259)"),
            ("Infinity", hd.FRONTIER_PATH, with_constant(frontier(), "Infinity"), "data/frontier.json: Infinity is not a JSON number (RFC 8259)"),
            ("-Infinity", hd.FRONTIER_PATH, with_constant(frontier(), "-Infinity"), "data/frontier.json: -Infinity is not a JSON number (RFC 8259)"),
            ("NaN in the inventory", hd.INVENTORY_PATH, b'{"schema": "yukon-commons-inventory/1", "files": [{"size": NaN}]}', "inventory.json: NaN is"),
        ):
            for strict in (False, True):
                with self.subTest(name, strict=strict):
                    found, said_checked = self.check({path: body}, strict=strict)
                    self.assertEqual([(rule, detail) for rule, _message, detail in found], [("data-json-invalid", {"path": path})])
                    self.assertTrue(found[0][1].startswith(said), found)
                    self.assertTrue(said_checked.endswith(f"; not checked, since it cannot be read as JSON: {path}"), said_checked)
        # Before the change to load_json_unique, Python took these, or stopped the auditor with a ValueError.
        self.assertEqual(json.loads(with_constant(frontier(), "Infinity"))["accepted_submissions"][0]["metrics_float64"], {"W": float("inf")})
        with self.assertRaises(ValueError):
            json.loads(LONG)

    def test_another_format_at_the_path(self) -> None:
        other = {"schema": "example-hub-frontier/2", "rows": []}
        self.assertEqual(
            self.check({hd.FRONTIER_PATH: other}, strict=True)[0],
            [(
                "data-schema-unknown",
                'data/frontier.json declares the schema "example-hub-frontier/2"; at this path this guide reads '
                "yukon-commons-frontier/1, yukon-commons-frontier/2 (docs/03 §4), whatever builds the edition",
                {"path": hd.FRONTIER_PATH},
            )],
        )
        self.assertEqual(
            self.check({hd.FRONTIER_PATH: [1, 2]}, strict=True)[0][0][1].split(";")[0], "data/frontier.json declares no `schema`"
        )
        # The builder's summary says what it did not check, though its finding stops the build.
        self.assertEqual(
            self.check({hd.FRONTIER_PATH: other}, strict=True)[1].split("; ")[-1],
            'not checked, since this guide does not read its schema: data/frontier.json (the schema "example-hub-frontier/2")',
        )
        # The auditor reads editions signed before these checks: it says so, and reports nothing.
        found, said = self.check({hd.FRONTIER_PATH: other, hd.LEADS_PATH: samples()[hd.LEADS_PATH]})
        self.assertEqual(found, [])
        self.assertEqual(
            said,
            'data/leads.json checked against its schema; not in the edition: data/submissions.json, data/bibliography.json; '
            'not checked, since this guide does not read its schema: data/frontier.json (the schema "example-hub-frontier/2")',
        )

    def test_a_classic_and_a_repository_by_its_url(self) -> None:
        # A bibliography lists works from the year 1000 on. Widening the range refuses nothing, so the version stays /1.
        doc = T.bibliography("Newton1687")
        for year, problems in ((1687, []), (1000, []), (2100, []), (999, ["$.entries[0].year: 999 is outside 1000 to 2100"])):
            doc["entries"][0]["year"] = year
            self.assertEqual([message.split(": ", 1)[1] for _rule, message, _detail in self.check({hd.BIBLIOGRAPHY_PATH: doc})[0]], problems)
        # The frontier names its repository by a URI with a scheme; an scp-style address is not one.
        doc = frontier()
        for repository, problems in (
            ("https://github.com/example/demo", []),
            ("git@github:example/demo.git", ['$.source_repository: "git@github:example/demo.git" is not a uri']),
        ):
            doc["source_repository"] = repository
            self.assertEqual([message.split(": ", 1)[1] for _rule, message, _detail in self.check({hd.FRONTIER_PATH: doc})[0]], problems)

    def test_floats_in_display_fields_are_taken(self) -> None:
        # docs/03 §6.3 keeps floats to `*_float64` fields; hub_negatives.not_integers is for the negative results only.
        doc = frontier()
        doc["accepted_submissions"][0]["metrics_float64"] = {"W": 1.4098232919935094e19}
        self.assertNotEqual(hn.not_integers(doc), [])
        self.assertEqual(self.check({hd.FRONTIER_PATH: doc}, strict=True)[0], [])


class PerTrackTests(unittest.TestCase):
    """Mixed contracts and the public fields a listing can leave blank."""

    def setUp(self) -> None:
        doc = self.doc = frontier()
        pin = doc.pop("evaluator_commit")
        doc.update(schema="yukon-commons-frontier/2", mode="mixed")
        doc["tracks"][0].update(direction="pareto", source_ref=pin)
        benchmark = "00000000-0000-0000-0000-000000000003"
        doc["tracks"].append(dict(name="product", benchmark_id=benchmark, direction="lower", source_ref="a" * 40))
        vector = doc["accepted_submissions"][0]
        vector.update(promotion_status="none", submission_commit="c" * 40, evaluation_source_ref=pin, promoted_commit=None)
        uid = "87654321-0000-0000-0000-000000000000"
        self.scalar = dict(vector, submission_id=uid, benchmark_id=benchmark, track="product",
                           promotion_status="promoted", promoted_commit="d" * 40, evaluated_commit=None,
                           evaluation_source_ref=None, metrics_exact={"product": 222})
        doc["accepted_submissions"].append(self.scalar)
        nodes = self.nodes = T.lineage(uid)
        nodes["schema"] = "yukon-commons-submissions/2"
        self.node = nodes["nodes"][0]
        self.node.update({k: v for k, v in self.scalar.items() if k != "submission_id"})

    def assert_problem(self, doc: dict[str, Any], text: str) -> None:
        path = hd.SUBMISSIONS_PATH if "nodes" in doc else hd.FRONTIER_PATH
        for strict in (True, False):
            findings, other = hd.file_findings(path, raw(doc), strict=strict)
            self.assertIsNone(other)
            self.assertTrue(any(text in msg for rule, msg, _ in findings if rule == "data-schema-invalid"), findings)

    def test_both_files_build_and_audit_reads_both_versions(self) -> None:
        # The two lookup results must remain distinct in the stored data.
        failed = "4a4a0000-0000-4aaa-8bbb-000000000991"
        self.nodes["nodes"].append(dict(
            self.node, id=failed, short_id=failed[:8],
            status="failed", submission_commit=None, promoted_commit=None, promotion_status="none",
            metrics_exact={}, verified_parents=None, caveats="Attribution was unavailable on repeated lookup.",
        ))
        docs = {hd.FRONTIER_PATH: self.doc, hd.SUBMISSIONS_PATH: self.nodes}
        for path, doc in [*docs.items(), *samples().items()]:
            self.assertEqual(hd.file_findings(path, raw(doc)), ([], None))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rc, _out, err = N.build(staged(root, docs), root / "drafts")
            self.assertEqual(rc, 0, err)
            inv = T.populate_synthetic_store(root / "store", root / "staging", root / "drafts")
            blobs = root / "store" / "blobs" / "sha256"
            inventory = json.loads((blobs / inv.removeprefix("sha256:")).read_bytes())
            entry, = [item for item in inventory["files"] if item["path"] == hd.SUBMISSIONS_PATH]
            stored = json.loads((blobs / entry["content"].removeprefix("sha256:")).read_bytes())
            self.assertEqual(len(stored["nodes"]), 2)
            self.assertEqual({row["id"]: row["verified_parents"] for row in stored["nodes"]},
                             {self.node["id"]: [], failed: None})
            rc, out, err = T.run_audit("--store", str(root / "store"), "--inventory-digest", inv, "--json")
            self.assertEqual(rc, 0, err)
            self.assertTrue(any("data/frontier.json, data/submissions.json checked against their schemas" in note
                                for note in json.loads(out)["checked"]), out)

    def test_unknown_parentage_differs_from_no_accepted_edges(self) -> None:
        self.node.update(submission_commit=None, promoted_commit=None, promotion_status="none", verified_parents=None)
        for state in ("accepted", "review", "baseline"):
            self.node.update(status=state, metrics_exact={})
            self.assert_problem(self.nodes, ".status")
        for state in ("failed", "rejected", "received", "validating", "cancelled"):
            self.node.update(status=state, metrics_exact={})
            self.assertEqual(hd.file_findings(hd.SUBMISSIONS_PATH, raw(self.nodes), strict=True), ([], None))
            self.node.update(metrics_exact={"score": 222})
            self.assert_problem(self.nodes, "metrics_exact")
        self.node.update(status="rejected", verified_parents=[])
        self.assertEqual(hd.file_findings(hd.SUBMISSIONS_PATH, raw(self.nodes)), ([], None))

    def test_lineage_uses_distinct_full_ids(self) -> None:
        for key in ("verified_parents", "editorial_related"):
            self.node[key] = [UID[:8]]
            self.assert_problem(self.nodes, key)
            self.node[key] = [UID]
        self.assertEqual(hd.file_findings(hd.SUBMISSIONS_PATH, raw(self.nodes)), ([], None))
        self.nodes["nodes"].append(self.node)
        self.assert_problem(self.nodes, "repeated submission")

    def test_old_schemas_still_require_an_evaluated_commit(self) -> None:
        docs = samples()
        for path, group in ((hd.FRONTIER_PATH, "accepted_submissions"), (hd.SUBMISSIONS_PATH, "nodes")):
            docs[path][group][0]["evaluated_commit"] = None
            self.assert_problem(docs[path], "evaluated_commit")

    def test_source_fields_may_be_null_but_must_be_present_and_valid(self) -> None:
        for doc, row in ((self.doc, self.scalar), (self.nodes, self.node)):
            for field in ("submission_commit", "evaluated_commit", "promoted_commit", "evaluation_source_ref"):
                original = row.pop(field)
                self.assert_problem(doc, field)
                row[field] = "a" * 39
                self.assert_problem(doc, field)
                row[field] = original
        self.doc["tracks"][0]["source_ref"] = None
        self.assert_problem(self.doc, "source_ref")

    def test_direction_and_track_binding(self) -> None:
        self.doc["mode"] = "pareto"
        self.assert_problem(self.doc, "$.mode")
        self.doc["mode"] = "mixed"
        self.doc["tracks"][0]["direction"] = "higher"
        self.assert_problem(self.doc, "require 'scalar'")
        self.doc["mode"] = "scalar"
        self.assertEqual(hd.file_findings(hd.FRONTIER_PATH, raw(self.doc), strict=True), ([], None))
        self.scalar["benchmark_id"] = self.doc["tracks"][0]["benchmark_id"]
        self.assert_problem(self.doc, "unknown track and benchmark pair")

    def test_duplicate_identifiers_and_rejected_rows(self) -> None:
        self.doc["tracks"].append(self.doc["tracks"][1])
        self.assert_problem(self.doc, "repeated benchmark")
        self.assert_problem(self.doc, "repeated track")
        self.doc["tracks"].pop()
        self.doc["accepted_submissions"].append(self.scalar)
        self.assert_problem(self.doc, "repeated submission")
        self.doc["accepted_submissions"].pop()
        self.scalar["status"] = "rejected"
        self.assert_problem(self.doc, ".status")


class SchemaReaderTests(unittest.TestCase):
    """The schemas the scripts read use only what hub_negatives.schema_problems reads, at every node.

    The reader checks its keywords only where a file's data reaches, so a later edit at a node the data rarely reaches
    would otherwise show first as a traceback in a hub's build or an `audit-stopped` in its audit.
    """

    def test_every_node_uses_only_what_the_reader_reads(self) -> None:
        names = sorted({name for versions in (*hd.SCHEMAS.values(), *hn.SCHEMAS.values()) for name in versions.values()})
        self.assertEqual(len(names), 10, names)
        self.assertIn("submission-credits.schema.json", names)
        for name in names:
            nodes = dict(schema_nodes(json.loads((hn.SCHEMA_DIR / name).read_text(encoding="utf-8"))))
            for where, node in nodes.items():
                with self.subTest(name, where=where):
                    self.assertIsInstance(node, dict)
                    self.assertLessEqual(set(node), hn.KEYWORDS)
                    wanted = node.get("type", [])
                    self.assertLessEqual({wanted} if isinstance(wanted, str) else set(wanted), set(hn.TYPES))
                    if "format" in node:  # a format the reader does not know would pass unchecked
                        self.assertIn(node["format"], ("date-time", "date", "uri", "uri-template"))
        # The walk reaches a node that the suite's samples do not, and finds a keyword the reader does not take there.
        deep = "#/properties/program_families/items/properties/program_sha256"
        frontier_schema = hd.load_schema(hd.FRONTIER_PATH, "yukon-commons-frontier/1")
        frontier_schema["properties"]["program_families"]["items"]["properties"]["program_sha256"]["uniqueItems"] = True
        self.assertEqual([where for where, node in schema_nodes(frontier_schema) if set(node) - hn.KEYWORDS], [deep])


class BuilderTests(unittest.TestCase):
    """The builder stops before it writes anything, with one `validation error:` line per problem."""

    def test_the_samples_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = staged(root, samples())
            # A citation the bibliography lists and no paper note answers to.
            lead = "---\nid: example-lead\nrole: lead\nstatus: active-lead\ncites: [Knuth1997]\n---\n# Lead\n"
            T.write_text(staging / "leads" / "example-lead.md", lead)
            rc, out, err = N.build(staging, root / "drafts")
            self.assertEqual((rc, stopped_on(err)), (0, []), err)
            self.assertIn(
                "Data files: data/frontier.json, data/submissions.json, data/leads.json, data/bibliography.json checked against their schemas.",
                out.splitlines(),
            )
            self.assertEqual(hd.file_findings(hd.INVENTORY_PATH, (staging / "inventory.json").read_bytes(), strict=True), ([], None))
            plan = json.loads((root / "drafts" / "publish-plan.json").read_text(encoding="utf-8"))
            self.assertIn(
                ("Knuth1997", "no-paper-note", True),
                [(row["reference"], row["problem"], row.get("in_bibliography")) for row in plan["references"]["unresolved"]],
            )
        # The minimal tree has no submissions, leads or bibliography: that is said, and stops nothing.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rc, out, err = N.build(staged(root, {}), root / "drafts")
            self.assertEqual((rc, stopped_on(err)), (0, []), err)
            self.assertIn(
                "Data files: data/frontier.json checked against its schema; "
                "not in the edition: data/submissions.json, data/leads.json, data/bibliography.json.",
                out.splitlines(),
            )

    def test_a_file_that_breaks_its_schema_stops_the_build(self) -> None:
        for path, (change, problem) in BREAKS.items():
            with self.subTest(path), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                docs = samples()
                change(docs[path])
                staging = staged(root, docs)
                rc, out, err = N.build(staging, root / "drafts")
                self.assertEqual((rc, out), (1, ""))
                lines = stopped_on(err)
                self.assertEqual(len(lines), 1, err)
                said = f"validation error: {path} does not match schemas/{Path(path).stem}.schema.json: {problem}"
                self.assertTrue(lines[0].startswith(said), lines)
                self.assertFalse((staging / "inventory.json").exists())
                self.assertFalse((root / "drafts" / "publish-plan.json").exists())

    def test_every_problem_is_listed_together(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = samples()
            for path, (change, _problem) in BREAKS.items():
                change(docs[path])
            docs[hd.FRONTIER_PATH]["accepted_submissions"][0]["model"] = 7
            staging = staged(root, docs)
            # The negative results' problems come in the same list.
            for rel, body in N.negatives_files().items():
                if rel != hn.INDEX_PATH:
                    T.write_text(staging / rel, body.decode("utf-8").replace("[All negative results](README.md)", "All negative results"))
            rc, _out, err = N.build(staging, root / "drafts")
            lines = stopped_on(err)
            self.assertEqual(rc, 1)
            files = [line.split(": ", 2)[1].split(" does not match ")[0] for line in lines if " does not match schemas/" in line]
            self.assertEqual(files, [hd.FRONTIER_PATH, *BREAKS], err)
            self.assertIn(
                "validation error: data/frontier.json does not match schemas/frontier.schema.json: "
                "$.accepted_submissions[0].model: is an integer, not string or null",
                lines,
            )
            self.assertTrue(any(line.startswith("validation error: negatives/README.md is missing") for line in lines), lines)

    def test_another_format_at_a_data_path_stops_the_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rc, _out, err = N.build(staged(root, {hd.LEADS_PATH: {"schema": "example-hub-leads/1", "leads": []}}), root / "drafts")
            self.assertEqual(
                (rc, stopped_on(err)),
                (1, [
                    'validation error: data/leads.json declares the schema "example-hub-leads/1"; at this path this guide reads '
                    "yukon-commons-leads/1 (docs/03 §4), whatever builds the edition",
                ]),
            )

    def test_a_file_the_builder_cannot_read_is_reported_once(self) -> None:
        for name, path, body, said in (
            ("not JSON", hd.LEADS_PATH, b"leads: none\n", "validation error: data/leads.json: invalid JSON"),
            ("not UTF-8", hd.LEADS_PATH, b'{"schema": "\xff"}', "validation error: data/leads.json: not UTF-8"),
            # These stopped the builder with a traceback.
            ("an integer longer than Python converts", hd.LEADS_PATH, LONG, "validation error: data/leads.json: cannot be read as JSON ("),
            ("nested too deeply", hd.LEADS_PATH, b"[" * 2_000_000, "validation error: data/leads.json: nested too deeply to be read"),
            # The builder's own read takes NaN and Infinity, as Python does; the schema check refuses them.
            ("NaN", hd.FRONTIER_PATH, with_constant(frontier(), "NaN"), "validation error: data/frontier.json: NaN is not a JSON number (RFC 8259)"),
            ("Infinity", hd.FRONTIER_PATH, with_constant(frontier(), "Infinity"), "validation error: data/frontier.json: Infinity is not a JSON number"),
        ):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                rc, _out, err = N.build(staged(root, {path: body}), root / "drafts")
                self.assertEqual(rc, 1)
                self.assertEqual(len(stopped_on(err)), 1, err)
                self.assertTrue(stopped_on(err)[0].startswith(said), err)
                self.assertNotIn("Traceback", err)
        # The negative results are read the same way.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = N.negatives_files()
            files[hn.UNACCEPTED_PATH] = files[hn.UNACCEPTED_PATH].replace(b'"claimed": null', b'"claimed": NaN', 1)
            N.populate_negatives_staging(root / "staging", files)
            rc, _out, err = N.build(root / "staging", root / "drafts")
            self.assertEqual((rc, stopped_on(err)), (1, ["validation error: data/unaccepted.json: NaN is not a JSON number (RFC 8259)"]))
        # A repeated key is JSON the builder can read, so it is this check that reports it.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rc, _out, err = N.build(staged(root, {hd.LEADS_PATH: b'{"schema": "yukon-commons-leads/1", "schema": "x"}'}), root / "drafts")
            self.assertEqual((rc, stopped_on(err)), (1, ["validation error: data/leads.json: duplicate JSON key 'schema'"]))

    def test_a_file_refused_for_a_number_is_checked_all_the_same(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc = frontier()
            doc["accepted_submissions"][0]["metrics_exact"] = {"W": 2**53}
            doc["accepted_submissions"][0]["status"] = "verifying"
            rc, _out, err = N.build(staged(root, {hd.FRONTIER_PATH: doc}), root / "drafts")
            lines = stopped_on(err)
            self.assertEqual(rc, 1)
            self.assertEqual(len(lines), 3, lines)
            self.assertTrue(lines[0].startswith("validation error: data/frontier.json.accepted_submissions[0].metrics_exact.W: integer 9007199254740992"), lines)
            problems = [line.split(": ", 2)[2] for line in lines[1:]]
            self.assertTrue(problems[0].startswith('$.accepted_submissions[0].status: "verifying" is not one of ["accepted", '), problems)
            self.assertEqual(problems[1], "$.accepted_submissions[0].metrics_exact.W: 9007199254740992 is not exactly one of the allowed forms")
        # A repeated key in such a file is reported too: only a file the builder could not read is left to its own line.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            body = b'{"schema": "yukon-commons-leads/1", "schema": "yukon-commons-leads/1", "n": 9007199254740993}'
            rc, _out, err = N.build(staged(root, {hd.LEADS_PATH: body}), root / "drafts")
            self.assertEqual(rc, 1)
            self.assertEqual(
                stopped_on(err),
                [
                    "validation error: data/leads.json.n: integer 9007199254740993 exceeds I-JSON safe bound (+/-9007199254740991); "
                    "serialize as an exact decimal string",
                    "validation error: data/leads.json: duplicate JSON key 'schema'",
                ],
            )

    def test_the_inventory_is_checked_before_it_is_written(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = staged(root, {})
            for extra, tag, problem in (
                ((), "v1", '$.tag: "v1" does not match ^edition-[0-9]{3,}$'),
                (("--captured-at", "yesterday"), "edition-001", '$.captured_at: "yesterday" is not a date-time'),
            ):
                with self.subTest(problem):
                    rc, out, err = N.build(staging, root / "drafts", *extra, tag=tag)
                    self.assertEqual((rc, out, stopped_on(err)), (1, "", [f"validation error: {INVENTORY_SCHEMA}{problem}"]))
                    self.assertFalse((staging / "inventory.json").exists())
                    self.assertFalse((staging / "data" / "semantic-graph.jsonld").exists())
                    self.assertFalse((root / "drafts" / "publish-plan.json").exists())
            # A problem in a row names the row's path, since the inventory was never written.
            T.write_text(staging / "concepts" / "terms.md", "---\nid: terms\nlicence: X\n---\n# Terms\n")
            T.write_text(staging / "concepts" / "an example.md", "---\nid: spaced\n---\n# Spaced\n")
            rc, _out, err = N.build(staging, root / "drafts")
            self.assertEqual(rc, 1)
            self.assertEqual(len(stopped_on(err)), 2, err)
            self.assertRegex(
                stopped_on(err)[0],
                r'^validation error: inventory\.json does not match schemas/inventory\.schema\.json: \$\.files\[[0-9]+\]\.path: '
                r'"concepts/an example\.md" does not match ',
            )
            self.assertRegex(
                stopped_on(err)[1],
                r'^validation error: inventory\.json does not match schemas/inventory\.schema\.json: \$\.files\[[0-9]+\]\.licence: '
                r'has 1 characters, outside 2 to any \(the row of "concepts/terms\.md"\)$',
            )

    def test_a_row_is_named_by_its_whole_path(self) -> None:
        long = "concepts/montgomery-ladder-constant-time-scalar-multiplication"
        licensed = (f"{long}-draft.md", f"{long}-final.md")
        odd = (f"{long} (draft).md", f"{long} (final).md", "papers/v1..v2-comparison.md")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = staged(root, {})
            for n, name in enumerate(licensed + odd):
                T.write_text(staging / name, f"---\nid: page-{n}\n" + ("licence: X\n" if name in licensed else "") + "---\n# Page\n")
            rc, _out, err = N.build(staging, root / "drafts")
            lines = stopped_on(err)
            self.assertEqual((rc, len(lines)), (1, 5), err)
            # Each line names its file whole, so no two files print the same words.
            for name in licensed:
                self.assertEqual(sum(line.endswith(f'.licence: has 1 characters, outside 2 to any (the row of "{name}")') for line in lines), 1, lines)
            for name in odd:  # a space, brackets, `..`
                self.assertEqual(sum(f'.path: "{name}" does not match ' in line for line in lines), 1, lines)
            self.assertFalse(any("..." in line for line in lines), lines)


class AuditorTests(unittest.TestCase):
    """The auditor reads the data files of the signed edition, and reports each problem as a failing `edition` finding."""

    def audit(self, *args: str) -> dict[str, Any]:
        """Run the auditor with --json and without; both agree, and the report fits its schema."""
        rc, out, err = T.run_audit(*args, "--json")
        doc = json.loads(out)
        self.assertEqual(T.schema_errors(N.AUDIT_SCHEMA, doc), [])
        self.assertEqual(rc, 1 if doc["result"] == "fail" else 0)
        text_rc, _text_out, text_err = T.run_audit(*args)
        self.assertEqual((text_rc, text_err), (rc, err))
        return doc

    def signed(self, root: Path, docs: dict[str, Any], tag: str = "edition-001", loose: bool = False) -> dict[str, Any]:
        """Sign an edition with these data files, as a builder without these checks did, and audit it.

        With `loose`, that builder also took an integer of any length.
        """
        staging = staged(root, docs)
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(bes.hub_data, "file_findings", return_value=([], None)))
            if loose:
                stack.enter_context(mock.patch.object(bes, "check_ijson_bounds", lambda *args: None))
                stack.callback(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
                sys.set_int_max_str_digits(0)
            rc, _out, err = N.build(staging, root / "drafts", tag=tag)
        self.assertEqual(rc, 0, err)
        inv = T.populate_synthetic_store(root / "store", staging, root / "drafts")
        return self.audit("--store", str(root / "store"), "--inventory-digest", inv)

    def test_a_clean_edition_passes_and_says_what_was_checked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report = self.signed(Path(tmp), samples())
            self.assertEqual((report["result"], report["findings"]), ("pass", []))
            self.assertIn(
                "data files: inventory.json, data/frontier.json, data/submissions.json, data/leads.json, data/bibliography.json "
                "checked against their schemas",
                report["checked"],
            )
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                _staging, _drafts, store, inv = T.build_store(Path(tmp))
            report = self.audit("--store", str(store), "--inventory-digest", inv)
            self.assertEqual(report["result"], "pass")
            self.assertIn(
                "data files: inventory.json, data/frontier.json checked against their schemas; "
                "not in the edition: data/submissions.json, data/leads.json, data/bibliography.json",
                report["checked"],
            )

    def test_each_problem_is_a_failing_edition_finding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs = samples()
            for path, (change, _problem) in BREAKS.items():
                change(docs[path])
            report = self.signed(Path(tmp), docs, tag="v1")
            self.assertEqual(report["result"], "fail")
            self.assertEqual(
                [(f["rule"], f["scope"], f["fails"], f["object"]) for f in report["findings"]],
                [("data-schema-invalid", "edition", True, {"kind": "path", "id": path}) for path in (hd.INVENTORY_PATH, *BREAKS)],
            )
            self.assertEqual(
                [f["message"] for f in report["findings"]],
                [f'{INVENTORY_SCHEMA}$.tag: "v1" does not match ^edition-[0-9]{{3,}}$']
                + [message for path in BREAKS for _rule, message, _detail in hd.file_findings(path, raw(docs[path]))[0]],
            )
            self.assertEqual(report["counts"]["by_rule"], {"data-schema-invalid": {"edition": 5}})
            _rc, out, err = T.run_audit("--store", str(Path(tmp) / "store"), "--inventory-digest", report["edition"]["inventory"])
            self.assertIn(f'FAIL: {INVENTORY_SCHEMA}$.tag: "v1" does not match ^edition-[0-9]{{3,}}$', (out + err).splitlines())

    def test_a_file_that_is_not_json_with_unique_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report = self.signed(Path(tmp), {hd.LEADS_PATH: b'{"schema": "yukon-commons-leads/1", "schema": "x"}'})
            self.assertEqual(
                [(f["rule"], f["object"], f["message"]) for f in report["findings"]],
                [("data-json-invalid", {"kind": "path", "id": hd.LEADS_PATH}, "data/leads.json: duplicate JSON key 'schema'")],
            )
        # An integer longer than Python converts stopped the audit (`audit-stopped`), and NaN and Infinity passed. The
        # negative results read data/leads.json too, for the leads their register names.
        for name, docs, said in (
            ("an integer longer than Python converts", {hd.LEADS_PATH: LONG, **N.negatives_files()}, "data/leads.json cannot be read as JSON: "),
            ("NaN", {hd.FRONTIER_PATH: with_constant(frontier(), "NaN")}, "data/frontier.json: NaN is not a JSON number (RFC 8259)"),
            ("Infinity", {hd.FRONTIER_PATH: with_constant(frontier(), "Infinity")}, "data/frontier.json: Infinity is not a JSON number (RFC 8259)"),
        ):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                path = next(iter(docs))
                report = self.signed(Path(tmp), docs, loose=True)
                self.assertEqual(
                    [(f["rule"], f["scope"], f["fails"], f["object"]) for f in report["findings"]],
                    [("data-json-invalid", "edition", True, {"kind": "path", "id": path})],
                )
                self.assertTrue(report["findings"][0]["message"].startswith(said), report["findings"])
                self.assertTrue(
                    any(line.startswith("data files: ") and line.endswith(f"; not checked, since it cannot be read as JSON: {path}") for line in report["checked"]),
                    report["checked"],
                )

    def test_an_inventory_the_reader_cannot_take_is_one_finding(self) -> None:
        # The auditor reads the inventory before anything else of the edition: one it cannot read is `inventory-invalid`.
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                _staging, _drafts, store, inv = T.build_store(Path(tmp))
            held = (store / "blobs" / "sha256" / inv[len("sha256:"):]).read_bytes().rstrip()
            for name, body, said in (
                ("an integer longer than Python converts", held[:-1] + b', "n": ' + b"1" * 5000 + b"}\n", "inventory.json blob cannot be read as JSON: "),
                ("NaN", held[:-1] + b', "n": NaN}\n', "inventory.json blob: NaN is not a JSON number (RFC 8259)"),
            ):
                with self.subTest(name):
                    digest = "sha256:" + T.sha256_hex(body)
                    (store / "blobs" / "sha256" / digest[len("sha256:"):]).write_bytes(body)
                    report = self.audit("--store", str(store), "--inventory-digest", digest)
                    self.assertEqual(
                        [(f["rule"], f["scope"]) for f in report["findings"]], [("blob-unreferenced", "store"), ("inventory-invalid", "edition")]
                    )
                    self.assertTrue(report["findings"][1]["message"].startswith(said), report["findings"])
                    (store / "blobs" / "sha256" / digest[len("sha256:"):]).unlink()

    def test_another_format_is_said_and_not_checked(self) -> None:
        # A hub signed its own format at one of these paths before the guide checked them: that edition still passes.
        with tempfile.TemporaryDirectory() as tmp:
            docs = samples()
            docs[hd.LEADS_PATH] = {"schema": "example-hub-leads/1", "entries": []}
            report = self.signed(Path(tmp), docs)
            self.assertEqual((report["result"], report["findings"]), ("pass", []))
            self.assertIn(
                "data files: inventory.json, data/frontier.json, data/submissions.json, data/bibliography.json checked against "
                'their schemas; not checked, since this guide does not read its schema: data/leads.json (the schema "example-hub-leads/1")',
                report["checked"],
            )


if __name__ == "__main__":
    unittest.main()

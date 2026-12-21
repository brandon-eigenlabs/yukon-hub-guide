#!/usr/bin/env python3
"""Unit tests for build_edition_staging.py, render_wiki_tree.py, and verify_hub_and_wiki.py."""

from __future__ import annotations

import contextlib
import hashlib
import io
import itertools
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_edition_staging as bes  # noqa: E402
import hub_inventory as hi  # noqa: E402
import render_wiki_tree as rwt  # noqa: E402
import verify_hub_and_wiki as vhw  # noqa: E402


COLLECTION_ID = "a" * 64
SIGNER = "ed25519:" + ("1" * 64)
SIGNER_DIR = "ed25519-" + ("1" * 64)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def populate_minimal_staging(staging: Path) -> None:
    write_text(
        staging / "README.md",
        "# Demo Challenge Hub\n\nSee [COMMONS](COMMONS.md) and [Concept](concepts/example.md).\n",
    )
    write_text(
        staging / "COMMONS.md",
        "# COMMONS.md: Demo Challenge\n\nIntegration contract.\n",
    )
    write_text(
        staging / "overview" / "00-contract-and-thresholds.md",
        """---
id: contract-and-thresholds
title: "Contract and Thresholds"
role: overview
status: verified
licence: NOASSERTION
---

# Contract and Thresholds

Exact contract notes.
""",
    )
    write_text(
        staging / "papers" / "Demo2026.md",
        """---
id: Demo2026
title: "Demo Paper 2026"
role: paper-note
status: verified
licence: NOASSERTION
---

# Demo Paper 2026

Theorem 1 applies.
""",
    )
    write_text(
        staging / "concepts" / "example.md",
        """---
id: example-concept
title: "Example Concept"
role: concept
status: verified
licence: NOASSERTION
cites: [Demo2026]
submissions: [12345678-0000-0000-0000-000000000000]
relations:
  - { rel: bounds, target: overview/00-contract-and-thresholds.md }
  - { rel: related, target: https://example.org/spec }
---

# Example Concept

Links to [Contract](../overview/00-contract-and-thresholds.md) and [Paper](../papers/Demo2026.md).
""",
    )
    write_text(
        staging / "data" / "frontier.json",
        json.dumps(
            {
                "schema": "yukon-commons-frontier/1",
                "challenge": "eigenlabs/demo",
                "challenge_id": "00000000-0000-0000-0000-000000000001",
                "source_repository": "https://github.com/example/demo",
                "evaluator_commit": "b" * 40,
                "mode": "pareto",
                "captured_at": "2026-12-15T00:00:00Z",
                "licence": "NOASSERTION",
                "tracks": [{"name": "dim-64", "benchmark_id": "00000000-0000-0000-0000-000000000002"}],
                "accepted_submissions": [
                    {
                        "submission_id": "12345678-0000-0000-0000-000000000000",
                        "benchmark_id": "00000000-0000-0000-0000-000000000002",
                        "track": "dim-64",
                        "status": "accepted",
                        "promotion_status": "pareto-frontier",
                        "created_at": "2026-12-14T12:00:00Z",
                        "evaluated_commit": "c" * 40,
                        "metrics_exact": {"W_exact": "14098232919935093276"},
                    }
                ],
            },
            indent=2,
        )
        + "\n",
    )


def bibliography(*keys: str) -> dict[str, Any]:
    """A data/bibliography.json that its schema accepts, with one entry per citation key."""
    entry = {
        "authors": ["A. Author"], "year": 2026, "venue": "Demo Venue", "locators": [{"location": "Theorem 1", "claim": "It applies."}],
        "transfer_status": "foundational", "concepts": ["example-concept"], "relevance": "Bounds the demo.", "limitations": "None known.",
    }
    return {
        "schema": "yukon-commons-bibliography/1", "challenge": "eigenlabs/demo", "as_of": "2026-12-15", "licence": "NOASSERTION",
        "rights_notice": "Metadata only; each paper stays under its authors' terms.",
        "entries": [{"id": key, "title": f"Paper {key}", "identifiers": {"url": f"https://example.org/papers/{key}"}, **entry} for key in keys],
    }


def lineage(*uids: str) -> dict[str, Any]:
    """A data/submissions.json that its schema accepts, with one accepted node per submission ID."""
    node = {
        "track": "dim-64", "status": "accepted", "promotion_status": "promoted", "evaluated_commit": "c" * 40,
        "created_at": "2026-12-09T00:00:00Z", "metrics_exact": {}, "verified_parents": [], "editorial_related": [],
        "concepts": ["example-concept"], "mechanism": "m", "evidence": "e", "caveats": "c",
    }
    return {
        "schema": "yukon-commons-submissions/1", "challenge": "eigenlabs/demo", "captured_at": "2026-12-15T00:00:00Z",
        "licence": "NOASSERTION", "rights_notice": "Facts extracted from public Yukon records.",
        "nodes": [{"id": uid, "short_id": uid[:8], **node} for uid in uids],
    }


def populate_linked_staging(staging: Path) -> None:
    """The minimal staging tree plus a lead and a case study that use every kind of page reference."""
    populate_minimal_staging(staging)
    write_text(
        staging / "leads" / "example-lead.md",
        """---
id: example-lead
title: "Example Lead"
role: lead
status: active-lead
cites: [Demo2026, Knuth 1997, NotInBib2020]
submissions: [12345678-0000-0000-0000-000000000000, 99999999-0000-0000-0000-000000000000]
relations:
  - { rel: motivates, target: concepts/example.md }
  - { rel: refutes, target: https://doi.org/10.1000/182 }
  - { rel: related, target: example-concept }
  - { rel: prev, target: overview/00-contract-and-thresholds.md }
  - { rel: https://example.org/vocab#tests, target: papers/Demo2026.md }
  - { rel: extends, target: no-such-page }
---

# Example Lead
""",
    )
    write_text(
        staging / "submissions" / "12345678.md",
        """---
id: "12345678"
title: "Case study 12345678"
role: submission-note
status: verified
submissions: [12345678-0000-0000-0000-000000000000]
relations:
  - { rel: implements, target: concepts/example.md }
---

# Case study
""",
    )
    # `Knuth 1997` cannot be a key of the bibliography, whose schema allows no space in one: it is cited and not listed.
    write_text(staging / "data" / "bibliography.json", json.dumps(bibliography("Demo2026", "Knuth1997")) + "\n")


def populate_synthetic_store(store: Path, staging: Path, drafts: Path) -> str:
    """Create a synthetic rc-store/1 hub from staging + drafts (no commons binary needed)."""
    write_text(store / "rc-store", '{"layout":"rc-store/1"}\n')
    write_text(store / ".gitattributes", "blobs/** binary\nstatements/** -text -merge\n")
    write_text(store / ".github" / "workflows" / "hub-check.yml", "name: hub-check\n")
    write_text(
        store / "hub-policy.json",
        json.dumps(
            {
                "policy": "rc-hub-policy/1",
                "blobs": "stored",
                "limits": {"blob_bytes": 16777216},
                "not_served": [],
            }
        )
        + "\n",
    )

    plan = json.loads((drafts / "publish-plan.json").read_text(encoding="utf-8"))
    blobs_dir = store / "blobs" / "sha256"
    blobs_dir.mkdir(parents=True, exist_ok=True)
    stmts_dir = store / "statements" / SIGNER_DIR
    stmts_dir.mkdir(parents=True, exist_ok=True)

    seq = 0
    prev: str | None = None

    def append_stmt(kind: str, body: dict) -> str:
        nonlocal seq, prev
        st = {
            "rc": "rc/1",
            "alg": "ed25519",
            "signer": SIGNER,
            "seq": seq,
            "prev": prev,
            "ts": "2026-12-15T00:00:00Z",
            "kind": kind,
            "body": body,
            "sig": "0" * 128,
        }
        raw = json.dumps(st, sort_keys=True, separators=(",", ":")).encode("utf-8")
        sid = sha256_hex(raw)
        (stmts_dir / sid).write_bytes(raw)
        prev = sid
        seq += 1
        return sid

    for item in plan["publish_blobs"]:
        data = (staging / item["path"]).read_bytes()
        bhex = sha256_hex(data)
        (blobs_dir / bhex).write_bytes(data)
        append_stmt(
            "authored",
            {
                "type": item["type"],
                "licence": item["licence"],
                "availability": {"obtainable": True, "redistribution": "permitted"},
                "content": {
                    "digest": f"sha256:{bhex}",
                    "size": len(data),
                    "media_type": item["media_type"],
                },
            },
        )

    for drel in plan["describes_drafts"]:
        draft = json.loads((drafts / drel).read_text(encoding="utf-8"))
        append_stmt(draft["kind"], draft["body"])

    ed = json.loads((drafts / "edition.json").read_text(encoding="utf-8"))
    append_stmt(ed["kind"], ed["body"])
    return plan["inventory_digest"]


EDITION_ID = "e" * 64


def edition_members(store: Path) -> list[dict]:
    """The signed member list of the synthetic store's one edition statement."""
    for sp in sorted((store / "statements" / SIGNER_DIR).iterdir()):
        st = json.loads(sp.read_text(encoding="utf-8"))
        if st.get("kind") == "edition":
            return st["body"]["contents"]["members"]
    raise AssertionError("no edition statement in synthetic store")


def collection_report(store: Path, collection: str = COLLECTION_ID) -> dict:
    """What `commons verify <collection> --json` reports for the synthetic store's current edition."""
    rows = [
        {"by": "content", "member": m["content"], "member_role": m["role"], "state": "ok"}
        for m in edition_members(store)
    ]
    return {
        "exit": 0,
        "resource_view": {
            "resource": collection,
            "type": "collection",
            "current": EDITION_ID,
            "membership": {"count": len(rows), "endorsed": len(rows), "members": rows},
        },
    }


def build_store(root: Path, extra_args: list[str] | None = None) -> tuple[Path, Path, Path, str]:
    staging, drafts, store = root / "staging", root / "drafts", root / "store"
    populate_minimal_staging(staging)
    rc = bes.main(
        [
            "--staging-dir", str(staging), "--collection", COLLECTION_ID, "--challenge", "eigenlabs/demo",
            "--tag", "edition-001", "--captured-at", "2026-12-15T00:00:00Z", "--out-drafts", str(drafts),
            *(extra_args or []),
        ]
    )
    assert rc == 0
    return staging, drafts, store, populate_synthetic_store(store, staging, drafts)


def run_builder(staging: Path, drafts: Path, *extra: str, tag: str = "edition-001") -> tuple[int, str]:
    """Run the builder on a staging tree. Returns its exit status and what it wrote to stderr."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        rc = bes.main(
            [
                "--staging-dir", str(staging), "--collection", COLLECTION_ID, "--challenge", "eigenlabs/demo",
                "--tag", tag, "--captured-at", "2026-12-15T00:00:00Z", "--out-drafts", str(drafts), *extra,
            ]
        )
    return rc, err.getvalue()


def record(path: str, role: str, letter: str) -> dict[str, Any]:
    """A file record as the builder holds it, with a synthetic digest."""
    return {
        "path": path, "role": role, "title": path, "media_type": "text/markdown", "licence": "CC-BY-4.0",
        "content": "sha256:" + letter * 64,
    }


def both_outputs(records: list[dict], frontmatters: dict[str, dict]) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    """What the graph and the `describes` drafts each say the pages link to, keyed by path."""
    args = ("example/demo", "0" * 64)
    graph = bes.build_semantic_graph(*args, "edition-001", "2026-12-15T00:00:00Z", records, frontmatters)
    drafts = dict(bes.build_describes_drafts(*args, "sha256:" + "f" * 64, records, frontmatters))
    return {n["rc:path"]: n for n in graph["@graph"]}, {path: d["body"]["links"] for path, d in drafts.items()}


def read_drafts(drafts: Path) -> dict[str, dict]:
    """The body of every `describes` draft in a drafts directory, keyed by the path it annotates."""
    out: dict[str, dict] = {}
    for dp in sorted((drafts / "describes").glob("*.json")):
        body = json.loads(dp.read_text(encoding="utf-8"))["body"]
        out[body["note"].split(" · ")[0]] = body
    return out


def run_audit(*args: str) -> tuple[int, str, str]:
    """Run the auditor. Returns its exit status, stdout and stderr."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = vhw.main(list(args))
    return rc, out.getvalue(), err.getvalue()


def append_authored(store: Path, body: dict[str, Any]) -> tuple[str, int]:
    """Append one `authored` statement to the synthetic store's log. Returns its ID and sequence number."""
    stmts_dir = store / "statements" / SIGNER_DIR
    tip_id, tip = max(
        ((sp.name, json.loads(sp.read_text(encoding="utf-8"))) for sp in stmts_dir.iterdir()), key=lambda pair: pair[1]["seq"]
    )
    st = {
        "rc": "rc/1", "alg": "ed25519", "signer": SIGNER, "seq": tip["seq"] + 1, "prev": tip_id,
        "ts": "2026-12-15T00:02:00Z", "kind": "authored", "body": body, "sig": "0" * 128,
    }
    raw = json.dumps(st, sort_keys=True, separators=(",", ":")).encode("utf-8")
    (stmts_dir / sha256_hex(raw)).write_bytes(raw)
    return sha256_hex(raw), st["seq"]


RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"


def jsonld_quads(doc: dict[str, Any]) -> set[tuple[str, str, Any, str | None]]:
    """(subject, predicate, object, graph) for every triple a JSON-LD 1.1 processor derives from `doc`.

    A converter for the part of JSON-LD that data/semantic-graph.jsonld uses: prefix terms, a
    term for one IRI, terms that coerce their value to an IRI (`@type` of `@id` or `@vocab`),
    `@id`, `@type`, `@graph`, nested node objects and plain string values. A literal is
    ("literal", text); `graph` is None for the default graph. As in the real algorithms, a key
    the context does not define is dropped, a value that does not expand to an absolute IRI
    yields no triple, and a root object with a property of its own turns `@graph` into a named
    graph. On this file's fixture it returns the same quads as jsonld.js 9.0.0, PyLD 3.3.0 and
    rdflib 7.6.0 (compared by hand; those are not dependencies of this suite).
    """
    terms: dict[str, tuple[str, str | None, bool]] = {}  # term -> (IRI, coercion, usable as a prefix)
    for term, value in doc.get("@context", {}).items():
        if isinstance(value, str):
            terms[term] = (value, None, value[-1:] in tuple(":/?#[]@"))
        else:
            terms[term] = (value["@id"], value.get("@type"), bool(value.get("@prefix")))

    def expand(value: Any, vocab: bool) -> str | None:
        if not isinstance(value, str):
            return None
        if vocab and value in terms:
            return terms[value][0]
        if ":" in value[1:]:
            prefix, suffix = value.split(":", 1)
            if prefix != "_" and not suffix.startswith("//") and prefix in terms and terms[prefix][2]:
                return terms[prefix][0] + suffix
            return None if any(c.isspace() for c in value) else value
        return None  # a relative reference: the file has no @vocab and no @base

    quads: set[tuple[str, str, Any, str | None]] = set()
    labels = (f"_:b{n}" for n in itertools.count())

    def node(obj: dict[str, Any], graph: str | None) -> str | None:
        subject = expand(obj["@id"], False) if "@id" in obj else next(labels)
        for key, value in obj.items():
            values = value if isinstance(value, list) else [value]
            if key == "@type":
                for item in values:
                    if subject and expand(item, True):
                        quads.add((subject, RDF_TYPE, expand(item, True), graph))
                continue
            predicate = None if key.startswith("@") else expand(key, True)
            if predicate is None:
                continue
            coercion = terms[key][1] if key in terms else None
            for item in values:
                if isinstance(item, dict):
                    target: Any = node(item, graph)
                elif coercion in ("@id", "@vocab"):
                    target = expand(item, coercion == "@vocab")
                else:
                    target = ("literal", item)
                if subject and target:
                    quads.add((subject, predicate, target, graph))
        return subject

    own = {k: v for k, v in doc.items() if k not in ("@context", "@graph") and (k == "@id" or expand(k, True))}
    name = node(own, None) if own else None
    for member in doc.get("@graph", []):
        node(member, name)
    return quads


def schema_errors(schema: dict[str, Any], value: Any, where: str = "$") -> list[str]:
    """Check `value` against the part of JSON Schema 2020-12 that the frontier, lineage and audit report schemas use.

    `format` is an annotation here, as it is for a validator that was not asked to assert formats.
    A keyword this function does not know fails the test instead of passing silently (`else` is one:
    the schemas use `if` and `then` only).
    """
    known = {
        "$schema", "$id", "title", "description", "type", "const", "enum", "required", "properties",
        "additionalProperties", "items", "minItems", "minLength", "maxLength", "pattern", "format",
        "minimum", "maximum", "oneOf", "allOf", "if", "then",
    }
    if set(schema) - known:
        raise AssertionError(f"{where}: schema keyword(s) {sorted(set(schema) - known)} are not handled by this test")
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    checks = {
        "object": isinstance(value, dict), "array": isinstance(value, list), "string": isinstance(value, str),
        "number": is_number, "integer": is_number and float(value).is_integer(), "null": value is None,
        "boolean": isinstance(value, bool),
    }
    errors: list[str] = []
    if "type" in schema:
        wanted = [schema["type"]] if isinstance(schema["type"], str) else schema["type"]
        if not any(checks[name] for name in wanted):
            return [f"{where}: not of type {schema['type']}"]
    if "const" in schema and value != schema["const"]:
        errors.append(f"{where}: is not {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{where}: {value!r} is not one of {schema['enum']}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", len(value)):
            errors.append(f"{where}: length {len(value)} is out of range")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{where}: does not match {schema['pattern']}")
    if is_number and not (schema.get("minimum", value) <= value <= schema.get("maximum", value)):
        errors.append(f"{where}: {value} is out of range")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{where}: fewer than {schema['minItems']} items")
        if "items" in schema:
            for idx, item in enumerate(value):
                errors += schema_errors(schema["items"], item, f"{where}[{idx}]")
    if isinstance(value, dict):
        errors += [f"{where}: missing {name!r}" for name in schema.get("required", []) if name not in value]
        properties = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for name, item in value.items():
            if name in properties:
                errors += schema_errors(properties[name], item, f"{where}.{name}")
            elif extra is False:
                errors.append(f"{where}: unexpected {name!r}")
            elif isinstance(extra, dict):
                errors += schema_errors(extra, item, f"{where}.{name}")
    if "oneOf" in schema and sum(1 for option in schema["oneOf"] if not schema_errors(option, value, where)) != 1:
        errors.append(f"{where}: does not match exactly one of the allowed forms")
    for part in schema.get("allOf", []):
        errors += schema_errors(part, value, where)
    if "if" in schema and "then" in schema and not schema_errors(schema["if"], value, where):
        errors += schema_errors(schema["then"], value, where)
    return errors


class InventoryRuleTests(unittest.TestCase):
    def test_path_rules(self) -> None:
        for bad in (
            "../evil.md", "/etc/passwd", ".git/config", "docs/.git/config", "docs/.GIT/x", "a\\b.md",
            "inventory.json", "Inventory.JSON", "C:/x.md", "c:x.md", "a//b.md", "a/", "./a.md", "a/./b.md",
            "a\x00b.md", "a\nb.md", "a\x7fb.md", "", 7,
        ):
            with self.assertRaises(ValueError, msg=f"expected refusal for {bad!r}"):
                hi.validate_rel_path(bad)
        for good in ("README.md", "data/frontier.json", "papers/Demo2026.md", "a.b/c-d_e.md"):
            hi.validate_rel_path(good)

    def test_path_set_collisions(self) -> None:
        self.assertEqual(hi.path_set_errors(["a.md", "b/c.md"]), [])
        self.assertTrue(any("duplicate" in e for e in hi.path_set_errors(["a.md", "a.md"])))
        self.assertTrue(any("both a file and a directory" in e for e in hi.path_set_errors(["a", "a/b.md"])))
        self.assertTrue(any("differ only by case" in e for e in hi.path_set_errors(["Notes/a.md", "notes/b.md"])))
        self.assertTrue(any("differ only by case" in e for e in hi.path_set_errors(["a.md", "A.md"])))

    def test_duplicate_json_keys_are_refused(self) -> None:
        self.assertEqual(hi.load_json_unique(b'{"a": 1, "b": {"a": 2}}', "x"), {"a": 1, "b": {"a": 2}})
        for raw in (b'{"a": 1, "a": 2}', b'{"files": [{"path": "a", "path": "b"}]}', b"not json", b"\xff"):
            with self.assertRaises(hi.InventoryError):
                hi.load_json_unique(raw, "x")

    def test_selection_from_report(self) -> None:
        rows = [
            {"by": "content", "member": "sha256:" + "1" * 64, "member_role": "inventory", "state": "ok"},
            {"by": "content", "member": "sha256:" + "2" * 64, "member_role": "guide", "state": "ok"},
            {"by": "statement", "member": "3" * 64, "member_role": "annotation", "state": "ok"},
        ]
        membership = {"count": 3, "endorsed": 3, "members": rows}
        view = {"resource": COLLECTION_ID, "type": "collection", "current": EDITION_ID, "membership": membership}

        # A collection id selects the current edition.
        sel = hi.selection_from_report({"exit": 0, "resource_view": view})
        self.assertEqual((sel.collection, sel.edition), (COLLECTION_ID, EDITION_ID))
        self.assertEqual(hi.inventory_digest_of(sel), "sha256:" + "1" * 64)
        self.assertEqual(len(sel.other_rows()), 1)

        # A pin with its own member list (research-commons PR #338) is used as given,
        # even when the current edition differs.
        old = "d" * 64
        pinned_rows = [rows[0] | {"member": "sha256:" + "9" * 64}]
        sel = hi.selection_from_report(
            {
                "exit": 0,
                "resource_view": view,
                "pinned_edition": {"state": "edition", "edition": old, "membership": {"count": 1, "endorsed": 1, "members": pinned_rows}},
            }
        )
        self.assertEqual(sel.edition, old)
        self.assertEqual(hi.inventory_digest_of(sel), "sha256:" + "9" * 64)

        # Without that list, the current list is never substituted for an older pin.
        with self.assertRaises(hi.InventoryError):
            hi.selection_from_report({"exit": 0, "resource_view": view, "pinned_edition": {"state": "edition", "edition": old}})

        # ...but an approval statement's own signed members are that edition's list.
        signed = [{"content": "sha256:" + "9" * 64, "role": "inventory"}, {"statement": "4" * 64, "role": "annotation"}]
        sel = hi.selection_from_report(
            {
                "exit": 0, "kind": "edition", "status": "valid", "resource_view": view,
                "pinned_edition": {"state": "edition", "edition": old},
                "body": {"resource": COLLECTION_ID, "contents": {"members": signed}},
            }
        )
        self.assertEqual(hi.inventory_digest_of(sel), "sha256:" + "9" * 64)
        self.assertTrue(sel.notes)

        # A pin equal to the current edition may use the current list.
        sel = hi.selection_from_report({"exit": 0, "resource_view": view, "pinned_edition": {"state": "edition", "edition": EDITION_ID}})
        self.assertEqual(len(sel.rows), 3)

        # Refusals: an unauthorized proposal, a failed verification, no current edition, a batch.
        for bad in (
            {"exit": 0, "resource_view": view, "pinned_edition": {"state": "unauthorized", "edition": old}},
            {"exit": 1, "resource_view": view},
            {"exit": 0, "resource_view": {"resource": COLLECTION_ID}},
            {"results": []},
            [],
        ):
            with self.assertRaises(hi.InventoryError):
                hi.selection_from_report(bad)

        # Zero or two inventory members.
        for members in ([rows[1]], [rows[0], rows[0] | {"member": "sha256:" + "5" * 64}]):
            sel = hi.selection_from_report({"exit": 0, "resource_view": view | {"membership": {"members": members}}})
            with self.assertRaises(hi.InventoryError):
                hi.inventory_digest_of(sel)


class YukonHubScriptsTests(unittest.TestCase):
    def test_verify_with_pin_checks_collection_and_multiset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging, _drafts, store, inv_digest = build_store(root)
            wiki_out = root / "wiki_out"
            report = collection_report(store)
            report_path = root / "report.json"
            report_path.write_text(json.dumps(report), encoding="utf-8")

            # The renderer and the auditor both take the inventory from the report.
            self.assertEqual(rwt.main(["--store", str(store), "--pin-report", str(report_path), "--out", str(wiki_out)]), 0)
            self.assertEqual(vhw.main(["--store", str(store), "--pin-report", str(report_path), "--wiki-dir", str(wiki_out)]), 0)
            selection = hi.selection_from_report(report)
            self.assertEqual(vhw.audit_hub(store, selection=selection, wiki_dir=wiki_out), [])

            # A caller's digest that is not the edition's inventory is refused.
            errs = vhw.audit_hub(store, selection=selection, inventory_digest="sha256:" + "9" * 64)
            self.assertTrue(any("is not the inventory of edition" in e for e in errs))

            # The inventory must name the collection the edition belongs to.
            other = hi.selection_from_report(collection_report(store, collection="c" * 64))
            self.assertTrue(any("names collection" in e for e in vhw.audit_hub(store, selection=other)))

            # An edition that selects one file more than the inventory lists, or one fewer.
            extra = collection_report(store)
            extra["resource_view"]["membership"]["members"].append(
                {"by": "content", "member": "sha256:" + "7" * 64, "member_role": "paper-note", "state": "ok"}
            )
            errs = vhw.audit_hub(store, selection=hi.selection_from_report(extra))
            self.assertTrue(any("more time(s) than the inventory lists it" in e for e in errs))
            fewer = collection_report(store)
            fewer["resource_view"]["membership"]["members"].pop()
            errs = vhw.audit_hub(store, selection=hi.selection_from_report(fewer))
            self.assertTrue(any("more time(s) than the edition selects it" in e for e in errs))

            # A member whose own rules did not pass.
            unmet = collection_report(store)
            unmet["resource_view"]["membership"]["endorsed"] -= 1
            errs = vhw.audit_hub(store, selection=hi.selection_from_report(unmet))
            self.assertTrue(any("did not pass the edition's own rules" in e for e in errs))

            # Guide issue #9: an explicit digest the store does not hold fails without a wiki too.
            self.assertEqual(vhw.main(["--store", str(store), "--inventory-digest", inv_digest]), 0)
            self.assertEqual(vhw.main(["--store", str(store), "--inventory-digest", "sha256:" + "9" * 64]), 1)
            self.assertEqual(vhw.main(["--store", str(store), "--inventory-digest", "not-a-digest"]), 1)

    def test_history_findings_are_separated_from_the_chosen_edition(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging, _drafts, store, _inv = build_store(root)
            stmts_dir = store / "statements" / SIGNER_DIR
            chain = sorted((json.loads(p.read_text(encoding="utf-8")) for p in stmts_dir.iterdir()), key=lambda st: st["seq"])
            tip_raw = json.dumps(chain[-1], sort_keys=True, separators=(",", ":")).encode("utf-8")
            first_authored = next(st for st in chain if st["kind"] == "authored")

            def append(body: dict, prev: str, seq: int) -> str:
                st = {"rc": "rc/1", "alg": "ed25519", "signer": SIGNER, "seq": seq, "prev": prev,
                      "ts": "2026-12-15T00:02:00Z", "kind": "authored", "body": body, "sig": "0" * 128}
                raw = json.dumps(st, sort_keys=True, separators=(",", ":")).encode("utf-8")
                sid = sha256_hex(raw)
                (stmts_dir / sid).write_bytes(raw)
                return sid

            # A pre-guide statement about a file no edition selects, with no licence...
            stray = b"an older page that no edition selects\n"
            (store / "blobs" / "sha256" / sha256_hex(stray)).write_bytes(stray)
            old_body = {"type": "synthesis", "content": {"digest": "sha256:" + sha256_hex(stray), "size": len(stray), "media_type": "text/markdown"}}
            sid = append(old_body, sha256_hex(tip_raw), chain[-1]["seq"] + 1)
            # ...and an incomplete statement about a selected file, later replaced by a complete one.
            incomplete = {k: v for k, v in first_authored["body"].items() if k != "licence"}
            sid = append(incomplete, sid, chain[-1]["seq"] + 2)
            append(first_authored["body"], sid, chain[-1]["seq"] + 3)

            selection = hi.selection_from_report(collection_report(store))
            history: list[str] = []
            self.assertEqual(vhw.audit_hub(store, selection=selection, history=history), [])
            self.assertEqual(len([h for h in history if "undeclared licence" in h]), 2)
            # Without the history list, or without a chosen edition, they are failures as before.
            self.assertEqual(len([e for e in vhw.audit_hub(store, selection=selection) if "undeclared licence" in e]), 2)
            self.assertEqual(len([e for e in vhw.audit_hub(store, history=[]) if "undeclared licence" in e]), 2)

            # The latest statement about a selected file is never history.
            append(incomplete, sha256_hex(json.dumps(
                {"rc": "rc/1", "alg": "ed25519", "signer": SIGNER, "seq": chain[-1]["seq"] + 3, "prev": sid,
                 "ts": "2026-12-15T00:02:00Z", "kind": "authored", "body": first_authored["body"], "sig": "0" * 128},
                sort_keys=True, separators=(",", ":")).encode("utf-8")), chain[-1]["seq"] + 4)
            history = []
            errs = vhw.audit_hub(store, selection=selection, history=history)
            self.assertEqual(len([e for e in errs if "undeclared licence" in e]), 1)

    def test_builder_options_and_generated_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Guide issue #4: a clean staging directory may link to the two generated files.
            s1 = root / "s1"
            populate_minimal_staging(s1)
            write_text(s1 / "README.md", "# Hub\n[Inventory](inventory.json), [graph](data/semantic-graph.jsonld), [contract](COMMONS.md)\n")
            base = ["--collection", COLLECTION_ID, "--challenge", "eigenlabs/demo", "--tag", "edition-001"]
            self.assertEqual(bes.main(["--staging-dir", str(s1), *base, "--out-drafts", str(root / "d1")]), 0)
            s1b = root / "s1b"
            populate_minimal_staging(s1b)
            write_text(s1b / "README.md", "# Hub\n[Inventory](inventry.json)\n")
            self.assertEqual(bes.main(["--staging-dir", str(s1b), *base, "--out-drafts", str(root / "d1b")]), 1)

            # Guide issue #5: a previous inventory needs its edition id.
            prev = root / "prev.json"
            prev.write_bytes((s1 / "inventory.json").read_bytes())
            self.assertEqual(
                bes.main(["--staging-dir", str(s1), *base, "--prev-inventory", str(prev), "--out-drafts", str(root / "d2")]), 2
            )
            self.assertEqual(
                bes.main(["--staging-dir", str(s1), *base, "--prev-inventory", str(prev), "--prev-edition", "d" * 64,
                          "--tag", "edition-002", "--out-drafts", str(root / "d2")]), 0
            )

            # The generated script runs under macOS's bash 3.2 (no bare empty-array expansion
            # under `set -u`), keeps receipts, and dry-runs the edition before signing anything.
            script = (root / "d1" / "publish-commands.sh").read_text(encoding="utf-8")
            self.assertNotIn('"${ACTOR_ARGS[@]}" --', script.replace('${ACTOR_ARGS[@]+"${ACTOR_ARGS[@]}"}', ""))
            self.assertIn('${ACTOR_ARGS[@]+"${ACTOR_ARGS[@]}"}', script)
            self.assertRegex(script, r"\nrun_step edition-[0-9a-f]{12} ")
            self.assertLess(script.index("--dry-run"), script.index("run_step authored-0001"))
            import shutil
            import subprocess
            bash = shutil.which("bash")
            if bash:
                self.assertEqual(subprocess.run([bash, "-n", str(root / "d1" / "publish-commands.sh")]).returncode, 0)

            # Licence and redistribution are the hub owner's decision, passed in.
            s3 = root / "s3"
            populate_minimal_staging(s3)
            page = s3 / "overview/00-contract-and-thresholds.md"
            page.write_text(page.read_text().replace("licence: NOASSERTION", "licence: CC-BY-4.0"))
            self.assertEqual(
                bes.main(["--allow-page-licences", "--staging-dir", str(s3), *base, "--licence-prose", "NOASSERTION", "--licence-data", "NOASSERTION",
                          "--redistribution", "restricted", "--out-drafts", str(root / "d3")]), 0
            )
            plan = json.loads((root / "d3" / "publish-plan.json").read_text(encoding="utf-8"))
            licences = {item["path"]: item["licence"] for item in plan["publish_blobs"]}
            self.assertEqual(licences["inventory.json"], "NOASSERTION")
            self.assertEqual(licences["data/semantic-graph.jsonld"], "NOASSERTION")
            self.assertEqual(licences["COMMONS.md"], "NOASSERTION")
            # A page's own frontmatter still wins.
            self.assertEqual(licences["overview/00-contract-and-thresholds.md"], "CC-BY-4.0")
            script3 = (root / "d3" / "publish-commands.sh").read_text(encoding="utf-8")
            self.assertIn('"redistribution":"restricted"', script3)
            self.assertNotIn("CC0-1.0 and prose", script3)

            # The size estimate: 521, one byte per sequence-number digit, 96 + role per member.
            members = [{"content": "sha256:" + "0" * 64, "role": "submission-note"}] * 585
            self.assertEqual(bes.estimate_edition_bytes(members), 522 + 585 * (96 + 15))
            self.assertLessEqual(bes.estimate_edition_bytes(members), bes.SIGNED_STRING_LIMIT)
            self.assertGreater(bes.estimate_edition_bytes(members + members[:1]), bes.SIGNED_STRING_LIMIT)
            # 585 such members stay clear of the margin the builder keeps; the script checks the dry run the same way.
            self.assertLessEqual(bes.estimate_edition_bytes(members) + bes.SIZE_MARGIN_BYTES, bes.SIGNED_STRING_LIMIT)
            self.assertIn(f"PRE_BYTES + {bes.SIZE_MARGIN_BYTES}", script3)
            self.assertIn("""grep -o '"signed_bytes_limit":[0-9]*'""", script3)

    def test_build_render_verify_roundtrip_and_supersedes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            drafts1 = root / "drafts1"
            populate_minimal_staging(staging)

            rc = bes.main(
                [
                    "--staging-dir",
                    str(staging),
                    "--collection",
                    COLLECTION_ID,
                    "--challenge",
                    "eigenlabs/demo",
                    "--tag",
                    "edition-001",
                    "--captured-at",
                    "2026-12-15T00:00:00Z",
                    "--out-drafts",
                    str(drafts1),
                ]
            )
            self.assertEqual(rc, 0)

            # Verify edition draft has ONLY kind & body, no x_identity_v1
            ed1 = json.loads((drafts1 / "edition.json").read_text(encoding="utf-8"))
            self.assertEqual(set(ed1.keys()), {"kind", "body"})
            self.assertNotIn("x_identity_v1", ed1["body"])
            self.assertEqual(ed1["body"]["contents"]["members"][0]["role"], "inventory")

            # Verify describes links use "url" (never "href") and never carry x_identity_v1
            found_url = False
            for dp in sorted((drafts1 / "describes").glob("*.json")):
                dobj = json.loads(dp.read_text(encoding="utf-8"))
                self.assertEqual(set(dobj.keys()), {"kind", "body"})
                self.assertNotIn("x_identity_v1", dobj["body"])
                for lnk in dobj["body"].get("links", []):
                    self.assertNotIn("href", lnk)
                    if lnk.get("url") == "https://example.org/spec":
                        found_url = True
            self.assertTrue(found_url)

            # Verify JSON-LD uses portable urn:rc:sha256: @ids
            graph = json.loads((staging / "data" / "semantic-graph.jsonld").read_text(encoding="utf-8"))
            for node in graph["@graph"]:
                self.assertTrue(node["@id"].startswith("urn:rc:sha256:"))

            # Build synthetic store, render wiki, and audit
            store = root / "store"
            inv_digest = populate_synthetic_store(store, staging, drafts1)
            wiki_out = root / "wiki_out"
            rc = rwt.main(
                [
                    "--store",
                    str(store),
                    "--inventory-digest",
                    inv_digest,
                    "--out",
                    str(wiki_out),
                    "--clean",
                ]
            )
            self.assertEqual(rc, 0)

            errors = vhw.audit_hub(store, inventory_digest=inv_digest, wiki_dir=wiki_out)
            self.assertEqual(errors, [])

            # Edition 2: modify one file and verify unchanged reuse + supersedes emission
            prev_inv = root / "prev-inventory.json"
            prev_inv.write_bytes((staging / "inventory.json").read_bytes())
            write_text(
                staging / "COMMONS.md",
                "# COMMONS.md: Demo Challenge (Edition 2)\n\nUpdated integration contract.\n",
            )
            drafts2 = root / "drafts2"
            rc = bes.main(
                [
                    "--staging-dir",
                    str(staging),
                    "--collection",
                    COLLECTION_ID,
                    "--challenge",
                    "eigenlabs/demo",
                    "--tag",
                    "edition-002",
                    "--prev-edition",
                    "d" * 64,
                    "--prev-inventory",
                    str(prev_inv),
                    "--out-drafts",
                    str(drafts2),
                ]
            )
            self.assertEqual(rc, 0)
            plan2 = json.loads((drafts2 / "publish-plan.json").read_text(encoding="utf-8"))
            self.assertIn("concepts/example.md", plan2["skipped_unchanged"])
            commons_item = next(i for i in plan2["publish_blobs"] if i["path"] == "COMMONS.md")
            self.assertIn("supersedes", commons_item)

    def test_rejects_broken_link_large_int_and_github_jsonld_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Broken Markdown link
            s1 = root / "s1"
            populate_minimal_staging(s1)
            write_text(s1 / "README.md", "Broken [link](does-not-exist.md).\n")
            self.assertNotEqual(
                bes.main(
                    [
                        "--staging-dir",
                        str(s1),
                        "--collection",
                        COLLECTION_ID,
                        "--challenge",
                        "eigenlabs/demo",
                        "--tag",
                        "edition-001",
                        "--out-drafts",
                        str(root / "d1"),
                    ]
                ),
                0,
            )

            # 2. Integer > 2^53 - 1, in a file no schema covers, so that only this check refuses it
            s2 = root / "s2"
            populate_minimal_staging(s2)
            write_text(s2 / "data" / "experiment.json", json.dumps({"W": 2**64}) + "\n")
            self.assertNotEqual(
                bes.main(
                    [
                        "--staging-dir",
                        str(s2),
                        "--collection",
                        COLLECTION_ID,
                        "--challenge",
                        "eigenlabs/demo",
                        "--tag",
                        "edition-001",
                        "--out-drafts",
                        str(root / "d2"),
                    ]
                ),
                0,
            )

            # 3. Hardcoded GitHub wiki @id in JSON-LD
            s3 = root / "s3"
            populate_minimal_staging(s3)
            write_text(
                s3 / "data" / "semantic-graph.jsonld",
                json.dumps({"@id": "https://github.com/org/repo/blob/wiki-001/concepts/a.md"}),
            )
            self.assertNotEqual(
                bes.main(
                    [
                        "--staging-dir",
                        str(s3),
                        "--collection",
                        COLLECTION_ID,
                        "--challenge",
                        "eigenlabs/demo",
                        "--tag",
                        "edition-001",
                        "--out-drafts",
                        str(root / "d3"),
                    ]
                ),
                0,
            )

    def test_render_refuses_path_traversal(self) -> None:
        for bad in ("../evil.md", "/etc/passwd", ".git/config", "a\\b.md", "inventory.json"):
            with self.assertRaises(ValueError, msg=f"expected refusal for {bad}"):
                rwt.validate_rel_path(bad)

    def test_verify_catches_missing_licence_orphan_blob_fork_and_wiki_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            drafts = root / "drafts"
            populate_minimal_staging(staging)
            self.assertEqual(
                bes.main(
                    [
                        "--staging-dir",
                        str(staging),
                        "--collection",
                        COLLECTION_ID,
                        "--challenge",
                        "eigenlabs/demo",
                        "--tag",
                        "edition-001",
                        "--out-drafts",
                        str(drafts),
                    ]
                ),
                0,
            )
            store = root / "store"
            inv_digest = populate_synthetic_store(store, staging, drafts)
            wiki_out = root / "wiki_out"
            self.assertEqual(
                rwt.main(["--store", str(store), "--inventory-digest", inv_digest, "--out", str(wiki_out)]),
                0,
            )

            # Inject unreferenced orphan blob
            orphan = b"unreferenced bytes"
            (store / "blobs" / "sha256" / sha256_hex(orphan)).write_bytes(orphan)
            errs = vhw.audit_hub(store, inventory_digest=inv_digest, wiki_dir=wiki_out)
            self.assertTrue(any("unreferenced" in e for e in errs))
            (store / "blobs" / "sha256" / sha256_hex(orphan)).unlink()

            # Inject missing licence on an authored statement + FORK at seq=0
            stmts_dir = store / "statements" / SIGNER_DIR
            authored_path = None
            authored_st = None
            for sp in sorted(stmts_dir.iterdir()):
                cand = json.loads(sp.read_text(encoding="utf-8"))
                if cand.get("kind") == "authored":
                    authored_path = sp
                    authored_st = cand
                    break
            self.assertIsNotNone(authored_path)
            assert authored_path is not None and authored_st is not None
            authored_st["body"].pop("licence", None)
            authored_path.write_text(json.dumps(authored_st), encoding="utf-8")

            fork_stmt = dict(authored_st)
            fork_stmt["seq"] = 0
            fork_stmt["prev"] = None
            fork_stmt["ts"] = "2026-12-15T00:01:00Z"
            fork_raw = json.dumps(fork_stmt, sort_keys=True).encode("utf-8")
            fork_path = stmts_dir / sha256_hex(fork_raw)
            fork_path.write_bytes(fork_raw)

            # Drift a wiki file and add an extra unsigned file
            write_text(wiki_out / "README.md", "drifted content\n")
            write_text(wiki_out / "extra-unsigned.md", "surprise\n")

            errs = vhw.audit_hub(store, inventory_digest=inv_digest, wiki_dir=wiki_out)
            self.assertTrue(any("undeclared licence" in e for e in errs))
            self.assertTrue(any("FORK" in e for e in errs))
            self.assertTrue(any("digest mismatch" in e for e in errs))
            self.assertTrue(any("extra unsigned file" in e for e in errs))


class ReferenceTests(unittest.TestCase):
    """How `cites`, `submissions` and `relations` in page frontmatter are resolved (guide issues #7, #8, #11)."""

    CITES = bes.YUKON_REL_NS + "cites"
    DERIVES = bes.YUKON_REL_NS + "derives-from"

    def linked(self, links: list[dict], rel: str) -> list[str]:
        return [lnk["content"] for lnk in links if lnk["rel"] == rel]

    def test_citation_resolves_only_to_a_paper_note(self) -> None:
        """Guide issue #8: a concept or a data file that shares a paper's key is not the paper."""
        lead = record("leads/question.md", "lead", "a")
        concept = record("concepts/silence.md", "concept", "b")
        paper = record("papers/silence.md", "paper-note", "c")
        dataset = record("data/silence.json", "frontier-data", "d")
        fm = {
            lead["path"]: {"id": "question", "cites": ["silence"]},
            concept["path"]: {"id": "silence", "cites": ["silence"]},
            paper["path"]: {"id": "silence", "cites": ["silence"]},
        }
        logical = "urn:rc:yukon:example/demo:paper:silence"

        # No paper note: the citation keeps its logical ID, whatever else shares the name.
        for records in ([lead], [lead, concept], [lead, concept, dataset]):
            nodes, links = both_outputs(records, fm)
            self.assertEqual(nodes[lead["path"]]["yukon:cites"], [{"@id": logical}], records)
            self.assertEqual(self.linked(links[lead["path"]], self.CITES), [], records)
        # A concept that cites the key it is named after does not cite itself.
        self.assertEqual(nodes[concept["path"]]["yukon:cites"], [{"@id": logical}])
        self.assertEqual(self.linked(links[concept["path"]], self.CITES), [])

        # The absence is reported, and a bibliography says whether the key is known at all.
        for keys, known in ((None, None), ({"silence"}, True), ({"another"}, False)):
            refs = bes.resolve_references("example/demo", [lead, concept], fm, bibliography_keys=keys)
            self.assertEqual(refs.errors, [])
            self.assertEqual(
                refs.unresolved,
                [
                    {"page": page["path"], "field": "cites", "reference": "silence", "problem": "no-paper-note",
                     "logical_id": logical, "in_bibliography": known}
                    for page in (lead, concept)
                ],
            )
        self.assertTrue(any(line.startswith("warning: leads/question.md: cites 'silence'") for line in bes.reference_report(refs)))

        # With the paper note staged, both outputs name the paper.
        records = [lead, concept, dataset, paper]
        nodes, links = both_outputs(records, fm)
        for page in (lead, concept):
            self.assertEqual(nodes[page["path"]]["yukon:cites"], [{"@id": "urn:rc:" + paper["content"]}])
            self.assertEqual(self.linked(links[page["path"]], self.CITES), [paper["content"]])
        # A paper note that cites its own key links to nothing, in either output.
        self.assertNotIn("yukon:cites", nodes[paper["path"]])
        self.assertEqual(self.linked(links[paper["path"]], self.CITES), [])
        refs = bes.resolve_references("example/demo", records, fm)
        self.assertEqual(refs.self_references, [{"page": paper["path"], "field": "cites", "reference": "silence"}])
        self.assertEqual((refs.unresolved, refs.errors), ([], []))

        # Two paper notes with one id: neither can be what a citation means.
        twin = record("papers/silence-2.md", "paper-note", "e")
        fm_twin = fm | {twin["path"]: {"id": "silence"}}
        refs = bes.resolve_references("example/demo", [lead, paper, twin], fm_twin)
        self.assertTrue(any("both declare id 'silence'" in e for e in refs.errors))
        self.assertTrue(any(e.startswith("leads/question.md: cites 'silence' fits 2 paper notes") for e in refs.errors))
        with self.assertRaises(bes.StagingError):
            both_outputs([lead, paper, twin], fm_twin)
        # A file name and another note's id can collide too.
        refs = bes.resolve_references("example/demo", [lead, paper, twin], {lead["path"]: fm[lead["path"]], twin["path"]: {"id": "silence"}})
        self.assertTrue(any("fits 2 paper notes" in e for e in refs.errors))

    def test_whole_uuid_does_not_resolve_to_another_submission(self) -> None:
        """Guide issue #11: a whole UUID never resolves to another submission's case study."""
        # Both have hex letters, so that the upper-case spellings below are different strings.
        a = "12345678-0000-4000-8000-00000000000a"
        b = "12345678-9999-4000-8000-00000000000b"
        self.assertNotEqual((a.upper(), b.upper()), (a, b))
        lead = record("leads/question.md", "lead", "c")
        first = record("submissions/12345678.md", "submission-note", "a")
        second = record("submissions/12345678-9999.md", "submission-note", "b")
        fm = {lead["path"]: {"submissions": [b]}, first["path"]: {"id": a}, second["path"]: {"id": b}}

        def derived(records: list[dict], frontmatters: dict[str, dict]) -> tuple[list[dict], list[str]]:
            nodes, links = both_outputs(records, frontmatters)
            node = nodes[lead["path"]]
            self.assertEqual(node["prov:wasDerivedFrom"], node["yukon:derives-from"])
            return node["prov:wasDerivedFrom"], self.linked(links[lead["path"]], self.DERIVES)

        # The issue's case: adding the first study must not capture a citation of the second.
        for records in ([lead, second], [lead, first, second], [lead, second, first]):
            self.assertEqual(derived(records, fm), ([{"@id": "urn:rc:" + second["content"]}], [second["content"]]), records)
        # An upper-case UUID is the same submission.
        self.assertEqual(derived([lead, first, second], fm | {lead["path"]: {"submissions": [b.upper()]}})[1], [second["content"]])

        # A case study that carries only a short id is matched by prefix...
        short = {lead["path"]: {"submissions": [b]}, first["path"]: {"id": "12345678"}}
        self.assertEqual(derived([lead, first], short)[1], [first["content"]])
        # ...unless the frontier or lineage data shows that two submissions share the prefix.
        listing = ["data/submissions.json"]
        refs = bes.resolve_references("example/demo", [lead, first], short, ledger={a: listing, b: listing})
        self.assertEqual(len(refs.errors), 1)
        self.assertIn("only by the prefix '12345678'", refs.errors[0])
        self.assertIn(a, refs.errors[0])
        self.assertIn(b, refs.errors[0])
        self.assertEqual(refs.links, {})
        self.assertTrue(any("share the prefix '12345678'" in note for note in refs.notes))
        refs = bes.resolve_references("example/demo", [lead, first], short, ledger={b: listing})
        self.assertEqual((refs.errors, refs.notes), ([], []))
        self.assertEqual([lnk.path for lnk in refs.links[lead["path"]]], [first["path"]])
        # A frontier that lists the submission by eight characters and a page that cites the whole
        # UUID spell one submission two ways. A second whole UUID is a second submission.
        refs = bes.resolve_references("example/demo", [lead, first], short, ledger={"12345678": listing})
        self.assertEqual((refs.errors, refs.notes), ([], []))
        self.assertEqual([lnk.path for lnk in refs.links[lead["path"]]], [first["path"]])
        refs = bes.resolve_references("example/demo", [lead, first], short, ledger={"12345678": listing, a: listing})
        self.assertEqual(len(refs.errors), 1)
        self.assertIn(f"which 2 submissions share ({a}, {b})", refs.errors[0])

        # A case study that declares the UUID and one that is only named by its beginning, with no
        # whole UUID of its own: either could be the submission, so the build stops. It does not
        # prefer the first, because the link would then depend on a file it does not name.
        refs = bes.resolve_references("example/demo", [lead, first, second], short | {second["path"]: {"id": b}})
        self.assertEqual(len(refs.errors), 1)
        self.assertIn(f"submissions '{b}' fits 2 case studies ({second['path']}, {first['path']})", refs.errors[0])
        self.assertEqual(refs.links, {})

        # Two case studies that both fit by prefix: refuse instead of picking one.
        refs = bes.resolve_references("example/demo", [lead, first, second], {lead["path"]: {"submissions": [b]}})
        self.assertTrue(any("fits 2 case studies" in e for e in refs.errors))
        with self.assertRaises(bes.StagingError):
            both_outputs([lead, first, second], {lead["path"]: {"submissions": [b]}})
        # A shortened reference that two declared UUIDs share is refused too.
        refs = bes.resolve_references("example/demo", [lead, first, second], fm | {lead["path"]: {"submissions": ["12345678"]}})
        self.assertTrue(any("fits 2 case studies" in e for e in refs.errors))
        # A longer prefix that only one of them has is enough.
        refs = bes.resolve_references("example/demo", [lead, first, second], fm | {lead["path"]: {"submissions": ["12345678-9999"]}})
        self.assertEqual(refs.errors, [])
        self.assertEqual([lnk.path for lnk in refs.links[lead["path"]]], [second["path"]])
        # Two case studies may not declare the same UUID.
        refs = bes.resolve_references("example/demo", [first, second], {first["path"]: {"id": a}, second["path"]: {"id": a.upper()}})
        self.assertTrue(any("both declare id" in e for e in refs.errors))

    def test_submission_without_a_case_study_is_reported(self) -> None:
        """Guide issue #7: a ledger-only submission keeps its logical ID, and the build says so."""
        uid = "114821b9-d545-4186-aaf7-516ac24c9a07"
        study = record("submissions/30d31164.md", "submission-note", "a")
        note = record("submissions/114821b9.md", "submission-note", "b")
        fm = {study["path"]: {"submissions": [uid]}}
        logical = "urn:rc:yukon:example/demo:submission:" + uid

        nodes, links = both_outputs([study, note], fm)
        self.assertEqual(nodes[study["path"]]["prov:wasDerivedFrom"], [{"@id": "urn:rc:" + note["content"]}])
        self.assertEqual(self.linked(links[study["path"]], self.DERIVES), [note["content"]])

        nodes, links = both_outputs([study], fm)
        self.assertEqual(nodes[study["path"]]["prov:wasDerivedFrom"], [{"@id": logical}])
        self.assertEqual([lnk for lnk in links[study["path"]] if lnk["rel"] == self.DERIVES], [])

        other = "0" * 8 + uid[8:]
        for ledger, listed in (
            (None, None),
            ({uid: ["data/submissions.json", "scores.json"]}, ["data/submissions.json", "scores.json"]),
            ({other: ["scores.json"]}, []),
        ):
            refs = bes.resolve_references("example/demo", [study], fm, ledger=ledger)
            self.assertEqual(
                refs.unresolved,
                [{"page": study["path"], "field": "submissions", "reference": uid, "problem": "no-case-study",
                  "logical_id": logical, "in_ledger": listed}],
            )
            report = "\n".join(bes.reference_report(refs))
            self.assertIn("submission references without a case study: 1", report)
            self.assertEqual("listed in the frontier or lineage data: 1, not listed: 0" in report, bool(listed))
            self.assertEqual(f"warning: {study['path']}: submissions '{uid}' has no case study" in report, listed == [])

    def test_builder_reports_and_refuses_references(self) -> None:
        """The same rules through the command line, with the data files read from the staging tree."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            populate_linked_staging(staging)
            rc, err = run_builder(staging, root / "drafts")
            self.assertEqual(rc, 0, err)
            plan = json.loads((root / "drafts" / "publish-plan.json").read_text(encoding="utf-8"))
            refs = plan["references"]
            self.assertEqual((refs["to_staged_files"], refs["external"]), (10, 2))
            self.assertEqual(
                [(row["reference"], row["problem"], row.get("in_bibliography"), row.get("in_ledger")) for row in refs["unresolved"]],
                [
                    ("Knuth 1997", "no-paper-note", False, None),
                    ("NotInBib2020", "no-paper-note", False, None),
                    ("99999999-0000-0000-0000-000000000000", "no-case-study", None, []),
                    ("no-such-page", "no-such-page", None, None),
                ],
            )
            self.assertEqual(refs["self"], [{"page": "submissions/12345678.md", "field": "submissions", "reference": "12345678-0000-0000-0000-000000000000"}])
            # A logical ID is escaped where an IRI needs it.
            self.assertEqual(refs["unresolved"][0]["logical_id"], "urn:rc:yukon:eigenlabs/demo:paper:Knuth%201997")
            self.assertIn("citations without a paper note: 2 (in the bibliography: 0, not in it: 2)", err)
            self.assertIn("warning: leads/example-lead.md: cites 'NotInBib2020' has no paper note and is not in the bibliography", err)
            self.assertIn("warning: leads/example-lead.md: relations 'no-such-page' is not a staged path, id or file name", err)
            self.assertIn("references from a page to itself: 1", err)

            # Without the case study, the concept's submission is one the frontier data lists.
            (staging / "submissions" / "12345678.md").unlink()
            rc, err = run_builder(staging, root / "drafts")
            self.assertEqual(rc, 0, err)
            rows = json.loads((root / "drafts" / "publish-plan.json").read_text(encoding="utf-8"))["references"]["unresolved"]
            self.assertIn(
                {"page": "concepts/example.md", "field": "submissions", "reference": "12345678-0000-0000-0000-000000000000",
                 "problem": "no-case-study", "in_ledger": ["data/frontier.json"],
                 "logical_id": "urn:rc:yukon:eigenlabs/demo:submission:12345678-0000-0000-0000-000000000000"},
                rows,
            )
            self.assertIn("submission references without a case study: 3 (listed in the frontier or lineage data: 2, not listed: 1)", err)

            # A second listed submission with the same first eight characters makes the short case study ambiguous.
            ambiguous = root / "ambiguous"
            populate_linked_staging(ambiguous)
            write_text(ambiguous / "data" / "submissions.json", json.dumps(lineage("12345678-9999-4000-8000-000000000002")) + "\n")
            rc, err = run_builder(ambiguous, root / "drafts-ambiguous")
            self.assertEqual(rc, 1)
            self.assertIn("matches submissions/12345678.md only by the prefix '12345678', which 2 submissions share", err)
            self.assertFalse((root / "drafts-ambiguous" / "edition.json").exists())
            # Declaring the whole UUID in the case study settles it.
            text = (ambiguous / "submissions" / "12345678.md").read_text(encoding="utf-8")
            write_text(ambiguous / "submissions" / "12345678.md", text.replace('id: "12345678"', "id: 12345678-0000-0000-0000-000000000000"))
            rc, err = run_builder(ambiguous, root / "drafts-ambiguous")
            self.assertEqual(rc, 0, err)
            self.assertIn("share the prefix '12345678'", err)

            # Two paper notes with one id, an unregistered relation name and an unusable URL are all
            # refused. So is a URL with a space that only some JSON-LD processors take for one
            # (jsonld.js and PyLD drop the triple for U+00A0, jsonld.js for U+FEFF), and a list
            # entry that the frontmatter reader took for a mapping, which would otherwise be skipped.
            # So is anything else under `cites`, `submissions` or `relations` that would be read as
            # no entry at all.
            for name, path, text, message in (
                ("twin", "papers/Demo2026-copy.md", "---\nid: Demo2026\nrole: paper-note\n---\n# Copy\n", "both declare id 'Demo2026'"),
                ("rel", "leads/other.md", "---\nrelations:\n  - { rel: depends_on, target: concepts/example.md }\n---\n# Other\n", "relation 'depends_on' is not one of the typed relations"),
                ("url", "leads/other.md", "---\nrelations:\n  - { rel: related, target: https://example.org/a b }\n---\n# Other\n", "is not a usable URL"),
                ("nbsp", "leads/other.md", "---\nrelations:\n  - { rel: related, target: https://example.org/a\u00a0b }\n---\n# Other\n", "is not a usable URL"),
                ("bom", "leads/other.md", "---\nrelations:\n  - { rel: related, target: https://example.org/a\ufeffb }\n---\n# Other\n", "is not a usable URL"),
                ("colon", "leads/other.md", "---\ncites:\n  - cryptoeprint: 2025/055\n---\n# Other\n", "leads/other.md: cites entry {'cryptoeprint': '2025/055'} is a mapping to YAML, not text, so it cannot be looked up: write the entry as text, with no space after a colon in it (`- cryptoeprint:2025/055`), or in quotes"),
                ("mapping", "leads/other.md", "---\nsubmissions:\n  - id: 12345678\n---\n# Other\n", "leads/other.md: submissions entry {'id': '12345678'} is a mapping to YAML, not text"),
                ("scalar-cites", "leads/other.md", "---\ncites: Demo2026\n---\n# Other\n", "leads/other.md: cites is 'Demo2026', which is not a list, so it is not read"),
                ("scalar-submissions", "leads/other.md", "---\nsubmissions: 12345678\n---\n# Other\n", "leads/other.md: submissions is '12345678', which is not a list"),
                ("comment", "leads/other.md", "---\ncites: Demo2026  # main source\n---\n# Other\n", "A comment goes on a line of its own"),
                ("scalar-relations", "leads/other.md", "---\nrelations: bounds\n---\n# Other\n", "leads/other.md: relations is 'bounds', which is not a list"),
                ("bare-relation", "leads/other.md", "---\nrelations:\n  - concepts/example.md\n---\n# Other\n", "relations entry 'concepts/example.md' is not written as a relation"),
                ("no-target", "leads/other.md", "---\nrelations:\n  - { rel: bounds }\n---\n# Other\n", "relations entry {'rel': 'bounds'} has no target"),
                ("no-dash", "leads/other.md", "---\ncites:\n  Demo2026\n---\n# Other\n", "leads/other.md: the line 'Demo2026' under `cites:` is not a list item"),
                ("twice", "leads/other.md", "---\ncites: [Demo2026]\ncites: [Knuth 1997]\n---\n# Other\n", "leads/other.md: `cites:` appears twice"),
            ):
                bad = root / name
                populate_linked_staging(bad)
                write_text(bad / path, text)
                rc, err = run_builder(bad, root / ("drafts-" + name))
                self.assertEqual(rc, 1, name)
                self.assertIn(message, err)
                self.assertFalse((bad / "inventory.json").exists(), name)

            # A staged page or data file that is not UTF-8 is named, not a traceback.
            for name, path, data, message in (
                ("latin1-md", "leads/other.md", b"---\ntitle: Caf\xe9\n---\n# Caf\xe9\n", "leads/other.md: not UTF-8 (byte 0xe9 at offset 14)"),
                ("latin1-json", "data/extra.json", b'{"name": "Caf\xe9"}\n', "data/extra.json: not UTF-8 (byte 0xe9 at offset 13)"),
            ):
                bad = root / name
                populate_linked_staging(bad)
                (bad / path).parent.mkdir(parents=True, exist_ok=True)
                (bad / path).write_bytes(data)
                rc, err = run_builder(bad, root / ("drafts-" + name))
                self.assertEqual(rc, 1, name)
                self.assertIn(message, err)
                self.assertFalse((bad / "inventory.json").exists(), name)

            # The same key with no space after its colon is text, in brackets or as a `- ` entry, as YAML reads
            # it, and resolves like any other.
            for name, cites in (("bracketed", "cites: [cryptoeprint:2025/055]"), ("entry", "cites:\n  - cryptoeprint:2025/055")):
                good = root / name
                populate_linked_staging(good)
                write_text(good / "papers" / "eprint-2025-055.md", "---\nid: cryptoeprint:2025/055\n---\n# A paper\n")
                write_text(good / "leads" / "other.md", f"---\n{cites}\n---\n# Other\n")
                rc, err = run_builder(good, root / ("drafts-" + name))
                self.assertEqual(rc, 0, err)
                cited = read_drafts(root / ("drafts-" + name))["leads/other.md"]["links"]
                self.assertEqual(len([l for l in cited if l["rel"] == bes.YUKON_REL_NS + "cites"]), 1, name)

    def test_frontmatter_reader_reports_what_it_drops(self) -> None:
        """Under `cites`, `submissions` and `relations` the reader drops nothing without saying so."""

        def read(fm: str) -> tuple[dict[str, Any], list[str]]:
            problems: list[str] = []
            meta, _body = bes.parse_frontmatter("---\n" + fm + "---\nBody\n", problems)
            return meta, problems

        # What the reader knows gives no problems. A bare `-` is an empty entry.
        meta, problems = read(
            "cites:\n  - A\n  -\n  # a comment\n  - B\n"
            "relations:\n  - rel: bounds\n    target: x.md\n  - { rel: extends, target: y.md }\n"
        )
        self.assertEqual(problems, [])
        self.assertEqual(meta["cites"], ["A", "B"])
        self.assertEqual(meta["relations"], [{"rel": "bounds", "target": "x.md"}, {"rel": "extends", "target": "y.md"}])
        # Each thing it would drop is named.
        for fm, said in (
            ("cites:\n  Demo2026\n", "the line 'Demo2026' under `cites:` is not a list item"),
            ("submissions:\n12345678\n", "the line '12345678' under `submissions:` is not a list item"),
            ("relations:\n  rel: bounds\n  target: x.md\n", "the line 'rel: bounds' under `relations:` is not a list item"),
            ("cites: A\n  - B\n", "`cites:` has the value 'A' on its own line and more lines below it"),
            ("cites: [A]\ntitle: T\ncites: [B]\n", "`cites:` appears twice, so only the second is read"),
        ):
            _meta, problems = read(fm)
            self.assertTrue(problems and said in problems[0], (fm, problems))
        # Other keys are read as before, without a word.
        meta, problems = read("tags:\n  oops\ntags: [x]\ntitle: T\n")
        self.assertEqual((meta["tags"], problems), (["x"], []))

    def test_frontmatter_examples_parse_as_written(self) -> None:
        """The frontmatter the skill and the page template show is read the way they show it."""
        skill = (ROOT / "skills" / "yukon-commons-hub" / "SKILL.md").read_text(encoding="utf-8")
        example = skill.split("```yaml\n", 1)[1].split("```", 1)[0] + "Body\n"
        template = (ROOT / "templates" / "wiki-starter" / "page-frontmatter.md.tmpl").read_text(encoding="utf-8")
        for name, text in (("skill", example), ("template", template)):
            problems: list[str] = []
            meta, _body = bes.parse_frontmatter(text, problems)
            self.assertEqual(problems, [], name)
            # A comment on the `status:` line would be read as part of the status.
            self.assertEqual((meta["role"], meta["status"]), ("concept", "verified"), name)
            for field in ("cites", "submissions"):
                self.assertTrue(meta[field] and all(isinstance(entry, str) for entry in meta[field]), (name, field))
            for edge in meta["relations"]:
                self.assertIsNotNone(bes.relation_names(edge["rel"]), (name, edge))
                self.assertTrue(edge["target"], (name, edge))

    def test_relation_names(self) -> None:
        yukon, iana = bes.YUKON_REL_NS, bes.IANA_REL_NS
        # These two strings are in every typed link a hub has signed and in every graph: spelled out
        # here, not taken from the constants, so that a change to either constant fails.
        self.assertEqual(yukon, "https://w3id.org/research-commons/yukon/rel/")
        self.assertEqual(iana, "http://www.iana.org/assignments/relation/")
        self.assertEqual(bes.relation_names("cites"), ("https://w3id.org/research-commons/yukon/rel/cites",) * 2)
        self.assertEqual(bes.relation_names("prev"), ("prev", "http://www.iana.org/assignments/relation/prev"))
        self.assertEqual((self.CITES, self.DERIVES), (yukon + "cites", yukon + "derives-from"))
        self.assertEqual(
            sorted(bes.TYPED_RELATIONS), ["bounds", "cites", "derives-from", "extends", "implements", "motivates", "refutes"]
        )
        self.assertEqual(bes.relation_names("motivates"), (yukon + "motivates", yukon + "motivates"))
        self.assertEqual(bes.relation_names(yukon + "bounds"), (yukon + "bounds", yukon + "bounds"))
        self.assertEqual(bes.relation_names("related"), ("related", "http://purl.org/dc/terms/relation"))
        self.assertEqual(bes.relation_names("Related"), ("related", "http://purl.org/dc/terms/relation"))
        self.assertEqual(bes.relation_names("prev"), ("prev", iana + "prev"))
        self.assertEqual(bes.relation_names("cite-as"), ("cite-as", iana + "cite-as"))
        self.assertEqual(bes.relation_names("https://example.org/vocab#tests"), ("https://example.org/vocab#tests",) * 2)
        self.assertEqual(bes.relation_names("urn:example:rel"), ("urn:example:rel", "urn:example:rel"))
        for refused in (
            "depends_on", "depends-on", "Motivates", "rc:rel", "see also", "", "https://example.org/a<b", "urn:x:a`b",
            "https://example.org/a\u00a0b", "https://example.org/a\u2003b", "urn:x:a\u3000b", "https://example.org/a\ufeffb",
        ):
            self.assertIsNone(bes.relation_names(refused), refused)
        # No typed relation is also a registered link relation, so a name means one thing.
        self.assertEqual(bes.TYPED_RELATIONS & bes.IANA_LINK_RELATIONS, set())
        self.assertEqual(len(bes.IANA_LINK_RELATIONS), 134)
        # The list decides which bare words may be signed as a `rel`, so its content is pinned and
        # not only its size: SHA-256 of the sorted names, one to a line. A change to the list has
        # to be made here as well, with the date of the registry it was taken from.
        self.assertEqual(
            hashlib.sha256("\n".join(sorted(bes.IANA_LINK_RELATIONS)).encode("utf-8")).hexdigest(),
            "cde676c697854c0d01d0234277e0adeadb63b1c346c50360f7a57011f385b8ae",
        )
        self.assertTrue({"about", "related", "prev", "cite-as", "describedby"} <= bes.IANA_LINK_RELATIONS)


class SemanticGraphTests(unittest.TestCase):
    """data/semantic-graph.jsonld read as JSON-LD, not as plain JSON (guide issue #1)."""

    RC = bes.RC_VOCAB_NS

    def test_converter_shows_the_two_losses_the_issue_reported(self) -> None:
        rel = bes.YUKON_REL_NS + "motivates"
        doc: dict[str, Any] = {
            "@context": {"rc": self.RC},
            "@graph": [{"@id": "urn:example:page", "rc:relations": [{"rel": rel, "target": "urn:example:lead"}]}],
        }
        # `rel` and `target` are not in the context: the edge is an empty blank node.
        self.assertEqual(jsonld_quads(doc), {("urn:example:page", self.RC + "relations", "_:b0", None)})
        # A root key that is also a prefix becomes a predicate, and the members move to a named graph.
        doc = {"@context": {"schema": "https://schema.org/", "rc": self.RC}, "schema": "x/1", "@graph": [{"@id": "urn:example:page", "rc:path": "a.md"}]}
        self.assertEqual(
            jsonld_quads(doc),
            {("_:b0", "https://schema.org/", ("literal", "x/1"), None), ("urn:example:page", self.RC + "path", ("literal", "a.md"), "_:b0")},
        )

    def test_every_link_survives_jsonld_expansion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            populate_linked_staging(staging)
            rc, err = run_builder(staging, root / "drafts")
            self.assertEqual(rc, 0, err)
            graph = json.loads((staging / "data" / "semantic-graph.jsonld").read_text(encoding="utf-8"))
            inventory = json.loads((staging / "inventory.json").read_text(encoding="utf-8"))
            digest = {f["path"]: f["content"] for f in inventory["files"]}
            quads = jsonld_quads(graph)

            # Everything is in the default graph, and the root object adds no triple of its own.
            self.assertEqual({q[3] for q in quads}, {None})
            self.assertEqual(set(graph["@context"]) & set(graph), set())
            subjects = {q[0] for q in quads if not q[0].startswith("_:")}
            self.assertEqual(subjects, {"urn:rc:" + d for path, d in digest.items() if path != "data/semantic-graph.jsonld"})
            self.assertEqual(
                {q[2] for q in quads if q[1] == RDF_TYPE},
                {"https://schema.org/DigitalDocument", "http://www.w3.org/2004/02/skos/core#Concept"},
            )
            triples = {q[:3] for q in quads}

            # Every link a page's annotation carries is a triple with the same subject, predicate and object.
            structural = {"collection", "describedby", "alternate"}
            checked = []
            for path, body in read_drafts(root / "drafts").items():
                for link in body["links"]:
                    if link["rel"] in structural:
                        continue
                    predicate = {"related": bes.DCT_RELATION, "prev": bes.IANA_REL_NS + "prev"}.get(link["rel"], link["rel"])
                    target = "urn:rc:" + link["content"] if "content" in link else link["url"]
                    self.assertIn(("urn:rc:" + body["about"]["content"], predicate, target), triples, (path, link))
                    checked.append((path, link["rel"].rsplit("/", 1)[-1]))
            lead, concept, study = "leads/example-lead.md", "concepts/example.md", "submissions/12345678.md"
            self.assertEqual(
                sorted(checked),
                sorted(
                    [(concept, "cites"), (concept, "derives-from"), (concept, "bounds"), (concept, "related"), (study, "implements")]
                    + [(lead, rel) for rel in ("cites", "derives-from", "motivates", "refutes", "related", "prev", "vocab#tests")]
                ),
            )
            lead_id = "urn:rc:" + digest[lead]
            # An external target stays an absolute identifier.
            self.assertIn((lead_id, bes.YUKON_REL_NS + "refutes", "https://doi.org/10.1000/182"), triples)
            self.assertIn(("urn:rc:" + digest[concept], bes.DCT_RELATION, "https://example.org/spec"), triples)
            # A submission is both a typed relation and PROV derivation.
            self.assertIn((lead_id, "http://www.w3.org/ns/prov#wasDerivedFrom", "urn:rc:" + digest[study]), triples)
            # What no staged file answers to keeps a logical ID, escaped so that it is still an IRI.
            for predicate, logical in (
                ("cites", "paper:Knuth%201997"), ("cites", "paper:NotInBib2020"),
                ("derives-from", "submission:99999999-0000-0000-0000-000000000000"), ("extends", "ref:no-such-page"),
            ):
                self.assertIn((lead_id, bes.YUKON_REL_NS + predicate, "urn:rc:yukon:eigenlabs/demo:" + logical), triples)
            # A page that names itself has no edge to itself.
            self.assertFalse([t for t in triples if t[0] == t[2]])

            # The plain-JSON edge list expands to the same relations.
            listed = set()
            for node in graph["@graph"]:
                for edge in node.get("rc:relations", []):
                    self.assertEqual(set(edge), {"rel", "target"})
                    listed.add((node["@id"], bes.DCT_RELATION if edge["rel"] == "related" else edge["rel"], edge["target"]))
            expanded = set()
            for subject, predicate, blank in triples:
                if predicate == self.RC + "relations":
                    rels = [t[2] for t in triples if t[0] == blank and t[1] == self.RC + "rel"]
                    targets = [t[2] for t in triples if t[0] == blank and t[1] == self.RC + "target"]
                    self.assertEqual((len(rels), len(targets)), (1, 1))
                    expanded.add((subject, rels[0], targets[0]))
            self.assertEqual(expanded, listed)
            self.assertEqual(len(listed), 9)
            self.assertTrue(listed <= triples)
            self.assertIn((lead_id, bes.DCT_RELATION, "urn:rc:" + digest[concept]), listed)


class IncrementalBuildTests(unittest.TestCase):
    """An unchanged page is annotated again when a page it links to changed (guide issue #3)."""

    CITES = bes.YUKON_REL_NS + "cites"

    def build(self, root: Path, staging: Path, name: str, *extra: str) -> tuple[dict, dict[str, dict]]:
        rc, err = run_builder(staging, root / name, *extra, tag=name)
        self.assertEqual(rc, 0, err)
        plan = json.loads((root / name / "publish-plan.json").read_text(encoding="utf-8"))
        return plan, read_drafts(root / name)

    def next_edition(self, root: Path, staging: Path, name: str, *extra: str) -> tuple[dict, dict[str, dict]]:
        prev = root / (name + "-prev-inventory.json")
        prev.write_bytes((staging / "inventory.json").read_bytes())
        return self.build(root, staging, name, "--prev-edition", "d" * 64, "--prev-inventory", str(prev), *extra)

    def test_revised_citation_gets_a_new_annotation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            populate_minimal_staging(staging)
            concept, paper = "concepts/example.md", "papers/Demo2026.md"
            plan, drafts = self.build(root, staging, "edition-001")
            self.assertEqual(plan["reannotated"], [])
            first = {f["path"]: f["content"] for f in plan["publish_blobs"]}

            # Only the cited paper note changes.
            with (staging / paper).open("a", encoding="utf-8") as fh:
                fh.write("See also Theorem 2.\n")
            plan, drafts = self.next_edition(root, staging, "edition-002")
            changed = {f["path"]: f["content"] for f in plan["publish_blobs"]}
            self.assertNotIn(concept, changed)
            self.assertIn(concept, plan["skipped_unchanged"])
            self.assertNotEqual(changed[paper], first[paper])
            self.assertEqual(plan["reannotated"], [{"path": concept, "because": [paper]}])
            # The concept's bytes are reused, and its new annotation cites the revised paper.
            self.assertEqual(drafts[concept]["about"]["content"], first[concept])
            self.assertEqual([l["content"] for l in drafts[concept]["links"] if l["rel"] == self.CITES], [changed[paper]])
            # Nothing else that did not change is annotated again. (The inventory is never annotated.)
            self.assertEqual(set(drafts), (set(changed) - {"inventory.json"}) | {concept})
            self.assertNotIn("overview/00-contract-and-thresholds.md", drafts)

            # An edition in which the citation did not move reuses the concept's annotation too.
            write_text(staging / "COMMONS.md", "# COMMONS.md: Demo Challenge\n\nRevised contract.\n")
            plan, drafts = self.next_edition(root, staging, "edition-003")
            self.assertEqual(plan["reannotated"], [])
            self.assertEqual(set(drafts), {"COMMONS.md", "data/semantic-graph.jsonld"})

            # --refresh-annotations drafts one for every file. No page is signed again: only the two
            # files the builder writes, which name the edition, are new.
            plan, drafts = self.next_edition(root, staging, "edition-004", "--refresh-annotations")
            inventory = json.loads((staging / "inventory.json").read_text(encoding="utf-8"))
            self.assertEqual(set(drafts), {f["path"] for f in inventory["files"]})
            self.assertEqual([f["path"] for f in plan["publish_blobs"]], ["data/semantic-graph.jsonld", "inventory.json"])

            # A case study that appears later is a new target for the page that names its submission...
            write_text(staging / "submissions" / "12345678.md", "---\nid: 12345678-0000-0000-0000-000000000000\n---\n# Case study\n")
            plan, drafts = self.next_edition(root, staging, "edition-005")
            self.assertEqual(plan["reannotated"], [{"path": concept, "because": ["submissions/12345678.md"]}])
            self.assertEqual(len([l for l in drafts[concept]["links"] if l["rel"].endswith("/derives-from")]), 1)
            # ...and one that is withdrawn takes the link away again.
            (staging / "submissions" / "12345678.md").unlink()
            plan, drafts = self.next_edition(root, staging, "edition-006")
            self.assertEqual(plan["reannotated"], [{"path": concept, "because": ["submissions/12345678.md"]}])
            self.assertEqual([l for l in drafts[concept]["links"] if l["rel"].endswith("/derives-from")], [])
            self.assertEqual(len([l for l in drafts[concept]["links"] if l["rel"] == self.CITES]), 1)

            # The bibliography's formats link to each other as `alternate`, and follow the same rule.
            bib_json, bib_tex = "data/bibliography.json", "data/bibliography.bib"
            write_text(staging / bib_json, json.dumps(bibliography("Demo2026")))
            write_text(staging / bib_tex, "@misc{Demo2026}\n")
            plan, drafts = self.next_edition(root, staging, "edition-007")
            self.assertEqual(plan["reannotated"], [])
            write_text(staging / bib_tex, "@misc{Demo2026, year = 2026}\n")
            plan, drafts = self.next_edition(root, staging, "edition-008")
            self.assertEqual(plan["reannotated"], [{"path": bib_json, "because": [bib_tex]}])
            self.assertEqual(len([l for l in drafts[bib_json]["links"] if l["rel"] == "alternate"]), 1)
            (staging / bib_tex).unlink()
            plan, drafts = self.next_edition(root, staging, "edition-009")
            self.assertEqual(plan["reannotated"], [{"path": bib_json, "because": [bib_tex]}])
            self.assertEqual([l for l in drafts[bib_json]["links"] if l["rel"] == "alternate"], [])

            # A paper note may answer to an `id` that its file name does not show.
            note, citing, never = "papers/knuth-taocp.md", "leads/sorting.md", "leads/other.md"
            write_text(staging / note, "---\nid: Knuth1997\n---\n# The Art of Computer Programming\n")
            write_text(staging / citing, "---\nid: sorting\ncites: [Knuth1997]\n---\n# Sorting\n")
            write_text(staging / never, "---\nid: other\ncites: [NoNote2020]\n---\n# Other\n")
            plan, drafts = self.next_edition(root, staging, "edition-010")
            note_digest = {f["path"]: f["content"] for f in plan["publish_blobs"]}[note]
            self.assertEqual([l["content"] for l in drafts[citing]["links"] if l["rel"] == self.CITES], [note_digest])
            # The previous inventory records a path and a role, not an id. So when a paper note goes
            # away, every unchanged page with a citation that names no staged file is annotated
            # again: the one that cited it, and one that never did. The concept's unresolved
            # submission is not a citation, so the concept is left alone.
            (staging / note).unlink()
            plan, drafts = self.next_edition(root, staging, "edition-011")
            self.assertEqual(plan["reannotated"], [{"path": never, "because": [note]}, {"path": citing, "because": [note]}])
            self.assertEqual([l for l in drafts[citing]["links"] if l["rel"] == self.CITES], [])
            self.assertNotIn(concept, drafts)
            # No paper note went away or was edited in the next edition, so the unresolved citations cost nothing.
            write_text(staging / "README.md", "# Demo Challenge Hub\n\nSee [COMMONS](COMMONS.md).\n")
            plan, drafts = self.next_edition(root, staging, "edition-012")
            self.assertEqual(plan["reannotated"], [])
            # A page that goes away while it is still a relation target, named by its id.
            write_text(staging / never, "---\nid: other\nrelations:\n  - { rel: extends, target: sorting }\n---\n# Other\n")
            plan, drafts = self.next_edition(root, staging, "edition-013")
            self.assertEqual(len([l for l in drafts[never]["links"] if l["rel"].endswith("/extends")]), 1)
            write_text(staging / "leads" / "third.md", "---\nid: third\nrelations:\n  - { rel: extends, target: other }\n---\n# Third\n")
            plan, drafts = self.next_edition(root, staging, "edition-014")
            (staging / never).unlink()
            plan, drafts = self.next_edition(root, staging, "edition-015")
            self.assertEqual(plan["reannotated"], [{"path": "leads/third.md", "because": [never]}])
            self.assertEqual([l for l in drafts["leads/third.md"]["links"] if l["rel"].endswith("/extends")], [])

            # A file can stop answering to a reference without going away: its `id` is edited.
            # The previous inventory does not record ids, so an edited file of the matching kind
            # counts for every reference that names no staged file now.
            write_text(staging / note, "---\nid: Knuth1997\n---\n# The Art of Computer Programming\n")
            plan, drafts = self.next_edition(root, staging, "edition-016")
            self.assertEqual([p["path"] for p in plan["reannotated"]], [citing])
            self.assertEqual(len([l for l in drafts[citing]["links"] if l["rel"] == self.CITES]), 1)
            write_text(staging / note, "---\nid: Knuth1997a\n---\n# The Art of Computer Programming\n")
            plan, drafts = self.next_edition(root, staging, "edition-017")
            # The third lead is listed with it: its relation target names no staged file, and a
            # relation target may be any file. The concept's unresolved submission is not a
            # citation, and no case study changed.
            self.assertEqual(plan["reannotated"], [{"path": path, "because": [note]} for path in (citing, "leads/third.md")])
            self.assertEqual([l for l in drafts[citing]["links"] if l["rel"] == self.CITES], [])
            self.assertNotIn(concept, drafts)

            # A case study that is named by the beginning of a UUID answers to it until it
            # declares a whole UUID of its own. Doing that is what the standard asks for, and it
            # can show that a page linked to the wrong study all along.
            uid = "abcdef01-9999-4000-8000-000000000002"
            named, user = "submissions/abcdef01.md", "leads/uses-x.md"
            write_text(staging / named, "---\nid: abcdef01\n---\n# A study\n")
            write_text(staging / user, f"---\nid: uses-x\nsubmissions: [{uid}]\n---\n# Uses X\n")
            plan, drafts = self.next_edition(root, staging, "edition-018")
            digest = {f["path"]: f["content"] for f in plan["publish_blobs"]}
            derived = lambda body: [l["content"] for l in body["links"] if l["rel"].endswith("/derives-from")]
            self.assertEqual(derived(drafts[user]), [digest[named]])
            write_text(staging / named, "---\nid: abcdef01-0000-4000-8000-000000000001\n---\n# A study\n")
            plan, drafts = self.next_edition(root, staging, "edition-019")
            # The concept and the third lead are listed too, by the same rule: the concept's
            # submission and the lead's relation target name no staged file either.
            self.assertEqual(
                plan["reannotated"],
                [{"path": path, "because": [named]} for path in (concept, "leads/third.md", user)],
            )
            self.assertEqual(derived(drafts[user]), [])
            self.assertEqual(
                [(row["reference"], row["problem"]) for row in plan["references"]["unresolved"] if row["page"] == user],
                [(uid, "no-case-study")],
            )

            # A file that takes on the bytes of a page that links to it is that page: the link goes.
            twin, linker = "stubs/twin.md", "stubs/linker.md"
            body = f"---\nrelations:\n  - {{ rel: related, target: {twin} }}\n---\n# Stub\n"
            write_text(staging / linker, body)
            write_text(staging / twin, "# Twin\n")
            plan, drafts = self.next_edition(root, staging, "edition-020")
            self.assertEqual(len([l for l in drafts[linker]["links"] if l["rel"] == "related"]), 1)
            write_text(staging / twin, body)
            plan, drafts = self.next_edition(root, staging, "edition-021")
            # (The third lead again: its relation target still names no staged file, and a file was edited.)
            self.assertEqual(plan["reannotated"], [{"path": path, "because": [twin]} for path in ("leads/third.md", linker)])
            self.assertEqual([l for l in drafts[linker]["links"] if l["rel"] == "related"], [])
            self.assertEqual(
                [row for row in plan["references"]["self"] if row["page"] in (twin, linker)],
                [{"field": "relations", "page": linker, "reference": twin}, {"field": "relations", "page": twin, "reference": twin}],
            )

            # A relation target written as a path prefers the file at that path. When it goes
            # away, a page that declares the same string as its id takes its place.
            at_path, alias, pointer = "leads/first.md", "leads/alias.md", "leads/pointer.md"
            write_text(staging / at_path, "---\nid: first\n---\n# First\n")
            write_text(staging / alias, f"---\nid: {at_path}\n---\n# Alias\n")
            write_text(staging / pointer, f"---\nid: pointer\nrelations:\n  - {{ rel: extends, target: {at_path} }}\n---\n# Pointer\n")
            plan, drafts = self.next_edition(root, staging, "edition-022")
            digest = {f["path"]: f["content"] for f in plan["publish_blobs"]}
            extends = lambda body: [l["content"] for l in body["links"] if l["rel"].endswith("/extends")]
            self.assertEqual(extends(drafts[pointer]), [digest[at_path]])
            (staging / at_path).unlink()
            plan, drafts = self.next_edition(root, staging, "edition-023")
            self.assertEqual(
                plan["reannotated"],
                [{"path": path, "because": [at_path]} for path in (pointer, "leads/third.md")],
            )
            self.assertEqual(extends(drafts[pointer]), [digest[alias]])


class SchemaTests(unittest.TestCase):
    """The frontier and lineage schemas keep Yukon's `superseded` and `failed` promotion statuses (guide issue #10)."""

    def load(self, name: str) -> dict[str, Any]:
        return json.loads((ROOT / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))

    def test_accepted_and_superseded_is_a_valid_row(self) -> None:
        frontier_schema, lineage_schema = self.load("frontier"), self.load("submissions")
        with tempfile.TemporaryDirectory() as tmp:
            populate_minimal_staging(Path(tmp))
            frontier = json.loads((Path(tmp) / "data" / "frontier.json").read_text(encoding="utf-8"))
        self.assertEqual(schema_errors(frontier_schema, frontier), [])

        # An accepted submission whose promotion was superseded, as ConsensusFast recorded two of them.
        row = dict(
            frontier["accepted_submissions"][0],
            submission_id="0b0fcca1-7837-4c03-b72b-a2793e50ca1e", status="accepted", promotion_status="superseded",
        )
        frontier["accepted_submissions"].append(row)
        self.assertEqual(schema_errors(frontier_schema, frontier), [])
        lineage = {
            "schema": "yukon-commons-submissions/1",
            "challenge": "eigenlabs/demo",
            "captured_at": "2026-12-15T00:00:00Z",
            "licence": "NOASSERTION",
            "rights_notice": "Facts extracted from public Yukon records.",
            "nodes": [
                {
                    "id": row["submission_id"], "short_id": "0b0fcca1", "track": "dim-64", "status": "accepted",
                    "promotion_status": "superseded", "evaluated_commit": "c" * 40, "created_at": "2026-12-09T00:00:00Z",
                    "metrics_exact": {"official_ns": "141777360"}, "verified_parents": [], "editorial_related": [],
                    "concepts": ["example-concept"], "mechanism": "m", "evidence": "e", "caveats": "c",
                }
            ],
        }
        self.assertEqual(schema_errors(lineage_schema, lineage), [])

        # An accepted submission whose promotion failed, as Proximity Prize captured one
        # (af92c9f3-1d45-4f97-8ad1-1bf7b248ac1b): the captured value is recorded, not folded into `unpromoted`.
        failed = dict(row, submission_id="af92c9f3-1d45-4f97-8ad1-1bf7b248ac1b", promotion_status="failed")
        frontier["accepted_submissions"].append(failed)
        self.assertEqual(schema_errors(frontier_schema, frontier), [])
        frontier["accepted_submissions"].pop()
        lineage["nodes"].append(dict(lineage["nodes"][0], id=failed["submission_id"], short_id="af92c9f3", promotion_status="failed"))
        self.assertEqual(schema_errors(lineage_schema, lineage), [])
        lineage["nodes"].pop()

        # Both files use one vocabulary, and it still refuses a value that is not in it. The list is
        # spelled out, so that a literal added to both schemas by mistake fails here.
        def enum(schema: dict[str, Any], rows: str) -> list[str]:
            return schema["properties"][rows]["items"]["properties"]["promotion_status"]["enum"]

        self.assertEqual(enum(frontier_schema, "accepted_submissions"), enum(lineage_schema, "nodes"))
        self.assertEqual(
            enum(lineage_schema, "nodes"),
            ["promoted", "superseded", "unpromoted", "failed", "queued", "promoting", "pareto-frontier", "pareto-dominated", "baseline", "none"],
        )
        self.assertIn("superseded", enum(lineage_schema, "nodes"))
        frontier["accepted_submissions"][-1]["promotion_status"] = "withdrawn"
        lineage["nodes"][0]["promotion_status"] = "withdrawn"
        for schema, doc in ((frontier_schema, frontier), (lineage_schema, lineage)):
            errors = schema_errors(schema, doc)
            self.assertEqual(len(errors), 1, errors)
            self.assertIn("'withdrawn' is not one of", errors[0])

        # The checker itself refuses what the schemas refuse: a missing field, an extra one, a
        # short commit, an integer past 2^53 - 1, and a null where a string is required.
        lineage["nodes"][0]["promotion_status"] = "superseded"
        node = lineage["nodes"][0]
        for change, message in (
            ({"evaluated_commit": "c" * 39}, "does not match"),
            ({"note": "x"}, "unexpected 'note'"),
            ({"metrics_exact": {"W": 2**53}}, "does not match exactly one"),
            ({"promotion_status": None}, "not of type string"),
        ):
            lineage["nodes"][0] = node | change
            errors = schema_errors(lineage_schema, lineage)
            self.assertEqual(len(errors), 1, errors)
            self.assertIn(message, errors[0])
        lineage["nodes"][0] = {k: v for k, v in node.items() if k != "caveats"}
        self.assertEqual(schema_errors(lineage_schema, lineage), ["$.nodes[0]: missing 'caveats'"])
        with self.assertRaises(AssertionError):
            schema_errors({"type": "string", "contentEncoding": "base64"}, "x")


class AuditReportTests(unittest.TestCase):
    """The auditor's --json report: every finding by rule, scope and object ID (guide issue #2)."""

    def test_json_report_separates_edition_history_store_and_wiki(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging, _drafts, store, inv_digest = build_store(root)
            inventory = json.loads((staging / "inventory.json").read_text(encoding="utf-8"))
            statements = {sp.name: json.loads(sp.read_text(encoding="utf-8")) for sp in (store / "statements" / SIGNER_DIR).iterdir()}
            approval = next(sid for sid, st in statements.items() if st["kind"] == "edition")
            report = collection_report(store)
            report["resource_view"]["editions"] = [
                {"edition": EDITION_ID, "state": "edition", "approvals": [{"statement": approval, "signer": SIGNER, "counted": "counted"}]}
            ]
            report_path = root / "report.json"
            report_path.write_text(json.dumps(report), encoding="utf-8")
            wiki = root / "wiki_out"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rwt.main(["--store", str(store), "--pin-report", str(report_path), "--out", str(wiki)]), 0)
            schema = json.loads((ROOT / "schemas" / "audit-report.schema.json").read_text(encoding="utf-8"))
            base = ["--store", str(store), "--pin-report", str(report_path), "--wiki-dir", str(wiki)]

            def audit(*extra: str) -> tuple[dict[str, Any], str]:
                rc, out, err = run_audit(*base, "--json", *extra)
                doc = json.loads(out)  # stdout is one JSON document and nothing else
                self.assertEqual(schema_errors(schema, doc), [])
                self.assertEqual(rc, 1 if doc["result"] == "fail" else 0)
                self.assertEqual(doc["counts"]["failures"], sum(1 for f in doc["findings"] if f["fails"]))
                self.assertEqual(doc["counts"]["findings"], len(doc["findings"]))
                self.assertEqual(sum(doc["counts"]["by_scope"].values()), len(doc["findings"]))
                self.assertEqual(sum(n for scopes in doc["counts"]["by_rule"].values() for n in scopes.values()), len(doc["findings"]))
                return doc, err

            # A clean store: nothing to report, and the report says which edition was read.
            doc, err = audit()
            self.assertEqual((doc["result"], doc["findings"], err), ("pass", [], ""))
            self.assertEqual(
                doc["counts"],
                {"findings": 0, "failures": 0, "by_scope": {"store": 0, "edition": 0, "history": 0, "wiki": 0}, "by_rule": {}},
            )
            self.assertEqual(
                doc["edition"],
                {
                    "collection": COLLECTION_ID, "edition": EDITION_ID, "inventory": inv_digest, "chosen_by": "commons-report",
                    "files": len(inventory["files"]),
                    "approvals": [{"statement": approval, "signer": SIGNER, "seq": statements[approval]["seq"], "counted": "counted"}],
                },
            )
            self.assertTrue(any(line.startswith("wiki: ") for line in doc["checked"]))

            # An old statement about a file no edition selects, and an incomplete statement about a
            # selected file that its signer later replaced: both are history, for different reasons.
            stray = b"an older page that no edition selects\n"
            (store / "blobs" / "sha256" / sha256_hex(stray)).write_bytes(stray)
            first = next(st["body"] for st in statements.values() if st["kind"] == "authored")
            stray_id, stray_seq = append_authored(
                store,
                {"type": "synthesis", "availability": first["availability"],
                 "content": {"digest": "sha256:" + sha256_hex(stray), "size": len(stray), "media_type": "text/markdown"}},
            )
            incomplete = {k: v for k, v in first.items() if k != "licence"}
            old_id, old_seq = append_authored(store, incomplete)
            new_id, new_seq = append_authored(store, first)
            doc, err = audit()
            self.assertEqual((doc["result"], err), ("pass", ""))
            self.assertEqual(doc["counts"]["by_scope"], {"store": 0, "edition": 0, "history": 2, "wiki": 0})
            self.assertEqual(doc["counts"]["by_rule"], {"authored-licence-undeclared": {"history": 2}})
            by_id = {f["object"]["id"]: f for f in doc["findings"]}
            self.assertEqual(
                by_id[stray_id],
                {
                    "rule": "authored-licence-undeclared", "scope": "history", "fails": False,
                    "object": {"kind": "statement", "id": stray_id},
                    "message": f"authored statement {stray_id} has undeclared licence (R6 blocker)",
                    "signer": SIGNER, "seq": stray_seq, "content": "sha256:" + sha256_hex(stray), "reason": "not-selected",
                },
            )
            self.assertEqual(
                {k: by_id[old_id][k] for k in ("scope", "fails", "seq", "content", "reason", "replaced_by")},
                {"scope": "history", "fails": False, "seq": old_seq, "content": first["content"]["digest"],
                 "reason": "replaced", "replaced_by": {"statement": new_id, "seq": new_seq}},
            )
            # The sequence numbers say when: both were signed after the edition was approved.
            self.assertGreater(by_id[old_id]["seq"], doc["edition"]["approvals"][0]["seq"])

            # --strict-history makes the same findings fail, and they are still history.
            doc, err = audit("--strict-history")
            self.assertEqual((doc["result"], doc["strict_history"], doc["counts"]["failures"]), ("fail", True, 2))
            self.assertEqual({(f["scope"], f["fails"]) for f in doc["findings"]}, {("history", True)})
            self.assertIn("Audit failed with 2 finding(s).", err)

            # The latest statement about a selected file is the edition's, an orphan blob is the
            # store's, and a drifted or unsigned file is the reading copy's.
            latest_id, _latest_seq = append_authored(store, incomplete)
            orphan = b"unreferenced bytes"
            (store / "blobs" / "sha256" / sha256_hex(orphan)).write_bytes(orphan)
            write_text(wiki / "README.md", "drifted content\n")
            write_text(wiki / "extra-unsigned.md", "surprise\n")
            doc, err = audit()
            self.assertEqual((doc["result"], doc["counts"]["failures"]), ("fail", 4))
            self.assertEqual(doc["counts"]["by_scope"], {"store": 1, "edition": 1, "history": 2, "wiki": 2})
            self.assertEqual(
                doc["counts"]["by_rule"],
                {
                    "authored-licence-undeclared": {"edition": 1, "history": 2},
                    "blob-unreferenced": {"store": 1},
                    "wiki-digest-mismatch": {"wiki": 1},
                    "wiki-file-unsigned": {"wiki": 1},
                },
            )
            failing = {f["rule"]: f for f in doc["findings"] if f["fails"]}
            self.assertEqual(failing["authored-licence-undeclared"]["object"], {"kind": "statement", "id": latest_id})
            self.assertEqual(failing["authored-licence-undeclared"]["scope"], "edition")
            self.assertEqual(failing["blob-unreferenced"]["object"], {"kind": "blob", "id": "sha256:" + sha256_hex(orphan)})
            readme = next(f["content"] for f in inventory["files"] if f["path"] == "README.md")
            self.assertEqual(
                {k: failing["wiki-digest-mismatch"][k] for k in ("object", "expected", "actual")},
                {"object": {"kind": "path", "id": "README.md"}, "expected": readme,
                 "actual": "sha256:" + sha256_hex(b"drifted content\n")},
            )
            self.assertEqual(failing["wiki-file-unsigned"]["object"], {"kind": "path", "id": "extra-unsigned.md"})
            # The statement that was history still names the one that followed it, not the newest.
            self.assertEqual(
                {f["object"]["id"]: f for f in doc["findings"]}[old_id]["replaced_by"], {"statement": new_id, "seq": new_seq}
            )

            # The text output reports the same failures, and the same exit status.
            rc, out, text_err = run_audit(*base)
            self.assertEqual(rc, 1)
            self.assertEqual(
                sorted(line[len("FAIL: "):] for line in text_err.splitlines() if line.startswith("FAIL: ")),
                sorted(f["message"] for f in doc["findings"] if f["fails"]),
            )
            self.assertEqual(sorted(line[len("FAIL: "):] for line in err.splitlines() if line.startswith("FAIL: ")),
                             sorted(f["message"] for f in doc["findings"] if f["fails"]))
            self.assertIn("history: 2 finding(s) about statements or files outside the chosen edition", out)

            # Without a chosen edition there is no history: every disclosure finding is the store's.
            rc, out, _err = run_audit("--store", str(store), "--json")
            doc = json.loads(out)
            self.assertEqual(schema_errors(schema, doc), [])
            self.assertEqual((rc, doc["edition"]), (1, None))
            self.assertEqual(doc["counts"]["by_scope"], {"store": 4, "edition": 0, "history": 0, "wiki": 0})
            self.assertNotIn("reason", doc["findings"][-1])

            # A bare digest is the caller's claim, and the report says so.
            rc, out, _err = run_audit("--store", str(store), "--inventory-digest", inv_digest, "--json")
            doc = json.loads(out)
            self.assertEqual(schema_errors(schema, doc), [])
            self.assertEqual(
                doc["edition"],
                {"collection": None, "edition": None, "inventory": inv_digest, "chosen_by": "caller",
                 "files": len(inventory["files"]), "approvals": []},
            )
            self.assertEqual(doc["counts"]["by_scope"], {"store": 1, "edition": 1, "history": 2, "wiki": 0})

            # A report that commons marked as failed is not read, and that is reported in the same format.
            bad = root / "bad-report.json"
            bad.write_text(json.dumps({"exit": 1, "resource_view": {}}), encoding="utf-8")
            rc, out, err = run_audit("--store", str(store), "--pin-report", str(bad), "--json")
            doc = json.loads(out)
            self.assertEqual(schema_errors(schema, doc), [])
            self.assertEqual(
                (rc, doc["result"], doc["edition"], doc["findings"][0]["rule"], doc["findings"][0]["object"]),
                (1, "fail", None, "pin-unreadable", {"kind": "report", "id": "bad-report.json"}),
            )

    def test_inventory_and_log_findings_name_their_rule_and_object(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _staging, _drafts, store, inv_digest = build_store(root)

            def rules(selection: Any = None, **kwargs: Any) -> dict[str, dict[str, Any]]:
                findings: list[dict[str, Any]] = []
                errors = vhw.audit_hub(store, selection=selection, findings=findings, **kwargs)
                self.assertEqual(errors, [f["message"] for f in findings if f["fails"]])
                return {f["rule"]: f for f in findings}

            self.assertEqual(rules(hi.selection_from_report(collection_report(store))), {})

            # The edition selects a file the inventory does not list, and the other way round.
            extra = collection_report(store)
            extra["resource_view"]["membership"]["members"].append(
                {"by": "content", "member": "sha256:" + "7" * 64, "member_role": "paper-note", "state": "ok"}
            )
            found = rules(hi.selection_from_report(extra))["edition-selects-unlisted-file"]
            self.assertEqual(
                {k: found[k] for k in ("scope", "fails", "object", "content", "role", "times")},
                {"scope": "edition", "fails": True, "object": {"kind": "blob", "id": inv_digest},
                 "content": "sha256:" + "7" * 64, "role": "paper-note", "times": 1},
            )
            fewer = collection_report(store)
            dropped = fewer["resource_view"]["membership"]["members"].pop()
            found = rules(hi.selection_from_report(fewer))["inventory-lists-unselected-file"]
            self.assertEqual((found["content"], found["role"]), (dropped["member"], dropped["member_role"]))
            other = hi.selection_from_report(collection_report(store, collection="c" * 64))
            self.assertEqual(rules(other)["inventory-collection-mismatch"]["scope"], "edition")
            self.assertIn("inventory-digest-mismatch", rules(hi.selection_from_report(collection_report(store)), inventory_digest="sha256:" + "9" * 64))
            self.assertEqual(rules(inventory_digest="sha256:" + "9" * 64)["inventory-not-held"]["object"], {"kind": "blob", "id": "sha256:" + "9" * 64})

            # Path rules, by name.
            self.assertEqual(
                [rule for rule, _message, _detail in hi.path_set_findings(["a.md", "a.md", "b", "b/c.md", "Notes/x.md", "notes/y.md"])],
                ["inventory-path-duplicate", "inventory-path-file-and-directory", "inventory-path-case-collision"],
            )

            # A fork is the store's, and names the statements on each side.
            stmts_dir = store / "statements" / SIGNER_DIR
            root_stmt = next(st for st in (json.loads(sp.read_text(encoding="utf-8")) for sp in stmts_dir.iterdir()) if st["seq"] == 0)
            fork = dict(root_stmt, ts="2026-12-15T00:01:00Z")
            raw = json.dumps(fork, sort_keys=True).encode("utf-8")
            (stmts_dir / sha256_hex(raw)).write_bytes(raw)
            found = rules(hi.selection_from_report(collection_report(store)))["log-fork"]
            self.assertEqual((found["scope"], found["object"]), ("store", {"kind": "signer", "id": SIGNER}))
            self.assertIn(sha256_hex(raw), found["statements"])
            self.assertEqual(len(found["statements"]), 2)

    def test_unreadable_wiki_ref_is_a_finding(self) -> None:
        """A ref git cannot read is one finding about the ref, in the text and in the report, not a traceback."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _staging, _drafts, store, _inv_digest = build_store(root)
            schema = json.loads((ROOT / "schemas" / "audit-report.schema.json").read_text(encoding="utf-8"))
            rc, out, err = run_audit("--store", str(store), "--wiki-git-ref", "no-such-ref", "--json")
            doc = json.loads(out)
            self.assertEqual(schema_errors(schema, doc), [])
            self.assertEqual((rc, doc["result"]), (1, "fail"))
            self.assertEqual(
                [(f["rule"], f["scope"], f["object"]) for f in doc["findings"]],
                [("wiki-unreadable", "wiki", {"kind": "ref", "id": "no-such-ref"})],
            )
            rc, out, err = run_audit("--store", str(store), "--wiki-git-ref", "no-such-ref")
            self.assertEqual(rc, 1)
            self.assertIn("checked: wiki: the ref 'no-such-ref' could not be read, so the reading copy was not compared", out)
            self.assertIn("the wiki ref 'no-such-ref'", err)
            self.assertIn("Audit failed with 1 finding(s).", err)

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_wiki_from_a_git_ref_is_compared_with_the_inventory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _staging, _drafts, store, inv_digest = build_store(root)
            wiki_out = root / "wiki-out"
            self.assertEqual(rwt.main(["--store", str(store), "--inventory-digest", inv_digest, "--out", str(wiki_out)]), 0)

            def git(*args: str) -> None:
                settings = ["-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                            "-c", f"core.hooksPath={root / 'no-hooks'}"]
                subprocess.run(["git", "-C", str(store), *settings, *args], check=True, capture_output=True)

            git("init", "-q")
            git("symbolic-ref", "HEAD", "refs/heads/wiki")
            git(f"--work-tree={wiki_out}", "add", "-A")
            git(f"--work-tree={wiki_out}", "commit", "-q", "-m", "wiki")
            rc, out, err = run_audit("--store", str(store), "--inventory-digest", inv_digest, "--wiki-git-ref", "wiki")
            self.assertEqual(rc, 0, err)
            self.assertIn("files compared with the inventory, both ways", out)

            write_text(wiki_out / "README.md", "drifted content\n")
            git(f"--work-tree={wiki_out}", "commit", "-q", "-a", "-m", "drift")
            rc, out, err = run_audit("--store", str(store), "--inventory-digest", inv_digest, "--wiki-git-ref", "wiki")
            self.assertEqual(rc, 1)
            self.assertIn("wiki digest mismatch for README.md", err)

    def test_json_report_keeps_its_shape_when_the_input_does_not(self) -> None:
        """The audit reads files it did not write. A value of the wrong shape must not break the report's schema."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _staging, _drafts, store, _inv_digest = build_store(root)
            schema = json.loads((ROOT / "schemas" / "audit-report.schema.json").read_text(encoding="utf-8"))
            log = store / "statements" / SIGNER_DIR
            statements = {sp.name: json.loads(sp.read_text(encoding="utf-8")) for sp in log.iterdir()}
            approval = next(sid for sid, st in statements.items() if st["kind"] == "edition")
            first = next(st["body"] for st in statements.values() if st["kind"] == "authored")

            # An `authored` statement whose sequence number is `true`, about a file with no licence.
            odd_id, _seq = append_authored(store, {k: v for k, v in first.items() if k != "licence"})
            odd = json.loads((log / odd_id).read_text(encoding="utf-8"))
            odd["seq"] = True
            (log / odd_id).write_text(json.dumps(odd), encoding="utf-8")
            # A report that lists a member by a digest in upper case, and approvals that are not
            # statement IDs or whose signer is not text.
            report = collection_report(store)
            shouting = "sha256:" + "A" * 64
            report["resource_view"]["membership"]["members"].append({"by": "content", "member": shouting, "member_role": "extra", "state": "ok"})
            report["resource_view"]["editions"] = [
                {"edition": EDITION_ID, "state": "edition", "approvals": [
                    {"statement": "not-a-statement-id", "signer": SIGNER, "counted": "counted"},
                    {"statement": approval, "signer": 7, "counted": ["counted"]},
                ]}
            ]
            report_path = root / "report.json"
            report_path.write_text(json.dumps(report), encoding="utf-8")

            rc, out, _err = run_audit("--store", str(store), "--pin-report", str(report_path), "--json")
            doc = json.loads(out)
            self.assertEqual(schema_errors(schema, doc), [])
            self.assertEqual((rc, doc["result"]), (1, "fail"))
            about_odd = [f for f in doc["findings"] if f["object"] == {"kind": "statement", "id": odd_id} and f["rule"] == "authored-licence-undeclared"]
            self.assertEqual([f["seq"] for f in about_odd], [None])
            unlisted = [f for f in doc["findings"] if f["rule"] == "edition-selects-unlisted-file"]
            self.assertEqual(len(unlisted), 1)
            self.assertNotIn("content", unlisted[0])
            self.assertIn(shouting, unlisted[0]["message"])
            self.assertEqual(
                doc["edition"]["approvals"],
                [{"statement": approval, "signer": SIGNER, "seq": statements[approval]["seq"], "counted": None}],
            )


if __name__ == "__main__":
    unittest.main()

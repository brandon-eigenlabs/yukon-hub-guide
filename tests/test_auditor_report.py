#!/usr/bin/env python3
"""Tests for the auditor's report (guide issue #2): what it says about input it cannot read, the
rule names it may use, and the checks a deliberate break used to get past the suite.

The shared helpers are test_scripts's, imported as a module so that its test classes run once.
"""

from __future__ import annotations

import ast
import contextlib
import copy
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import test_scripts as T

hi, rwt, vhw = T.hi, T.rwt, T.vhw
SCHEMA_PATH = T.ROOT / "schemas" / "audit-report.schema.json"
DEEP = b"[" * 2_000_000  # JSON nested more deeply than the parser follows (Python 3.15 follows about 130,000 levels)


def emitted_rules() -> tuple[set[str], list[str]]:
    """Every rule name written in the auditor and its two helpers, and each place that passes a rule on without naming it.

    In the auditor a rule is the first argument of `audit.add`, `disclosure` and `_finding` and the second of
    `audit.defer`. In hub_inventory.py, hub_data.py and hub_negatives.py it is the first item of a (rule, message,
    detail) triple.
    """
    rules: set[str] = set()
    passed_on: list[str] = []
    auditor = ast.parse((T.ROOT / "scripts" / "verify_hub_and_wiki.py").read_text(encoding="utf-8"))
    for node in ast.walk(auditor):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "audit" and func.attr in ("add", "defer"):
            rule = node.args[0 if func.attr == "add" else 1]
        elif isinstance(func, ast.Name) and func.id in ("_finding", "disclosure"):
            rule = node.args[0]
        else:
            continue
        if isinstance(rule, ast.Constant) and isinstance(rule.value, str):
            rules.add(rule.value)
        else:
            passed_on.append(f"{ast.unparse(node.func)}({ast.unparse(rule)})")
    for helper in ("hub_inventory.py", "hub_data.py", "hub_negatives.py"):
        for node in ast.walk(ast.parse((T.ROOT / "scripts" / helper).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Tuple) and len(node.elts) == 3 and isinstance(node.elts[2], ast.Dict):
                first = node.elts[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    rules.add(first.value)
    return rules, passed_on


class AuditCase(unittest.TestCase):
    """A clean synthetic store, a `commons` report that names its edition, and helpers to break one thing."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.staging, _drafts, self.store, self.inv_digest = T.build_store(self.root)
        self.log = self.store / "statements" / T.SIGNER_DIR
        self.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.approval = next(sid for sid, st in self.statements().items() if st["kind"] == "edition")
        self.report = self.root / "report.json"
        self.write_report(T.collection_report(self.store))
        self.bare = ["--store", str(self.store)]
        self.pinned = [*self.bare, "--pin-report", str(self.report)]

    def write_report(self, report: dict[str, Any]) -> None:
        self.report.write_text(json.dumps(report), encoding="utf-8")

    def statements(self) -> dict[str, dict[str, Any]]:
        return {sp.name: json.loads(sp.read_text(encoding="utf-8")) for sp in self.log.iterdir()}

    def at_seq(self, seq: int) -> str:
        """The ID of the statement at one place in the log."""
        return next(sid for sid, st in self.statements().items() if type(st["seq"]) is int and st["seq"] == seq)

    def complete_body(self) -> dict[str, Any]:
        """The body of the log's first statement: `authored`, with every disclosure, about a file the edition selects."""
        return self.statements()[self.at_seq(0)]["body"]

    def rewrite(self, sid: str, **fields: Any) -> None:
        """Change fields of a held statement. The file keeps its name: the auditor does not check signatures."""
        st = json.loads((self.log / sid).read_text(encoding="utf-8"))
        st.update(fields)
        (self.log / sid).write_text(json.dumps(st), encoding="utf-8")

    def render(self) -> Path:
        """The reading copy of the store's edition."""
        wiki = self.root / "wiki_out"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rwt.main([*self.pinned, "--out", str(wiki)]), 0)
        return wiki

    def audit(self, *args: str) -> tuple[dict[str, Any], str]:
        """Run the auditor with --json and again without. Returns the report and what --json wrote to stderr.

        Whatever the store holds: stdout is one document that fits the schema, the exit status is 1 exactly
        when a finding fails, and the text mode prints the same failures as FAIL lines with the same status.
        An exception from either run fails the test, which is what a traceback would be on the command line.
        """
        rc, out, err = T.run_audit(*args, "--json")
        doc = json.loads(out)
        self.assertEqual(T.schema_errors(self.schema, doc), [])
        failing = [f["message"] for f in doc["findings"] if f["fails"]]
        self.assertEqual((rc, doc["result"]), (1, "fail") if failing else (0, "pass"))
        text_rc, text_out, text_err = T.run_audit(*args)
        self.assertEqual((text_rc, text_err), (rc, err))
        self.assertEqual([line[len("FAIL: "):] for line in err.splitlines() if line.startswith("FAIL: ")], failing)
        self.assertEqual(err.splitlines()[-1:], [f"Audit failed with {len(failing)} finding(s)."] if failing else [])
        self.assertEqual(text_out.splitlines()[-1:] == ["PASS: no findings in what was checked above. Signatures and authorization are `commons fsck` and `commons verify`."], not failing)
        return doc, err

    def found(self, doc: dict[str, Any]) -> list[tuple[str, str, bool, dict[str, str]]]:
        return [(f["rule"], f["scope"], f["fails"], f["object"]) for f in doc["findings"]]

    def statement(self, sid: str) -> dict[str, str]:
        return {"kind": "statement", "id": sid}


class UnreadableInputTests(AuditCase):
    """An input the audit cannot read is a failing finding in both formats, never a traceback and an empty stdout."""

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_git_ref_that_git_cannot_read(self) -> None:
        doc, _err = self.audit(*self.pinned, "--wiki-git-ref", "no-such-ref")
        self.assertEqual(self.found(doc), [("wiki-unreadable", "wiki", True, {"kind": "ref", "id": "no-such-ref"})])
        message = doc["findings"][0]["message"]
        self.assertIn("git cannot read the wiki ref 'no-such-ref': ", message)
        self.assertIn("--wiki-dir", message)
        # What git said is in the finding (and not loose on stderr), not the name of the command that failed.
        self.assertNotIn("returned non-zero exit status", message)
        # The store and the inventory were audited before the reading copy was asked for.
        self.assertEqual(doc["edition"]["inventory"], self.inv_digest)
        self.assertTrue(any(line.startswith("inventory: ") for line in doc["checked"]))
        self.assertEqual(
            [line for line in doc["checked"] if line.startswith("wiki: ")],
            ["wiki: the ref 'no-such-ref' could not be read, so the reading copy was not compared"],
        )

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_git_ref_is_compared_like_a_directory(self) -> None:
        wiki = self.render()
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        repo = ["git", f"--git-dir={self.store / '.git'}", f"--work-tree={wiki}",
                "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false"]

        def git(*args: str, stdin: bytes | None = None) -> str:
            return subprocess.run([*repo, *args], check=True, capture_output=True, env=env, input=stdin).stdout.decode("ascii").strip()

        subprocess.run(["git", "init", "-q", str(self.store)], check=True, capture_output=True, env=env)
        git("add", "-A")
        git("commit", "-q", "-m", "wiki: edition 001")
        git("tag", "wiki-001")
        doc, _err = self.audit(*self.pinned, "--wiki-git-ref", "wiki-001")
        self.assertEqual((doc["result"], doc["findings"]), ("pass", []))
        self.assertIn(f"wiki: {doc['edition']['files'] + 1} files compared with the inventory, both ways", doc["checked"])

        T.write_text(wiki / "README.md", "drifted content\n")
        T.write_text(wiki / "extra-unsigned.md", "surprise\n")
        git("add", "-A")
        git("commit", "-q", "-m", "wiki: drift")
        git("tag", "wiki-002")
        doc, _err = self.audit(*self.pinned, "--wiki-git-ref", "wiki-002")
        self.assertEqual(
            self.found(doc),
            [("wiki-digest-mismatch", "wiki", True, {"kind": "path", "id": "README.md"}),
             ("wiki-file-unsigned", "wiki", True, {"kind": "path", "id": "extra-unsigned.md"})],
        )

        # A tree can hold a name that is not UTF-8 (made here without a file, as some file systems refuse
        # one). No inventory can list it, so it is an unsigned file like any other.
        blob = git("hash-object", "-w", "--stdin", stdin=b"odd\n")
        tree = git("mktree", "-z", stdin=b"100644 blob " + blob.encode("ascii") + b"\todd-\xff.md\x00")
        git("tag", "wiki-odd", git("commit-tree", tree, "-m", "wiki: a name that is not UTF-8"))
        doc, _err = self.audit(*self.pinned, "--wiki-git-ref", "wiki-odd")
        # The byte that is not UTF-8 is shown as an escape in plain characters, in the report and in the FAIL line.
        self.assertEqual(self.found(doc)[-1], ("wiki-file-unsigned", "wiki", True, {"kind": "path", "id": "odd-\\udcff.md"}))
        self.assertEqual({f["rule"] for f in doc["findings"][:-1]}, {"wiki-file-missing"})

    def test_statement_file_that_is_not_a_json_object(self) -> None:
        odd = self.log / ("f" * 64)
        read = f"store: {len(list((self.store / 'blobs' / 'sha256').iterdir()))} blobs re-hashed, {len(self.statements())} statements read from 1 signer log(s)"
        for name, raw in (("an array", b"[]"), ("null", b"null"), ("a string", b'"text"'), ("a number", b"7"),
                          ("not UTF-8", b'{"seq": "\xff\xfe"}'), ("cut short", b'{"seq": '), ("nested too deeply", DEEP),
                          ("nested deeply, but readable", b"[" * 125_000 + b"]" * 125_000)):
            with self.subTest(name):
                odd.write_bytes(raw)
                doc, _err = self.audit(*self.pinned)
                self.assertEqual(
                    self.found(doc),
                    [("statement-json-invalid", "store", True, {"kind": "file", "id": f"statements/{T.SIGNER_DIR}/{odd.name}"})],
                )
                self.assertIn(f"invalid statement JSON statements/{T.SIGNER_DIR}/{odd.name}: ", doc["findings"][0]["message"])
                # Every other statement and the edition were audited all the same.
                self.assertIn(read, doc["checked"])
                self.assertEqual(doc["edition"]["chosen_by"], "commons-report")

    def test_authored_body_or_content_that_is_not_an_object(self) -> None:
        good = self.complete_body()
        disclosures = ["authored-type-missing", "authored-licence-undeclared", "authored-availability-undeclared"]
        for name, body, why, also in (
            ("body is a list", [good], "its body is [{", disclosures),
            ("body is a string", "text", 'its body is "text", not a JSON object', disclosures),
            ("content is a string", good | {"content": good["content"]["digest"]}, "body.content is \"sha256:", []),
        ):
            with self.subTest(name):
                sid, seq = T.append_authored(self.store, body)
                doc, _err = self.audit(*self.pinned)
                self.assertEqual(
                    self.found(doc),
                    [(rule, "store", True, self.statement(sid)) for rule in ["authored-content-unreadable", *also]],
                )
                self.assertIn(why, doc["findings"][0]["message"])
                self.assertEqual((doc["findings"][0]["signer"], doc["findings"][0]["seq"]), (T.SIGNER, seq))
                (self.log / sid).unlink()

    def test_links_inputs_members_or_contents_of_the_wrong_shape(self) -> None:
        sid, _seq = T.append_authored(self.store, self.complete_body() | {"links": 5, "provenance": {"inputs": 7.5}})
        doc, _err = self.audit(*self.pinned)
        self.assertEqual(self.found(doc), [("statement-body-invalid", "store", True, self.statement(sid))] * 2)
        self.assertEqual(
            [f["message"] for f in doc["findings"]],
            [f"statement {sid}: body.links is 5, not a list; it was read as empty",
             f"statement {sid}: body.provenance.inputs is 7.5, not a list; it was read as empty"],
        )
        (self.log / sid).unlink()

        signed = self.statements()[self.approval]["body"]
        for contents, field in (({"members": True}, "body.contents.members is true, not a list"), ("members", 'body.contents is "members", not an object')):
            with self.subTest(field):
                self.rewrite(self.approval, body=signed | {"contents": contents})
                doc, _err = self.audit(*self.pinned)
                self.assertEqual(self.found(doc), [("statement-body-invalid", "store", True, self.statement(self.approval))])
                self.assertIn(field, doc["findings"][0]["message"])

    def test_edition_whose_seq_is_not_a_number(self) -> None:
        wiki = self.render()
        for seq, shown in (("seven", 'has seq="seven"'), (None, "has seq=null")):
            with self.subTest(seq=seq):
                self.rewrite(self.approval, seq=seq)
                doc, _err = self.audit(*self.bare, "--wiki-dir", str(wiki))
                self.assertEqual(self.found(doc), [("statement-seq-invalid", "store", True, self.statement(self.approval))])
                self.assertIn(shown, doc["findings"][0]["message"])
                # It is still the only edition statement on disk, so its inventory is the one compared.
                self.assertEqual((doc["edition"]["chosen_by"], doc["edition"]["inventory"]), ("highest-seq-on-disk", self.inv_digest))

    def test_signer_that_is_not_text(self) -> None:
        others = len(self.statements()) - 1
        for signer in (["ed25519:" + "1" * 64], {"key": "ed25519:" + "1" * 64}):
            with self.subTest(signer=signer):
                self.rewrite(self.approval, signer=signer)
                doc, _err = self.audit(*self.pinned)
                self.assertEqual(self.found(doc), [("statement-signer-invalid", "store", True, self.statement(self.approval))])
                self.assertIn("belongs to no signer's log", doc["findings"][0]["message"])
                self.assertIn(f"{others} statements read from 1 signer log(s)", doc["checked"][0])

    def test_control_file_that_is_not_a_json_object_or_not_utf8(self) -> None:
        for name, rule, wanted in (
            ("rc-store", "store-marker-invalid", ', not the JSON object {"layout": "rc-store/1"}'),
            ("hub-policy.json", "hub-policy-invalid", ", not a JSON object with an explicit limits.blob_bytes"),
        ):
            original = (self.store / name).read_bytes()
            for raw, shown in ((b"[]", f"{name} holds []{wanted}"), (b"null", f"{name} holds null{wanted}"),
                               (b'"rc-store/1"', f'{name} holds "rc-store/1"{wanted}'), (b"\xff\xfe", "'utf-8' codec can't decode"),
                               (DEEP, "while decoding a JSON array")):
                with self.subTest(name=name, raw=raw):
                    (self.store / name).write_bytes(raw)
                    doc, _err = self.audit(*self.pinned)
                    self.assertEqual(self.found(doc), [(rule, "store", True, {"kind": "file", "id": name})])
                    self.assertIn(shown, doc["findings"][0]["message"])
            (self.store / name).write_bytes(original)

    def test_json_nested_too_deeply_to_read(self) -> None:
        # The inventory, named by the caller: no statement is about these bytes, so the blob is also an orphan.
        deep = "sha256:" + T.sha256_hex(DEEP)
        (self.store / "blobs" / "sha256" / deep[7:]).write_bytes(DEEP)
        doc, _err = self.audit(*self.bare, "--inventory-digest", deep)
        self.assertEqual(
            self.found(doc),
            [("blob-unreferenced", "store", True, {"kind": "blob", "id": deep}), ("inventory-invalid", "edition", True, {"kind": "blob", "id": deep})],
        )
        self.assertEqual(doc["findings"][1]["message"], "inventory.json blob is nested too deeply to be read as JSON")

        # A JSON-LD blob that a statement is about.
        T.append_authored(self.store, self.complete_body() | {"content": {"digest": deep, "size": len(DEEP), "media_type": "application/ld+json"}})
        doc, _err = self.audit(*self.pinned)
        self.assertEqual(self.found(doc), [("jsonld-invalid", "store", True, {"kind": "blob", "id": deep})])

        # The saved commons report.
        self.report.write_bytes(DEEP)
        doc, err = self.audit(*self.pinned)
        self.assertEqual(self.found(doc), [("pin-unreadable", "edition", True, {"kind": "report", "id": "report.json"})])
        self.assertEqual(err, "FAIL: the commons report is nested too deeply to be read as JSON\nAudit failed with 1 finding(s).\n")

        # A value the parser reads and json.dumps does not follow is described in a message, not quoted.
        value: list[Any] = []
        for _ in range(1_000_000):
            value = [value]
        self.assertEqual(vhw._as_json(value), "a value nested too deeply to show")

    def test_anything_else_is_one_failing_finding_after_what_was_found(self) -> None:
        orphan = b"unreferenced bytes"
        (self.store / "blobs" / "sha256" / T.sha256_hex(orphan)).write_bytes(orphan)
        wiki = self.render()
        with mock.patch.object(vhw, "read_wiki_from_dir", side_effect=RuntimeError("boom")):
            doc, _err = self.audit(*self.pinned, "--wiki-dir", str(wiki))
        self.assertEqual(
            self.found(doc),
            [("blob-unreferenced", "store", True, {"kind": "blob", "id": "sha256:" + T.sha256_hex(orphan)}),
             ("audit-stopped", "store", True, {"kind": "store", "id": ""})],
        )
        self.assertIn("(RuntimeError: boom, raised at ", doc["findings"][1]["message"])
        self.assertEqual(doc["edition"]["inventory"], self.inv_digest)

        # The same outside the store audit, where nothing was found before it.
        with mock.patch.object(vhw, "audit_hub", side_effect=KeyError("lost")):
            doc, _err = self.audit(*self.pinned)
        self.assertEqual(self.found(doc), [("audit-stopped", "store", True, {"kind": "store", "id": ""})])
        self.assertIsNone(doc["edition"])

        # audit_hub returns it with the other failures instead of raising.
        with mock.patch.object(vhw, "inventory_findings", side_effect=ValueError("odd")):
            errors = vhw.audit_hub(self.store, inventory_digest=self.inv_digest)
        self.assertEqual(len(errors), 2)
        self.assertIn("unreferenced orphan blob", errors[0])
        self.assertIn("ValueError: odd", errors[1])

    def test_text_that_cannot_be_printed_as_it_is(self) -> None:
        # JSON can hold half of a surrogate pair. Here one is in a mutable @id, beside a letter that ASCII lacks.
        graph = b'{"@id": "https://github.com/org/repo/blob/wiki/caf\xc3\xa9-\\ud800.md"}'
        digest = "sha256:" + T.sha256_hex(graph)
        (self.store / "blobs" / "sha256" / digest[7:]).write_bytes(graph)
        T.append_authored(self.store, self.complete_body() | {"content": {"digest": digest, "size": len(graph), "media_type": "application/ld+json"}})

        # In the report the half pair is an escape in plain characters, so any JSON parser reads the document.
        doc, _err = self.audit(*self.pinned)
        self.assertEqual(self.found(doc), [("jsonld-mutable-id", "history", False, {"kind": "blob", "id": digest})])
        message = doc["findings"][0]["message"]
        self.assertTrue(message.endswith("in @id: https://github.com/org/repo/blob/wiki/caf\u00e9-\\ud800.md"), message)
        doc, err = self.audit(*self.bare)
        self.assertEqual(err, f"FAIL: {message}\nAudit failed with 1 finding(s).\n")

        # The text output for a terminal that has neither character: both are escapes, and there is no traceback.
        proc = subprocess.run(
            [sys.executable, str(T.ROOT / "scripts" / "verify_hub_and_wiki.py"), *self.pinned, "--list-history"],
            capture_output=True, env=dict(os.environ, PYTHONIOENCODING="ascii", PYTHONDONTWRITEBYTECODE="1"),
        )
        self.assertEqual((proc.returncode, proc.stderr), (0, b""))
        lines = proc.stdout.decode("ascii").splitlines()
        self.assertEqual(lines[-2], "history: " + message.replace("\u00e9", "\\xe9"))
        self.assertTrue(lines[-1].startswith("PASS: "))

    def test_empty_pin_is_refused_before_anything_is_audited(self) -> None:
        wiki = self.render()
        for empty in ("", "  "):
            with self.subTest(pin=empty):
                out, err = io.StringIO(), io.StringIO()
                with self.assertRaises(SystemExit) as stop, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    vhw.main([*self.bare, "--pin", empty, "--wiki-dir", str(wiki), "--json"])
                self.assertEqual((stop.exception.code, out.getvalue()), (2, ""))
                self.assertIn("--pin was given an empty value", err.getvalue())
                self.assertIn("check that the variable is set", err.getvalue())


class LogAndDisclosureTests(AuditCase):
    """Sequence numbers, the statement that replaced another, and statements that name no file."""

    def test_seq_that_is_not_a_whole_number_is_a_finding_of_its_own(self) -> None:
        second, third = self.at_seq(1), self.at_seq(2)
        invalid = [("statement-seq-invalid", "store", True, self.statement(second))]
        for seq, shown in ((True, "has seq=true"), (False, "has seq=false"), (1.5, "has seq=1.5"), ("1", 'has seq="1"'), (None, "has seq=null")):
            with self.subTest(seq=seq):
                self.rewrite(second, seq=seq)
                doc, _err = self.audit(*self.pinned)
                self.assertEqual(self.found(doc), invalid)
                self.assertEqual(
                    doc["findings"][0]["message"],
                    f"signer {T.SIGNER}: statement {second} {shown}; a sequence number is a whole number of zero or more, written 0, 1, 2 and so on",
                )
        with self.subTest("no seq"):
            st = self.statements()[second]
            del st["seq"]
            (self.log / second).write_text(json.dumps(st), encoding="utf-8")
            doc, _err = self.audit(*self.pinned)
            self.assertEqual(self.found(doc), invalid)
            self.assertIn(f"statement {second} has no seq; ", doc["findings"][0]["message"])
        with self.subTest("a negative number is also out of step with its neighbours"):
            self.rewrite(second, seq=-1)
            doc, _err = self.audit(*self.pinned)
            self.assertEqual(sorted(f["rule"] for f in doc["findings"]), ["log-seq-gap", "log-seq-gap", "statement-seq-invalid"])
        self.rewrite(second, seq=1)

        # `true` is not 1: in the place of seq 2 it is reported once, as what it is, and takes no part
        # in the arithmetic of the gap check (True == 1 in Python, so it would be a gap on both sides).
        self.rewrite(third, seq=True)
        doc, _err = self.audit(*self.pinned)
        self.assertEqual(self.found(doc), [("statement-seq-invalid", "store", True, self.statement(third))])
        self.rewrite(third, seq=2)

        # `false` is not 0: a log whose first statement says so has no root.
        root = self.at_seq(0)
        self.rewrite(root, seq=False)
        doc, _err = self.audit(*self.pinned)
        self.assertEqual(
            sorted(self.found(doc)),
            [("log-root-missing", "store", True, {"kind": "signer", "id": T.SIGNER}),
             ("statement-detached", "store", True, self.statement(root)),
             ("statement-seq-invalid", "store", True, self.statement(root))],
        )

    def test_sequence_gap(self) -> None:
        tip = self.statements()[self.approval]
        self.rewrite(self.approval, seq=tip["seq"] + 4)
        doc, _err = self.audit(*self.pinned)
        self.assertEqual(self.found(doc), [("log-seq-gap", "store", True, self.statement(self.approval))])
        self.assertIn(f"(seq={tip['seq'] + 4}, prev seq={tip['seq'] - 1})", doc["findings"][0]["message"])

    def test_statement_whose_parent_is_not_held(self) -> None:
        parent = self.statements()[self.approval]["prev"]
        (self.log / parent).unlink()
        doc, _err = self.audit(*self.pinned)
        self.assertEqual(self.found(doc), [("statement-detached", "store", True, self.statement(self.approval))])
        self.assertIn(f"missing prev={parent}", doc["findings"][0]["message"])

    def test_replaced_by_names_the_next_statement_not_the_newest(self) -> None:
        """With the next statement named, a reader can tell whether a correction was in place at approval time."""
        first, second = self.at_seq(0), self.at_seq(1)
        complete = self.complete_body()
        incomplete = {k: v for k, v in complete.items() if k != "licence"}
        # Before the approval: an incomplete statement about a selected file (seq 0) and its correction (seq 1).
        self.rewrite(first, body=incomplete)
        self.rewrite(second, body=complete)
        # After the approval the signer signs the same file again, complete.
        third, third_seq = T.append_authored(self.store, complete)
        report = T.collection_report(self.store)
        report["resource_view"]["editions"] = [
            {"edition": T.EDITION_ID, "state": "edition", "approvals": [{"statement": self.approval, "signer": T.SIGNER, "counted": "counted"}]}
        ]
        self.write_report(report)

        doc, _err = self.audit(*self.pinned)
        self.assertEqual(doc["counts"]["by_scope"], {"store": 0, "edition": 0, "history": 1, "wiki": 0})
        finding = doc["findings"][0]
        self.assertEqual((finding["object"], finding["seq"], finding["reason"]), (self.statement(first), 0, "replaced"))
        self.assertEqual(finding["replaced_by"], {"statement": second, "seq": 1})
        approved_at = doc["edition"]["approvals"][0]["seq"]
        # The documented rule now answers yes: the finding and its correction both precede the approval,
        # although the newest statement about the file was signed after it.
        self.assertLess(finding["seq"], approved_at)
        self.assertLess(finding["replaced_by"]["seq"], approved_at)
        self.assertGreater(third_seq, approved_at)

        # A later incomplete statement did not exist when the edition was approved: its own seq says so,
        # and each replaced statement names the one that followed it.
        fourth, fourth_seq = T.append_authored(self.store, incomplete)
        fifth, fifth_seq = T.append_authored(self.store, complete)
        doc, _err = self.audit(*self.pinned)
        by_id = {f["object"]["id"]: f for f in doc["findings"]}
        self.assertEqual(set(by_id), {first, fourth})
        self.assertEqual(by_id[first]["replaced_by"], {"statement": second, "seq": 1})
        self.assertEqual(by_id[fourth]["replaced_by"], {"statement": fifth, "seq": fifth_seq})
        self.assertGreater(by_id[fourth]["seq"], approved_at)
        self.assertNotIn(third, json.dumps(doc["findings"]))

    def test_authored_statement_that_names_no_file_is_the_stores(self) -> None:
        complete = self.complete_body()
        no_licence = {k: v for k, v in complete.items() if k != "licence"}
        digest = complete["content"]["digest"]
        licence = ["authored-licence-undeclared"]
        everything = ["authored-type-missing", "authored-licence-undeclared", "authored-availability-undeclared"]
        for name, body, why, also in (
            ("no digest", no_licence | {"content": {"size": 1, "media_type": "text/markdown"}}, "body.content has no digest", licence),
            ("upper-case digest", no_licence | {"content": complete["content"] | {"digest": "sha256:" + digest[7:].upper()}}, "not sha256:<64 lower-case hex>", licence),
            ("another algorithm", no_licence | {"content": complete["content"] | {"digest": "sha512:" + digest[7:]}}, "not sha256:<64 lower-case hex>", licence),
            ("no content", {k: v for k, v in no_licence.items() if k != "content"}, "its body has no content", licence),
            ("body is null", None, "it has no body", everything),
        ):
            with self.subTest(name):
                sid, seq = T.append_authored(self.store, body)
                doc, _err = self.audit(*self.pinned)
                # Not history with reason not-selected: no edition could select a file the statement does not name.
                self.assertEqual(
                    self.found(doc),
                    [(rule, "store", True, self.statement(sid)) for rule in ["authored-content-unreadable", *also]],
                )
                first = doc["findings"][0]
                self.assertTrue(first["message"].startswith(f"authored statement {sid} names no file the audit can look up: "))
                self.assertIn(why, first["message"])
                self.assertEqual((first["signer"], first["seq"]), (T.SIGNER, seq))
                self.assertTrue(all("reason" not in f and "content" not in f for f in doc["findings"]))
                (self.log / sid).unlink()


class RuleCoverageTests(AuditCase):
    """One test for each check that a deliberate one-line break used to get past the suite."""

    def test_blob_whose_bytes_do_not_hash_to_its_name(self) -> None:
        name = T.sha256_hex((self.staging / "README.md").read_bytes())
        tampered = b"X" + (self.staging / "README.md").read_bytes()[1:]
        (self.store / "blobs" / "sha256" / name).write_bytes(tampered)
        doc, _err = self.audit(*self.bare)
        self.assertEqual(self.found(doc), [("blob-hash-mismatch", "store", True, {"kind": "blob", "id": f"sha256:{name}"})])
        self.assertEqual(doc["findings"][0]["actual"], "sha256:" + T.sha256_hex(tampered))

    def test_jsonld_blob_with_mutable_wiki_identifiers(self) -> None:
        graph = json.dumps(
            {"@graph": [{"@id": "https://github.com/org/repo/blob/wiki-001/concepts/a.md"},
                        {"@id": "urn:rc:yukon:demo:concept:b", "rc:sameAs": {"@id": "https://github.com/org/repo/blob/wiki/b.md"}},
                        {"@id": "https://github.com/org/repo/tree/main/b.md"}]}
        ).encode("utf-8")
        digest = "sha256:" + T.sha256_hex(graph)
        (self.store / "blobs" / "sha256" / digest[7:]).write_bytes(graph)
        T.append_authored(self.store, self.complete_body() | {"content": {"digest": digest, "size": len(graph), "media_type": "application/ld+json"}})

        # Without a chosen edition it is the store's and fails.
        doc, _err = self.audit(*self.bare)
        self.assertEqual(self.found(doc), [("jsonld-mutable-id", "store", True, {"kind": "blob", "id": digest})])
        self.assertEqual(doc["findings"][0]["count"], 2)
        self.assertIn("first: blob " + digest[7:19], doc["findings"][0]["message"])
        # The edition does not select the blob, so with a pin it is history.
        doc, _err = self.audit(*self.pinned)
        self.assertEqual(self.found(doc), [("jsonld-mutable-id", "history", False, {"kind": "blob", "id": digest})])
        self.assertEqual((doc["findings"][0]["count"], doc["findings"][0]["reason"]), (2, "not-selected"))

    def test_file_missing_from_the_reading_copy(self) -> None:
        wiki = self.render()
        (wiki / "README.md").unlink()
        doc, _err = self.audit(*self.pinned, "--wiki-dir", str(wiki))
        self.assertEqual(self.found(doc), [("wiki-file-missing", "wiki", True, {"kind": "path", "id": "README.md"})])
        self.assertEqual(doc["findings"][0]["expected"], "sha256:" + T.sha256_hex((self.staging / "README.md").read_bytes()))

    def test_inventory_row_whose_blob_is_not_held(self) -> None:
        content = "sha256:" + T.sha256_hex((self.staging / "README.md").read_bytes())
        (self.store / "blobs" / "sha256" / content[7:]).unlink()
        doc, _err = self.audit(*self.pinned)
        self.assertEqual(self.found(doc), [("inventory-file-not-held", "edition", True, {"kind": "blob", "id": content})])
        self.assertEqual(doc["findings"][0]["path"], "README.md")

    def test_list_history_prints_each_history_finding(self) -> None:
        complete = self.complete_body()
        incomplete = {k: v for k, v in complete.items() if k != "licence"}
        T.append_authored(self.store, incomplete)
        T.append_authored(self.store, {k: v for k, v in incomplete.items() if k != "type"})
        T.append_authored(self.store, complete)
        doc, _err = self.audit(*self.pinned)
        messages = [f["message"] for f in doc["findings"]]
        self.assertEqual((doc["result"], doc["counts"]["by_scope"]["history"], len(messages)), ("pass", 3, 3))
        summary = "history: 3 finding(s) about statements or files outside the chosen edition (not counted as failures; --strict-history counts them, --list-history prints them)"

        _rc, out, _err = T.run_audit(*self.pinned)
        self.assertEqual([line for line in out.splitlines() if line.startswith("history: ")], [summary])
        _rc, out, _err = T.run_audit(*self.pinned, "--list-history")
        self.assertEqual([line for line in out.splitlines() if line.startswith("history: ")], [summary, *(f"history: {m}" for m in messages)])

    def test_edition_nobody_named_is_labelled_as_such(self) -> None:
        wiki = self.render()
        doc, _err = self.audit(*self.bare, "--wiki-dir", str(wiki))
        self.assertEqual((doc["result"], doc["findings"]), ("pass", []))
        self.assertEqual(
            doc["edition"],
            {"collection": None, "edition": None, "inventory": self.inv_digest, "chosen_by": "highest-seq-on-disk",
             "files": doc["edition"]["files"], "approvals": []},
        )
        _rc, out, _err = T.run_audit(*self.bare, "--wiki-dir", str(wiki))
        self.assertIn(f"WARNING: inventory {self.inv_digest} was picked from the highest-numbered edition statement on disk", out.splitlines()[1])

    def test_unreadable_pin_prints_the_same_fail_line_in_both_formats(self) -> None:
        bad = self.root / "bad-report.json"
        bad.write_text(json.dumps({"exit": 1, "resource_view": {}}), encoding="utf-8")
        doc, err = self.audit(*self.bare, "--pin-report", str(bad))  # audit() compares stderr with and without --json
        self.assertEqual(self.found(doc), [("pin-unreadable", "edition", True, {"kind": "report", "id": "bad-report.json"})])
        self.assertEqual(err, "FAIL: the commons report records exit 1, not 0\nAudit failed with 1 finding(s).\n")
        self.assertEqual((doc["edition"], doc["checked"]), (None, []))

    def test_approvals_listed_only_under_the_pinned_edition(self) -> None:
        members = [
            {"by": "content", "member": m["content"], "member_role": m["role"], "state": "ok"} for m in T.edition_members(self.store)
        ]
        membership = {"count": len(members), "endorsed": len(members), "members": members}
        withdrawn, counted = "5" * 64, self.approval
        report = {
            "exit": 0,
            "resource_view": {"resource": T.COLLECTION_ID, "type": "collection", "current": "c" * 64},
            "pinned_edition": {
                "state": "edition", "edition": T.EDITION_ID, "membership": membership,
                "approvals": [
                    {"statement": withdrawn, "signer": T.SIGNER, "counted": "not counted"},
                    {"statement": counted, "signer": T.SIGNER, "counted": "counted"},
                ],
            },
        }
        selection = hi.selection_from_report(report)
        self.assertEqual(
            selection.approvals,
            [{"statement": withdrawn, "signer": T.SIGNER, "counted": "not counted"},
             {"statement": counted, "signer": T.SIGNER, "counted": "counted"}],
        )
        self.write_report(report)
        doc, _err = self.audit(*self.pinned)
        self.assertEqual(
            doc["edition"]["approvals"],
            [{"statement": withdrawn, "signer": T.SIGNER, "seq": None, "counted": "not counted"},
             {"statement": counted, "signer": T.SIGNER, "seq": self.statements()[counted]["seq"], "counted": "counted"}],
        )


class PatternTests(unittest.TestCase):
    def test_a_digest_or_id_with_a_line_feed_after_it_is_not_one(self) -> None:
        """`$` also matches before a last line feed: such a value reached fields the report schema constrains."""
        hexes = "0123456789abcdef" * 4
        for pattern, value in (
            (hi.HEX64_RE, hexes),
            (hi.DIGEST_RE, "sha256:" + hexes),
            (T.bes.HEX64_RE, hexes),
            (T.bes.DIGEST_RE, "sha256:" + hexes),
        ):
            self.assertTrue(pattern.match(value), pattern.pattern)
            self.assertIsNone(pattern.match(value + "\n"), pattern.pattern)
        self.assertTrue(vhw._is_statement_id(hexes))
        self.assertFalse(vhw._is_statement_id(hexes + "\n"))


class ReportSchemaTests(unittest.TestCase):
    """The schema names every rule and refuses a report that breaks the documented meaning."""

    def setUp(self) -> None:
        self.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.finding = self.schema["properties"]["findings"]["items"]

    def test_rule_enum_is_the_list_of_rules_the_scripts_can_emit(self) -> None:
        listed = self.finding["properties"]["rule"]["enum"]
        self.assertEqual(listed, sorted(set(listed)), "the enum is kept sorted and without repeats")
        written, passed_on = emitted_rules()
        self.assertEqual(sorted(written), listed)
        # A rule that reaches a finding through a variable cannot be read from the source. Five places hand
        # one on: _Audit.add and _Audit.defer (to _finding), the `disclosure` helper (to audit.defer), and the
        # loops over the inventory rules and over the rules of the data files and the negative results, whose
        # names are collected from hub_inventory.py, hub_data.py and hub_negatives.py above. A sixth place
        # needs its rule names added to this test's reading of the source.
        self.assertEqual(
            sorted(passed_on), ["_finding(rule)", "_finding(rule)", "audit.add(rule)", "audit.add(rule)", "audit.defer(rule)"]
        )

    def test_schema_refuses_a_report_that_breaks_the_documented_meaning(self) -> None:
        one, two = "1" * 64, "2" * 64
        replaced = {
            "rule": "authored-licence-undeclared", "scope": "history", "fails": False, "object": {"kind": "statement", "id": one},
            "message": "m", "signer": T.SIGNER, "seq": 3, "content": "sha256:" + "3" * 64,
            "reason": "replaced", "replaced_by": {"statement": two, "seq": 4},
        }
        unselected = {
            "rule": "jsonld-mutable-id", "scope": "history", "fails": False, "object": {"kind": "blob", "id": "sha256:" + "4" * 64},
            "message": "m", "count": 2, "reason": "not-selected",
        }
        orphan = {"rule": "blob-unreferenced", "scope": "store", "fails": True, "object": {"kind": "blob", "id": "sha256:" + "5" * 64}, "message": "m"}
        base = vhw.audit_report([replaced, unselected, orphan], ["store: 1 blobs re-hashed"], None, False)
        self.assertEqual(T.schema_errors(self.schema, base), [])
        strict = vhw.audit_report([replaced | {"fails": True}, unselected | {"fails": True}, orphan], [], None, True)
        self.assertEqual(T.schema_errors(self.schema, strict), [])

        def refused(name: str, index: int, change: Any) -> None:
            doc = copy.deepcopy(base)
            change(doc["findings"][index])
            self.assertTrue(T.schema_errors(self.schema, doc), f"the schema accepts {name}")

        refused("a history finding without a reason", 1, lambda f: f.pop("reason"))
        refused("reason `replaced` without replaced_by", 0, lambda f: f.pop("replaced_by"))
        for scope in ("store", "edition", "wiki"):
            refused(f"a {scope} finding that does not fail", 2, lambda f, scope=scope: f.update(scope=scope, fails=False))
        refused("a rule the scripts do not have", 2, lambda f: f.update(rule="no-such-rule"))
        refused("a key the schema does not define", 2, lambda f: f.update(note="x"))
        refused("a finding without `fails`", 2, lambda f: f.pop("fails"))
        refused("a finding without `rule`", 2, lambda f: f.pop("rule"))
        refused("a scope the schema does not define", 2, lambda f: f.update(scope="other"))
        refused("an object kind the schema does not define", 2, lambda f: f["object"].update(kind="thing"))
        refused("replaced_by that is not a statement ID", 0, lambda f: f["replaced_by"].update(statement="xyz"))
        refused("a sequence number below zero", 0, lambda f: f.update(seq=-1))
        refused("a sequence number that is `true`", 0, lambda f: f.update(seq=True))


if __name__ == "__main__":
    unittest.main()

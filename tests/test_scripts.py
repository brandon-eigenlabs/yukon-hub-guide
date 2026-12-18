#!/usr/bin/env python3
"""Unit tests for build_edition_staging.py, render_wiki_tree.py, and verify_hub_and_wiki.py."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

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
licence: CC-BY-4.0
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
licence: CC-BY-4.0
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
licence: CC-BY-4.0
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
                "licence": "CC0-1.0",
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
                          "--out-drafts", str(root / "d2")]), 0
            )

            # The generated script runs under macOS's bash 3.2 (no bare empty-array expansion
            # under `set -u`), keeps receipts, and dry-runs the edition before signing anything.
            script = (root / "d1" / "publish-commands.sh").read_text(encoding="utf-8")
            self.assertNotIn('"${ACTOR_ARGS[@]}" --', script.replace('${ACTOR_ARGS[@]+"${ACTOR_ARGS[@]}"}', ""))
            self.assertIn('${ACTOR_ARGS[@]+"${ACTOR_ARGS[@]}"}', script)
            self.assertIn("run_step edition ", script)
            self.assertLess(script.index("--dry-run"), script.index("run_step authored-0001"))
            import shutil
            import subprocess
            bash = shutil.which("bash")
            if bash:
                self.assertEqual(subprocess.run([bash, "-n", str(root / "d1" / "publish-commands.sh")]).returncode, 0)

            # Licence and redistribution are the hub owner's decision, passed in.
            s3 = root / "s3"
            populate_minimal_staging(s3)
            self.assertEqual(
                bes.main(["--staging-dir", str(s3), *base, "--licence-prose", "NOASSERTION", "--licence-data", "NOASSERTION",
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

            # 2. Integer > 2^53 - 1
            s2 = root / "s2"
            populate_minimal_staging(s2)
            write_text(s2 / "data" / "frontier.json", json.dumps({"W": 2**64}) + "\n")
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


if __name__ == "__main__":
    unittest.main()

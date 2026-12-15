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


class YukonHubScriptsTests(unittest.TestCase):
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

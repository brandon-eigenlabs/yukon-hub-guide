"""A file its contributor signed is taken as it is: the hub signs no `authored` statement for it (docs/03 §4.4, Credit).

The shared helpers are test_scripts's, imported as a module so that its test classes run once.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from typing import Any

import test_scripts as T

CONTRIBUTOR = "ed25519:" + ("2" * 64)
PAGE = "concepts/contributed-route.md"
PAGE_TEXT = """---
id: contributed-route
title: "A Contributed Route"
role: concept
status: verified
---

# A Contributed Route

Measured by a contributor, and signed with their own key.
"""
INVENTORY_SCHEMA = json.loads((T.ROOT / "schemas" / "inventory.schema.json").read_text(encoding="utf-8"))


def write_statement(
    store: Path,
    signer: str,
    kind: str,
    body: dict[str, Any],
    name: str | None = None,
    *,
    after: str | None = "tip",
    seq: int | None = None,
    merges: list[str] | None = None,
) -> str:
    """Add a statement to `signer`'s log in the store, as a merged pull request or the hub's own push leaves it.

    It follows `after`: by default the statement with the highest seq in that log, none for the first one. Its seq
    is the next one unless `seq` is given. Returns its ID: the name of its file, the hash of its bytes unless `name`
    is given.
    """
    T.write_text(store / "rc-store", '{"layout":"rc-store/1"}\n')
    log = store / "statements" / signer.replace(":", "-", 1)
    log.mkdir(parents=True, exist_ok=True)
    held = {p.name: json.loads(p.read_bytes())["seq"] for p in log.iterdir()}
    if after == "tip":
        after = max(held, key=lambda sid: (held[sid], sid)) if held else None
    st: dict[str, Any] = {
        "rc": "rc/1", "alg": "ed25519" if signer.startswith("ed25519:") else "eip191-secp256k1", "signer": signer,
        "seq": seq if seq is not None else (0 if after is None else held[after] + 1), "prev": after,
        "ts": "2026-12-15T00:01:00Z", "kind": kind, "body": body, "sig": "0" * 128,
    }
    if merges:
        st["merges"] = merges
    raw = json.dumps(st, sort_keys=True, separators=(",", ":")).encode("utf-8")
    sid = name or T.sha256_hex(raw)
    (log / sid).write_bytes(raw)
    return sid


def hub_genesis(store: Path, controllers: list[Any] | None = None) -> None:
    """The collection's genesis, signed by the hub's key as Step 3 leaves it in the store: it names the hub's keys."""
    write_statement(
        store, T.SIGNER, "genesis",
        {"type": "collection", "name": "demo", "controllers": controllers or [T.SIGNER], "rule": {"any_one": True}},
        name=T.COLLECTION_ID,
    )


def merged_contribution(
    store: Path,
    data: bytes,
    signer: str = CONTRIBUTOR,
    *,
    after: str | None = "tip",
    seq: int | None = None,
    merges: list[str] | None = None,
    **body: Any,
) -> str:
    """Put `data` and its signer's `authored` statement in the store, as a merged pull request does.

    Returns the statement's ID. `body` replaces fields of the statement's body; the rest go to write_statement.
    """
    bhex = T.sha256_hex(data)
    blobs = store / "blobs" / "sha256"
    blobs.mkdir(parents=True, exist_ok=True)
    (blobs / bhex).write_bytes(data)
    fields: dict[str, Any] = {
        "type": "synthesis",
        "licence": "CC-BY-SA-4.0",
        "availability": {"obtainable": True, "redistribution": "permitted"},
        "content": {"digest": f"sha256:{bhex}", "size": len(data), "media_type": "text/markdown"},
    }
    fields.update(body)
    return write_statement(store, signer, "authored", fields, after=after, seq=seq, merges=merges)


class ContributedFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.staging, self.store = self.root / "staging", self.root / "store"
        T.populate_minimal_staging(self.staging)
        T.write_text(self.staging / PAGE, PAGE_TEXT)
        self.data = (self.staging / PAGE).read_bytes()
        self.digest = "sha256:" + T.sha256_hex(self.data)
        hub_genesis(self.store)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def build(self, name: str, *extra: str, tag: str = "edition-001") -> tuple[int, str]:
        # These synthetic stores have no real approvals. Real predecessor checks run in integration tests.
        with mock.patch.object(T.bes, "verify_predecessor"):
            return T.run_builder(self.staging, self.root / name, *extra, tag=tag)

    def plan(self, name: str) -> dict[str, Any]:
        return json.loads((self.root / name / "publish-plan.json").read_text(encoding="utf-8"))

    def row(self, path: str = PAGE) -> dict[str, Any]:
        inventory = json.loads((self.staging / "inventory.json").read_text(encoding="utf-8"))
        self.assertEqual(T.schema_errors(INVENTORY_SCHEMA, inventory), [])
        return next(r for r in inventory["files"] if r["path"] == path)

    def refused(self, name: str, *extra: str, tag: str = "edition-001") -> str:
        """Build, check that the build stops with nothing written, and return what it said."""
        rc, err = self.build(name, *extra, tag=tag)
        self.assertEqual(rc, 1, err)
        self.assertFalse((self.root / name / "publish-plan.json").exists())
        return err

    def first_edition(self) -> tuple[str, tuple[str, ...]]:
        """Edition 001 takes the contribution. Returns its statement's ID and the options of the build after it."""
        sid = merged_contribution(self.store, self.data)
        rc, err = self.build("edition-001", "--contributed", PAGE, "--store", str(self.store))
        self.assertEqual(rc, 0, err)
        prev = self.root / "prev-inventory.json"
        prev.write_bytes((self.staging / "inventory.json").read_bytes())
        return sid, ("--prev-edition", "d" * 64, "--prev-inventory", str(prev), "--store", str(self.store))

    def test_the_edition_takes_it_under_its_contributors_statement(self) -> None:
        sid = merged_contribution(self.store, self.data)
        rc, err = self.build("drafts", "--contributed", PAGE, "--store", str(self.store))
        self.assertEqual(rc, 0, err)
        plan, drafts = self.plan("drafts"), self.root / "drafts"
        self.assertEqual(
            plan["contributed"],
            [{"path": PAGE, "content": self.digest, "author": CONTRIBUTOR, "statement": sid, "unchanged": False}],
        )
        self.assertNotIn(PAGE, [item["path"] for item in plan["publish_blobs"]])

        # The inventory row carries the contributor's terms, not the hub's default licence.
        row = self.row()
        self.assertEqual(
            (row["author"], row["licence"], row["type"], row["media_type"], row["content"]),
            (CONTRIBUTOR, "CC-BY-SA-4.0", "synthesis", "text/markdown", self.digest),
        )
        inventory = json.loads((self.staging / "inventory.json").read_text(encoding="utf-8"))
        self.assertEqual([r["path"] for r in inventory["files"] if "author" in r], [PAGE])

        # The edition lists it and the hub annotates it, but the script signs no `authored` statement for it.
        edition = json.loads((drafts / "edition.json").read_text(encoding="utf-8"))
        self.assertIn({"content": self.digest, "role": "concept"}, edition["body"]["contents"]["members"])
        self.assertIn(PAGE, T.read_drafts(drafts))
        script = (drafts / "publish-commands.sh").read_text(encoding="utf-8")
        commands = "".join(line for line in script.splitlines(keepends=True) if not line.lstrip().startswith("#"))
        # It is named once, in the files whose bytes the store has to hold once the edition is signed.
        start = commands.index("LISTED=(\n")
        listed = commands[start : commands.index("\n)\n", start)]
        self.assertIn(f"  {self.digest} {PAGE}\n", listed)
        self.assertNotIn(PAGE, commands.replace(listed, ""))
        self.assertIn(f'#   "{PAGE}" by "{CONTRIBUTOR}"', script)

        # The store the hub then holds: the contributor's merged statement beside the hub's own. The wiki
        # renders the file from it byte for byte, and the auditor has nothing to report.
        published = self.root / "published"
        merged_contribution(published, self.data)
        inv_digest = T.populate_synthetic_store(published, self.staging, drafts)
        wiki = self.root / "wiki"
        rc = T.rwt.main(["--store", str(published), "--inventory-digest", inv_digest, "--out", str(wiki), "--clean"])
        self.assertEqual(rc, 0)
        self.assertEqual((wiki / PAGE).read_bytes(), self.data)
        self.assertEqual(T.vhw.audit_hub(published, inventory_digest=inv_digest, wiki_dir=wiki), [])

    def test_it_is_refused_unless_one_other_signer_claims_it_openly(self) -> None:
        # Before anything is read or written.
        rc, err = self.build("no-store", "--contributed", PAGE)
        self.assertEqual(rc, 2, err)
        self.assertIn("--contributed needs --store", err)
        rc, err = self.build("not-a-store", "--contributed", PAGE, "--store", str(self.staging))
        self.assertEqual(rc, 2, err)
        self.assertIn("holds no rc-store file", err)
        merged_contribution(self.root / "another-hub", self.data)
        rc, err = self.build("another-hub", "--contributed", PAGE, "--store", str(self.root / "another-hub"))
        self.assertEqual(rc, 2, err)
        self.assertIn("does not hold the genesis statement of the collection", err)

        def refused_by(case: str, path: str = PAGE) -> str:
            hub_genesis(self.root / case)
            return self.refused("drafts-" + case, "--contributed", path, "--store", str(self.root / case))

        self.assertIn("holds no `authored` statement for its bytes", refused_by("empty"))
        merged_contribution(self.root / "edited", self.data + b"\nA line the curator added.\n")
        self.assertIn("holds no `authored` statement for its bytes", refused_by("edited"))
        merged_contribution(self.root / "elsewhere", self.data)
        self.assertIn("no such file in the staging directory", refused_by("elsewhere", "concepts/not-staged.md"))

        merged_contribution(self.root / "twice", self.data)
        merged_contribution(self.root / "twice", self.data, signer=T.SIGNER)
        err = refused_by("twice")
        self.assertIn("2 signers claim its bytes", err)
        self.assertIn("one of them this hub's own key", err)
        self.assertIn("`contested`", err)
        merged_contribution(self.root / "ours", self.data, signer=T.SIGNER)
        self.assertIn("is this hub's own", refused_by("ours"))

        for case, body, said in (
            ("unlicensed", {"licence": "NOASSERTION"}, "its licence is"),
            ("one-letter", {"licence": "X"}, "its licence is"),
            ("restricted", {"availability": {"obtainable": True, "redistribution": "restricted"}}, "its availability is"),
            ("unobtainable", {"availability": {"obtainable": False, "redistribution": "permitted"}}, "its availability is"),
            ("untyped", {"type": "observation"}, "its type is"),
        ):
            merged_contribution(self.root / case, self.data, **body)
            self.assertIn(said, refused_by(case))
        merged_contribution(self.root / "unheld", self.data)
        (self.root / "unheld" / "blobs" / "sha256" / T.sha256_hex(self.data)).unlink()
        self.assertIn("does not hold its bytes", refused_by("unheld"))

        # The contributor's latest statement counts, and a retraction recalls the file.
        merged_contribution(self.root / "amended", self.data)
        merged_contribution(self.root / "amended", self.data, licence="NOASSERTION")
        self.assertIn("its licence is", refused_by("amended"))
        sid = merged_contribution(self.root / "retracted", self.data)
        write_statement(self.root / "retracted", CONTRIBUTOR, "retracts", {"of": sid})
        self.assertIn("retracted their `authored` statement", refused_by("retracted"))
        sid = merged_contribution(self.root / "uncertain", self.data)
        write_statement(self.root / "uncertain", CONTRIBUTOR, "retracts", {"of": sid}, seq=99)
        self.assertIn("detached `retracts`", refused_by("uncertain"))

        # Their log as commons reads it: each branch of a fork has a current statement, and branches that give
        # the file different terms make them `contested`; a statement that does not chain counts for nothing; a
        # key revocation or rotation changes which statements count.
        base = merged_contribution(self.root / "forked", self.data)
        merged_contribution(self.root / "forked", self.data, licence="NOASSERTION")
        merged_contribution(self.root / "forked", self.data, licence="CC0-1.0", after=base)
        self.assertIn("log forks, and its branches give these bytes different terms", refused_by("forked"))
        apart = self.root / "branches"
        base = write_statement(apart, CONTRIBUTOR, "describes", {"note": "the start of their log"})
        merged_contribution(apart, self.data, licence="NOASSERTION", after=base)
        other = write_statement(apart, CONTRIBUTOR, "describes", {"note": "a second line from the same point"}, after=base)
        merged_contribution(apart, self.data, after=other)
        self.assertIn("log forks", refused_by("branches"))
        merged_contribution(self.root / "detached", self.data, after="e" * 64, seq=4)
        self.assertIn("does not chain to the start of their log", refused_by("detached"))
        merged_contribution(self.root / "revoked", self.data)
        write_statement(self.root / "revoked", CONTRIBUTOR, "revoke_key", {"reason": "key_compromise"})
        self.assertIn("`revoke_key` or `rotate_key`", refused_by("revoked"))

        # The same bytes at a second path are not signed by the hub either: they need --contributed too.
        copy = "leads/contributed-route.md"
        T.write_text(self.staging / copy, PAGE_TEXT)
        merged_contribution(self.root / "copied", self.data)
        self.assertIn(f"{copy}: its bytes ({self.digest}) carry an `authored` statement by {CONTRIBUTOR}", refused_by("copied"))
        (self.staging / copy).unlink()

        # The file cannot be edited, so frontmatter that names other terms stops the build.
        T.write_text(self.staging / PAGE, PAGE_TEXT.replace("status: verified\n", "status: verified\nlicence: CC-BY-4.0\n"))
        merged_contribution(self.root / "other-terms", (self.staging / PAGE).read_bytes())
        self.assertIn("its frontmatter says `licence: CC-BY-4.0`", refused_by("other-terms"))

    def test_its_contributors_current_terms_and_either_key_type_are_taken(self) -> None:
        # A later statement of the contributor's replaces their earlier terms.
        merged_contribution(self.store, self.data, licence="NOASSERTION")
        sid = merged_contribution(self.store, self.data, licence="CC0-1.0")
        rc, err = self.build("amended", "--contributed", PAGE, "--store", str(self.store))
        self.assertEqual(rc, 0, err)
        self.assertEqual([(c["statement"], c["author"]) for c in self.plan("amended")["contributed"]], [(sid, CONTRIBUTOR)])
        self.assertEqual(self.row()["licence"], "CC0-1.0")

        # A fork they settle with a statement that names the other branch in `merges`, and one whose branches
        # give the same terms.
        settled = self.root / "settled"
        hub_genesis(settled)
        base = merged_contribution(settled, self.data)
        tip = merged_contribution(settled, self.data, licence="NOASSERTION")
        other = merged_contribution(settled, self.data, licence="CC-BY-4.0", after=base)
        sid = merged_contribution(settled, self.data, licence="CC0-1.0", after=tip, merges=[other])
        rc, err = self.build("settled", "--contributed", PAGE, "--store", str(settled))
        self.assertEqual(rc, 0, err)
        self.assertEqual([c["statement"] for c in self.plan("settled")["contributed"]], [sid])
        self.assertEqual(self.row()["licence"], "CC0-1.0")
        agreeing = self.root / "agreeing"
        hub_genesis(agreeing)
        base = merged_contribution(agreeing, self.data)
        one = merged_contribution(agreeing, self.data, after=base)
        two = merged_contribution(agreeing, self.data, after=base, description="The same terms, signed again.")
        rc, err = self.build("agreeing", "--contributed", PAGE, "--store", str(agreeing))
        self.assertEqual(rc, 0, err)
        self.assertEqual([c["statement"] for c in self.plan("agreeing")["contributed"]], [max(one, two)])
        self.assertEqual(self.row()["licence"], "CC-BY-SA-4.0")

        # A contributor who signs with an eip191-secp256k1 key is credited by its address.
        eth, store = "0x" + "3" * 40, self.root / "eth-store"
        hub_genesis(store)
        merged_contribution(store, self.data, signer=eth)
        rc, err = self.build("eth", "--contributed", PAGE, "--store", str(store))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.row()["author"], eth)

    def test_a_contribution_stays_its_contributors_in_later_editions(self) -> None:
        sid, after = self.first_edition()

        # The previous inventory names a contribution, so the next build needs the store to check it again.
        rc, err = self.build("no-store", *after[:-2], tag="edition-002")
        self.assertEqual(rc, 2, err)
        self.assertIn("lists 1 file(s) that contributors signed", err)

        # No --contributed: the previous inventory says whose bytes these are, and the store still agrees.
        rc, err = self.build("edition-002", *after, tag="edition-002")
        self.assertEqual(rc, 0, err)
        plan = self.plan("edition-002")
        self.assertEqual(
            [(c["path"], c["author"], c["statement"], c["unchanged"]) for c in plan["contributed"]],
            [(PAGE, CONTRIBUTOR, sid, True)],
        )
        self.assertNotIn(PAGE, [item["path"] for item in plan["publish_blobs"]] + plan["skipped_unchanged"])
        self.assertEqual((self.row()["author"], self.row()["licence"]), (CONTRIBUTOR, "CC-BY-SA-4.0"))

        # Moved to another path, or copied to a second one, it is found by its bytes.
        moved = "concepts/route.md"
        (self.staging / PAGE).rename(self.staging / moved)
        rc, err = self.build("edition-moved", *after, tag="edition-002")
        self.assertEqual(rc, 0, err)
        plan = self.plan("edition-moved")
        self.assertEqual([(c["path"], c["unchanged"]) for c in plan["contributed"]], [(moved, False)])
        self.assertNotIn(moved, [item["path"] for item in plan["publish_blobs"]])
        self.assertEqual(self.row(moved)["author"], CONTRIBUTOR)
        (self.staging / moved).rename(self.staging / PAGE)
        copy = "leads/contributed-route.md"
        T.write_text(self.staging / copy, PAGE_TEXT)
        rc, err = self.build("edition-copied", *after, tag="edition-002")
        self.assertEqual(rc, 0, err)
        self.assertEqual(sorted(c["path"] for c in self.plan("edition-copied")["contributed"]), [PAGE, copy])
        (self.staging / copy).unlink()

        # A previous inventory whose row does not say whose file it is cannot be carried over.
        bad = json.loads(Path(after[3]).read_text(encoding="utf-8"))
        next(r for r in bad["files"] if r["path"] == PAGE)["author"] = "a contributor"
        bad_prev = self.root / "bad-prev-inventory.json"
        bad_prev.write_text(json.dumps(bad), encoding="utf-8")
        rc, err = self.build(
            "edition-bad", "--prev-edition", "d" * 64, "--prev-inventory", str(bad_prev), "--store", str(self.store),
            tag="edition-bad",
        )
        self.assertEqual(rc, 2, err)
        self.assertIn('has an "author"', err)

    def test_new_terms_new_bytes_and_a_retraction_are_checked_against_the_store(self) -> None:
        sid, after = self.first_edition()

        def store_after_edition(name: str) -> Path:
            copy = self.root / name
            shutil.copytree(self.store, copy)
            return copy

        # The contributor amends their statement to terms the hub cannot serve, or retracts it: the build stops.
        amended = store_after_edition("amended-store")
        merged_contribution(amended, self.data, licence="NOASSERTION")
        err = self.refused("amended", *after[:-1], str(amended), tag="edition-002")
        self.assertIn(f"{PAGE} (a contribution in the previous edition)", err)
        self.assertIn("its licence is", err)
        retracted = store_after_edition("retracted-store")
        write_statement(retracted, CONTRIBUTOR, "retracts", {"of": sid})
        err = self.refused("retracted", *after[:-1], str(retracted), tag="edition-002")
        self.assertIn("retracted their `authored` statement", err)

        # The contributor's second version at the same path: the hub does not sign it, and takes it as they
        # signed it only when the curator asks.
        T.write_text(self.staging / PAGE, PAGE_TEXT.replace("their own key.", "their own key. A second version."))
        v2_store = store_after_edition("v2-store")
        v2_sid = merged_contribution(v2_store, (self.staging / PAGE).read_bytes())
        v2_after = (*after[:-1], str(v2_store))
        err = self.refused("v2", *v2_after, tag="edition-002")
        self.assertIn(f"carry an `authored` statement by {CONTRIBUTOR}", err)
        self.assertIn(f"Pass --contributed {PAGE}", err)
        rc, err = self.build("v2-taken", *v2_after, "--contributed", PAGE, tag="edition-002")
        self.assertEqual(rc, 0, err)
        plan = self.plan("v2-taken")
        self.assertEqual([(c["statement"], c["unchanged"]) for c in plan["contributed"]], [(v2_sid, False)])
        self.assertNotIn(PAGE, [item["path"] for item in plan["publish_blobs"]])

        # Bytes no key has signed at that path are the hub's own page, signed by the hub and superseding the
        # contribution.
        T.write_text(self.staging / PAGE, PAGE_TEXT.replace("Measured by a contributor", "Rewritten in the hub's words"))
        rc, err = self.build("rewritten", *after, tag="edition-002")
        self.assertEqual(rc, 0, err)
        plan = self.plan("rewritten")
        self.assertEqual(plan["contributed"], [])
        page = next(item for item in plan["publish_blobs"] if item["path"] == PAGE)
        self.assertEqual((page["licence"], page["supersedes"]), ("NOASSERTION", self.digest))
        self.assertNotIn("author", page)

    def test_the_hub_signs_its_own_bytes_again_and_never_anyone_elses(self) -> None:
        # The hub's own page, signed in the store by the genesis's signer and by a key its controllers name, moves:
        # the hub signs it again, as before.
        recovery, proposer = "ed25519:" + ("5" * 64), "ed25519:" + ("4" * 64)
        store = self.root / "hub-store"
        hub_genesis(store, controllers=[{"identity": "6" * 64}, {"key": recovery}])
        own = "concepts/hub-route.md"
        T.write_text(self.staging / own, PAGE_TEXT.replace("contributed-route", "hub-route").replace("A Contributed Route", "A Hub Route"))
        rc, err = self.build("edition-001", "--store", str(store))
        self.assertEqual(rc, 0, err)
        prev = self.root / "prev-inventory.json"
        prev.write_bytes((self.staging / "inventory.json").read_bytes())
        own_bytes = (self.staging / own).read_bytes()
        for key in (T.SIGNER, recovery):
            merged_contribution(store, own_bytes, signer=key)
        moved = "concepts/hub-route-moved.md"
        (self.staging / own).rename(self.staging / moved)
        after = ("--prev-edition", "d" * 64, "--prev-inventory", str(prev), "--store", str(store))
        rc, err = self.build("edition-002", *after, tag="edition-002")
        self.assertEqual(rc, 0, err)
        self.assertIn(moved, [item["path"] for item in self.plan("edition-002")["publish_blobs"]])
        self.assertEqual(self.plan("edition-002")["contributed"], [])

        # Signing an edition of the collection makes no key the hub's: commons reads that edition as unauthorized.
        write_statement(store, proposer, "edition", {"resource": T.COLLECTION_ID, "predecessors": [T.COLLECTION_ID], "contents": {}})
        merged_contribution(store, own_bytes, signer=proposer)
        err = self.refused("proposed", *after, tag="edition-002")
        self.assertIn(f"{moved}: its bytes (sha256:{T.sha256_hex(own_bytes)}) carry an `authored` statement by {proposer}", err)

        # Without the previous inventory, the store still stops the hub from signing a contributor's bytes.
        merged_contribution(store, self.data)
        err = self.refused("fallback", "--prev-edition", "d" * 64, "--store", str(store), tag="edition-002")
        self.assertIn(f"{PAGE}: its bytes ({self.digest}) carry an `authored` statement by {CONTRIBUTOR}", err)
        rc, err = self.build("fallback-no-store", "--prev-edition", "d" * 64, tag="edition-002")
        self.assertEqual(rc, 0, err)
        self.assertIn("Pass --store as well", err)

    def test_the_files_the_build_writes_are_checked_too(self) -> None:
        # Another key signs the exact bytes this build writes for the semantic graph or the inventory: it stops
        # before it writes either.
        rc, err = self.build("first", "--store", str(self.store))
        self.assertEqual(rc, 0, err)
        written = {rel: (self.staging / rel).read_bytes() for rel in ("data/semantic-graph.jsonld", "inventory.json")}
        for rel in written:
            (self.staging / rel).unlink()
        for rel, data in written.items():
            store = self.root / ("store-" + rel.replace("/", "-"))
            hub_genesis(store)
            merged_contribution(store, data)
            err = self.refused("drafts-" + rel.replace("/", "-"), "--store", str(store))
            self.assertIn(f"{rel}: its bytes (sha256:{T.sha256_hex(data)}) carry an `authored` statement by {CONTRIBUTOR}", err)
            self.assertEqual([name for name in written if (self.staging / name).exists()], [])

    def test_a_store_it_cannot_read_stops_it(self) -> None:
        sid = merged_contribution(self.store, self.data)
        unreadable = self.store / "statements" / CONTRIBUTOR.replace(":", "-", 1) / sid
        unreadable.chmod(0)
        try:
            if os.access(unreadable, os.R_OK):
                self.skipTest("this user can read a file without read permission")
            rc, err = self.build("drafts", "--contributed", PAGE, "--store", str(self.store))
        finally:
            unreadable.chmod(0o644)
        self.assertEqual(rc, 2, err)
        self.assertIn(f"error: cannot read {unreadable}", err)
        self.assertFalse((self.root / "drafts").exists())


if __name__ == "__main__":
    unittest.main()

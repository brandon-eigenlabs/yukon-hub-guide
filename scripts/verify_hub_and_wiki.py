#!/usr/bin/env python3
"""Offline auditor for a Yukon Research Commons Hub (rc-store/1) and optional wiki mirror.

Pure Python 3 standard library. It does NOT check signatures or decide which
edition is authorized: `commons fsck` and `commons verify` do that. Checks:
  1. Control-plane files: rc-store, .gitattributes, .github/workflows/hub-check.yml,
     and hub-policy.json (explicit limits.blob_bytes <= 100 MiB).
  2. Blob integrity: every file under blobs/sha256/<64-hex> hashes to its filename.
  3. Statement log & disclosure hygiene:
     - Per-signer seq/prev continuity (detects FORKs and detached lines).
     - Every authored statement explicitly declares type, licence, and availability.
     - Zero unreferenced orphan blobs under blobs/sha256/.
     - Zero hardcoded github.com/.../blob/wiki @ids in stored JSON-LD blobs.
  4. The signed inventory.json of one edition, chosen with --pin, --pin-report or
     --inventory-digest: unique JSON keys, safe and non-colliding paths, and, when
     the edition comes from a `commons` report (--pin / --pin-report), that the
     inventory names the right collection and that its (content, role) pairs equal
     the edition's other content members.
  5. Bidirectional byte-for-byte sha256 parity with --wiki-dir or --wiki-git-ref
     against that inventory (zero missing, mismatched, or extra unsigned files).

--pin <id> takes a collection, edition or approval id and runs
`commons verify <id> --json` in the store. --pin-report reads a saved report.
A bare --inventory-digest is the caller's claim: the audit then says so.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hub_inventory import (  # noqa: E402
    DIGEST_RE,
    HEX64_RE,
    INVENTORY_PATH,
    InventoryError,
    Selection,
    inventory_digest_of,
    inventory_errors,
    inventory_rows,
    load_json_unique,
    run_commons_report,
    selection_from_report,
)

GITHUB_WIKI_ID_RE = re.compile(r"https?://github\.com/[^/]+/[^/]+/blob/wiki")
MAX_GITHUB_BLOB_BYTES = 104857600  # 100 MiB


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def collect_referenced_blobs(body: dict[str, Any], refs: set[str]) -> None:
    def add_digest(val: Any) -> None:
        if isinstance(val, str):
            m = DIGEST_RE.match(val)
            if m:
                refs.add(m.group(1))

    if isinstance(body.get("content"), dict):
        add_digest(body["content"].get("digest"))
    add_digest(body.get("evidence"))
    add_digest(body.get("report"))
    add_digest(body.get("comparator"))
    add_digest(body.get("proof"))
    add_digest(body.get("supersedes"))
    add_digest(body.get("extends"))

    prov = body.get("provenance")
    if isinstance(prov, dict):
        add_digest(prov.get("workflow"))
        for inp in prov.get("inputs") or []:
            add_digest(inp)

    about = body.get("about")
    if isinstance(about, dict):
        add_digest(about.get("content"))

    for lnk in body.get("links") or []:
        if isinstance(lnk, dict):
            add_digest(lnk.get("content"))

    contents = body.get("contents")
    if isinstance(contents, dict):
        add_digest(contents.get("schema"))
        for mem in contents.get("members") or []:
            if isinstance(mem, dict):
                add_digest(mem.get("content"))


def check_jsonld_ids(obj: Any, loc: str, errors: list[str]) -> None:
    if isinstance(obj, dict):
        if isinstance(obj.get("@id"), str) and GITHUB_WIKI_ID_RE.search(obj["@id"]):
            errors.append(f"{loc}: hardcoded mutable GitHub wiki URL in @id: {obj['@id']}")
        for k, v in obj.items():
            check_jsonld_ids(v, f"{loc}.{k}", errors)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            check_jsonld_ids(item, f"{loc}[{idx}]", errors)


def read_wiki_from_dir(wiki_dir: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for p in sorted(wiki_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(wiki_dir).as_posix()
        if rel == ".git" or rel.startswith(".git/"):
            continue
        files[rel] = p.read_bytes()
    return files


def read_wiki_from_git_ref(store_dir: Path, ref: str) -> dict[str, bytes]:
    out = subprocess.check_output(
        ["git", "-C", str(store_dir), "ls-tree", "-r", "--name-only", "-z", ref]
    )
    paths = [p.decode("utf-8") for p in out.split(b"\x00") if p]
    files: dict[str, bytes] = {}
    for rel in paths:
        files[rel] = subprocess.check_output(["git", "-C", str(store_dir), "show", f"{ref}:{rel}"])
    return files


def audit_hub(
    store_dir: Path,
    inventory_digest: str | None = None,
    wiki_dir: Path | None = None,
    wiki_git_ref: str | None = None,
    selection: Selection | None = None,
    notes: list[str] | None = None,
    history: list[str] | None = None,
) -> list[str]:
    """Audit the store and return every finding as text. An empty list is a pass.

    `selection` is an authorized edition's member list read from a `commons`
    report (see hub_inventory.selection_from_report). `notes`, when given,
    receives one line per thing that was checked or deliberately not checked.

    `history`, when given and an edition's inventory was read, receives the
    disclosure and JSON-LD findings that are not about that edition: an
    `authored` statement the same signer later replaced, or one about a file the
    edition does not select. A signed log cannot be rewritten, so a hub that
    predates this guide carries such statements for good. Without `history`
    every finding is returned as an error, as before.
    """
    errors: list[str] = []
    if notes is None:
        notes = []
    # (signer, blob hex, seq, message): findings that are about one file's disclosures.
    scoped: list[tuple[str, str, int, str]] = []
    latest_authored: dict[tuple[str, str], int] = {}
    holder: dict[str, set[str] | None] = {"selected": None}

    def flush_scoped() -> None:
        for signer, bhex, seq, message in scoped:
            selected_hex = holder["selected"]
            current = selected_hex is not None and bhex in selected_hex and (
                seq < 0 or latest_authored.get((signer, bhex), seq) == seq
            )
            if history is None or selected_hex is None or current:
                errors.append(message)
            else:
                history.append(message)

    try:
        return _audit(
            store_dir, inventory_digest, wiki_dir, wiki_git_ref, selection, notes, errors, scoped, latest_authored,
            holder,
        )
    finally:
        flush_scoped()


def _audit(
    store_dir: Path,
    inventory_digest: str | None,
    wiki_dir: Path | None,
    wiki_git_ref: str | None,
    selection: Selection | None,
    notes: list[str],
    errors: list[str],
    scoped: list[tuple[str, str, int, str]],
    latest_authored: dict[tuple[str, str], int],
    holder: dict[str, set[str] | None],
) -> list[str]:

    # 1. Control-plane checks
    rc_store = store_dir / "rc-store"
    if not rc_store.is_file():
        errors.append("missing rc-store marker")
    else:
        try:
            marker = json.loads(rc_store.read_text(encoding="utf-8"))
            if marker.get("layout") != "rc-store/1":
                errors.append(f"unexpected rc-store layout: {marker}")
        except json.JSONDecodeError as exc:
            errors.append(f"invalid rc-store JSON: {exc}")

    if not (store_dir / ".gitattributes").is_file():
        errors.append("missing .gitattributes (required to protect blobs/** and statements/** from Git text filtering)")

    if not (store_dir / ".github" / "workflows" / "hub-check.yml").is_file():
        errors.append("missing .github/workflows/hub-check.yml CI gate")

    policy_path = store_dir / "hub-policy.json"
    if not policy_path.is_file():
        errors.append("missing hub-policy.json")
    else:
        try:
            pol = json.loads(policy_path.read_text(encoding="utf-8"))
            lim = pol.get("limits")
            if not isinstance(lim, dict) or "blob_bytes" not in lim:
                errors.append("hub-policy.json must set an explicit limits.blob_bytes (empty limits: {} inherits 1 GiB)")
            elif not isinstance(lim["blob_bytes"], int) or lim["blob_bytes"] <= 0 or lim["blob_bytes"] > MAX_GITHUB_BLOB_BYTES:
                errors.append(
                    f"hub-policy.json limits.blob_bytes={lim['blob_bytes']} must be in 1..{MAX_GITHUB_BLOB_BYTES}"
                )
        except json.JSONDecodeError as exc:
            errors.append(f"invalid hub-policy.json: {exc}")

    # 2. Blob integrity
    held_blobs: dict[str, bytes] = {}
    blobs_dir = store_dir / "blobs" / "sha256"
    if blobs_dir.is_dir():
        for p in sorted(blobs_dir.iterdir()):
            if not p.is_file():
                continue
            if not HEX64_RE.match(p.name):
                errors.append(f"invalid blob filename under blobs/sha256/: {p.name}")
                continue
            data = p.read_bytes()
            actual = sha256_hex(data)
            if actual != p.name:
                errors.append(f"blob hash mismatch: {p.name} hashes to {actual}")
            held_blobs[p.name] = data

    # 3. Statements: chain continuity, disclosure hygiene, referenced blobs, latest inventory
    referenced_blobs: set[str] = set()
    by_signer: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    latest_edition_inv: tuple[int, str] | None = None
    jsonld_seen: set[str] = set()

    stmts_root = store_dir / "statements"
    if stmts_root.is_dir():
        for signer_dir in sorted(stmts_root.iterdir()):
            if not signer_dir.is_dir():
                continue
            for sp in sorted(signer_dir.iterdir()):
                if not sp.is_file():
                    continue
                if not HEX64_RE.match(sp.name):
                    errors.append(f"invalid statement filename: {sp.relative_to(store_dir)}")
                    continue
                try:
                    st = json.loads(sp.read_text(encoding="utf-8"))
                except json.JSONDecodeError as exc:
                    errors.append(f"invalid statement JSON {sp.relative_to(store_dir)}: {exc}")
                    continue

                signer = st.get("signer", signer_dir.name)
                by_signer[signer][sp.name] = st
                kind = st.get("kind")
                body = st.get("body") or {}
                if isinstance(body, dict):
                    collect_referenced_blobs(body, referenced_blobs)

                if kind == "authored":
                    content = body.get("content") or {}
                    dm = DIGEST_RE.match(str(content.get("digest", "")))
                    bhex = dm.group(1) if dm else ""
                    seq_n = st.get("seq") if isinstance(st.get("seq"), int) else -1
                    key = (str(signer), bhex)
                    latest_authored[key] = max(latest_authored.get(key, -1), seq_n)

                    def disclosure(message: str) -> None:
                        scoped.append((str(signer), bhex, seq_n, message))

                    if not isinstance(body.get("type"), str) or not body["type"].strip():
                        disclosure(f"authored statement {sp.name} missing type")
                    if not isinstance(body.get("licence"), str) or not body["licence"].strip():
                        disclosure(f"authored statement {sp.name} has undeclared licence (R6 blocker)")
                    avail = body.get("availability")
                    if not isinstance(avail, dict) or "obtainable" not in avail or "redistribution" not in avail:
                        disclosure(f"authored statement {sp.name} has undeclared availability (R7)")
                    if content.get("media_type") == "application/ld+json" and bhex in held_blobs and bhex not in jsonld_seen:
                        jsonld_seen.add(bhex)
                        try:
                            ld = json.loads(held_blobs[bhex].decode("utf-8"))
                            found: list[str] = []
                            check_jsonld_ids(ld, f"blob {bhex[:12]}", found)
                            if found:
                                scoped.append(
                                    ("", bhex, -1, f"JSON-LD blob {bhex}: {len(found)} @id value(s) are mutable GitHub wiki URLs; first: {found[0]}")
                                )
                        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                            errors.append(f"invalid JSON-LD blob {bhex}: {exc}")

                if kind == "edition" and isinstance(body, dict):
                    seq = int(st.get("seq", -1))
                    members = (body.get("contents") or {}).get("members") or []
                    for mem in members:
                        if isinstance(mem, dict) and mem.get("role") == "inventory":
                            c = mem.get("content")
                            if isinstance(c, str) and DIGEST_RE.match(c):
                                if latest_edition_inv is None or seq >= latest_edition_inv[0]:
                                    latest_edition_inv = (seq, c)

    # Check per-signer chain continuity (FORK and detached detection)
    for signer, stmts in by_signer.items():
        roots = [sid for sid, st in stmts.items() if st.get("seq") == 0 and st.get("prev") is None]
        if len(roots) == 0:
            errors.append(f"signer {signer}: detached log (no seq=0 root statement held)")
        elif len(roots) > 1:
            errors.append(f"signer {signer}: FORK at seq=0 ({len(roots)} root statements)")

        children: dict[str, list[str]] = defaultdict(list)
        merged_ids: set[str] = set()
        for sid, st in stmts.items():
            for mid in st.get("merges") or []:
                merged_ids.add(mid)
            seq = st.get("seq")
            prev = st.get("prev")
            if seq == 0:
                if prev is not None:
                    errors.append(f"signer {signer}: seq=0 statement {sid} has non-null prev")
                continue
            if not isinstance(prev, str) or prev not in stmts:
                errors.append(f"signer {signer}: detached statement {sid} (seq={seq}, missing prev={prev})")
                continue
            parent_seq = stmts[prev].get("seq")
            if isinstance(parent_seq, int) and isinstance(seq, int) and seq != parent_seq + 1:
                errors.append(f"signer {signer}: non-contiguous seq on {sid} (seq={seq}, prev seq={parent_seq})")
            children[prev].append(sid)

        for prev_id, kids in children.items():
            if len(kids) > 1:
                errors.append(f"signer {signer}: FORK after {prev_id[:12]} ({len(kids)} branches)")

    # Unreferenced blobs
    for bhex in sorted(held_blobs):
        if bhex not in referenced_blobs:
            errors.append(f"unreferenced orphan blob in blobs/sha256/{bhex}")

    notes.append(
        f"store: {len(held_blobs)} blobs re-hashed, "
        f"{sum(len(v) for v in by_signer.values())} statements read from {len(by_signer)} signer log(s)"
    )

    # 4. The inventory of one edition
    wiki_wanted = wiki_dir is not None or wiki_git_ref is not None
    inv_dig: str | None = None
    if selection is not None:
        try:
            inv_dig = inventory_digest_of(selection)
        except InventoryError as exc:
            errors.append(str(exc))
            return errors
        if inventory_digest and inventory_digest != inv_dig:
            errors.append(
                f"--inventory-digest {inventory_digest} is not the inventory of edition {selection.edition}: "
                f"that edition selects {inv_dig}"
            )
            return errors
        notes.append(f"inventory {inv_dig} taken from edition {selection.edition} ({selection.source})")
        notes.extend(selection.notes)
        others = selection.other_rows()
        if others:
            notes.append(
                f"{len(others)} statement or resource member(s) of the edition are outside the inventory "
                "convention and were not compared"
            )
    elif inventory_digest:
        inv_dig = inventory_digest
        notes.append(
            f"inventory {inv_dig} was named by the caller: nothing here checked that an authorized "
            "edition selects it (pass --pin)"
        )
    elif wiki_wanted:
        if latest_edition_inv:
            inv_dig = latest_edition_inv[1]
            notes.append(
                f"WARNING: inventory {inv_dig} was picked from the highest-numbered edition statement on "
                "disk, without asking whether that edition is authorized (pass --pin)"
            )
        else:
            errors.append("cannot check wiki parity: pass --pin, or --inventory-digest, for an edition with a role='inventory' member")
            return errors

    if inv_dig is None:
        notes.append("no edition chosen: inventory and wiki not checked")
        return errors

    m = DIGEST_RE.match(inv_dig)
    if not m:
        errors.append(f"inventory digest is not sha256:<64 hex>: {inv_dig}")
        return errors
    if m.group(1) not in held_blobs:
        errors.append(f"inventory blob not held in store: {inv_dig}")
        return errors

    try:
        inv_obj = load_json_unique(held_blobs[m.group(1)], "inventory.json blob")
    except InventoryError as exc:
        errors.append(str(exc))
        return errors

    inv_problems = inventory_errors(inv_obj, inv_dig, selection)
    errors.extend(f"inventory: {msg}" for msg in inv_problems)
    try:
        rows = inventory_rows(inv_obj)
    except InventoryError:
        return errors
    holder["selected"] = {content[len("sha256:"):] for _path, content, _role in rows} | {m.group(1)}
    for _path, content, _role in rows:
        if content[len("sha256:"):] not in held_blobs:
            errors.append(f"inventory names a blob the store does not hold: {content} ({_path})")
    if selection is not None:
        notes.append(f"inventory: {len(rows)} paths checked; collection and (content, role) pairs compared with the edition")
    else:
        notes.append(f"inventory: {len(rows)} paths checked; not compared with any edition")

    # 5. Wiki parity check (optional)
    if not wiki_wanted:
        notes.append("no wiki given: reading copy not checked")
        return errors

    expected: dict[str, str] = {INVENTORY_PATH: inv_dig}
    for path, content, _role in rows:
        expected[path] = content

    if wiki_dir is not None:
        actual_files = read_wiki_from_dir(wiki_dir)
    else:
        assert wiki_git_ref is not None
        actual_files = read_wiki_from_git_ref(store_dir, wiki_git_ref)

    for rel, exp_digest in sorted(expected.items()):
        if rel not in actual_files:
            errors.append(f"wiki missing expected file: {rel}")
            continue
        got = "sha256:" + sha256_hex(actual_files[rel])
        if got != exp_digest:
            errors.append(f"wiki digest mismatch for {rel}: expected {exp_digest}, got {got}")

    for rel in sorted(actual_files):
        if rel not in expected:
            errors.append(f"wiki contains extra unsigned file not in inventory.json: {rel}")

    notes.append(f"wiki: {len(actual_files)} files compared with the inventory, both ways")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--store", required=True, type=Path, help="Path to rc-store/1 hub directory")
    pin_grp = parser.add_mutually_exclusive_group()
    pin_grp.add_argument("--pin", default=None, help="Collection, edition or approval id; runs `commons verify <id> --json` in the store")
    pin_grp.add_argument("--pin-report", type=Path, default=None, help="Saved output of `commons verify <id> --json` (or show --json)")
    parser.add_argument("--commons-bin", default=None, help="commons binary for --pin (default: the one on PATH)")
    parser.add_argument(
        "--inventory-digest",
        default=None,
        help="sha256:<64-hex> digest of inventory.json. With --pin it must match the edition's; alone it is unchecked",
    )
    parser.add_argument(
        "--strict-history",
        action="store_true",
        help="Also fail on disclosure and JSON-LD findings outside the chosen edition (the behaviour before pins)",
    )
    parser.add_argument("--list-history", action="store_true", help="Print each finding outside the chosen edition")
    wiki_grp = parser.add_mutually_exclusive_group()
    wiki_grp.add_argument("--wiki-dir", type=Path, default=None, help="Directory containing rendered wiki files")
    wiki_grp.add_argument("--wiki-git-ref", default=None, help="Git ref/tag of orphan wiki branch (e.g., wiki or wiki-001)")
    args = parser.parse_args(argv)

    store_dir = args.store.resolve()
    selection: Selection | None = None
    try:
        if args.pin:
            selection = selection_from_report(run_commons_report(store_dir, args.pin, args.commons_bin))
        elif args.pin_report:
            selection = selection_from_report(load_json_unique(args.pin_report.read_bytes(), str(args.pin_report)))
    except (InventoryError, OSError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        print("Audit failed with 1 finding(s).", file=sys.stderr)
        return 1

    notes: list[str] = []
    history: list[str] | None = None if args.strict_history else []
    errors = audit_hub(
        store_dir=store_dir,
        inventory_digest=args.inventory_digest,
        wiki_dir=args.wiki_dir.resolve() if args.wiki_dir else None,
        wiki_git_ref=args.wiki_git_ref,
        selection=selection,
        notes=notes,
        history=history,
    )
    for note in notes:
        print(f"checked: {note}" if not note.startswith("WARNING") else note)
    if history:
        print(
            f"history: {len(history)} finding(s) about statements or files outside the chosen edition "
            "(not counted as failures; --strict-history counts them, --list-history prints them)"
        )
        if args.list_history:
            for item in history:
                print(f"history: {item}")
    if errors:
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        print(f"Audit failed with {len(errors)} finding(s).", file=sys.stderr)
        return 1

    print("PASS: no findings in what was checked above. Signatures and authorization are `commons fsck` and `commons verify`.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

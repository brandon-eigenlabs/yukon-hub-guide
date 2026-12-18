#!/usr/bin/env python3
"""Render a byte-identical wiki reading tree from an rc-store/1 hub and its signed inventory.json.

Pure Python 3 standard library. Every blob is re-hashed before anything is
written, and every path is checked by the rules in hub_inventory.py.

Choose the inventory in one of three ways:

  --pin <id>            a collection, edition or approval id. The script runs
                        `commons verify <id> --json` in the store and takes the
                        inventory from the edition that report shows as authorized.
  --pin-report <file>   the same report, saved beforehand.
  --inventory-digest    a digest you already took from such a report.

A digest copied from a tag message or a README is a hint about where to look,
not evidence of what the controllers approved.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hub_inventory import (  # noqa: E402
    DIGEST_RE,
    inventory_digest_of,
    inventory_errors,
    inventory_rows,
    load_json_unique,
    run_commons_report,
    selection_from_report,
    validate_rel_path,
)

__all__ = ["validate_rel_path", "load_verified_blob", "main"]


def sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def load_verified_blob(store_dir: Path, digest: str) -> bytes:
    m = DIGEST_RE.match(digest)
    if not m:
        raise ValueError(f"invalid sha256 digest: {digest!r}")
    hex_digest = m.group(1)
    blob_path = store_dir / "blobs" / "sha256" / hex_digest
    if not blob_path.is_file():
        raise FileNotFoundError(f"missing blob in store: {blob_path}")
    data = blob_path.read_bytes()
    actual = sha256_bytes(data)
    if actual != digest:
        raise ValueError(f"corrupt blob {blob_path}: expected {digest}, got {actual}")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path, help="Path to rc-store/1 hub directory")
    inv_group = parser.add_mutually_exclusive_group(required=True)
    inv_group.add_argument("--pin", help="Collection, edition or approval id; the inventory is taken from `commons verify <id> --json`")
    inv_group.add_argument("--pin-report", type=Path, help="Saved output of `commons verify <id> --json` (or show --json)")
    inv_group.add_argument("--inventory-digest", help="sha256:<64-hex> digest of inventory.json in store")
    inv_group.add_argument("--inventory-file", type=Path, help="Path to inventory.json file")
    parser.add_argument("--commons-bin", default=None, help="commons binary for --pin (default: the one on PATH)")
    parser.add_argument("--out", required=True, type=Path, help="Target directory for rendered wiki tree")
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Remove existing files in --out before rendering (refuses if --out looks like an rc-store)",
    )
    args = parser.parse_args(argv)

    store_dir: Path = args.store.resolve()
    if not (store_dir / "rc-store").is_file():
        print(f"error: {store_dir} does not contain an rc-store marker", file=sys.stderr)
        return 2

    selection = None
    try:
        if args.pin or args.pin_report:
            if args.pin:
                report = run_commons_report(store_dir, args.pin, args.commons_bin)
            else:
                report = load_json_unique(args.pin_report.read_bytes(), str(args.pin_report))
            selection = selection_from_report(report)
            inv_digest = inventory_digest_of(selection)
            inv_bytes = load_verified_blob(store_dir, inv_digest)
        elif args.inventory_digest:
            inv_digest = args.inventory_digest
            inv_bytes = load_verified_blob(store_dir, inv_digest)
        else:
            inv_bytes = args.inventory_file.read_bytes()
            inv_digest = sha256_bytes(inv_bytes)
            # Confirm the exact same bytes exist in the store
            store_inv = load_verified_blob(store_dir, inv_digest)
            if store_inv != inv_bytes:
                raise ValueError("inventory file differs from store blob")
        inventory = load_json_unique(inv_bytes, "inventory.json")
    except Exception as exc:
        print(f"error: failed to load inventory: {exc}", file=sys.stderr)
        return 1

    # Check the whole inventory, and pre-verify every blob, before mutating --out
    problems = inventory_errors(inventory, inv_digest, selection)
    if problems:
        for msg in problems:
            print(f"error: {msg}", file=sys.stderr)
        return 1

    validated: list[tuple[PurePosixPath, bytes]] = []
    try:
        for rel_str, digest, _role in inventory_rows(inventory):
            validated.append((PurePosixPath(rel_str), load_verified_blob(store_dir, digest)))
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    out_dir: Path = args.out.resolve()
    if out_dir == store_dir or (out_dir / "rc-store").exists():
        print(f"error: refusing to render wiki into an rc-store directory: {out_dir}", file=sys.stderr)
        return 2

    if args.clean and out_dir.exists():
        if (out_dir / "blobs").exists() or (out_dir / "statements").exists():
            print(f"error: refusing --clean on directory containing blobs/ or statements/: {out_dir}", file=sys.stderr)
            return 2
        for child in list(out_dir.iterdir()):
            if child.name == ".git":
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()

    out_dir.mkdir(parents=True, exist_ok=True)
    out_root = out_dir.resolve()

    # Write inventory.json + every verified member blob
    (out_dir / "inventory.json").write_bytes(inv_bytes)
    for rel, data in validated:
        dest = (out_dir / Path(*rel.parts)).resolve()
        try:
            dest.relative_to(out_root)
        except ValueError:
            print(f"error: resolved destination escapes output directory: {dest}", file=sys.stderr)
            return 1
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)

    print(f"Rendered inventory.json + {len(validated)} verified files into {out_dir}.")
    if selection is not None:
        print(f"Inventory {inv_digest} taken from edition {selection.edition} ({selection.source}).")
        for note in selection.notes:
            print(f"note: {note}")
    else:
        print(
            f"note: inventory {inv_digest} was named by the caller; nothing here checked that an "
            "authorized edition selects it (pass --pin to check)."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

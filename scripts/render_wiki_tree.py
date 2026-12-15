#!/usr/bin/env python3
"""Render a byte-identical wiki reading tree from an rc-store/1 hub and its signed inventory.json.

Pure Python 3 standard library. Enforces path-traversal protection and verifies
every blob's SHA-256 digest before writing output files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path, PurePosixPath

DIGEST_RE = re.compile(r"^sha256:([0-9a-f]{64})$")


def sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def validate_rel_path(rel_path: str) -> PurePosixPath:
    if not isinstance(rel_path, str) or not rel_path:
        raise ValueError("empty path in inventory")
    if "\\" in rel_path:
        raise ValueError(f"backslash not allowed in path: {rel_path!r}")
    if rel_path.startswith("/") or "\x00" in rel_path:
        raise ValueError(f"absolute or NUL path forbidden: {rel_path!r}")
    p = PurePosixPath(rel_path)
    if p.is_absolute():
        raise ValueError(f"absolute path forbidden: {rel_path!r}")
    parts = p.parts
    if not parts:
        raise ValueError(f"invalid empty path: {rel_path!r}")
    if parts[0] == ".git" or any(seg in ("..", ".", "") for seg in parts):
        raise ValueError(f"unsafe path segment in inventory: {rel_path!r}")
    if rel_path == "inventory.json":
        raise ValueError("inventory.json must not list itself inside files[]")
    return p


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
    inv_group.add_argument("--inventory-digest", help="sha256:<64-hex> digest of inventory.json in store")
    inv_group.add_argument("--inventory-file", type=Path, help="Path to inventory.json file")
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

    try:
        if args.inventory_digest:
            inv_bytes = load_verified_blob(store_dir, args.inventory_digest)
        else:
            inv_bytes = args.inventory_file.read_bytes()
            inv_digest = sha256_bytes(inv_bytes)
            # Confirm the exact same bytes exist in the store
            store_inv = load_verified_blob(store_dir, inv_digest)
            if store_inv != inv_bytes:
                raise ValueError("inventory file differs from store blob")
        inventory = json.loads(inv_bytes.decode("utf-8"))
    except Exception as exc:
        print(f"error: failed to load inventory: {exc}", file=sys.stderr)
        return 1

    files = inventory.get("files")
    if not isinstance(files, list) or not files:
        print("error: inventory.json has no non-empty 'files' array", file=sys.stderr)
        return 1

    # Validate all paths and pre-verify all blobs before mutating --out
    validated: list[tuple[PurePosixPath, bytes]] = []
    seen_paths: set[str] = set()
    try:
        for entry in files:
            rel_str = entry.get("path", "")
            digest = entry.get("content", "")
            rel = validate_rel_path(rel_str)
            norm = rel.as_posix()
            if norm in seen_paths:
                raise ValueError(f"duplicate path in inventory: {norm}")
            seen_paths.add(norm)
            data = load_verified_blob(store_dir, digest)
            validated.append((rel, data))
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

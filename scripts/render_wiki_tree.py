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

--out is a folder outside every store. Before it reads the inventory, the
script refuses an --out that is the store, is inside it or holds it, and an
--out in any other store: one where --out or a folder above it holds an
rc-store file. It does so with or without --clean. It compares folders on
disk, not their names, so a link, `..`, a trailing slash or letter case on a
case-insensitive file system cannot get past the check. A --store or --out it
cannot resolve, such as a path through a link loop, is refused. It writes no
file through a link: before it writes anything, it refuses a link in --out at
a file of the tree or at a folder on the way to one. Each file is written to
a new file and then moved into place, so a file already at its name, a hard
link included, is replaced, not written through. --clean first empties --out,
except .git, and removes a link there without following it.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import stat
import sys
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hub_inventory import (  # noqa: E402
    DIGEST_RE,
    INVENTORY_PATH,
    inventory_digest_of,
    inventory_errors,
    inventory_rows,
    load_json_unique,
    run_commons_report,
    selection_from_report,
    validate_rel_path,
)

__all__ = [
    "validate_rel_path", "load_verified_blob", "fully_resolved", "out_dir_problem", "destination", "write_new_file", "main"
]

NOTHING_DONE = "Nothing was written or deleted"
OUTSIDE = f"{NOTHING_DONE}: render into a folder of its own outside the store, as docs/05 does with --out ../work/wiki-out"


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


def _folder_id(path: Path) -> tuple[int, int]:
    st = os.stat(path)
    return st.st_dev, st.st_ino


def fully_resolved(name: str, given: Path) -> Path:
    """`given` with every link in it resolved, or raise ValueError.

    The checks on --store and --out walk the folders above each path, and those
    are the real ones only when no link is left in it. A fully resolved path
    holds none. At a link loop, Python 3.12 and older raise RuntimeError, or
    give up and return the rest of the path as written, with `..` folded away
    by name, so that a link can be left in it. Python 3.13 and later keep the
    looping link in the path. Either way the path is refused here.
    """
    try:
        path = given.resolve()
    except (OSError, RuntimeError) as exc:  # a link loop is a RuntimeError before Python 3.13
        raise ValueError(f"cannot resolve {name} {given}: {exc}") from None
    link = next((p for p in (path, *path.parents) if os.path.islink(p)), None)
    if link is not None:
        raise ValueError(
            f"cannot resolve {name} {given}: after resolving, it still goes through the link {link}, "
            "as a path through a link loop does"
        )
    return path


def out_dir_problem(store_dir: Path, out_dir: Path, clean: bool) -> str | None:
    """Why the tree may not be rendered into `out_dir`, or None.

    `store_dir` and `out_dir` come from fully_resolved(), so no link is left in
    either. They are compared as folders on disk, by device and inode, from each
    up to the root, so letter case on a case-insensitive file system and links
    cannot hide that one is the other or holds it. An `out_dir` that does not
    exist yet is judged by its nearest existing parent, where it would be made.
    Any other store is found by its rc-store file, in `out_dir` or a folder
    above it.
    """
    out_exists = os.path.exists(out_dir)
    nearest = out_dir
    while not os.path.exists(nearest):
        if os.path.lexists(nearest):  # a link fully_resolved() refuses, for a caller that did not use it
            return f"cannot resolve --out {out_dir}: {nearest} is a link that cannot be followed. {NOTHING_DONE}."
        nearest = nearest.parent
    if not nearest.is_dir():
        if out_exists:
            return f"--out {out_dir} is not a folder. {NOTHING_DONE}."
        return f"--out {out_dir} cannot be made: {nearest} is not a folder. {NOTHING_DONE}."
    try:
        store_id = _folder_id(store_dir)
        out_and_above = [_folder_id(p) for p in (nearest, *nearest.parents)]
        store_and_above = [_folder_id(p) for p in (store_dir, *store_dir.parents)]
    except OSError as exc:
        return f"cannot tell whether --out {out_dir} and the store {store_dir} overlap ({exc}). {NOTHING_DONE}."
    if out_exists and out_and_above[0] == store_id:
        return f"--out {out_dir} is the store. {OUTSIDE}."
    if store_id in out_and_above:
        return f"--out {out_dir} is inside the store {store_dir}. {OUTSIDE}."
    if out_exists and out_and_above[0] in store_and_above:
        return f"--out {out_dir} holds the store {store_dir}. {OUTSIDE}."
    # os.path answers False where a folder cannot be searched; nothing can be made or deleted in one either.
    for folder in (nearest, *nearest.parents):
        if os.path.isfile(folder / "rc-store"):
            if folder == out_dir:
                return f"--out {out_dir} holds an rc-store file, so it is a store. {OUTSIDE}."
            return f"--out {out_dir} is inside the store {folder}, which holds an rc-store file. {OUTSIDE}."
    if clean and (os.path.exists(out_dir / "blobs") or os.path.exists(out_dir / "statements")):
        return f"--out {out_dir} holds blobs/ or statements/, as a store does, and --clean would delete them. {OUTSIDE}."
    return None


def destination(out_dir: Path, rel: PurePosixPath) -> Path:
    """Where the file `rel` of the tree is written in `out_dir`, or raise ValueError.

    Nothing already in `out_dir` may send a write elsewhere. A link at the file
    or at a folder on the way to it is refused, not followed, and so is a file
    where a folder goes, or anything but a file where the file goes. The path,
    with links resolved, has to be inside `out_dir`.
    """
    dest = out_dir.joinpath(*rel.parts)
    path = out_dir
    for i, part in enumerate(rel.parts):
        path = path / part
        try:
            mode = os.lstat(path).st_mode
        except FileNotFoundError:
            break
        if stat.S_ISLNK(mode):
            raise ValueError(f"{path} is a link, and no file of the tree is written through a link: remove it, or pass --clean")
        if i < len(rel.parts) - 1 and not stat.S_ISDIR(mode):
            raise ValueError(f"{path} is not a folder, and {rel} goes inside it: remove it, or pass --clean")
        if i == len(rel.parts) - 1 and not stat.S_ISREG(mode):
            raise ValueError(f"{path} is not a file, and {rel} goes there: remove it, or pass --clean")
    resolved = dest.resolve()
    try:
        resolved.relative_to(out_dir)
    except ValueError:
        raise ValueError(f"resolved destination escapes output directory: {resolved}") from None
    return dest


def write_new_file(dest: Path, data: bytes) -> None:
    """Write `data` to a new file in the folder of `dest`, then move it to `dest`.

    A file already at `dest` is replaced, not written through, so a hard link
    there, to a store blob say, leaves the file it links to as it was. Modes
    are as when the file was written in place: a new file gets 0666 less the
    umask, and a file that is replaced keeps its permission bits.
    """
    try:
        old = os.lstat(dest)
    except FileNotFoundError:
        old = None
    tmp = dest.parent / f".render_wiki_tree.{os.urandom(6).hex()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        with open(fd, "wb") as f:
            f.write(data)
        if old is not None and stat.S_ISREG(old.st_mode):
            os.chmod(tmp, stat.S_IMODE(old.st_mode) & 0o777)
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path, help="Path to rc-store/1 hub directory")
    inv_group = parser.add_mutually_exclusive_group(required=True)
    inv_group.add_argument("--pin", help="Collection, edition or approval id; the inventory is taken from `commons verify <id> --json`")
    inv_group.add_argument("--pin-report", type=Path, help="Saved output of `commons verify <id> --json` (or show --json)")
    inv_group.add_argument("--inventory-digest", help="sha256:<64-hex> digest of inventory.json in store")
    inv_group.add_argument("--inventory-file", type=Path, help="Path to inventory.json file")
    parser.add_argument("--commons-bin", default=None, help="commons binary for --pin (default: the one on PATH)")
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Folder for the rendered wiki tree, outside every store. Refused when it is the store, is inside it or "
        "holds it, or when it or a folder above it holds an rc-store file",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Empty --out before rendering, except .git. A link there is removed, not followed. Refused when --out "
        "holds rc-store, blobs/ or statements/",
    )
    args = parser.parse_args(argv)

    # Before the inventory is read and before anything is written or deleted, with or without --clean: the
    # tree is never rendered into a store, inside one or around the store (guide issue #38).
    try:
        store_dir = fully_resolved("--store", args.store)
        out_dir = fully_resolved("--out", args.out)
    except ValueError as exc:
        print(f"error: {exc}. {NOTHING_DONE}.", file=sys.stderr)
        return 2
    if not (store_dir / "rc-store").is_file():
        print(f"error: {store_dir} does not contain an rc-store marker", file=sys.stderr)
        return 2
    problem = out_dir_problem(store_dir, out_dir, args.clean)
    if problem:
        print(f"error: {problem}", file=sys.stderr)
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

    if args.clean and os.path.isdir(out_dir):
        try:
            for child in sorted(out_dir.iterdir()):
                if child.name == ".git":
                    continue
                if child.is_symlink() or not child.is_dir():
                    child.unlink()  # a link is removed, never followed
                else:
                    shutil.rmtree(child)
        except OSError as exc:
            print(f"error: --clean could not empty {out_dir}: {exc}", file=sys.stderr)
            return 1

    # inventory.json and every verified member blob: each is checked like the others, all before any is written.
    files = [(PurePosixPath(INVENTORY_PATH), inv_bytes), *validated]
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        planned = [(destination(out_dir, rel), data) for rel, data in files]
    except (OSError, ValueError) as exc:
        print(f"error: {exc}. Nothing was written.", file=sys.stderr)
        return 1
    try:
        for dest, data in planned:
            dest.parent.mkdir(parents=True, exist_ok=True)
            write_new_file(dest, data)
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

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

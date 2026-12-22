#!/usr/bin/env python3
"""Shared rules for the signed inventory of a Yukon Commons Hub edition.

Pure Python 3 standard library. Imported by render_wiki_tree.py and
verify_hub_and_wiki.py.

The inventory is an application convention, not something `commons` checks.
These rules follow the optional convention in research-commons
`docs/READING-AN-EDITION.md` (research-commons#327, PR #338):

  * take the inventory digest from the edition that `commons` reports as
    authorized, never from a tag message, a README or the newest statement file;
  * the inventory is a JSON object with unique keys;
  * its `collection` is the collection being read;
  * every path is a relative, slash-separated label, with no duplicates, no
    file/directory collisions and no names that collide on a case-insensitive
    file system;
  * the multiset of (content, role) pairs in `files` equals the edition's other
    content members.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from typing import Any

HEX64_RE = re.compile(r"^[0-9a-f]{64}\Z")
DIGEST_RE = re.compile(r"^sha256:([0-9a-f]{64})\Z")
DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")
INVENTORY_ROLE = "inventory"
INVENTORY_PATH = "inventory.json"
AUTHORIZED_STATE = "edition"


class InventoryError(ValueError):
    """The inventory, or the report it was selected from, breaks the convention."""


# --------------------------------------------------------------------------- JSON


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise InventoryError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def _not_a_number(name: str) -> Any:
    raise InventoryError(f"{name} is not a JSON number (RFC 8259)")


def decode_json(text: str, *, exact: bool = False) -> Any:
    """Read JSON text with the same numeric and duplicate-key rules in all validators."""
    def read_fraction(token: str) -> Decimal | float:
        # Keep the decimal for exact schema comparisons. Even a finite Decimal
        # can overflow when a reader consumes it as a binary64 display value.
        approx = float(token)
        if not math.isfinite(approx):
            raise InventoryError("number outside the finite float64 range")
        return Decimal(token) if exact else approx

    return json.loads(text, object_pairs_hook=_unique_object, parse_constant=_not_a_number,
                      parse_float=read_fraction)


def load_json_unique(data: bytes, what: str, *, exact: bool = False) -> Any:
    """Parse JSON, refusing a repeated key in any object, and NaN and Infinity.

    A JSON parser that keeps the last of two equal keys and one that keeps the
    first read the same bytes differently, so the same signed inventory could
    name different files to different readers. Python also reads `NaN`,
    `Infinity` and `-Infinity`, which RFC 8259 does not allow and other
    readers refuse. Whatever cannot be read, such as an integer longer than
    Python converts (4300 digits), raises InventoryError; nesting deeper than
    Python follows raises RecursionError.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InventoryError(f"{what} is not UTF-8: {exc}") from exc
    try:
        return decode_json(text, exact=exact)
    except InventoryError as exc:
        raise InventoryError(f"{what}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise InventoryError(f"{what} is not valid JSON: {exc}") from exc
    except (ValueError, InvalidOperation) as exc:
        raise InventoryError(f"{what} cannot be read as JSON: {exc}") from exc


# -------------------------------------------------------------------------- paths


def validate_rel_path(rel_path: Any) -> PurePosixPath:
    """Accept one inventory path, or raise ValueError saying why not.

    A path is a label for a file in the reading copy, not an instruction. It is
    relative and slash-separated, and has no empty, `.` or `..` component, no
    backslash, no drive prefix and no control character. `.git` is refused as a
    component and `inventory.json` is reserved for the inventory itself.
    """
    if not isinstance(rel_path, str) or not rel_path:
        raise InventoryError("empty path in inventory")
    if any(unicodedata.category(ch) == "Cc" for ch in rel_path):
        raise InventoryError(f"control character in path: {rel_path!r}")
    if "\\" in rel_path:
        raise InventoryError(f"backslash not allowed in path: {rel_path!r}")
    if rel_path.startswith("/"):
        raise InventoryError(f"absolute path forbidden: {rel_path!r}")
    if DRIVE_PREFIX_RE.match(rel_path):
        raise InventoryError(f"drive prefix forbidden in path: {rel_path!r}")
    parts = rel_path.split("/")
    for seg in parts:
        if seg in ("", ".", ".."):
            raise InventoryError(f"unsafe path segment in inventory: {rel_path!r}")
        if seg.lower() == ".git":
            raise InventoryError(f"unsafe path segment in inventory (.git): {rel_path!r}")
    if rel_path.lower() == INVENTORY_PATH:
        raise InventoryError("inventory.json must not list itself inside files[]")
    return PurePosixPath(rel_path)


def _fold(path: str) -> str:
    return unicodedata.normalize("NFC", path).casefold()


def path_set_findings(paths: list[str]) -> list[tuple[str, str, dict[str, Any]]]:
    """Problems that only show when the paths are read together, as (rule, message, detail).

    Duplicate names, a name that is both a file and a directory, and names that
    differ only by letter case or Unicode normalization (they would be one file
    on the default macOS and Windows file systems).
    """
    found: list[tuple[str, str, dict[str, Any]]] = []
    seen: set[str] = set()
    for p in paths:
        if p in seen:
            found.append(("inventory-path-duplicate", f"duplicate path in inventory: {p}", {"path": p}))
        seen.add(p)

    directories: set[str] = set()
    for p in seen:
        parts = p.split("/")
        for i in range(1, len(parts)):
            directories.add("/".join(parts[:i]))
    for p in sorted(seen & directories):
        found.append(("inventory-path-file-and-directory", f"path is both a file and a directory in inventory: {p}", {"path": p}))

    folded: dict[str, set[str]] = {}
    for name in seen | directories:
        folded.setdefault(_fold(name), set()).add(name)
    for names in sorted(sorted(v) for v in folded.values() if len(v) > 1):
        found.append(
            ("inventory-path-case-collision", "paths differ only by case or Unicode normalization: " + ", ".join(names), {"paths": names})
        )
    return found


def path_set_errors(paths: list[str]) -> list[str]:
    """The messages of path_set_findings."""
    return [message for _rule, message, _detail in path_set_findings(paths)]


# ---------------------------------------------------------------- edition members


@dataclass
class Selection:
    """The member list of one authorized edition, as `commons` reported it."""

    collection: str | None
    edition: str | None
    rows: list[tuple[str, str, str]]  # (by, member, role); by is content, statement or resource
    source: str
    count: int | None = None
    endorsed: int | None = None
    notes: list[str] = field(default_factory=list)
    # The approval statements the report lists for this edition: {"statement", "signer", "counted"}.
    approvals: list[dict[str, Any]] = field(default_factory=list)

    def content_pairs(self) -> list[tuple[str, str]]:
        return [(member, role) for by, member, role in self.rows if by == "content"]

    def other_rows(self) -> list[tuple[str, str, str]]:
        return [row for row in self.rows if row[0] != "content"]


def _rows_from_view(members: Any) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    if not isinstance(members, list):
        raise InventoryError("the report's member list is not a list")
    for m in members:
        if not isinstance(m, dict):
            raise InventoryError("a row of the report's member list is not an object")
        by, member, role = m.get("by"), m.get("member"), m.get("member_role")
        if not all(isinstance(v, str) and v for v in (by, member, role)):
            raise InventoryError(f"a row of the report's member list lacks by, member or member_role: {m!r}")
        rows.append((by, member, role))
    return rows


def _rows_from_signed_body(members: Any) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    if not isinstance(members, list):
        raise InventoryError("the approval's signed member list is not a list")
    for m in members:
        if not isinstance(m, dict) or not isinstance(m.get("role"), str):
            raise InventoryError(f"a signed member has no role: {m!r}")
        kinds = [k for k in ("content", "statement", "resource") if isinstance(m.get(k), str)]
        if len(kinds) != 1:
            raise InventoryError(f"a signed member does not name exactly one of content, statement, resource: {m!r}")
        rows.append((kinds[0], m[kinds[0]], m["role"]))
    return rows


def _approvals_of(report: dict[str, Any], edition: str | None) -> list[dict[str, Any]]:
    """The approvals a report lists for one edition: under `pinned_edition`, or in `resource_view.editions`."""
    candidates: list[Any] = []
    pinned = report.get("pinned_edition")
    if isinstance(pinned, dict) and pinned.get("edition") == edition:
        candidates.append(pinned.get("approvals"))
    rv = report.get("resource_view")
    for row in (rv.get("editions") if isinstance(rv, dict) and isinstance(rv.get("editions"), list) else []):
        if isinstance(row, dict) and row.get("edition") == edition:
            candidates.append(row.get("approvals"))
    for rows in candidates:
        if isinstance(rows, list) and rows:
            return [
                {"statement": a["statement"], "signer": a.get("signer"), "counted": a.get("counted")}
                for a in rows
                if isinstance(a, dict) and isinstance(a.get("statement"), str)
            ]
    return []


def selection_from_report(report: Any) -> Selection:
    """Read an authorized edition's member list from a `commons` JSON report.

    `report` is the output of `commons verify <id> --json` (or `show`, or
    `explain`) for a collection id, an edition id or an approval id.

    * A pinned edition's own list (`pinned_edition.membership`, research-commons
      PR #338) is used when the report has one.
    * A collection id selects the current edition (`resource_view.membership`).
    * On a build without PR #338, a pin that is not the current edition has no
      list in the report. If the report is for an approval statement, its signed
      `body.contents.members` is that edition's list and is used instead.

    The current list is never substituted for a missing pin.
    """
    if not isinstance(report, dict):
        raise InventoryError("the commons report is not a JSON object")
    if "results" in report and "resource_view" not in report:
        raise InventoryError("this is a batch report: pass the report for one target")
    if "exit" in report and report["exit"] != 0:
        raise InventoryError(f"the commons report records exit {report['exit']}, not 0")

    rv = report.get("resource_view")
    if not isinstance(rv, dict):
        raise InventoryError("the commons report has no resource_view: it is not about a collection or one of its editions")
    collection = rv.get("resource") if isinstance(rv.get("resource"), str) else None
    current = rv.get("current") if isinstance(rv.get("current"), str) else None
    rv_membership = rv.get("membership") if isinstance(rv.get("membership"), dict) else None

    def from_membership(membership: dict[str, Any], edition: str | None, source: str) -> Selection:
        sel = Selection(collection, edition, _rows_from_view(membership.get("members")), source)
        if isinstance(membership.get("count"), int):
            sel.count = membership["count"]
        if isinstance(membership.get("endorsed"), int):
            sel.endorsed = membership["endorsed"]
        sel.approvals = _approvals_of(report, edition)
        return sel

    pinned = report.get("pinned_edition")
    if isinstance(pinned, dict):
        state = pinned.get("state")
        edition = pinned.get("edition") if isinstance(pinned.get("edition"), str) else None
        if state != AUTHORIZED_STATE:
            raise InventoryError(
                f"the pinned edition's state is {state!r}, not {AUTHORIZED_STATE!r}: "
                "an edition that is not authorized has no member list to read"
            )
        membership = pinned.get("membership")
        if isinstance(membership, dict):
            return from_membership(membership, edition, "pinned_edition.membership")
        if edition and edition == current and rv_membership is not None:
            return from_membership(rv_membership, edition, "resource_view.membership (the pin is the current edition)")
        body = report.get("body")
        if report.get("kind") == "edition" and isinstance(body, dict):
            if report.get("status", "valid") != "valid":
                raise InventoryError(f"the approval statement's status is {report.get('status')!r}, not 'valid'")
            if collection and body.get("resource") != collection:
                raise InventoryError("the approval's signed resource is not the collection in the report")
            contents = body.get("contents")
            if isinstance(contents, dict):
                sel = Selection(
                    collection,
                    edition,
                    _rows_from_signed_body(contents.get("members")),
                    "the approval's signed body",
                )
                sel.notes.append(
                    "this commons build does not list a pinned edition's members "
                    "(research-commons#325), so the list is the approval's own signed members "
                    "and member rule outcomes were not read"
                )
                sel.approvals = _approvals_of(report, edition)
                return sel
        raise InventoryError(
            "the report pins an edition that is not the current one and does not list its members. "
            "Use a commons build that has research-commons PR #338, or name the approval statement: "
            "--pin <approval id>, or --pin-report with the output of `commons show <approval id> --json`"
        )

    if not current or rv_membership is None:
        raise InventoryError("the collection has no unique current edition to read")
    return from_membership(rv_membership, current, "resource_view.membership (the current edition)")


def inventory_digest_of(selection: Selection) -> str:
    """The one content member with role `inventory`, or raise."""
    found = [member for member, role in selection.content_pairs() if role == INVENTORY_ROLE]
    if not found:
        raise InventoryError(
            "the edition has no content member with role 'inventory': "
            "it does not use the inventory convention, so its files have no names"
        )
    if len(found) > 1:
        raise InventoryError(f"the edition has {len(found)} content members with role 'inventory'; exactly one is allowed")
    if not DIGEST_RE.match(found[0]):
        raise InventoryError(f"the inventory member is not a sha256 digest: {found[0]!r}")
    return found[0]


def inventory_rows(inv_obj: Any) -> list[tuple[str, str, str]]:
    """(path, content, role) for every row of `files`, or raise."""
    if not isinstance(inv_obj, dict):
        raise InventoryError("inventory.json is not a JSON object")
    files = inv_obj.get("files")
    if not isinstance(files, list) or not files:
        raise InventoryError("inventory.json has no non-empty 'files' array")
    rows: list[tuple[str, str, str]] = []
    for idx, entry in enumerate(files):
        if not isinstance(entry, dict):
            raise InventoryError(f"inventory.json files[{idx}] is not an object")
        path, content, role = entry.get("path"), entry.get("content"), entry.get("role")
        validate_rel_path(path)
        if not isinstance(content, str) or not DIGEST_RE.match(content):
            raise InventoryError(f"inventory.json files[{idx}] ({path}) has no sha256 content digest")
        if not isinstance(role, str) or not role:
            raise InventoryError(f"inventory.json files[{idx}] ({path}) has no role")
        rows.append((path, content, role))
    return rows


def inventory_findings(inv_obj: Any, inv_digest: str, selection: Selection | None) -> list[tuple[str, str, dict[str, Any]]]:
    """Every way the inventory disagrees with the convention or with the edition, as (rule, message, detail)."""
    try:
        rows = inventory_rows(inv_obj)
    except InventoryError as exc:
        return [("inventory-invalid", str(exc), {})]
    found = path_set_findings([path for path, _, _ in rows])
    if selection is None:
        return found

    if selection.collection and inv_obj.get("collection") != selection.collection:
        found.append(
            (
                "inventory-collection-mismatch",
                f"inventory.json names collection {inv_obj.get('collection')!r}, "
                f"but the edition belongs to {selection.collection}",
                {},
            )
        )

    listed = Counter((content, role) for _, content, role in rows)
    selected = Counter(selection.content_pairs())
    selected[(inv_digest, INVENTORY_ROLE)] -= 1
    selected = +selected
    for (content, role), n in sorted((listed - selected).items()):
        found.append(
            (
                "inventory-lists-unselected-file",
                f"inventory lists {content} as {role!r} {n} more time(s) than the edition selects it",
                {"content": content, "role": role, "times": n},
            )
        )
    for (content, role), n in sorted((selected - listed).items()):
        found.append(
            (
                "edition-selects-unlisted-file",
                f"the edition selects {content} as {role!r} {n} more time(s) than the inventory lists it",
                {"content": content, "role": role, "times": n},
            )
        )

    if selection.count is not None and selection.endorsed is not None and selection.count != selection.endorsed:
        found.append(
            (
                "edition-member-rules-unmet",
                f"{selection.count - selection.endorsed} of {selection.count} members did not pass the edition's own rules "
                "(see the member list's state column in the commons report)",
                {},
            )
        )
    return found


def inventory_errors(inv_obj: Any, inv_digest: str, selection: Selection | None) -> list[str]:
    """The messages of inventory_findings."""
    return [message for _rule, message, _detail in inventory_findings(inv_obj, inv_digest, selection)]


# ---------------------------------------------------------------- asking commons


def _failure_reason(stdout: bytes) -> str:
    """Commons can return a failed verification or a problem report on stdout."""
    try:
        report = load_json_unique(stdout, "the commons report")
    except (InventoryError, RecursionError):
        return ""
    if not isinstance(report, dict):
        return ""
    causes = report.get("causes")
    fields = [c.get("state") for c in causes if isinstance(c, dict)] if isinstance(causes, list) else []
    fields.extend(report.get(key) for key in ("status", "title", "detail"))
    reason = ", ".join(value for value in fields if isinstance(value, str) and value)
    return json.dumps(reason[:512]) if reason else ""


def _run_commons(binary: str, store_dir: Path, args: list[str]) -> dict[str, Any]:
    try:
        proc = subprocess.run([binary, *args], cwd=str(store_dir), capture_output=True, check=False)
    except OSError as exc:
        raise InventoryError(f"could not run {binary}: {exc}") from exc
    if proc.returncode != 0:
        lines = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        reason = lines[-1] if lines else _failure_reason(proc.stdout)
        message = f"`commons {' '.join(args)}` exited {proc.returncode}"
        raise InventoryError(f"{message}: {reason}" if reason else message)
    report = load_json_unique(proc.stdout, "the commons report")
    if not isinstance(report, dict):
        raise InventoryError("the commons report is not a JSON object")
    return report


def run_commons_report(store_dir: Path, target: str, commons_bin: str | None = None) -> dict[str, Any]:
    """Run `commons verify <target> --json` in the store and return its report.

    `verify` decides the exit code but does not print a statement's signed body.
    When the target is an approval statement and the build does not list a
    pinned edition's members, the body is read with `commons show` and added.
    """
    binary = commons_bin or shutil.which("commons")
    if not binary:
        raise InventoryError("no commons binary found: put the pinned commons executable on PATH")
    report = _run_commons(binary, store_dir, ["verify", target, "--json"])
    pinned = report.get("pinned_edition")
    if (
        report.get("kind") == "edition"
        and "body" not in report
        and isinstance(pinned, dict)
        and not isinstance(pinned.get("membership"), dict)
    ):
        shown = _run_commons(binary, store_dir, ["show", target, "--json"])
        if shown.get("statement") == report.get("statement") and isinstance(shown.get("body"), dict):
            report["body"] = shown["body"]
    return report

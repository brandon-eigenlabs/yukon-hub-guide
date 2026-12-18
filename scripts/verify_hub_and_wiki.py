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

--json prints the audit as one JSON document (schemas/audit-report.schema.json):
every finding with its rule, its scope (store, edition, history or wiki), the ID
of the object it is about and whether it fails the run, plus counts by scope and
by rule. The exit status is the same with and without --json.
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
    inventory_findings,
    inventory_rows,
    load_json_unique,
    run_commons_report,
    selection_from_report,
)

GITHUB_WIKI_ID_RE = re.compile(r"https?://github\.com/[^/]+/[^/]+/blob/wiki")
MAX_GITHUB_BLOB_BYTES = 104857600  # 100 MiB
REPORT_SCHEMA = "yukon-commons-audit/1"
# What a finding is about. `store`: the store as a whole (control files, blob hashes, signer logs);
# always a failure. `edition`: the chosen edition, its inventory and the files it selects; a failure.
# `history`: a disclosure or JSON-LD finding about a statement the same signer later replaced, or about
# a file the chosen edition does not select; a failure only with --strict-history. `wiki`: the reading
# copy compared with the inventory; a failure.
SCOPES = ("store", "edition", "history", "wiki")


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


class WikiUnreadable(Exception):
    """git could not read the reading copy at the ref the caller gave."""


def read_wiki_from_git_ref(store_dir: Path, ref: str) -> dict[str, bytes]:
    """The files of the reading copy at `ref`. Raises WikiUnreadable when git cannot read them."""

    def git(*args: str) -> bytes:
        try:
            done = subprocess.run(["git", "-C", str(store_dir), *args], capture_output=True)
        except OSError as exc:  # git is not installed, or cannot be started
            raise WikiUnreadable(f"cannot run git to read the wiki ref '{ref}': {exc}") from exc
        if done.returncode != 0:
            said = done.stderr.decode("utf-8", "replace").strip().splitlines()
            raise WikiUnreadable(
                f"git cannot read the wiki ref '{ref}': {said[-1] if said else f'git exited {done.returncode}'}"
            )
        return done.stdout

    files: dict[str, bytes] = {}
    for name in git("ls-tree", "-r", "--name-only", "-z", ref).split(b"\x00"):
        if not name:
            continue
        try:
            rel = name.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise WikiUnreadable(f"the wiki ref '{ref}' holds a file whose name is not UTF-8: {name!r}") from exc
        files[rel] = git("show", f"{ref}:{rel}")
    return files


class _Audit:
    """Collects findings while the store is read.

    A finding about one file's disclosures cannot be placed until the chosen
    edition's inventory has been read, so those wait in `pending` and are
    placed by settle().
    """

    def __init__(self) -> None:
        self.findings: list[dict[str, Any]] = []
        self.pending: list[tuple[str, str, int, dict[str, Any]]] = []  # (signer, blob hex, seq, finding)
        self.latest_authored: dict[tuple[str, str], tuple[int, str]] = {}  # (signer, blob hex) -> (seq, statement)
        self.selected: set[str] | None = None  # blob hexes of the chosen edition, once its inventory is read
        self.statements: dict[str, dict[str, Any]] = {}
        self.edition: dict[str, Any] | None = None

    def add(self, rule: str, scope: str, message: str, kind: str, ident: str, **more: Any) -> None:
        self.findings.append(
            {"rule": rule, "scope": scope, "fails": True, "object": {"kind": kind, "id": ident}, "message": message, **more}
        )

    def defer(self, about: tuple[str, str, int], rule: str, message: str, kind: str, ident: str, **more: Any) -> None:
        """Hold a finding about one file's disclosures; `about` is (signer, blob hex, seq of the statement)."""
        finding = {"rule": rule, "scope": "store", "fails": True, "object": {"kind": kind, "id": ident}, "message": message, **more}
        self.pending.append((*about, finding))

    def settle(self, strict_history: bool) -> None:
        """Place each waiting finding: the store, the chosen edition, or its history."""
        for signer, bhex, seq, finding in self.pending:
            if self.selected is None:
                pass  # no edition was read: the finding is about the store, as before pins existed
            elif bhex not in self.selected:
                finding.update(scope="history", fails=strict_history, reason="not-selected")
            elif seq >= 0 and self.latest_authored.get((signer, bhex), (seq, ""))[0] != seq:
                later_seq, later_id = self.latest_authored[(signer, bhex)]
                finding.update(
                    scope="history", fails=strict_history, reason="replaced",
                    replaced_by={"statement": later_id, "seq": later_seq},
                )
            else:
                finding["scope"] = "edition"
            self.findings.append(finding)
        self.pending = []


def audit_hub(
    store_dir: Path,
    inventory_digest: str | None = None,
    wiki_dir: Path | None = None,
    wiki_git_ref: str | None = None,
    selection: Selection | None = None,
    notes: list[str] | None = None,
    history: list[str] | None = None,
    findings: list[dict[str, Any]] | None = None,
    edition: dict[str, Any] | None = None,
) -> list[str]:
    """Audit the store and return every failing finding as text. An empty list is a pass.

    `selection` is an authorized edition's member list read from a `commons`
    report (see hub_inventory.selection_from_report). `notes`, when given,
    receives one line per thing that was checked or deliberately not checked.

    `history`, when given and an edition's inventory was read, receives the
    disclosure and JSON-LD findings that are not about that edition: an
    `authored` statement the same signer later replaced, or one about a file the
    edition does not select. A signed log cannot be rewritten, so a hub that
    predates this guide carries such statements for good. Without `history`
    every finding is returned as an error, as before.

    `findings`, when given, receives one record per finding, failing or not:
    `rule`, `scope` (one of SCOPES), `fails`, `object` (`kind` and `id`),
    `message`, and what else is known about it (see audit_report). `edition`,
    when given, receives what was learned about the chosen edition.
    """
    if notes is None:
        notes = []
    audit = _Audit()
    try:
        _audit(store_dir, inventory_digest, wiki_dir, wiki_git_ref, selection, notes, audit)
    finally:
        audit.settle(strict_history=history is None)
    if history is not None:
        history.extend(f["message"] for f in audit.findings if not f["fails"])
    if findings is not None:
        findings.extend(audit.findings)
    if edition is not None and audit.edition is not None:
        edition.update(audit.edition)
    return [f["message"] for f in audit.findings if f["fails"]]


def _whole_number(value: Any) -> int | None:
    """A sequence number or a count as JSON has one: a non-negative integer, and not `true`."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _is_statement_id(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64_RE.match(value))


def _fit_finding(finding: dict[str, Any]) -> dict[str, Any]:
    """A finding as the report schema allows it, whatever a statement or a `commons` report held.

    The audit reads files it did not write. A value of the wrong shape (a digest
    that is not sha256 hex, a statement ID that is not 64 hex characters, a
    sequence number that is not a whole number) is left out of the finding's
    typed fields. `message` still says it.
    """
    out = dict(finding)
    if "seq" in out:
        out["seq"] = _whole_number(out["seq"])
    if "content" in out and not (isinstance(out["content"], str) and DIGEST_RE.match(out["content"])):
        del out["content"]
    if "signer" in out and not isinstance(out["signer"], str):
        del out["signer"]
    later = out.get("replaced_by")
    if later is not None and not (isinstance(later, dict) and _is_statement_id(later.get("statement")) and _whole_number(later.get("seq")) is not None):
        del out["replaced_by"]
    if "statements" in out:
        out["statements"] = [sid for sid in out["statements"] if _is_statement_id(sid)]
    return out


def _fit_edition(edition: dict[str, Any] | None) -> dict[str, Any] | None:
    """The chosen edition as the report schema allows it: an approval row that is not about a statement ID is left out."""
    if not edition:
        return None

    def text(value: Any) -> str | None:
        return value if isinstance(value, str) else None

    out = dict(edition)
    out["approvals"] = [
        {"statement": row["statement"], "signer": text(row.get("signer")), "seq": _whole_number(row.get("seq")), "counted": text(row.get("counted"))}
        for row in edition.get("approvals", [])
        if _is_statement_id(row.get("statement"))
    ]
    return out


def audit_report(
    findings: list[dict[str, Any]],
    notes: list[str],
    edition: dict[str, Any] | None,
    strict_history: bool,
) -> dict[str, Any]:
    """The audit as one JSON-serialisable document (schemas/audit-report.schema.json).

    `counts.by_scope` has every scope, zero included, so "the chosen edition
    has no findings" can be read directly. `counts.by_rule` maps each rule that
    fired to its count per scope.
    """
    findings = [_fit_finding(f) for f in findings]
    by_scope = {scope: 0 for scope in SCOPES}
    by_rule: dict[str, dict[str, int]] = {}
    for f in findings:
        by_scope[f["scope"]] += 1
        per_rule = by_rule.setdefault(f["rule"], {})
        per_rule[f["scope"]] = per_rule.get(f["scope"], 0) + 1
    failures = sum(1 for f in findings if f["fails"])
    return {
        "schema": REPORT_SCHEMA,
        "result": "fail" if failures else "pass",
        "strict_history": strict_history,
        "edition": _fit_edition(edition),
        "counts": {
            "findings": len(findings),
            "failures": failures,
            "by_scope": by_scope,
            "by_rule": {rule: by_rule[rule] for rule in sorted(by_rule)},
        },
        "findings": findings,
        "checked": notes,
    }


def _audit(
    store_dir: Path,
    inventory_digest: str | None,
    wiki_dir: Path | None,
    wiki_git_ref: str | None,
    selection: Selection | None,
    notes: list[str],
    audit: _Audit,
) -> None:

    # 1. Control-plane checks
    rc_store = store_dir / "rc-store"
    if not rc_store.is_file():
        audit.add("store-marker-missing", "store", "missing rc-store marker", "file", "rc-store")
    else:
        try:
            marker = json.loads(rc_store.read_text(encoding="utf-8"))
            if marker.get("layout") != "rc-store/1":
                audit.add("store-marker-invalid", "store", f"unexpected rc-store layout: {marker}", "file", "rc-store")
        except json.JSONDecodeError as exc:
            audit.add("store-marker-invalid", "store", f"invalid rc-store JSON: {exc}", "file", "rc-store")

    if not (store_dir / ".gitattributes").is_file():
        audit.add(
            "gitattributes-missing", "store",
            "missing .gitattributes (required to protect blobs/** and statements/** from Git text filtering)",
            "file", ".gitattributes",
        )

    if not (store_dir / ".github" / "workflows" / "hub-check.yml").is_file():
        audit.add(
            "hub-check-missing", "store", "missing .github/workflows/hub-check.yml CI gate",
            "file", ".github/workflows/hub-check.yml",
        )

    policy_path = store_dir / "hub-policy.json"
    if not policy_path.is_file():
        audit.add("hub-policy-missing", "store", "missing hub-policy.json", "file", "hub-policy.json")
    else:
        try:
            pol = json.loads(policy_path.read_text(encoding="utf-8"))
            lim = pol.get("limits")
            if not isinstance(lim, dict) or "blob_bytes" not in lim:
                audit.add(
                    "hub-policy-invalid", "store",
                    "hub-policy.json must set an explicit limits.blob_bytes (empty limits: {} inherits 1 GiB)",
                    "file", "hub-policy.json",
                )
            elif not isinstance(lim["blob_bytes"], int) or lim["blob_bytes"] <= 0 or lim["blob_bytes"] > MAX_GITHUB_BLOB_BYTES:
                audit.add(
                    "hub-policy-invalid", "store",
                    f"hub-policy.json limits.blob_bytes={lim['blob_bytes']} must be in 1..{MAX_GITHUB_BLOB_BYTES}",
                    "file", "hub-policy.json",
                )
        except json.JSONDecodeError as exc:
            audit.add("hub-policy-invalid", "store", f"invalid hub-policy.json: {exc}", "file", "hub-policy.json")

    # 2. Blob integrity
    held_blobs: dict[str, bytes] = {}
    blobs_dir = store_dir / "blobs" / "sha256"
    if blobs_dir.is_dir():
        for p in sorted(blobs_dir.iterdir()):
            if not p.is_file():
                continue
            if not HEX64_RE.match(p.name):
                audit.add(
                    "blob-name-invalid", "store", f"invalid blob filename under blobs/sha256/: {p.name}",
                    "file", f"blobs/sha256/{p.name}",
                )
                continue
            data = p.read_bytes()
            actual = sha256_hex(data)
            if actual != p.name:
                audit.add(
                    "blob-hash-mismatch", "store", f"blob hash mismatch: {p.name} hashes to {actual}",
                    "blob", f"sha256:{p.name}", actual=f"sha256:{actual}",
                )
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
                rel_name = sp.relative_to(store_dir).as_posix()
                if not HEX64_RE.match(sp.name):
                    audit.add("statement-name-invalid", "store", f"invalid statement filename: {rel_name}", "file", rel_name)
                    continue
                try:
                    st = json.loads(sp.read_text(encoding="utf-8"))
                except json.JSONDecodeError as exc:
                    audit.add("statement-json-invalid", "store", f"invalid statement JSON {rel_name}: {exc}", "file", rel_name)
                    continue

                signer = st.get("signer", signer_dir.name)
                by_signer[signer][sp.name] = st
                audit.statements[sp.name] = st
                kind = st.get("kind")
                body = st.get("body") or {}
                if isinstance(body, dict):
                    collect_referenced_blobs(body, referenced_blobs)

                if kind == "authored":
                    content = body.get("content") or {}
                    dm = DIGEST_RE.match(str(content.get("digest", "")))
                    bhex = dm.group(1) if dm else ""
                    seq_n = _whole_number(st.get("seq"))
                    seq_n = -1 if seq_n is None else seq_n
                    key = (str(signer), bhex)
                    if seq_n >= audit.latest_authored.get(key, (-1, ""))[0]:
                        audit.latest_authored[key] = (seq_n, sp.name)

                    def disclosure(rule: str, message: str) -> None:
                        more: dict[str, Any] = {"signer": str(signer), "seq": seq_n if seq_n >= 0 else None}
                        if bhex:
                            more["content"] = f"sha256:{bhex}"
                        audit.defer((str(signer), bhex, seq_n), rule, message, "statement", sp.name, **more)

                    if not isinstance(body.get("type"), str) or not body["type"].strip():
                        disclosure("authored-type-missing", f"authored statement {sp.name} missing type")
                    if not isinstance(body.get("licence"), str) or not body["licence"].strip():
                        disclosure("authored-licence-undeclared", f"authored statement {sp.name} has undeclared licence (R6 blocker)")
                    avail = body.get("availability")
                    if not isinstance(avail, dict) or "obtainable" not in avail or "redistribution" not in avail:
                        disclosure("authored-availability-undeclared", f"authored statement {sp.name} has undeclared availability (R7)")
                    if content.get("media_type") == "application/ld+json" and bhex in held_blobs and bhex not in jsonld_seen:
                        jsonld_seen.add(bhex)
                        try:
                            ld = json.loads(held_blobs[bhex].decode("utf-8"))
                            found: list[str] = []
                            check_jsonld_ids(ld, f"blob {bhex[:12]}", found)
                            if found:
                                audit.defer(
                                    ("", bhex, -1), "jsonld-mutable-id",
                                    f"JSON-LD blob {bhex}: {len(found)} @id value(s) are mutable GitHub wiki URLs; first: {found[0]}",
                                    "blob", f"sha256:{bhex}", count=len(found),
                                )
                        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                            audit.add("jsonld-invalid", "store", f"invalid JSON-LD blob {bhex}: {exc}", "blob", f"sha256:{bhex}")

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
            audit.add("log-root-missing", "store", f"signer {signer}: detached log (no seq=0 root statement held)", "signer", str(signer))
        elif len(roots) > 1:
            audit.add(
                "log-fork", "store", f"signer {signer}: FORK at seq=0 ({len(roots)} root statements)",
                "signer", str(signer), statements=sorted(roots),
            )

        children: dict[str, list[str]] = defaultdict(list)
        for sid, st in stmts.items():
            seq = st.get("seq")
            prev = st.get("prev")
            if seq == 0:
                if prev is not None:
                    audit.add(
                        "log-root-has-prev", "store", f"signer {signer}: seq=0 statement {sid} has non-null prev",
                        "statement", sid, signer=str(signer),
                    )
                continue
            if not isinstance(prev, str) or prev not in stmts:
                audit.add(
                    "statement-detached", "store", f"signer {signer}: detached statement {sid} (seq={seq}, missing prev={prev})",
                    "statement", sid, signer=str(signer),
                )
                continue
            parent_seq = stmts[prev].get("seq")
            if isinstance(parent_seq, int) and isinstance(seq, int) and seq != parent_seq + 1:
                audit.add(
                    "log-seq-gap", "store", f"signer {signer}: non-contiguous seq on {sid} (seq={seq}, prev seq={parent_seq})",
                    "statement", sid, signer=str(signer),
                )
            children[prev].append(sid)

        for prev_id, kids in children.items():
            if len(kids) > 1:
                audit.add(
                    "log-fork", "store", f"signer {signer}: FORK after {prev_id[:12]} ({len(kids)} branches)",
                    "statement", prev_id, signer=str(signer), statements=sorted(kids),
                )

    # Unreferenced blobs
    for bhex in sorted(held_blobs):
        if bhex not in referenced_blobs:
            audit.add("blob-unreferenced", "store", f"unreferenced orphan blob in blobs/sha256/{bhex}", "blob", f"sha256:{bhex}")

    notes.append(
        f"store: {len(held_blobs)} blobs re-hashed, "
        f"{sum(len(v) for v in by_signer.values())} statements read from {len(by_signer)} signer log(s)"
    )

    # 4. The inventory of one edition
    wiki_wanted = wiki_dir is not None or wiki_git_ref is not None
    inv_dig: str | None = None
    chosen_by = ""
    if selection is not None:
        try:
            inv_dig = inventory_digest_of(selection)
        except InventoryError as exc:
            audit.add("edition-inventory-member", "edition", str(exc), "edition", selection.edition or "")
            return
        if inventory_digest and inventory_digest != inv_dig:
            audit.add(
                "inventory-digest-mismatch", "edition",
                f"--inventory-digest {inventory_digest} is not the inventory of edition {selection.edition}: "
                f"that edition selects {inv_dig}",
                "edition", selection.edition or "",
            )
            return
        chosen_by = "commons-report"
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
        chosen_by = "caller"
        notes.append(
            f"inventory {inv_dig} was named by the caller: nothing here checked that an authorized "
            "edition selects it (pass --pin)"
        )
    elif wiki_wanted:
        if latest_edition_inv:
            inv_dig = latest_edition_inv[1]
            chosen_by = "highest-seq-on-disk"
            notes.append(
                f"WARNING: inventory {inv_dig} was picked from the highest-numbered edition statement on "
                "disk, without asking whether that edition is authorized (pass --pin)"
            )
        else:
            audit.add(
                "edition-not-chosen", "wiki",
                "cannot check wiki parity: pass --pin, or --inventory-digest, for an edition with a role='inventory' member",
                "store", "",
            )
            return

    if inv_dig is None:
        notes.append("no edition chosen: inventory and wiki not checked")
        return

    approvals = []
    for row in selection.approvals if selection is not None else []:
        held = audit.statements.get(row["statement"], {})
        approvals.append(
            {
                "statement": row["statement"],
                "signer": row["signer"] if isinstance(row.get("signer"), str) and row["signer"] else held.get("signer"),
                "seq": _whole_number(held.get("seq")),
                "counted": row.get("counted") if isinstance(row.get("counted"), str) else None,
            }
        )
    audit.edition = {
        "collection": selection.collection if selection is not None else None,
        "edition": selection.edition if selection is not None else None,
        "inventory": inv_dig,
        "chosen_by": chosen_by,
        "files": None,
        "approvals": approvals,
    }

    m = DIGEST_RE.match(inv_dig)
    if not m:
        audit.add("inventory-digest-invalid", "edition", f"inventory digest is not sha256:<64 hex>: {inv_dig}", "blob", inv_dig)
        return
    if m.group(1) not in held_blobs:
        audit.add("inventory-not-held", "edition", f"inventory blob not held in store: {inv_dig}", "blob", inv_dig)
        return

    try:
        inv_obj = load_json_unique(held_blobs[m.group(1)], "inventory.json blob")
    except InventoryError as exc:
        audit.add("inventory-invalid", "edition", str(exc), "blob", inv_dig)
        return

    for rule, message, detail in inventory_findings(inv_obj, inv_dig, selection):
        audit.add(rule, "edition", f"inventory: {message}", "blob", inv_dig, **detail)
    try:
        rows = inventory_rows(inv_obj)
    except InventoryError:
        return
    audit.selected = {content[len("sha256:"):] for _path, content, _role in rows} | {m.group(1)}
    audit.edition["files"] = len(rows)
    for _path, content, _role in rows:
        if content[len("sha256:"):] not in held_blobs:
            audit.add(
                "inventory-file-not-held", "edition", f"inventory names a blob the store does not hold: {content} ({_path})",
                "blob", content, path=_path,
            )
    if selection is not None:
        notes.append(f"inventory: {len(rows)} paths checked; collection and (content, role) pairs compared with the edition")
    else:
        notes.append(f"inventory: {len(rows)} paths checked; not compared with any edition")

    # 5. Wiki parity check (optional)
    if not wiki_wanted:
        notes.append("no wiki given: reading copy not checked")
        return

    expected: dict[str, str] = {INVENTORY_PATH: inv_dig}
    for path, content, _role in rows:
        expected[path] = content

    if wiki_dir is not None:
        actual_files = read_wiki_from_dir(wiki_dir)
    else:
        assert wiki_git_ref is not None
        try:
            actual_files = read_wiki_from_git_ref(store_dir, wiki_git_ref)
        except WikiUnreadable as exc:
            audit.add("wiki-unreadable", "wiki", str(exc), "ref", wiki_git_ref)
            notes.append(f"wiki: the ref '{wiki_git_ref}' could not be read, so the reading copy was not compared")
            return

    for rel, exp_digest in sorted(expected.items()):
        if rel not in actual_files:
            audit.add("wiki-file-missing", "wiki", f"wiki missing expected file: {rel}", "path", rel, expected=exp_digest)
            continue
        got = "sha256:" + sha256_hex(actual_files[rel])
        if got != exp_digest:
            audit.add(
                "wiki-digest-mismatch", "wiki", f"wiki digest mismatch for {rel}: expected {exp_digest}, got {got}",
                "path", rel, expected=exp_digest, actual=got,
            )

    for rel in sorted(actual_files):
        if rel not in expected:
            audit.add("wiki-file-unsigned", "wiki", f"wiki contains extra unsigned file not in inventory.json: {rel}", "path", rel)

    notes.append(f"wiki: {len(actual_files)} files compared with the inventory, both ways")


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
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the audit as one JSON document on stdout instead of text: every finding with its rule, scope "
        "and object ID, and counts by scope and by rule (schemas/audit-report.schema.json)",
    )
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
        if args.json:
            unread = {
                "rule": "pin-unreadable", "scope": "edition", "fails": True,
                "object": {"kind": "report", "id": args.pin or args.pin_report.name}, "message": str(exc),
            }
            print(json.dumps(audit_report([unread], [], None, args.strict_history), indent=2))
        print(f"FAIL: {exc}", file=sys.stderr)
        print("Audit failed with 1 finding(s).", file=sys.stderr)
        return 1

    notes: list[str] = []
    history: list[str] | None = None if args.strict_history else []
    findings: list[dict[str, Any]] = []
    edition: dict[str, Any] = {}
    errors = audit_hub(
        store_dir=store_dir,
        inventory_digest=args.inventory_digest,
        wiki_dir=args.wiki_dir.resolve() if args.wiki_dir else None,
        wiki_git_ref=args.wiki_git_ref,
        selection=selection,
        notes=notes,
        history=history,
        findings=findings,
        edition=edition,
    )
    if args.json:
        print(json.dumps(audit_report(findings, notes, edition, args.strict_history), indent=2))
    else:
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

    if not args.json:
        print("PASS: no findings in what was checked above. Signatures and authorization are `commons fsck` and `commons verify`.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

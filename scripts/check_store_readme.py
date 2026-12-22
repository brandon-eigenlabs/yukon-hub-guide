#!/usr/bin/env python3
"""Compare an unsigned store README with an independently specified approval.

Only the guide's structured Markdown and literal shell examples are in scope.
No command from the document is executed. This check is separate from push CI.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_inventory import (HEX64_RE, InventoryError, inventory_digest_of, load_json_unique,
                           run_commons_report, selection_from_report)


def expected(report, approval, number):
    sel = selection_from_report(report)
    if (report.get("statement") != approval or report.get("kind") != "edition"
            or not sel.collection or not sel.edition or not report.get("pinned_edition")
            or not any(a["statement"] == approval and a["counted"] == "counted"
                       for a in sel.approvals)):
        raise InventoryError("supply a counted approval statement ID for this edition")
    return {"collection": sel.collection, "edition": sel.edition, "approval": approval,
            "inventory": inventory_digest_of(sel), "store": "edition-" + number,
            "wiki": "wiki-" + number, "reader": "reader-" + number,
            "members": str(sel.count if sel.count is not None else len(sel.rows))}


def section(text, name):
    heading = re.search(rf"(?im)^(#{{1,6}})[ \t]+(?:{name})\b[^\n]*", text)
    if not heading:
        return None
    rest = text[heading.end():]
    return heading[0] + re.split(r"(?m)^#{1," + str(len(heading[1])) + r"}[ \t]", rest, maxsplit=1)[0]


def commit(store, tag):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]*", tag) or ".." in tag:
        return None
    p = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "refs/tags/" + tag + "^{commit}"],
                       cwd=store, capture_output=True)
    return p.stdout.strip() if not p.returncode else None


def option(words, *flags):
    for i, word in enumerate(words):
        flag, sep, val = word.partition("=")
        if flag in flags:
            yield val if sep else (words[i + 1] if i + 1 < len(words) else "")


def commands(text):
    """Read command lines, including continuations, only in shell fences."""
    for block in re.finditer(r"(?ms)^```(?:sh|bash|shell|zsh)?[ \t]*\n(.*?)^```[ \t]*$", text):
        for line in block[1].replace("\\\n", " ").splitlines():
            try:
                lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|")
                lexer.whitespace_split = True
                words = []
                for word in lexer:
                    if word in (";", "&&", "||", "|", "&"):
                        if words:
                            yield words
                        words = []
                    else:
                        words.append(word)
                if words:
                    yield words
            except ValueError:
                yield ["<unsupported>"]


class Check:
    def __init__(self, store, values):
        self.store = store
        self.values = values
        self.findings = []
        self.seen = set()

    def note(self, where, field, problem, want, got):
        self.findings.append(dict(section=where, field=field, result=problem,
                                  expected=want, observed=got))

    def compare(self, where, field, key, got, *, alias=False):
        self.seen.add((where, field))
        want = self.values[key]
        if got == want:
            return
        if not got:
            problem = "missing"
        elif "$" in got or "`" in got:
            problem = "unresolved"
        elif alias:
            a, b = commit(self.store, want), commit(self.store, got)
            problem = "unverified" if not a or not b else "alias" if a == b else "mismatch"
        else:
            problem = "mismatch"
        self.note(where, field, problem, want, got)

    def tag(self, where, key, cell):
        link = re.fullmatch(r"\[([^\]]+)\]\(([^)]+)\)", cell)
        self.compare(where, key, key, link[1] if link else cell)
        if link:
            target = link[2].partition("/tree/")[2].rstrip("/")
            self.compare(where, key + " link", key, target)

    def snapshot(self, text):
        heading, _, text = text.partition("\n")
        for tag in re.findall(r"\bedition-[0-9]+\b", heading):
            self.compare("snapshot", "heading tag", "store", tag)
        text = text.replace("`", "").replace("*", "")
        for key, label in (("store", "edition tag"), ("wiki", "wiki tag"),
                           ("reader", "reader tag"), ("collection", "collection(?: resource)? ID"),
                           ("edition", "(?:current )?edition ID"), ("approval", "approval(?: statement(?: ID)?| ID|(?=:))"),
                           ("inventory", r"(?:signed )?inventory(?: \(inventory.json\))?(?: digest)?")):
            matches = re.findall(rf"(?i)\b{label}:?[ \t]+(\S+)", text)
            if not matches and key != "reader":
                self.compare("snapshot", key, key, None)
            for val in matches:
                if key in ("store", "wiki", "reader"):
                    self.tag("snapshot", key, val)
                else:
                    self.compare("snapshot", key, key, val.rstrip("),."))
        for n in re.findall(r"(?i)\b(\d+) (?:curated |signed )?members\b|\bmembers:\s*(\d+)", text):
            self.compare("snapshot", "members", "members", n[0] or n[1])

    def table(self, text):
        def cells(line):
            return [x.strip().replace("`", "") for x in line.strip().strip("|").split("|")]

        lines = [cells(line) for line in text.splitlines() if line.lstrip().startswith("|")]
        labels = {"edition": "store", "edition tag": "store", "store tag": "store", "wiki": "wiki",
                  "wiki tag": "wiki", "reader tag": "reader", "members": "members", "member count": "members",
                  "edition id": "edition", "approval statement id": "approval", "approval id": "approval",
                  "inventory": "inventory", "inventory digest": "inventory", "collection id": "collection"}
        cols = [labels.get(c.lower().strip("*")) for c in lines[0]] if lines else []
        required = {"store", "wiki", "edition", "approval", "members"}
        if not required.issubset(cols) or any(cols.count(c) > 1 for c in required):
            self.note("table", "headers", "unsupported", sorted(required), cols)
            return
        matches = []
        for row in lines[1:]:
            if any(key in ("store", "wiki", "edition", "approval") and self.values[key] in value
                   for key, value in zip(cols, row)):
                matches.append(row)
        if len(matches) != 1:
            self.note("table", "matching rows", "missing" if not matches else "ambiguous", 1, len(matches))
            return
        row = matches[0]
        if len(row) != len(cols):
            self.note("table", "columns", "unsupported", len(cols), len(row))
            return
        for key, value in zip(cols, row):
            if key in ("store", "wiki", "reader"):
                self.tag("table", key, value)
            elif key:
                self.compare("table", key, key, value)

    def citation(self, text):
        text = text.replace("`", "")
        for key, label in (("store", "store tag"), ("wiki", "wiki tag"), ("collection", "collection ID")):
            for val in re.findall(rf"(?i){label}:\s*([^\s,)]+)", text) or [None]:
                self.compare("citation", key, key, val)
        for val in re.findall(r"/tree/([^)\s]+)", text) or [None]:
            self.compare("citation", "link", "wiki", val)

    def offline(self, text):
        def check(field, key, value, alias=False):
            self.compare("verification", field, key, value, alias=alias)

        for words in commands(text):
            if words[0] == "<unsupported>":
                self.note("verification", "command", "unsupported", "literal arguments", None)
            elif words[:2] == ["git", "clone"] and not any("/yukon-hub-guide" in w for w in words):
                for val in list(option(words, "-b", "--branch")) or [None]:
                    check("clone", "store", val, True)
            elif words[:2] == ["git", "fetch"]:
                for spec in words[2:]:
                    if spec.lstrip("+").startswith("refs/tags/") or "$" in spec:
                        src, _, dest = spec.lstrip("+").partition(":")
                        check("fetch source", "wiki", src.removeprefix("refs/tags/"), True)
                        check("fetch destination", "wiki", dest.removeprefix("refs/tags/"), True)
            elif words[:2] == ["commons", "pull"]:
                name = words[-1].rstrip("/").split("/")[-1]
                check("archive", "store", name[name.rfind("edition-"):] if "edition-" in name else name)
            elif words[:2] in (["commons", "verify"], ["commons", "show"]):
                key = "approval" if words[1] == "verify" else "collection"
                args = [w for w in words[2:] if not w.startswith("-")]
                for val in args or [None]:
                    if val not in (self.values["edition"], self.values["inventory"]):
                        check(words[1], key, val)
            elif any(w.split("/")[-1] == "verify_hub_and_wiki.py" for w in words[:4]):
                for flag, key in (("--pin", "approval"), ("--wiki-git-ref", "wiki")):
                    for val in list(option(words, flag)) or [None]:
                        check(flag, key, val, key == "wiki")
        for field, key in (("clone", "store"), ("fetch source", "wiki"), ("fetch destination", "wiki"),
                           ("show", "collection"), ("verify", "approval"), ("--pin", "approval"),
                           ("--wiki-git-ref", "wiki")):
            if ("verification", field) not in self.seen:
                check(field, key, None)

    def run(self, text):
        for name, pattern, handler in (("snapshot", "current snapshot|snapshot", self.snapshot),
                                       ("table", "editions|edition history", self.table),
                                       ("citation", "cite this hub", self.citation),
                                       ("verification", "offline verification|verify the snapshot|verification", self.offline)):
            body = section(text, pattern)
            if body is not None:
                handler(body)
            elif name != "citation":
                self.note(name, "heading", "missing", pattern, None)
        return self.findings


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--store", type=Path, required=True)
    p.add_argument("--approval", required=True)
    p.add_argument("--number", required=True, help="edition number with three or more digits, e.g. 013")
    p.add_argument("--commons-bin")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--tagged", action="store_true", help="read README.md from the local edition tag")
    group.add_argument("--readme", type=Path, help="candidate README (default: store README.md)")
    args = p.parse_args(argv)
    if not HEX64_RE.fullmatch(args.approval) or not re.fullmatch("[0-9]{3,}", args.number):
        p.error("expected a full approval ID and an edition number with three or more digits")
    try:
        report = run_commons_report(args.store, args.approval, args.commons_bin)
        values = expected(report, args.approval, args.number)
        digest = values["inventory"]
        raw = (args.store / "blobs" / "sha256" / digest[7:]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest[7:]:
            raise InventoryError("inventory digest mismatch")
        inventory = load_json_unique(raw, "selected inventory")
        if not isinstance(inventory, dict) or inventory.get("tag") != values["store"]:
            raise InventoryError("the approval's inventory does not name the requested edition tag")
        if args.tagged:
            ref = "refs/tags/" + values["store"] + ":README.md"
            text = subprocess.run(["git", "show", ref], cwd=args.store, capture_output=True,
                                  check=True).stdout.decode("utf-8")
        else:
            text = (args.readme or args.store / "README.md").read_text(encoding="utf-8")
        findings = Check(args.store, values).run(text)
    except (OSError, UnicodeError, InventoryError, subprocess.CalledProcessError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    passed = all(f["result"] == "alias" for f in findings)
    print(json.dumps({"passed": passed, "expected": values, "findings": findings}, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

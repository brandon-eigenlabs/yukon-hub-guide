#!/usr/bin/env python3
"""Compile a staged Yukon Commons Hub wiki directory into signed-ready rc-store/1 drafts.

Pure Python 3 standard library (no external dependencies).

Validates:
  - Relative Markdown links resolve inside --staging-dir.
  - JSON/JSON-LD files contain no integers outside I-JSON bounds (|n| <= 2^53 - 1).
  - JSON-LD files do not hardcode mutable github.com/.../blob/wiki @id URLs.
  - Every `cites`, `submissions` and `relations` entry in page frontmatter names at most one
    staged file. A reference that fits two files is refused; one that fits none is reported.
  - Every relation is a typed Yukon relation, a name in the IANA Link Relations registry, or
    an http(s) or urn URI.

Generates inside --staging-dir:
  - data/semantic-graph.jsonld (with portable urn:rc:sha256:<hex> @ids)
  - inventory.json (mapping every other reading file path to sha256, role, type, licence)

Emits into --out-drafts:
  - edition.json (curated collection edition draft listing inventory.json + all files)
  - describes/*.json (signed-ready describes drafts using RFC 8288 "url"/"content"/"resource"),
    one for each new or changed file other than the inventory, and one for each unchanged file
    whose links may lead somewhere else now (see moved_links)
  - publish-plan.json (ordered manifest of new/changed blobs with --supersedes links)
  - publish-commands.sh (executable script supporting both Tier 1 bare-key and Tier 2 rc/2 identity)
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import sys
import urllib.parse
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_SAFE_INT = 9007199254740991  # 2^53 - 1 (I-JSON / RFC 7493)
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
GITHUB_WIKI_ID_RE = re.compile(r"https?://github\.com/[^/]+/[^/]+/blob/wiki")
MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(([^)]+)\)")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
ABSOLUTE_REL_RE = re.compile(r"^(https?://|urn:)\S+$")
# Characters RDF does not allow inside an IRI as written: the IRIREF production of RDF 1.1
# N-Triples excludes #x00-#x20 and <>"{}|^`\ (DEL is refused here as well). What a processor does
# with one differs: jsonld.js 9.0.0 and PyLD 3.3.0 drop a triple whose IRI has a space, and each
# takes its own language's `\s` for a space. That is every Unicode space (U+00A0, U+2003, U+3000
# and the rest), and in jsonld.js U+FEFF as well. So these are refused in a URL or a relation
# URI, and percent-escaped in a logical ID, where everything but letters, digits and the
# characters of LOGICAL_ID_SAFE is escaped.
LOGICAL_ID_SAFE = "-._~!$&'()*+,;=:@/"
IRI_UNSAFE_RE = re.compile(r"[\x00-\x20<>\"{}|\\^`\x7f\s﻿]")
YUKON_REL_NS = "https://w3id.org/research-commons/yukon/rel/"
RC_VOCAB_NS = "https://w3id.org/research-commons/vocab#"
DCT_RELATION = "http://purl.org/dc/terms/relation"
# RFC 4287, section 4.2.7.2: a registered link relation name is equivalent to this prefix plus the name.
IANA_REL_NS = "http://www.iana.org/assignments/relation/"
SCHEMA_ORG_DOCUMENT = "https://schema.org/DigitalDocument"

# The shortest submission ID this script will match by prefix. The lineage schema
# (schemas/submissions.schema.json) allows short IDs of 6 to 16 characters.
MIN_SHORT_ID = 6

# How many unresolved references are printed one by one. All of them go into publish-plan.json.
MAX_PRINTED_NOTES = 20

CONTROLLED_ROLES = {
    "contract",
    "inventory",
    "guide",
    "overview",
    "bibliography",
    "frontier-data",
    "lineage-data",
    "leads-data",
    "semantic-graph",
    "concept",
    "paper-note",
    "submission-note",
    "lead",
    "negative-result",
    "report",
}

TYPED_RELATIONS = {
    "cites",
    "derives-from",
    "implements",
    "bounds",
    "extends",
    "refutes",
    "motivates",
}

# The names in the IANA Link Relations registry (https://www.iana.org/assignments/link-relations/),
# as last updated 2026-06-12. A `describes` link's `rel` is one of these or an absolute URI
# (research-commons docs/DESIGN-notes-wire-format.md, section 5). `commons` does not check it.
IANA_LINK_RELATIONS = frozenset(
    "about acl alternate amphtml api-catalog appendix apple-touch-icon apple-touch-startup-image archives "
    "author blocked-by bookmark c2pa-manifest canonical chapter cite-as collection compression-dictionary "
    "contents convertedfrom copyright create-form current deprecation describedby describes disclosure "
    "dns-prefetch dpp duplicate edit edit-form edit-media enclosure external first geofeed glossary help "
    "hosts hub ice-server icon index intervalafter intervalbefore intervalcontains intervaldisjoint "
    "intervalduring intervalequals intervalfinishedby intervalfinishes intervalin intervalmeets "
    "intervalmetby intervaloverlappedby intervaloverlaps intervalstartedby intervalstarts item last "
    "latest-version license linkset lrdd manifest mask-icon me media-feed memento micropub modulepreload "
    "monitor monitor-group next next-archive nofollow noopener noreferrer opener openid2.local_id "
    "openid2.provider original p3pv1 payment pingback preconnect predecessor-version prefetch preload "
    "prerender prev prev-archive preview previous privacy-policy profile publication rdap-active "
    "rdap-bottom rdap-down rdap-top rdap-up related replies restconf ruleinput search section self service "
    "service-desc service-doc service-meta sip-trunking-capability sponsored start status stylesheet "
    "subsection successor-version sunset tag terms-of-service timegate timemap type ugc up "
    "version-history via webmention working-copy working-copy-of".split()
)

# The JSON-LD context of data/semantic-graph.jsonld. `rel` and `target` are defined so that the
# entries of `rc:relations` survive expansion; `related` gives the bare token an IRI. No term here
# may equal a key of the graph's root object (see build_semantic_graph).
GRAPH_CONTEXT: dict[str, Any] = {
    "dct": "http://purl.org/dc/terms/",
    "prov": "http://www.w3.org/ns/prov#",
    "rc": RC_VOCAB_NS,
    "rel": {"@id": RC_VOCAB_NS + "rel", "@type": "@vocab"},
    "related": DCT_RELATION,
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "target": {"@id": RC_VOCAB_NS + "target", "@type": "@id"},
    "yukon": YUKON_REL_NS,
}


# Files this script writes into the staging directory on every run.
GENERATED_PATHS = ("inventory.json", "data/semantic-graph.jsonld")

# Signed size of an edition statement, measured on research-commons `next` (9acf988) for a
# bare-key statement with one predecessor: 521 bytes, plus one byte per digit of the signer's
# sequence number, plus 96 bytes and the role's length for each content member. The limit is
# 65,536 bytes (research-commons#333). The dry run in publish-commands.sh gives the exact figure.
EDITION_BASE_BYTES = 521
CONTENT_MEMBER_BYTES = 96
SIGNED_STRING_LIMIT = 65536
# The estimate and the dry run are both taken before the edition statement gets its real
# sequence number, which can have more digits, so neither is trusted this close to the limit.
SIZE_MARGIN_BYTES = 16


def estimate_edition_bytes(members: list[dict[str, Any]]) -> int:
    """Smallest possible signed size: the figure for a one-digit sequence number."""
    return EDITION_BASE_BYTES + 1 + sum(CONTENT_MEMBER_BYTES + len(m["role"]) for m in members)


def sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def strip_quotes(val: str) -> str:
    v = val.strip()
    if len(v) >= 2 and ((v[0] == '"' and v[-1] == '"') or (v[0] == "'" and v[-1] == "'")):
        return v[1:-1]
    return v


def parse_inline_list(raw: str) -> list[str]:
    inner = raw.strip()[1:-1].strip()
    if not inner:
        return []
    return [strip_quotes(item) for item in inner.split(",") if item.strip()]


def parse_inline_map(raw: str) -> dict[str, str]:
    inner = raw.strip()[1:-1].strip()
    out: dict[str, str] = {}
    if not inner:
        return out
    for part in inner.split(","):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        out[strip_quotes(k)] = strip_quotes(v)
    return out


# The keys whose entries become signed links. Nothing under them is dropped without a word.
REFERENCE_KEYS = ("cites", "submissions", "relations")
RELATION_FORM = "`- { rel: <relation>, target: <path, id or URL> }`"


def parse_frontmatter(text: str, problems: list[str] | None = None) -> tuple[dict[str, Any], str]:
    """Parse restricted YAML frontmatter without external dependencies.

    The reader knows `key: value`, `key: [a, b]`, and `- item` lines under a
    key, where an item is text, `{ k: v }`, or `k: v` followed by indented
    `k: v` lines. `problems`, when given, receives one sentence for each thing
    under `cites`, `submissions` or `relations` that this reader drops: a line
    that is none of these, a value on the key's line with more lines below it,
    and a key written twice.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, text

    fm_lines = lines[1:end_idx]
    body = "\n".join(lines[end_idx + 1 :])
    meta: dict[str, Any] = {}
    current_key: str | None = None
    seen: set[str] = set()

    def problem(sentence: str) -> None:
        if problems is not None and current_key in REFERENCE_KEYS:
            problems.append(sentence)

    i = 0
    while i < len(fm_lines):
        raw = fm_lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue

        if raw.startswith((" ", "\t")) or stripped.startswith("- "):
            if current_key is None:
                i += 1
                continue
            if not isinstance(meta.get(current_key), list):
                if meta.get(current_key):
                    problem(
                        f"`{current_key}:` has the value {meta[current_key]!r} on its own line and more lines below "
                        "it, so that value is not read; write every entry as a `- ` item below the key"
                    )
                meta[current_key] = []
            if stripped.startswith("- "):
                item_str = stripped[2:].strip()
                if item_str.startswith("{") and item_str.endswith("}"):
                    meta[current_key].append(parse_inline_map(item_str))
                elif ":" in item_str and not item_str.startswith(("http://", "https://")):
                    k, v = item_str.split(":", 1)
                    obj: dict[str, str] = {strip_quotes(k): strip_quotes(v)}
                    # Consume indented continuation lines belonging to this mapping item.
                    j = i + 1
                    while j < len(fm_lines):
                        nxt = fm_lines[j]
                        nxt_s = nxt.strip()
                        if not nxt_s or nxt_s.startswith("#"):
                            j += 1
                            continue
                        if nxt.startswith(("  ", "\t")) and not nxt_s.startswith("- ") and ":" in nxt_s:
                            nk, nv = nxt_s.split(":", 1)
                            obj[strip_quotes(nk)] = strip_quotes(nv)
                            j += 1
                        else:
                            break
                    meta[current_key].append(obj)
                    i = j
                    continue
                else:
                    meta[current_key].append(strip_quotes(item_str))
            elif stripped != "-":  # a bare `-` is an empty entry
                problem(_unread_line(current_key, stripped))
            i += 1
            continue

        if ":" in raw:
            key, val = raw.split(":", 1)
            key = key.strip()
            val = val.strip()
            current_key = key
            if key in seen:
                problem(f"`{key}:` appears twice, so only the second is read; write all its entries under one `{key}:`")
            seen.add(key)
            if val == "":
                meta[key] = []
            elif val.startswith("[") and val.endswith("]"):
                meta[key] = parse_inline_list(val)
            else:
                meta[key] = strip_quotes(val)
        elif stripped != "-":
            problem(_unread_line(current_key, stripped))
        i += 1

    return meta, body


def _unread_line(key: str, line: str) -> str:
    return f"the line {line!r} under `{key}:` is not a list item, so it is not read; begin each entry with `- `"


def not_utf8(rel: str, exc: UnicodeDecodeError) -> str:
    """What to say about a staged text file that cannot be decoded."""
    return (
        f"{rel}: not UTF-8 (byte 0x{exc.object[exc.start]:02x} at offset {exc.start}), so it cannot be read; "
        "save the file as UTF-8"
    )


def extract_title(rel_path: str, meta: dict[str, Any], body: str) -> str:
    if isinstance(meta.get("title"), str) and meta["title"].strip():
        return meta["title"].strip()
    if rel_path.endswith(".md"):
        for line in body.splitlines():
            s = line.strip()
            if s.startswith("# "):
                return s[2:].strip()
    return Path(rel_path).name


def classify_path(rel_path: str, meta: dict[str, Any]) -> tuple[str, str, str, str]:
    """Return (role, authored_type, media_type, licence)."""
    p = rel_path
    if p == "COMMONS.md":
        role, atype, mtype, lic = "contract", "report", "text/markdown", "CC-BY-4.0"
    elif p == "inventory.json":
        role, atype, mtype, lic = "inventory", "dataset", "application/json", "CC0-1.0"
    elif p == "README.md" or p.endswith("/README.md"):
        role, atype, mtype, lic = "guide", "synthesis", "text/markdown", "CC-BY-4.0"
    elif p.startswith("overview/") and p.endswith(".md"):
        role, atype, mtype, lic = "overview", "synthesis", "text/markdown", "CC-BY-4.0"
    elif p == "data/bibliography.json":
        role, atype, mtype, lic = "bibliography", "dataset", "application/json", "CC0-1.0"
    elif p == "data/bibliography.bib":
        role, atype, mtype, lic = "bibliography", "dataset", "application/x-bibtex", "CC0-1.0"
    elif p == "data/bibliography.csl.json":
        role, atype, mtype, lic = (
            "bibliography",
            "dataset",
            "application/vnd.citationstyles.csl+json",
            "CC0-1.0",
        )
    elif p == "data/frontier.json":
        role, atype, mtype, lic = "frontier-data", "dataset", "application/json", "CC0-1.0"
    elif p == "data/frontier.csv":
        role, atype, mtype, lic = "frontier-data", "dataset", "text/csv", "CC0-1.0"
    elif p == "data/submissions.json":
        role, atype, mtype, lic = "lineage-data", "dataset", "application/json", "CC0-1.0"
    elif p == "data/leads.json":
        role, atype, mtype, lic = "leads-data", "dataset", "application/json", "CC0-1.0"
    elif p == "data/semantic-graph.jsonld":
        role, atype, mtype, lic = "semantic-graph", "dataset", "application/ld+json", "CC0-1.0"
    elif p.startswith("concepts/") and p.endswith(".md"):
        role, atype, mtype, lic = "concept", "synthesis", "text/markdown", "CC-BY-4.0"
    elif p.startswith("papers/") and p.endswith(".md"):
        role, atype, mtype, lic = "paper-note", "synthesis", "text/markdown", "CC-BY-4.0"
    elif p.startswith("submissions/") and p.endswith(".md"):
        role, atype, mtype, lic = "submission-note", "synthesis", "text/markdown", "CC-BY-4.0"
    elif p.startswith("leads/") and p.endswith(".md"):
        role, atype, mtype, lic = "lead", "synthesis", "text/markdown", "CC-BY-4.0"
    elif p.startswith("negatives/") and p.endswith(".md"):
        role, atype, mtype, lic = "negative-result", "synthesis", "text/markdown", "CC-BY-4.0"
    elif p.startswith("experiments/") and p.endswith(".md"):
        role, atype, mtype, lic = "report", "report", "text/markdown", "CC-BY-4.0"
    elif p.endswith(".jsonld"):
        role, atype, mtype, lic = "semantic-graph", "dataset", "application/ld+json", "CC0-1.0"
    elif p.endswith(".json"):
        role, atype, mtype, lic = "frontier-data", "dataset", "application/json", "CC0-1.0"
    elif p.endswith(".csv"):
        role, atype, mtype, lic = "frontier-data", "dataset", "text/csv", "CC0-1.0"
    elif p.endswith(".bib"):
        role, atype, mtype, lic = "bibliography", "dataset", "application/x-bibtex", "CC0-1.0"
    else:
        role, atype, mtype, lic = "report", "synthesis", "text/markdown", "CC-BY-4.0"

    if isinstance(meta.get("role"), str) and meta["role"] in CONTROLLED_ROLES:
        role = meta["role"]
    if isinstance(meta.get("licence"), str) and meta["licence"].strip():
        lic = meta["licence"].strip()
    return role, atype, mtype, lic


def check_ijson_bounds(value: Any, loc: str, errors: list[str]) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, int):
        if abs(value) > MAX_SAFE_INT:
            errors.append(
                f"{loc}: integer {value} exceeds I-JSON safe bound (+/-{MAX_SAFE_INT}); serialize as an exact decimal string"
            )
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            check_ijson_bounds(item, f"{loc}[{idx}]", errors)
    elif isinstance(value, dict):
        for k, v in value.items():
            if k == "@id" and isinstance(v, str) and GITHUB_WIKI_ID_RE.search(v):
                errors.append(
                    f"{loc}.@id: hardcoded mutable GitHub wiki URL '{v}' is forbidden; use urn:rc:sha256:<hex> or a logical URN"
                )
            check_ijson_bounds(v, f"{loc}.{k}", errors)


def strip_fenced_code(md_text: str) -> str:
    out: list[str] = []
    in_fence = False
    for line in md_text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append(line)
    return "\n".join(out)


def validate_markdown_links(staging_dir: Path, rel_path: str, text: str, errors: list[str]) -> None:
    root = staging_dir.resolve()
    parent = (staging_dir / rel_path).parent.resolve()
    clean = strip_fenced_code(text)
    for match in MD_LINK_RE.finditer(clean):
        raw_target = match.group(1).strip()
        if not raw_target or raw_target.startswith(("#", "http://", "https://", "mailto:")):
            continue
        # Strip optional title (`path "title"`), anchor, and query
        target_path = raw_target.split()[0].split("#", 1)[0].split("?", 1)[0]
        if not target_path:
            continue
        resolved = (parent / target_path).resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            errors.append(f"{rel_path}: link '{raw_target}' escapes staging root")
            continue
        if not resolved.exists():
            # inventory.json and data/semantic-graph.jsonld are written by this script
            # after link validation, so a clean staging directory does not hold them yet.
            if resolved in (root / rel for rel in GENERATED_PATHS):
                continue
            errors.append(f"{rel_path}: broken relative link '{raw_target}'")


def collect_staged_files(staging_dir: Path) -> list[str]:
    paths: list[str] = []
    for p in sorted(staging_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(staging_dir).as_posix()
        if rel.startswith(".") or "/." in rel:
            continue
        if rel in ("inventory.json", "data/semantic-graph.jsonld"):
            continue
        paths.append(rel)
    return paths


def canonical_json_bytes(obj: Any) -> bytes:
    return (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


# ----------------------------------------------------------------- references


class StagingError(ValueError):
    """The staged pages name something ambiguously. Nothing should be signed from them."""


@dataclass(frozen=True)
class Link:
    """One `cites`, `submissions` or `relations` entry of a page, after it was resolved.

    Exactly one of `content` (a staged file), `url` (an external target) and
    `logical` (a name that no staged file answers to) is set.
    """

    field: str  # the frontmatter key the entry came from
    reference: str  # the entry as the page wrote it
    rel: str  # the relation, as the `rel` of a `describes` link
    predicate: str  # the same relation, as an RDF predicate IRI
    path: str | None = None
    content: str | None = None
    url: str | None = None
    logical: str | None = None

    @property
    def iri(self) -> str:
        if self.content:
            return f"urn:rc:{self.content}"
        return self.url or self.logical or ""


@dataclass
class References:
    """Every page's resolved links, and what could not be resolved.

    `errors` are references that fit more than one file, or that cannot be
    written as a link at all: the build must stop. `unresolved` has one row for
    each reference that fits no file. `self_references` has one row for each
    page that names itself (a paper note that cites its own key, a case study
    that lists its own submission): no link is written for those. `notes` are
    lines worth a curator's attention that do not stop the build.
    """

    links: dict[str, list[Link]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    unresolved: list[dict[str, Any]] = field(default_factory=list)
    self_references: list[dict[str, str]] = field(default_factory=list)
    own: dict[str, list[Link]] = field(default_factory=dict)  # the same entries as resolved, by page
    notes: list[str] = field(default_factory=list)


def relation_names(rel_name: str) -> tuple[str, str] | None:
    """(`describes` rel, RDF predicate IRI) for a relation named in page frontmatter.

    * A typed Yukon relation is its URI under YUKON_REL_NS in both places.
    * `related` stays the registered name in a link and is dct:relation in the graph.
    * Any other name in the IANA registry stays that name in a link and is the
      registry's IRI for it in the graph.
    * An http(s) or urn URI is used as it is in both.

    Anything else returns None: a bare word that IANA has not registered is not a
    relation a `describes` link may carry, and it has no IRI to expand to. So does
    a URI with a character an IRI cannot hold (IRI_UNSAFE_RE).
    """
    name = rel_name.strip()
    if name.startswith(YUKON_REL_NS) and name[len(YUKON_REL_NS) :] in TYPED_RELATIONS:
        name = name[len(YUKON_REL_NS) :]
    if name in TYPED_RELATIONS:
        return YUKON_REL_NS + name, YUKON_REL_NS + name
    registered = name.lower()
    if registered == "related":
        return "related", DCT_RELATION
    if registered in IANA_LINK_RELATIONS:
        return registered, IANA_REL_NS + registered
    if ABSOLUTE_REL_RE.match(name) and not IRI_UNSAFE_RE.search(name):
        return name, name
    return None


def logical_id(challenge: str, kind: str, name: str) -> str:
    """The URN that stands for a paper, a submission or a page that no staged file answers to.

    The name is escaped where an IRI needs it, so the ID survives an RDF conversion.
    Letters, digits and the punctuation of citation keys, UUIDs and paths are kept.
    """
    return f"urn:rc:yukon:{challenge}:{kind}:{urllib.parse.quote(name, safe=LOGICAL_ID_SAFE)}"


def _declared_id(fm: dict[str, Any]) -> str | None:
    val = fm.get("id")
    return val.strip() if isinstance(val, str) and val.strip() else None


def _by_name(
    records: list[dict[str, Any]],
    frontmatters: dict[str, dict[str, Any]],
    role: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Staged files of one role (or of any), by declared `id` and by file name without extension."""
    index: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        if role is not None and r["role"] != role:
            continue
        names = {Path(r["path"]).stem}
        declared = _declared_id(frontmatters.get(r["path"], {}))
        if declared:
            names.add(declared)
        for name in sorted(names):
            index[name].append(r)
    return index


def _duplicate_ids(
    records: list[dict[str, Any]],
    frontmatters: dict[str, dict[str, Any]],
    role: str,
    fold: bool,
    errors: list[str],
) -> None:
    """Two files of one role that declare the same `id` cannot both be what a reference means."""
    seen: dict[str, str] = {}
    for r in records:
        if r["role"] != role:
            continue
        declared = _declared_id(frontmatters.get(r["path"], {}))
        if not declared:
            continue
        key = declared.lower() if fold else declared
        if key in seen:
            errors.append(
                f"{seen[key]} and {r['path']} both declare id '{declared}': two files with the role "
                f"'{role}' cannot share an id"
            )
        else:
            seen[key] = r["path"]


@dataclass(frozen=True)
class _SubmissionNote:
    path: str
    content: str
    names: tuple[str, ...]  # lower case: the declared id, if any, and the file name
    full: str | None  # whichever of them is a whole UUID


def _shared_prefix(a: str, b: str) -> str | None:
    """The shorter of two IDs, when it is a prefix of the other and long enough to mean something."""
    short, longer = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) >= MIN_SHORT_ID and longer.startswith(short):
        return short
    return None


def _match_submission(ref: str, notes: list[_SubmissionNote]) -> list[tuple[_SubmissionNote, str | None]]:
    """The case studies a submission reference may mean.

    Each is paired with the prefix the match rests on, or None when the reference
    is a whole UUID and the note carries exactly that UUID. A note that carries a
    different whole UUID is a different submission, whatever its file is called.

    A note that carries the whole UUID is not preferred to one that is only
    named by its beginning: both are returned, and the caller stops. Whether a
    reference resolves to a note then depends on that note alone, which is what
    lets moved_links tell from one inventory whether a link moved.
    """
    exact = [n for n in notes if ref in n.names]
    if UUID_RE.match(ref):
        found: list[tuple[_SubmissionNote, str | None]] = [(n, None) for n in exact]
        for n in notes:
            if n in exact or n.full is not None:
                continue
            prefixes = [p for p in (_shared_prefix(ref, k) for k in n.names) if p]
            if prefixes:
                found.append((n, max(prefixes, key=len)))
        return found
    found = [(n, ref) for n in exact]
    for n in notes:
        if n in exact:
            continue
        prefixes = [p for p in (_shared_prefix(ref, k) for k in ((n.full,) if n.full else n.names)) if p]
        if prefixes:
            found.append((n, max(prefixes, key=len)))
    return found


def resolve_references(
    challenge: str,
    file_records: list[dict[str, Any]],
    frontmatters: dict[str, dict[str, Any]],
    bibliography_keys: set[str] | None = None,
    ledger: dict[str, list[str]] | None = None,
) -> References:
    """Resolve every page's `cites`, `submissions` and `relations` once, for both outputs.

    The semantic graph and the `describes` drafts are built from the same result,
    so they cannot disagree about what a page links to.

    * `cites` resolves only to a file with the role `paper-note`, by its `id` or
      its file name. A concept that happens to share a paper's key is not a paper.
    * `submissions` resolves only to a file with the role `submission-note`. A
      whole UUID matches the note that declares that UUID, and a note that is
      named by the beginning of it and declares no whole UUID. A shortened ID
      matches by prefix. A note that declares a different whole UUID never
      matches.
    * A `relations` target is a staged path, the `id` or file name of exactly one
      staged file, or an http(s) URL.

    Whether a `cites` or `submissions` entry fits a file depends on that file
    alone: its path, its `id` and its role. A `relations` target prefers the
    file at that path to one that only answers to the string.

    A reference that fits two files is an error. A reference that fits none keeps
    a logical URN in the graph, gets no `describes` link, and is listed in
    `unresolved`. `bibliography_keys` and `ledger` (submission ID to the data
    files that list it) only make those rows say more; `ledger` also catches a
    prefix that two listed submissions share.
    """
    refs = References()
    by_path = {r["path"]: r for r in file_records}
    pages = _by_name(file_records, frontmatters)
    papers = _by_name(file_records, frontmatters, role="paper-note")
    _duplicate_ids(file_records, frontmatters, "paper-note", False, refs.errors)
    _duplicate_ids(file_records, frontmatters, "submission-note", True, refs.errors)

    notes: list[_SubmissionNote] = []
    for r in file_records:
        if r["role"] != "submission-note":
            continue
        declared = _declared_id(frontmatters.get(r["path"], {}))
        names = tuple(dict.fromkeys(n.lower() for n in (declared, Path(r["path"]).stem) if n))
        notes.append(_SubmissionNote(r["path"], r["content"], names, next((n for n in names if UUID_RE.match(n)), None)))

    ledger_ids = sorted(ledger) if ledger else []

    def paths_of(records: list[dict[str, Any]]) -> str:
        return ", ".join(sorted(r["path"] for r in records))

    for r in file_records:
        path = r["path"]
        fm = frontmatters.get(path, {})
        out: list[Link] = []

        def keep(link: Link) -> None:
            # A `describes` statement is about bytes, so a file with the same bytes as this page is this page.
            if link.path == path or (link.content is not None and link.content == r["content"]):
                refs.self_references.append({"page": path, "field": link.field, "reference": link.reference})
                refs.own.setdefault(path, []).append(link)
            elif link not in out:
                out.append(link)

        def missing(link: Link, problem: str, **more: Any) -> None:
            row: dict[str, Any] = {
                "page": path,
                "field": link.field,
                "reference": link.reference,
                "problem": problem,
                "logical_id": link.logical,
            }
            row.update(more)
            refs.unresolved.append(row)
            keep(link)

        def not_text(name: str, entry: Any) -> None:
            # The frontmatter reader takes a list item with a colon, one item to a line, for a mapping.
            refs.errors.append(
                f"{path}: {name} entry {entry!r} is not text, so it cannot be looked up. An entry that has a "
                f"colon must be written in brackets on the key's own line, as in `{name}: [first, second]`"
            )

        def entries(name: str, how: str) -> list[Any]:
            """The list under `name`. A value of another shape is an error: it would be read as no entries."""
            value = fm.get(name)
            if isinstance(value, list):
                return value
            if value is None or (isinstance(value, str) and not value.strip()):
                return []
            comment = isinstance(value, str) and "#" in value
            refs.errors.append(
                f"{path}: {name} is {value!r}, which is not a list, so it is not read. {how}"
                + (". A comment goes on a line of its own: this reader takes the rest of the line for the value" if comment else "")
            )
            return []

        for key in entries("cites", "Write it in brackets, as in `cites: [first, second]`"):
            if not isinstance(key, str):
                not_text("cites", key)
                continue
            if not key.strip():
                continue
            key = key.strip()
            rel = YUKON_REL_NS + "cites"
            found = papers.get(key, [])
            if len(found) > 1:
                refs.errors.append(
                    f"{path}: cites '{key}' fits {len(found)} paper notes ({paths_of(found)}); "
                    "give each paper note its own id and cite that"
                )
            elif found:
                keep(Link("cites", key, rel, rel, path=found[0]["path"], content=found[0]["content"]))
            else:
                missing(
                    Link("cites", key, rel, rel, logical=logical_id(challenge, "paper", key)),
                    "no-paper-note",
                    in_bibliography=None if bibliography_keys is None else key in bibliography_keys,
                )

        for sid in entries("submissions", "Write it in brackets, as in `submissions: [first, second]`"):
            if not isinstance(sid, str):
                not_text("submissions", sid)
                continue
            if not sid.strip():
                continue
            sid = sid.strip()
            ref = sid.lower()
            rel = YUKON_REL_NS + "derives-from"
            matches = _match_submission(ref, notes)
            if len(matches) > 1:
                refs.errors.append(
                    f"{path}: submissions '{sid}' fits {len(matches)} case studies "
                    f"({', '.join(sorted(n.path for n, _ in matches))}); cite the whole UUID, and give each "
                    "case study its whole UUID as `id:`"
                )
                continue
            if matches:
                note, prefix = matches[0]
                if prefix is not None and ledger_ids:
                    # A match by prefix is a guess. The ledger can show the guess is not safe.
                    known = {x for x in (ref if UUID_RE.match(ref) else None, note.full) if x}
                    spelled = {u for u in ledger_ids if u.startswith(prefix)} | known
                    # An ID that is the beginning of another is taken for that submission, written short.
                    rivals = sorted(u for u in spelled if not any(v != u and v.startswith(u) for v in spelled))
                    if len(rivals) > 1:
                        refs.errors.append(
                            f"{path}: submissions '{sid}' matches {note.path} only by the prefix '{prefix}', "
                            f"which {len(rivals)} submissions share ({', '.join(rivals[:4])}"
                            f"{', ...' if len(rivals) > 4 else ''}); cite the whole UUID, and give the case "
                            "study its whole UUID as `id:`"
                        )
                        continue
                keep(Link("submissions", sid, rel, rel, path=note.path, content=note.content))
            else:
                listed: list[str] = []
                if ledger:
                    hits = [ref] if UUID_RE.match(ref) else [u for u in ledger_ids if _shared_prefix(ref, u) == ref]
                    listed = sorted({p for u in hits for p in ledger.get(u, [])})
                missing(
                    Link("submissions", sid, rel, rel, logical=logical_id(challenge, "submission", sid)),
                    "no-case-study",
                    in_ledger=None if ledger is None else listed,
                )

        for edge in entries("relations", f"Write one {RELATION_FORM} line per relation below `relations:`"):
            if not isinstance(edge, dict):
                refs.errors.append(
                    f"{path}: relations entry {edge!r} is not written as a relation, so it is not read. "
                    f"Write it as {RELATION_FORM}"
                )
                continue
            rel_name = str(edge.get("rel", "related")).strip() or "related"
            target = edge.get("target")
            target = target.strip() if isinstance(target, str) else ""
            if not target:
                refs.errors.append(
                    f"{path}: relations entry {edge!r} has no target, so it is not read. Give it one, as in "
                    f"{RELATION_FORM}, or remove it"
                )
                continue
            named = relation_names(rel_name)
            if named is None:
                refs.errors.append(
                    f"{path}: relation '{rel_name}' is not one of the typed relations "
                    f"({', '.join(sorted(TYPED_RELATIONS))}), not a name in the IANA Link Relations registry, "
                    "and not a usable http(s) or urn URI, so a `describes` link cannot carry it and the graph has "
                    "no predicate for it; use one of those, `related`, or the full URI of your own relation"
                )
                continue
            rel, predicate = named
            if target.startswith(("http://", "https://")):
                if IRI_UNSAFE_RE.search(target):
                    refs.errors.append(
                        f"{path}: relation target '{target}' is not a usable URL (it has a space or one of "
                        '<>"{}|\\^`); percent-encode it'
                    )
                    continue
                # Wire schema (internal/wire/schema.go, kind `describes`): an external link uses "url".
                keep(Link("relations", target, rel, predicate, url=target))
                continue
            if target in GENERATED_PATHS:
                # Written by this script after the graph: the graph cannot name its own digest.
                found = []
                problem = "generated-file"
            elif target in by_path:
                found = [by_path[target]]
                problem = ""
            else:
                found = pages.get(target, [])
                problem = "no-such-page"
            if len(found) > 1:
                refs.errors.append(
                    f"{path}: relation target '{target}' fits {len(found)} files ({paths_of(found)}); "
                    "name the file by its path"
                )
            elif found:
                keep(Link("relations", target, rel, predicate, path=found[0]["path"], content=found[0]["content"]))
            else:
                missing(
                    Link("relations", target, rel, predicate, logical=logical_id(challenge, "ref", target)),
                    problem,
                )

        if out:
            refs.links[path] = out

    # Two listed submissions that share their first eight characters cannot both be `submissions/<id8>.md`.
    by_id8: dict[str, list[str]] = defaultdict(list)
    for uid in ledger_ids:
        if UUID_RE.match(uid):
            by_id8[uid[:8]].append(uid)
    for id8, uids in sorted(by_id8.items()):
        if len(uids) > 1:
            refs.notes.append(
                f"submissions {', '.join(uids)} share the prefix '{id8}': name their case studies by a longer "
                "prefix or the whole UUID, declare the whole UUID as `id:`, and cite the whole UUID"
            )
    return refs


def _require_references(
    references: References | None,
    challenge: str,
    records: list[dict[str, Any]],
    frontmatters: dict[str, dict[str, Any]],
) -> References:
    if references is not None:
        return references
    staged = [r for r in records if r["path"] not in GENERATED_PATHS]
    references = resolve_references(challenge, staged, frontmatters)
    if references.errors:
        raise StagingError("; ".join(references.errors))
    return references


# ------------------------------------------------------------- semantic graph


def _predicate_key(predicate: str) -> str:
    """How a predicate IRI is written as a key of a graph node."""
    if predicate.startswith(YUKON_REL_NS) and re.fullmatch(r"[A-Za-z0-9_-]+", predicate[len(YUKON_REL_NS) :]):
        return "yukon:" + predicate[len(YUKON_REL_NS) :]
    if predicate == DCT_RELATION:
        return "dct:relation"
    return predicate


def build_semantic_graph(
    challenge: str,
    collection: str,
    tag: str,
    captured_at: str,
    file_records: list[dict[str, Any]],
    frontmatters: dict[str, dict[str, Any]],
    licence: str = "CC0-1.0",
    references: References | None = None,
) -> dict[str, Any]:
    """The edition's JSON-LD graph: one node per staged file, and every link as a direct triple.

    A JSON-LD processor keeps only what the context defines, so each link is
    written as a predicate of the page with an `{"@id": ...}` object. The
    `rc:relations` edge list is kept for readers that take the file as plain
    JSON; its `rel` and `target` are defined in the context, so it expands too.

    The root object's other keys (`schema`, `collection`, ...) are a plain-JSON
    envelope. None of them is a term of the context, so expansion drops them and
    the nodes land in the default graph. Keep it that way: a root key that the
    context defines turns the whole file into a named graph on a blank node.
    """
    references = _require_references(references, challenge, file_records, frontmatters)

    graph_nodes: list[dict[str, Any]] = []
    for r in file_records:
        path = r["path"]
        digest = r["content"]
        fm = frontmatters.get(path, {})
        node: dict[str, Any] = {
            "@id": f"urn:rc:{digest}",
            "@type": "skos:Concept" if r["role"] == "concept" else SCHEMA_ORG_DOCUMENT,
            "dct:title": r["title"],
            "rc:path": path,
            "rc:role": r["role"],
            "rc:mediaType": r["media_type"],
            "dct:license": r["licence"],
            "rc:challenge": challenge,
        }
        if fm.get("status"):
            node["rc:status"] = fm["status"]

        def add(key: str, obj: dict[str, str]) -> None:
            values = node.setdefault(key, [])
            if obj not in values:
                values.append(obj)

        edges: list[dict[str, str]] = []
        for link in references.links.get(path, []):
            target = {"@id": link.iri}
            add(_predicate_key(link.predicate), target)
            if link.field == "submissions":
                add("prov:wasDerivedFrom", target)
            elif link.field == "relations":
                edge = {"rel": "related" if link.rel == "related" else link.predicate, "target": link.iri}
                if edge not in edges:
                    edges.append(edge)
        if edges:
            node["rc:relations"] = edges

        graph_nodes.append(node)

    return {
        "@context": dict(GRAPH_CONTEXT),
        "schema": "yukon-commons-semantic-graph/1",
        "collection": collection,
        "challenge": challenge,
        "tag": tag,
        "captured_at": captured_at,
        "licence": licence,
        "@graph": graph_nodes,
    }


def make_safe_filename(path: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", path).strip("-")


# ---------------------------------------------------------------- annotations

BIBLIOGRAPHY_PATHS = ("data/bibliography.json", "data/bibliography.bib", "data/bibliography.csl.json")


def linked_files(path: str, path_to_digest: dict[str, str], references: References) -> list[tuple[str, str]]:
    """(path, digest) of every staged file that `path`'s annotation links to by meaning.

    These are the links a reader follows from one page to another: `cites`,
    `derives-from`, the page's `relations`, and `alternate` between the
    bibliography's formats. The links every annotation carries, to the
    collection, the inventory and COMMONS.md, are not among them.
    """
    found: list[tuple[str, str]] = []
    if path in BIBLIOGRAPHY_PATHS:
        found += [(alt, path_to_digest[alt]) for alt in BIBLIOGRAPHY_PATHS if alt != path and alt in path_to_digest]
    found += [(lnk.path, lnk.content) for lnk in references.links.get(path, []) if lnk.path and lnk.content]
    return found


def build_describes_drafts(
    challenge: str,
    collection: str,
    inventory_digest: str,
    all_records: list[dict[str, Any]],
    frontmatters: dict[str, dict[str, Any]],
    references: References | None = None,
) -> list[tuple[str, dict[str, Any]]]:
    references = _require_references(references, challenge, all_records, frontmatters)
    path_to_digest = {r["path"]: r["content"] for r in all_records}
    commons_digest = path_to_digest.get("COMMONS.md")

    challenge_tag = challenge.split("/")[-1].lower()
    drafts: list[tuple[str, dict[str, Any]]] = []

    for r in all_records:
        path = r["path"]
        digest = r["content"]
        fm = frontmatters.get(path, {})
        tags = [challenge_tag, r["role"]]
        if fm.get("status"):
            tags.append(str(fm["status"]))
        tags = sorted(set(tags))

        links: list[dict[str, str]] = [
            {"rel": "collection", "resource": collection},
            {"rel": "describedby", "content": inventory_digest},
        ]
        if commons_digest and path != "COMMONS.md":
            links.append({"rel": "describedby", "content": commons_digest})

        if path in BIBLIOGRAPHY_PATHS:
            for alt in BIBLIOGRAPHY_PATHS:
                if alt != path and alt in path_to_digest:
                    links.append({"rel": "alternate", "content": path_to_digest[alt]})

        for link in references.links.get(path, []):
            if link.content:
                links.append({"rel": link.rel, "content": link.content})
            elif link.url:
                links.append({"rel": link.rel, "url": link.url})
            # A logical reference names no signed bytes, so there is nothing to link to.

        # Deduplicate links deterministically
        seen: set[tuple[tuple[str, str], ...]] = set()
        dedup_links: list[dict[str, str]] = []
        for lnk in links:
            key = tuple(sorted(lnk.items()))
            if key not in seen:
                seen.add(key)
                dedup_links.append(lnk)

        draft = {
            "kind": "describes",
            "body": {
                "about": {"content": digest},
                "note": f"{path} · {r['title']}",
                "tags": tags,
                "links": dedup_links,
            },
        }
        drafts.append((path, draft))

    return drafts


def moved_links(
    file_records: list[dict[str, Any]],
    references: References,
    prev_map: dict[str, str],
    changed_paths: set[str],
    prev_roles: dict[str, str] | None = None,
) -> dict[str, list[str]]:
    """Unchanged files whose annotation would now link somewhere else, with the paths that moved.

    `prev_map` is the previous inventory, path to digest, and `prev_roles` its
    path to role. A file is listed when a file it links to has a different
    digest than in that inventory or is new.

    It is also listed when a file it may have linked to is gone or was edited.
    The previous inventory does not record the `id` a file answered to, so:

    * A reference that names no staged file now may have named any file of its
      kind that went away, or that is still there with other bytes and so
      perhaps another `id` or role: a paper note for a citation, a case study
      for a submission, any file for a relation target.
    * A relation target that is the path of a file that went away named it,
      even if another file answers to the same string now.
    * A reference to a file with this page's own bytes is no link. If that file
      had other bytes before, it was one.

    The first of these can list a file whose links did not change, which costs
    one annotation and loses nothing. Nothing else needs a guess: a reference
    resolves to a file by that file's own path, `id` and role (see
    resolve_references), so a reference that resolves to an unchanged file
    resolved to it before as well.

    Without a previous inventory every file is changed and nothing is listed.
    """
    if not prev_map:
        return {}
    path_to_digest = {r["path"]: r["content"] for r in file_records}
    roles = prev_roles or {}
    gone = sorted(p for p in prev_map if p not in path_to_digest and p not in GENERATED_PATHS)
    edited = sorted(p for p, digest in path_to_digest.items() if prev_map.get(p, digest) != digest and p not in GENERATED_PATHS)

    def by_kind(paths: list[str]) -> dict[str, list[str]]:
        # A path whose role the previous inventory does not give could have been anything.
        return {
            "cites": [p for p in paths if roles.get(p, "paper-note") == "paper-note"],
            "submissions": [p for p in paths if roles.get(p, "submission-note") == "submission-note"],
            "relations": paths,
        }

    may_have_answered = by_kind(sorted(gone + edited))
    out: dict[str, list[str]] = {}
    for r in file_records:
        path = r["path"]
        if path in changed_paths:
            continue
        moved = {p for p, digest in linked_files(path, path_to_digest, references) if prev_map.get(p) != digest}
        if path in BIBLIOGRAPHY_PATHS:
            moved.update(alt for alt in BIBLIOGRAPHY_PATHS if alt != path and alt in prev_map and alt not in path_to_digest)
        # An entry that names the page it is on, or a file with the same bytes, is written as no
        # link. It too may have meant a file that is gone, and a file that had other bytes before
        # was a link then.
        own = references.own.get(path, [])
        moved.update(lnk.path for lnk in own if lnk.path and lnk.path != path and prev_map.get(lnk.path) != lnk.content)
        for link in references.links.get(path, []) + own:
            if link.logical:
                if not (link.field == "relations" and link.reference in GENERATED_PATHS):
                    moved.update(may_have_answered[link.field])
            if link.field == "relations" and link.reference in gone:
                moved.add(link.reference)
        if moved:
            out[path] = sorted(moved)
    return out


def citation_keys(parsed: Any) -> set[str] | None:
    """The citation keys of a bibliography in this guide's layout, or None for any other file."""
    if not isinstance(parsed, dict) or not str(parsed.get("schema", "")).startswith("yukon-commons-bibliography/"):
        return None
    entries = parsed.get("entries")
    return {e["id"] for e in entries if isinstance(e, dict) and isinstance(e.get("id"), str)} if isinstance(entries, list) else set()


def listed_submissions(parsed: Any) -> set[str] | None:
    """The submission IDs a frontier or lineage file lists (lower case), or None for any other file."""
    if not isinstance(parsed, dict):
        return None
    schema = str(parsed.get("schema", ""))
    if schema.startswith("yukon-commons-submissions/"):
        rows, key = parsed.get("nodes"), "id"
    elif schema.startswith("yukon-commons-frontier/"):
        rows, key = parsed.get("accepted_submissions"), "submission_id"
    else:
        return None
    if not isinstance(rows, list):
        return set()
    return {row[key].strip().lower() for row in rows if isinstance(row, dict) and isinstance(row.get(key), str) and row[key].strip()}


def reference_summary(references: References) -> dict[str, Any]:
    """What publish-plan.json records about the pages' references."""
    links = [lnk for page in references.links.values() for lnk in page]
    return {
        "to_staged_files": sum(1 for lnk in links if lnk.content),
        "external": sum(1 for lnk in links if lnk.url),
        "unresolved": references.unresolved,
        "self": references.self_references,
        "notes": references.notes,
    }


def reference_report(references: References) -> list[str]:
    """Lines for the curator: one per kind of unresolved reference, then the ones that look like mistakes."""
    lines: list[str] = []
    rows = references.unresolved

    def count(problem: str, **where: Any) -> int:
        return sum(1 for row in rows if row["problem"] == problem and all(row.get(k) == v for k, v in where.items()))

    no_paper = [row for row in rows if row["problem"] == "no-paper-note"]
    if no_paper:
        in_bib = count("no-paper-note", in_bibliography=True)
        unknown = count("no-paper-note", in_bibliography=False)
        detail = (
            "no bibliography was read to check the keys against"
            if in_bib + unknown == 0
            else f"in the bibliography: {in_bib}, not in it: {unknown}"
        )
        lines.append(f"note: citations without a paper note: {len(no_paper)} ({detail}). Each keeps a logical ID.")
    no_study = [row for row in rows if row["problem"] == "no-case-study"]
    if no_study:
        listed = sum(1 for row in no_study if row.get("in_ledger"))
        unlisted = sum(1 for row in no_study if row.get("in_ledger") == [])
        detail = (
            "no frontier or lineage file was read to check the IDs against"
            if listed + unlisted == 0
            else f"listed in the frontier or lineage data: {listed}, not listed: {unlisted}"
        )
        lines.append(
            f"note: submission references without a case study: {len(no_study)} ({detail}). "
            "Each keeps a logical ID and gets no `derives-from` link."
        )
    dangling = [row for row in rows if row["problem"] in ("no-such-page", "generated-file")]
    if dangling:
        lines.append(f"note: relation targets that are not a staged file: {len(dangling)}. Each keeps a logical ID.")
    if references.self_references:
        lines.append(
            f"note: references from a page to itself: {len(references.self_references)} "
            "(a paper note citing its own key, a case study listing its own submission). No link is written for them."
        )

    suspects = [
        row
        for row in rows
        if row.get("in_bibliography") is False or row.get("in_ledger") == [] or row["problem"] == "no-such-page"
    ]
    for row in suspects[:MAX_PRINTED_NOTES]:
        why = {
            "no-paper-note": "has no paper note and is not in the bibliography",
            "no-case-study": "has no case study and is not in the frontier or lineage data",
            "no-such-page": "is not a staged path, id or file name",
        }[row["problem"]]
        lines.append(f"warning: {row['page']}: {row['field']} '{row['reference']}' {why}")
    if len(suspects) > MAX_PRINTED_NOTES:
        lines.append(f"warning: ... and {len(suspects) - MAX_PRINTED_NOTES} more.")
    for note in references.notes[:MAX_PRINTED_NOTES]:
        lines.append(f"warning: {note}")
    if len(references.notes) > MAX_PRINTED_NOTES:
        lines.append(f"warning: ... and {len(references.notes) - MAX_PRINTED_NOTES} more.")
    if lines:
        lines.append('Each of these is listed under "references" in publish-plan.json.')
    return lines


def generate_publish_script(
    staging_dir: Path,
    drafts_dir: Path,
    plan: dict[str, Any],
    attribution: str,
    redistribution: str = "permitted",
) -> str:
    """Write the ordered `commons publish` commands for one edition.

    The script can be run again after it stops part-way: a step whose receipt
    names statements this store already holds is skipped, so nothing is signed
    twice. It first dry-runs the edition statement, so an edition too large to
    sign is refused before any other statement is signed.
    """
    avail = json.dumps({"obtainable": True, "redistribution": redistribution}, separators=(",", ":"))
    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        "",
        "# Run from inside the hub store checkout (directory holding rc-store).",
        "# Tier 1 (bare key):  COMMONS_KEY=~/.commons-keys/<hub>.key bash publish-commands.sh",
        "# Tier 2 (rc/2 ID):   COMMONS_KEY=~/.commons-keys/<hub>-worker.key IDENTITY_ID=<id> GRANT_ID=<grant> bash publish-commands.sh",
        "#",
        "# Safe to run again after a failure: finished steps are skipped by their receipts.",
        "# Never run it in a copy of the store and then again in the real one: that signs",
        "# the same sequence numbers twice and forks the key's log (research-commons#336).",
        "",
        'COMMONS="${COMMONS:-commons}"',
        ': "${COMMONS_KEY:?Set COMMONS_KEY to a key file outside all Git repositories}"',
        '[ -f rc-store ] || { echo "error: run this from the hub store directory (no rc-store here)" >&2; exit 2; }',
        "ACTOR_ARGS=()",
        'if [ -n "${IDENTITY_ID:-}" ] || [ -n "${GRANT_ID:-}" ]; then',
        '  : "${IDENTITY_ID:?IDENTITY_ID is required when GRANT_ID is set}"',
        '  : "${GRANT_ID:?GRANT_ID is required when IDENTITY_ID is set}"',
        '  ACTOR_ARGS=(--as "$IDENTITY_ID" --grant "$GRANT_ID")',
        "fi",
        "",
        f"AVAIL={shlex.quote(avail)}",
        f"ATTRIB={shlex.quote(attribution)}",
        f"STAGING={shlex.quote(str(staging_dir.resolve()))}",
        f"DRAFTS={shlex.quote(str(drafts_dir.resolve()))}",
        'RECEIPTS="${RECEIPTS:-$DRAFTS/receipts}"',
        'mkdir -p "$RECEIPTS"',
        "",
        "# True when a receipt records a committed publish whose statements are all in this store.",
        "receipt_holds() {",
        '  local file="$1" sid found=0',
        '  [ -s "$file" ] || return 1',
        "  grep -q '\"committed\":true' \"$file\" || return 1",
        "  for sid in $(grep -o '\"statement\":\"[0-9a-f]\\{64\\}\"' \"$file\" | cut -d'\"' -f4); do",
        '    ls statements/*/"$sid" >/dev/null 2>&1 || return 1',
        "    found=1",
        "  done",
        '  [ "$found" -eq 1 ]',
        "}",
        "",
        "# run_step <name> <command...>: run one publish and keep its JSON output as the receipt.",
        "run_step() {",
        '  local name="$1"; shift',
        '  if receipt_holds "$RECEIPTS/$name.json"; then',
        '    echo "skip $name (already published)"',
        "    return 0",
        "  fi",
        '  "$@" > "$RECEIPTS/$name.partial"',
        '  mv "$RECEIPTS/$name.partial" "$RECEIPTS/$name.json"',
        '  echo "done $name"',
        "}",
        "",
        "# Preflight: refuse now, before anything is signed, if the edition statement is over the",
        "# 65,536-byte limit (research-commons#333). A dry run writes nothing to the store.",
        'if ! receipt_holds "$RECEIPTS/edition.json"; then',
        '  "$COMMONS" publish --key "$COMMONS_KEY" ${ACTOR_ARGS[@]+"${ACTOR_ARGS[@]}"} \\',
        '    --draft "$DRAFTS/edition.json" --dry-run --json > "$RECEIPTS/preflight-edition.json"',
        "  PRE_BYTES=$(grep -o '\"signed_bytes\":[0-9]*' \"$RECEIPTS/preflight-edition.json\" | head -1 | cut -d: -f2)",
        "  PRE_LIMIT=$(grep -o '\"signed_bytes_limit\":[0-9]*' \"$RECEIPTS/preflight-edition.json\" | head -1 | cut -d: -f2)",
        f'  if [ -n "$PRE_BYTES" ] && [ -n "$PRE_LIMIT" ] && [ $((PRE_BYTES + {SIZE_MARGIN_BYTES})) -gt "$PRE_LIMIT" ]; then',
        '    echo "error: the edition statement would be $PRE_BYTES of $PRE_LIMIT signed bytes. It is signed later, at a" >&2',
        '    echo "higher sequence number, and can be a few bytes larger: too close to the limit to start signing." >&2',
        "    exit 1",
        "  fi",
        '  echo "preflight ok: the edition statement is ${PRE_BYTES:-an unreported number} of ${PRE_LIMIT:-65536} signed bytes"',
        "fi",
        "",
    ]

    for idx, item in enumerate(plan["publish_blobs"], start=1):
        name = f"authored-{idx:04d}-{item['content'][len('sha256:'):][:12]}"
        cmd_parts = [
            f'run_step {name} "$COMMONS" publish --key "$COMMONS_KEY" ${{ACTOR_ARGS[@]+"${{ACTOR_ARGS[@]}}"}}',
            "--kind authored",
            f'--content "$STAGING/{item["path"]}"',
            f"--type {shlex.quote(item['type'])}",
            f"--media-type {shlex.quote(item['media_type'])}",
            f"--licence {shlex.quote(item['licence'])}",
            '--availability "$AVAIL"',
            '--attribution "$ATTRIB"',
            f"--description {shlex.quote(item['path'] + ' · ' + item['title'])}",
        ]
        if item["role"] in ("frontier-data", "lineage-data"):
            cmd_parts.append("--replication protocol --shelf-life-days 7")
        if item.get("supersedes"):
            cmd_parts.append(f"--supersedes {shlex.quote(item['supersedes'])}")
        cmd_parts.append("--json")
        lines.append(" \\\n  ".join(cmd_parts))
        lines.append("")

    lines.append("# Describes statements are always raw-key (no --as / --grant in rc/2 fixed-root-v1).")
    for drel in plan["describes_drafts"]:
        name = "describes-" + Path(drel).stem
        lines.append(f'run_step {shlex.quote(name)} "$COMMONS" publish --key "$COMMONS_KEY" --draft "$DRAFTS/{drel}" --json')
    lines.append("")
    lines.append("# Curated collection edition approval (uses --as/--grant in Tier 2).")
    lines.append(
        'run_step edition "$COMMONS" publish --key "$COMMONS_KEY" ${ACTOR_ARGS[@]+"${ACTOR_ARGS[@]}"} '
        '--draft "$DRAFTS/edition.json" --json'
    )
    lines.append("")
    lines.append('echo "approval statement: $(grep -o \'"statement":"[0-9a-f]\\{64\\}"\' "$RECEIPTS/edition.json" | cut -d\'"\' -f4)"')
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staging-dir", required=True, type=Path, help="Staged wiki directory")
    parser.add_argument("--collection", required=True, help="64-char hex collection genesis resource ID")
    parser.add_argument("--challenge", required=True, help="Yukon challenge slug (e.g., eigenlabs/shrincspl-us)")
    parser.add_argument("--tag", required=True, help="Edition tag name (e.g., edition-001)")
    parser.add_argument(
        "--captured-at",
        default=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        help="RFC 3339 UTC timestamp (default: now)",
    )
    parser.add_argument(
        "--prev-edition",
        default=None,
        help="64-char hex predecessor edition ID (defaults to --collection for edition-001)",
    )
    parser.add_argument(
        "--prev-inventory",
        type=Path,
        default=None,
        help="Optional prior edition inventory.json to reuse unchanged blobs and emit --supersedes",
    )
    parser.add_argument(
        "--attribution",
        default=None,
        help="Attribution disclosure written into publish-commands.sh (default: a sentence naming the licences in use)",
    )
    parser.add_argument(
        "--licence-prose",
        default="CC-BY-4.0",
        help="SPDX licence for prose pages that do not set `licence` in frontmatter (default: CC-BY-4.0). "
        "The licence is the rights holder's decision: use NOASSERTION until the hub owner has confirmed one",
    )
    parser.add_argument(
        "--licence-data",
        default="CC0-1.0",
        help="SPDX licence for data files, the semantic graph and the inventory (default: CC0-1.0)",
    )
    parser.add_argument(
        "--redistribution",
        choices=("permitted", "restricted"),
        default="permitted",
        help="availability.redistribution disclosed on every authored statement (default: permitted)",
    )
    parser.add_argument(
        "--refresh-annotations",
        action="store_true",
        help="Draft a `describes` statement for every file, changed or not. Use it once on a hub whose "
        "earlier editions were compiled before unchanged pages were re-annotated (one statement per file)",
    )
    parser.add_argument("--out-drafts", required=True, type=Path, help="Output directory for rc-store/1 drafts")
    args = parser.parse_args(argv)

    if not HEX64_RE.match(args.collection):
        print(f"error: --collection must be 64 lowercase hex characters: {args.collection}", file=sys.stderr)
        return 2
    if args.prev_inventory is not None and args.prev_edition is None:
        print(
            "error: --prev-inventory needs --prev-edition. Without it the new edition would name the "
            "collection genesis as its predecessor and skip the edition the inventory came from. "
            "Pass --prev-edition <collection id> only if you mean to branch from genesis.",
            file=sys.stderr,
        )
        return 2
    prev_edition = args.prev_edition or args.collection
    if not HEX64_RE.match(prev_edition):
        print(f"error: --prev-edition must be 64 lowercase hex characters: {prev_edition}", file=sys.stderr)
        return 2

    staging_dir: Path = args.staging_dir
    if not staging_dir.is_dir():
        print(f"error: staging directory does not exist: {staging_dir}", file=sys.stderr)
        return 2

    prev_map: dict[str, str] = {}
    prev_roles: dict[str, str] = {}
    prev_inv_digest: str | None = None
    if args.prev_inventory is not None:
        raw_prev = args.prev_inventory.read_bytes()
        prev_inv_digest = sha256_bytes(raw_prev)
        prev_obj = json.loads(raw_prev.decode("utf-8"))
        for entry in prev_obj.get("files", []):
            prev_map[entry["path"]] = entry["content"]
            if isinstance(entry.get("role"), str):
                prev_roles[entry["path"]] = entry["role"]

    errors: list[str] = []
    # Validate any pre-existing semantic-graph.jsonld too before overwriting
    existing_graph = staging_dir / "data" / "semantic-graph.jsonld"
    if existing_graph.is_file():
        try:
            g_obj = json.loads(existing_graph.read_bytes().decode("utf-8"))
            check_ijson_bounds(g_obj, "data/semantic-graph.jsonld", errors)
        except UnicodeDecodeError as exc:
            errors.append(not_utf8("data/semantic-graph.jsonld", exc))
        except json.JSONDecodeError as exc:
            errors.append(f"data/semantic-graph.jsonld: invalid JSON ({exc})")

    rel_paths = collect_staged_files(staging_dir)
    if not rel_paths:
        print(f"error: no files found in staging directory {staging_dir}", file=sys.stderr)
        return 1

    frontmatters: dict[str, dict[str, Any]] = {}
    file_records: list[dict[str, Any]] = []
    bibliography_keys: set[str] | None = None
    ledger: dict[str, list[str]] | None = None

    for rel in rel_paths:
        full = staging_dir / rel
        raw = full.read_bytes()
        fm: dict[str, Any] = {}
        body = ""
        if rel.endswith(".md"):
            unread: list[str] = []
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                errors.append(not_utf8(rel, exc))
                text = ""
            fm, body = parse_frontmatter(text, unread)
            errors.extend(f"{rel}: {problem}" for problem in unread)
            frontmatters[rel] = fm
            validate_markdown_links(staging_dir, rel, body, errors)
        elif rel.endswith((".json", ".jsonld")):
            try:
                parsed = json.loads(raw.decode("utf-8"))
                check_ijson_bounds(parsed, rel, errors)
                keys = citation_keys(parsed)
                if keys is not None:
                    bibliography_keys = (bibliography_keys or set()) | keys
                listed = listed_submissions(parsed)
                if listed is not None:
                    ledger = ledger if ledger is not None else {}
                    for uid in listed:
                        ledger.setdefault(uid, []).append(rel)
            except UnicodeDecodeError as exc:
                errors.append(not_utf8(rel, exc))
            except json.JSONDecodeError as exc:
                errors.append(f"{rel}: invalid JSON ({exc})")

        role, atype, mtype, lic = classify_path(rel, fm)
        if not (isinstance(fm.get("licence"), str) and fm["licence"].strip()):
            lic = args.licence_data if lic == "CC0-1.0" else args.licence_prose
        title = extract_title(rel, fm, body)
        digest = sha256_bytes(raw)
        rec: dict[str, Any] = {
            "path": rel,
            "content": digest,
            "size": len(raw),
            "role": role,
            "type": atype,
            "media_type": mtype,
            "licence": lic,
            "title": title,
        }
        if rel in prev_map and prev_map[rel] != digest:
            rec["supersedes"] = prev_map[rel]
        file_records.append(rec)

    # Resolve every page's cites / submissions / relations once. The graph and the
    # annotations are both written from this, and an ambiguous reference stops the build.
    references = resolve_references(args.challenge, file_records, frontmatters, bibliography_keys, ledger)
    errors.extend(references.errors)

    if errors:
        for err in errors:
            print(f"validation error: {err}", file=sys.stderr)
        return 1

    # Generate portable data/semantic-graph.jsonld
    graph_obj = build_semantic_graph(
        challenge=args.challenge,
        collection=args.collection,
        tag=args.tag,
        captured_at=args.captured_at,
        file_records=file_records,
        frontmatters=frontmatters,
        licence=args.licence_data,
        references=references,
    )
    graph_bytes = canonical_json_bytes(graph_obj)
    graph_path = staging_dir / "data" / "semantic-graph.jsonld"
    graph_path.parent.mkdir(parents=True, exist_ok=True)
    graph_path.write_bytes(graph_bytes)

    graph_digest = sha256_bytes(graph_bytes)
    graph_rec: dict[str, Any] = {
        "path": "data/semantic-graph.jsonld",
        "content": graph_digest,
        "size": len(graph_bytes),
        "role": "semantic-graph",
        "type": "dataset",
        "media_type": "application/ld+json",
        "licence": args.licence_data,
        "title": f"{args.challenge} Semantic Graph ({args.tag})",
    }
    if "data/semantic-graph.jsonld" in prev_map and prev_map["data/semantic-graph.jsonld"] != graph_digest:
        graph_rec["supersedes"] = prev_map["data/semantic-graph.jsonld"]

    file_records.append(graph_rec)
    file_records.sort(key=lambda r: r["path"])

    # Generate inventory.json (lists every reading file except inventory.json itself)
    inventory_obj: dict[str, Any] = {
        "schema": "yukon-commons-inventory/1",
        "collection": args.collection,
        "challenge": args.challenge,
        "tag": args.tag,
        "captured_at": args.captured_at,
        "self_role": "inventory",
        "prev_edition": prev_edition,
        "files": file_records,
    }
    inventory_bytes = canonical_json_bytes(inventory_obj)
    inventory_path = staging_dir / "inventory.json"
    inventory_path.write_bytes(inventory_bytes)
    inventory_digest = sha256_bytes(inventory_bytes)

    inv_rec: dict[str, Any] = {
        "path": "inventory.json",
        "content": inventory_digest,
        "size": len(inventory_bytes),
        "role": "inventory",
        "type": "dataset",
        "media_type": "application/json",
        "licence": args.licence_data,
        "title": f"{args.challenge} Signed Inventory ({args.tag})",
    }
    if prev_inv_digest and prev_inv_digest != inventory_digest:
        inv_rec["supersedes"] = prev_inv_digest

    # Edition members include inventory.json + all files in inventory.json["files"]
    all_members = [{"content": inv_rec["content"], "role": "inventory"}] + [
        {"content": r["content"], "role": r["role"]} for r in file_records
    ]

    edition_draft = {
        "kind": "edition",
        "body": {
            "resource": args.collection,
            "predecessors": [prev_edition],
            "contents": {
                "selection": "curated",
                "members": all_members,
            },
        },
    }

    estimated_bytes = estimate_edition_bytes(all_members)
    if estimated_bytes + SIZE_MARGIN_BYTES > SIGNED_STRING_LIMIT:
        print(
            f"error: the edition statement would be at least {estimated_bytes} bytes with {len(all_members)} members. "
            f"The limit is {SIGNED_STRING_LIMIT} (research-commons#333) and this script keeps {SIZE_MARGIN_BYTES} bytes "
            "clear of it, because the statement's real sequence number can add digits. Each content member costs "
            "96 bytes plus its role: retire or merge members, or split the library (docs/03-hub-standard.md, 5.2).",
            file=sys.stderr,
        )
        return 1

    out_drafts: Path = args.out_drafts
    describes_dir = out_drafts / "describes"
    describes_dir.mkdir(parents=True, exist_ok=True)
    for old_file in describes_dir.glob("*.json"):
        old_file.unlink()

    (out_drafts / "edition.json").write_bytes(canonical_json_bytes(edition_draft))

    # Determine which blobs are new or changed relative to --prev-inventory
    publish_blobs: list[dict[str, Any]] = []
    skipped_unchanged: list[str] = []
    for r in file_records:
        if prev_map.get(r["path"]) == r["content"]:
            skipped_unchanged.append(r["path"])
        else:
            publish_blobs.append(r)
    if prev_inv_digest != inventory_digest:
        publish_blobs.append(inv_rec)

    changed_paths = {r["path"] for r in publish_blobs}
    all_describes = build_describes_drafts(
        challenge=args.challenge,
        collection=args.collection,
        inventory_digest=inventory_digest,
        all_records=file_records,
        frontmatters=frontmatters,
        references=references,
    )
    # A file whose bytes did not change still needs a new annotation when a file it links to
    # did: its last annotation names the old digest (guide issue #3).
    reannotated = moved_links(file_records, references, prev_map, changed_paths, prev_roles)
    annotate = set(changed_paths) | set(reannotated)
    if args.refresh_annotations:
        annotate = {path for path, _ in all_describes}
    emitted_describes: list[str] = []
    idx = 1
    for path, draft in all_describes:
        if path not in annotate:
            continue
        fname = f"{idx:03d}-{make_safe_filename(path)}.json"
        (describes_dir / fname).write_bytes(canonical_json_bytes(draft))
        emitted_describes.append(f"describes/{fname}")
        idx += 1

    plan = {
        "challenge": args.challenge,
        "collection": args.collection,
        "tag": args.tag,
        "prev_edition": prev_edition,
        "inventory_digest": inventory_digest,
        "total_edition_members": len(all_members),
        "estimated_edition_bytes": estimated_bytes,
        "signed_string_limit": SIGNED_STRING_LIMIT,
        "publish_blobs": publish_blobs,
        "skipped_unchanged": skipped_unchanged,
        "describes_drafts": emitted_describes,
        "reannotated": [{"path": path, "because": reannotated[path]} for path in sorted(reannotated)],
        "references": reference_summary(references),
        "edition_draft": "edition.json",
    }
    (out_drafts / "publish-plan.json").write_bytes(canonical_json_bytes(plan))

    attribution = args.attribution
    if attribution is None:
        if "NOASSERTION" in (args.licence_prose, args.licence_data):
            attribution = (
                "Curated Yukon Research Commons Hub. No licence is asserted here beyond what each file's own "
                "statement declares; cited papers and Yukon submissions remain under their respective authors' terms."
            )
        else:
            attribution = (
                f"Curated Yukon Research Commons Hub. Original metadata is {args.licence_data} and prose syntheses "
                f"are {args.licence_prose}; cited papers and Yukon submissions remain under their respective authors' terms."
            )
    script_text = generate_publish_script(staging_dir, out_drafts, plan, attribution, args.redistribution)
    script_path = out_drafts / "publish-commands.sh"
    script_path.write_text(script_text, encoding="utf-8")
    os.chmod(script_path, 0o755)

    print(
        f"Compiled {len(all_members)} edition members (inventory={inventory_digest}, "
        f"new/changed blobs={len(publish_blobs)}, unchanged reused={len(skipped_unchanged)}, "
        f"describes drafts={len(emitted_describes)})."
    )
    if reannotated and not args.refresh_annotations:
        print(
            f"Re-annotated {len(reannotated)} unchanged file(s) because a file they link to changed or was added, "
            'or a file they may have linked to went away or was edited (see "reannotated" in publish-plan.json).'
        )
    for line in reference_report(references):
        print(line, file=sys.stderr)
    print(
        f"Edition statement: at least {estimated_bytes} of {SIGNED_STRING_LIMIT} bytes for a bare-key signer "
        "(one more byte per extra digit of the signer's sequence number). "
        "publish-commands.sh confirms the exact size with a dry run before signing."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

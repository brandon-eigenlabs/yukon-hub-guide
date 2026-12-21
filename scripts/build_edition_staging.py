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
  - The negative results (docs/03 §4.3): when data/unaccepted.json or data/negatives.json is
    staged, both are, with negatives/README.md, and they pass the checks of hub_negatives.py.
  - The data files (docs/03 §4): data/frontier.json, data/submissions.json, data/leads.json and
    data/bibliography.json, when staged, and the inventory this build writes match the version of
    their schema that they declare (hub_data.py), one `validation error:` line per problem.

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
import stat
import sys
import unicodedata
import urllib.parse
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hub_inventory  # noqa: E402
import hub_data  # noqa: E402
import hub_negatives  # noqa: E402

MAX_SAFE_INT = 9007199254740991  # 2^53 - 1 (I-JSON / RFC 7493)
HEX64_RE = re.compile(r"^[0-9a-f]{64}\Z")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}\Z")
GITHUB_WIKI_ID_RE = re.compile(r"https?://github\.com/[^/]+/[^/]+/blob/wiki")
MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(([^)]+)\)")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SHORTENED_UUID_RE = re.compile(r"^[0-9a-f]{8}[0-9a-f-]{0,28}$")  # a UUID, or its first eight characters or more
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
YUKON_REL_NS_HTTP = "http://" + YUKON_REL_NS[len("https://") :]  # the same namespace, as some will write it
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

# Added to both messages about listed submissions that share a prefix: the remedy they give
# (longer names, whole UUIDs) would keep a row that should not be there.
CAPTURED_TWICE = (
    "If their rows in the frontier or lineage data have the same author, time and commit, they are one "
    "submission captured twice, and the data file is what needs correcting"
)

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
# The roles a page's `role:` may give: those of a Markdown file in §5 of the hub standard. A data
# role on a page stops the build: a second `inventory` member, for one, makes the edition unreadable.
PAGE_ROLES = {
    "contract",
    "guide",
    "overview",
    "concept",
    "paper-note",
    "submission-note",
    "lead",
    "negative-result",
    "report",
}
DATA_ROLES = CONTROLLED_ROLES - PAGE_ROLES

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

# The `type` an inventory row can carry (schemas/inventory.schema.json, files[].type).
AUTHORED_TYPES = ("dataset", "workflow", "skill", "synthesis", "report", "other")
# A signer ID as `commons key show` prints it and a statement names its signer (research-commons wire
# format §4): an ed25519 public key, or the Ethereum address of an eip191-secp256k1 key.
SIGNER_ID_RE = re.compile(r"^(?:ed25519:[0-9a-f]{64}|0x[0-9a-f]{40})\Z")
SIGNER_ID_FORMS = "ed25519:<64 hex digits> or 0x<40 hex digits>"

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


# ---------------------------------------------------------------- frontmatter

# The frontmatter keys this script reads: one text value each, or a list each. A page may
# carry other keys; nothing here looks at them, and nothing here complains about them.
TEXT_KEYS = ("id", "title", "role", "status", "licence")
LIST_KEYS = ("cites", "submissions", "relations")
READ_KEYS = TEXT_KEYS + LIST_KEYS

LINE_END_RE = re.compile(r"\r\n|\r|\n")
# YAML's white space: the only characters it takes off around a key or a value, and the only ones
# that indent a line. str.strip() would also take off a no-break space or U+3000, which YAML keeps.
WS = " \t"
COMMENT_RE = re.compile(r"[ \t]#")
# Characters that libyaml, Ruby's Psych and other YAML 1.1 readers take for the end of a line, and
# YAML 1.2 readers do not.
OTHER_BREAKS = ("\x85", "\u2028", "\u2029")
# `key: |` or `key: >`, with an indentation digit and a `+` or `-` in either order and a comment
# after them, opens a YAML block of plain text, in which a `#` is not a comment. (libyaml takes a
# `#` right after the header for a comment too: `>#c`.)
BLOCK_TEXT_RE = re.compile(r"[|>](?:[1-9][+-]?|[+-][1-9]?)?(?:[ \t]*#.*)?")
# The characters of an anchor's or an alias's name (`&a`, `*a`), as libyaml reads them, and of a tag
# (`!!str`, `!e!x`, `!<tag:yaml.org,2002:str>`).
NAME_CHARS = frozenset("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_-")
TAG_CHARS = NAME_CHARS | frozenset(";/?:@&=+$.%!~*'()")
# The anchors (`&a`) and tags (`!!str`) that YAML reads in front of a value, and not as part of it.
# Each is followed by white space or ends the line: in `&k:l` the name is `k`, and `:l` is the value.
PROPERTIES_RE = re.compile(r"(?:(?:&[0-9A-Za-z_-]+|!(?:<[^\s>]*>|[0-9A-Za-z_\-;/?:@&=+$.%!~*'()]*))(?:[ \t]+|$))+")
# A line `...`, which ends a YAML document, and ends frontmatter in some tools (Jekyll, Pandoc).
DOC_END_RE = re.compile(r"\.\.\.(?:[ \t]+#.*)?")
# The `- ` and `? ` that a line may begin with, any number of times (`- - a`, `? a`): each begins a node,
# an entry of a list or an explicit key, whose content follows on the line.
INDICATORS_RE = re.compile(r"(?:[-?](?:[ \t]+|$))*")
# Control characters, but for a tab: YAML reads some of them from escapes in double quotes (`"\0"`), and
# they have no place in a value the builder signs (bash, for one, drops a NUL from an argument).
CONTROL_RE = re.compile(r"[\x00-\x08\x0a-\x1f\x7f-\x9f]")
# What YAML makes of a value that begins with one of these characters, out of quotes: not the text
# as written. (A text value in brackets that close at the end of its line is read as a list.)
NOT_TEXT = {
    "{": "is a mapping, not text",
    "[": "is a list, not text",
    "*": "is an alias of a value written elsewhere, not text",
    "&": "names an anchor, which is not part of the text",
    "!": "has a tag, which is not part of the text",
    "|": "is a block of text on the lines below",
    ">": "is a block of text on the lines below",
}
# YAML's escapes in double quotes: a backslash and one character, or \x, \u or \U and 2, 4 or 8 hex digits.
DQ_ESCAPES = {
    "0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r",
    "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029",
}
DQ_HEX_DIGITS = {"x": 2, "u": 4, "U": 8}
COMMENT_AFTER_VALUE = (
    "the builder does not take a comment after a value, which YAML drops: put the comment on a line of its own, "
    "or quote the value if the # belongs to it"
)


class Frontmatter(dict[str, Any]):
    """A page's frontmatter as the reader took it, with what it could not take as written.

    It is the plain mapping the rest of this script reads. `problems` has one
    sentence for each line that the reader would otherwise drop or misread
    without a word. resolve_references puts each one among its errors under the
    page's path, so the build stops wherever references are resolved and no
    caller has to remember to ask.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.problems: list[str] = []


def strip_quotes(val: str) -> str:
    """A value without the quotes around it, read as YAML reads a quoted value on one line.

    In single quotes `''` is one quote. In double quotes a backslash begins one of YAML's
    escapes (`\\"`, `\\\\`, `\\t`, `\\u00e9` and the rest); a backslash that begins none
    is kept as written. Only spaces and tabs are taken off around the value, as YAML does.
    """
    v = val.strip(WS)
    if len(v) >= 2 and v[0] == "'" and v[-1] == "'":
        return v[1:-1].replace("''", "'")
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        return _unescape(v[1:-1])
    return v


def _unescape(s: str) -> str:
    """What is between a pair of double quotes, with YAML's escapes read."""
    if "\\" not in s:
        return s
    out: list[str] = []
    i = 0
    while i < len(s):
        nxt = s[i + 1 : i + 2]
        if s[i] == "\\" and nxt in DQ_ESCAPES:
            out.append(DQ_ESCAPES[nxt])
            i += 2
            continue
        if s[i] == "\\" and nxt in DQ_HEX_DIGITS:
            digits = s[i + 2 : i + 2 + DQ_HEX_DIGITS[nxt]]
            if len(digits) == DQ_HEX_DIGITS[nxt] and re.fullmatch(r"[0-9A-Fa-f]+", digits):
                point = int(digits, 16)
                if point <= 0x10FFFF and not 0xD800 <= point <= 0xDFFF:
                    out.append(chr(point))
                    i += 2 + len(digits)
                    continue
        out.append(s[i])
        i += 1
    return "".join(out)


def split_lines(text: str) -> list[str]:
    """Lines as YAML 1.2 counts them: ended by a line feed, a carriage return, or the two together.

    str.splitlines() also ends a line at U+2028, U+2029, U+0085, VT, FF, FS, GS and RS,
    which cut a frontmatter value short without a word. For text that has none of
    those characters this returns the same list. (A frontmatter line that holds U+2028,
    U+2029 or U+0085 stops the build: YAML 1.1 readers end the line there.)
    """
    lines = LINE_END_RE.split(text)
    if lines[-1] == "":
        lines.pop()
    return lines


def split_commas(inner: str) -> list[str]:
    """Split the inside of a one-line `[...]` or `{...}` at the commas between its entries.

    The inside is read as libyaml reads it (see _FlowReader): a comma in quotes, or in
    brackets or braces within the value, does not end an entry. A quote opens a value in
    quotes only where a value begins (after a comma, the `:` before a value, an anchor or a
    tag); in the middle of a value it is an ordinary character, so `[O'Neil 2020, d'Arcy 2021]`
    is two entries. The inside is that of a value that closes on its line, so every quote
    in it that opens a value closes there too.
    """
    reader = _FlowReader()
    reader.step("[")
    for ch in inner:
        reader.step(ch)
    parts: list[str] = []
    start = 0
    for at in reader.commas:
        parts.append(inner[start : at - 1])
        start = at
    parts.append(inner[start:])
    return parts


def parse_inline_list(raw: str) -> list[str]:
    inner = raw.strip(WS)[1:-1].strip(WS)
    if not inner:
        return []
    return [strip_quotes(item) for item in split_commas(inner) if item.strip(WS)]


def parse_inline_map(raw: str, stray: list[str] | None = None) -> dict[str, str]:
    """Read a one-line `{ key: value, ... }`. A part that is not `key: value` is added to `stray`.

    As in YAML, `{ rel:cites }` has no `key: value` part: a key ends at a colon followed
    by white space, or at one right after a key in quotes (`{"rel":"cites"}`).
    """
    inner = raw.strip(WS)[1:-1].strip(WS)
    out: dict[str, str] = {}
    if not inner:
        return out
    for part in split_commas(inner):
        p = part.strip(WS)
        colon = _flow_key_colon(p)
        if colon == -1:
            if stray is not None and p:
                stray.append(p)
            continue
        out[strip_quotes(p[:colon])] = strip_quotes(p[colon + 1 :])
    return out


# The keys whose entries become signed links. Nothing under them is dropped without a word.
REFERENCE_KEYS = LIST_KEYS
RELATION_FORM = "`- { rel: <relation>, target: <path, id or URL> }`"


def _right_form(key: str) -> str:
    """How to write a frontmatter key that this script reads, for a message."""
    if key == "relations":
        return (
            "`relations:` on a line of its own and, under it, one "
            "`  - { rel: <relation>, target: <path, id or URL> }` to a line"
        )
    if key in LIST_KEYS:
        return (
            f"`{key}: [first, second]` on one line with nothing after the closing bracket, or `{key}:` "
            "on a line of its own and one `  - entry` to a line under it"
        )
    return f"`{key}: <value>` on one line"


def _as_written(line: str) -> str:
    """A frontmatter line as a message quotes it, with each control character in it written `\\xNN`."""
    s = CONTROL_RE.sub(lambda m: f"\\x{ord(m.group()):02x}", line.strip(WS))
    return s if len(s) <= 96 else s[:93] + "..."


def _indent(line: str) -> int:
    """How far a line is indented: the spaces and tabs it begins with."""
    return len(line) - len(line.lstrip(WS))


def _quote_end(v: str) -> int | None:
    """Where the quote that `v` opens with closes, or None when it does not close in `v`.

    YAML's `\\"` inside double quotes and `''` inside single quotes do not close the value.
    """
    if not v or v[0] not in "\"'":
        return None
    quote, i = v[0], 1
    while i < len(v):
        if quote == '"' and v[i] == "\\":
            i += 2
        elif v[i] == quote and quote == "'" and v[i + 1 : i + 2] == "'":
            i += 2
        elif v[i] == quote:
            return i
        else:
            i += 1
    return None


def _quoted(v: str) -> bool:
    """True when `v` opens with a quote that closes at its very end.

    `"a" # "b"` is not quoted: it is a quoted value with a comment after it.
    """
    return len(v) >= 2 and _quote_end(v) == len(v) - 1


class _FlowReader:
    """A value in brackets or braces, read a character at a time as libyaml's scanner reads it.

    It counts the brackets and braces, to tell where the value is closed; one in quotes or
    in a comment does not count. As libyaml reads it, a value in quotes begins only where a
    value may begin: at the start, after white space, a bracket, a brace, a comma, `?`, the
    `:` before a value, a closing quote, an anchor or a tag. In the middle of a plain value
    a quote is an ordinary character. A comment begins at a `#` where a value may begin, or
    at one after white space, and runs to the end of the line. A plain value ends at a
    comma, a bracket or a brace, at a `:` followed by white space, and at a comment.

    Where libyaml stops with an error, this reads on, and may take a quote or a `#` for the
    start of a value in quotes or of a comment where libyaml would not: that only puts the
    end of the value later, so that more of what follows is taken for part of it.
    """

    def __init__(self, comments: bool = True) -> None:
        self.comments = comments  # with comments false, a `#` is an ordinary character
        self.depth = 0
        self.quote: str | None = None  # the quote a value is in
        self.escape = False  # a backslash in double quotes: the next character is escaped
        self.pending = False  # a quote in single quotes: it closes the value unless a second one follows (`''`)
        self.plain = False  # in a plain value
        self.blank = True  # the character before is white space or a line feed, or there is none
        self.colon = False  # a `:` in a plain value: the next character tells whether it ends the value
        self.name = ""  # in the name of an anchor or an alias (`&`, `*`), or of a tag (`!`)
        self.comment = False
        self.pos = 0  # how many characters have been read
        self.commas: list[int] = []  # where the commas are that end the entries of the outermost brackets

    def step(self, ch: str) -> bool:
        """Read one character. True when it is the bracket or the brace that closes the value."""
        pos = self.pos
        self.pos += 1
        if self.quote is not None:
            if self.pending:
                self.pending = False
                if ch == "'":
                    return False  # `''` is one quote
                self.quote = None  # the quote before `ch` closed the value: read `ch` as what follows it
                self.blank = False
            elif self.escape:
                self.escape = False
                return False
            elif self.quote == '"' and ch == "\\":
                self.escape = True
                return False
            elif ch == self.quote == "'":
                self.pending = True
                return False
            else:
                if ch == self.quote:
                    self.quote = None
                    self.blank = False
                return False
        if self.comment:
            if ch == "\n":
                self.comment = False
                self.blank = True
            return False
        if self.name:
            if ch in (TAG_CHARS if self.name == "!" else NAME_CHARS):
                return False
            self.name = ""
        if self.colon:
            self.colon = False
            if ch in " \t\n":
                self.plain = False  # the `:` ends the plain value: it is the one before a value
        if ch in " \t\n":
            self.blank = True
            return False
        blank, self.blank = self.blank, False
        if self.plain:
            if ch == ":":
                self.colon = True
                return False
            if ch == "#" and blank and self.comments:
                self.plain = False
                self.comment = True
                return False
            if ch not in ",[]{}":
                return False
            self.plain = False
        if ch == "#" and self.comments:
            self.comment = True
        elif ch in "\"'":
            self.quote = ch
        elif ch in "[{":
            self.depth += 1
        elif ch in "]}":
            self.depth -= 1
            return self.depth == 0
        elif ch == ",":
            if self.depth == 1:
                self.commas.append(pos)
        elif ch in "&*!":
            self.name = ch
        elif ch not in "?:":
            # `?` and a `:` where a value may begin are indicators, after which a value may begin.
            self.plain = True
        return False


def _flow_end(v: str, comments: bool = True) -> int | None:
    """Where the bracket or brace that `v` opens with is closed, or None when it is not closed in `v`.

    `v` is read as libyaml reads it (see _FlowReader): a bracket in quotes, or in a comment,
    does not count. With `comments` false, a `#` is taken for an ordinary character.
    """
    reader = _FlowReader(comments)
    for i, ch in enumerate(v):
        if reader.step(ch):
            return i
    return None


def _goes_on_below_said(value: str, what: str, form: str) -> str:
    """What to say about a value that goes on below its line, which `form` says how to write.

    When it is a comment that leaves its bracket open (`[a, b # c]`), that is said instead:
    the closing bracket is in the comment.
    """
    if value[:1] in ("[", "{") and _flow_end(value, comments=False) is not None:
        return (
            f"the `#` begins a comment, which runs to the end of the line, so the bracket or brace that closes the "
            f"{what} is in the comment and YAML reads the lines below as part of the {what}: put the comment on a "
            "line of its own, or quote the text that holds the # if the # belongs to it"
        )
    return (
        f"the {what} opens a quote or a bracket that the line does not close, so YAML reads the lines below it as "
        f"part of the {what}: write {form}"
    )


def _goes_on_below(value: str) -> bool:
    """True when a value opens a quote or a bracket that its line does not close.

    YAML then reads the lines below as the rest of the value, wherever they start, up to
    the closing quote or bracket.
    """
    if value[:1] in ("\"", "'"):
        return _quote_end(value) is None
    if value[:1] in ("[", "{"):
        return _flow_end(value) is None
    return False


class _OpenValue:
    """A value that opens a quote or a bracket that its line does not close, read on line by line.

    YAML reads the lines below as the rest of the value, up to the closing quote or bracket.
    Each line is read once, as `_quote_end` and `_flow_end` read a whole value, so a value that
    goes on for thousands of lines takes time in proportion to its length.
    """

    def __init__(self, value: str) -> None:
        self.flow = _FlowReader() if value[0] in "[{" else None  # a value in brackets or braces
        self.quote = None if self.flow else value[0]  # else the quote the value is in
        self.escape = False  # a backslash in double quotes: the next character is escaped
        self.pending = False  # a single quote: it closes unless a second one follows (`''`)
        self.closed = False
        self.feed(value if self.flow else value[1:])

    def feed(self, text: str) -> bool:
        """Read `text`, the next part of the value. True once the value is closed."""
        if self.closed:
            return True
        if self.flow is not None:
            step = self.flow.step
            for ch in text:
                if step(ch):
                    self.closed = True
                    break
            return self.closed
        for ch in text:
            if self.pending:
                self.pending = False
                if ch == "'":
                    continue  # `''` is one quote
                self.closed = True
                break
            if self.escape:
                self.escape = False
            elif self.quote == '"' and ch == "\\":
                self.escape = True
            elif ch == self.quote == "'":
                self.pending = True
            elif ch == self.quote:
                self.closed = True
                break
        # What follows this part is a line feed, or nothing.
        if self.pending:
            self.pending = False
            self.closed = True
        return self.closed


def _key_colon(s: str) -> int:
    """Where the colon that ends the key of `key: value` is in `s`, or -1 when `s` has no key.

    As in YAML, that colon is followed by white space or ends the line, so `id:7` and
    `https://example.org` have none. A key in quotes, brackets or braces may hold a colon of
    its own. A line that opens a quote, a bracket or a brace that it does not close has no
    key: all the rest of it is in the value so opened.
    """
    start = 0
    if s[:1] in ("\"", "'", "[", "{"):
        end = _quote_end(s) if s[0] in "\"'" else _flow_end(s)
        if end is None:
            return -1
        start = end + 1
    i = s.find(":", start)
    while i != -1:
        if i + 1 == len(s) or s[i + 1] in WS:
            return i
        i = s.find(":", i + 1)
    return -1


def _flow_key_colon(s: str) -> int:
    """Where the colon that ends the key of one `key: value` part of a one-line `{...}` is, or -1.

    As `_key_colon`, and also a colon right after a key in quotes, as in JSON: `"rel":"cites"`.
    """
    if s[:1] in ("\"", "'"):
        end = _quote_end(s)
        if end is not None:
            after = end + 1 + _indent(s[end + 1 :])
            if s[after : after + 1] == ":":
                return after
    return _key_colon(s)


def _named(stripped: str) -> str:
    """The key a line begins with, without its indentation, as the builder would read it; or ''.

    That is the key without an anchor or a tag in front of it, quotes, or any white space
    around it, in lower case: so that a key the builder reads, written another way, is named.
    A tag that some YAML readers end at a comma (`!t, title`) is taken off too.
    """
    colon = _key_colon(stripped)
    if colon == -1:
        return ""
    key = _without_properties(stripped[:colon])
    if key[:1] in ("!", "&"):
        # `!t, title`: libyaml before 0.2.2 (in Ruby's Psych, for one) ends that tag at the space.
        key = re.sub(r"^[!&][^ \t]*[ \t]+", "", key)
    return strip_quotes(key).strip().lower()


def _without_properties(val: str) -> str:
    """A value without the anchors and tags in front of it, which YAML does not read as part of it."""
    found = PROPERTIES_RE.match(val)
    return val[found.end() :] if found else val


def _has_comment(value: str) -> bool:
    """True when YAML takes the end of a value for a comment.

    `value` is what follows the colon, the dash or a closing brace, with the white space in
    front of it. After a value in quotes, brackets or braces a comment begins at a `#` right
    after the closing quote, bracket or brace, or after white space; a quote or a bracket that
    the line does not close holds the rest of the line. In any other value a comment begins
    at a `#` after a space or a tab, and a value that begins with `#` is a comment.
    """
    v = value.strip(WS)
    if v[:1] in ("\"", "'", "[", "{"):
        end = _quote_end(v) if v[0] in "\"'" else _flow_end(v)
        return end is not None and v[end + 1 :].lstrip(WS).startswith("#")
    return v.startswith("#") or COMMENT_RE.search(value) is not None


def _part_has_comment(part: str, mapping: bool) -> bool:
    """The same for one comma-separated part of a one-line list or mapping."""
    if mapping:
        p = part.strip(WS)
        colon = _flow_key_colon(p)
        if colon != -1:
            return _has_comment(p[colon + 1 :])
    return _has_comment(part)


def _node_value(stripped: str, indent: int) -> tuple[int, str] | None:
    """Where the last thing a frontmatter line begins starts, and the value it holds; or None.

    That thing is a key (`key: value`) or an entry (`- value`, or `? value`, an explicit key),
    at any depth: in `  - key: |` it is `key`, at column 4, and its value is `|`; in `  - |`
    it is the entry, at the column of its `-`. A line that begins neither, such as the rest
    of a value broken over lines, has none.
    """
    col, rest, entry = _after_indicators(stripped, indent)
    colon = _key_colon(rest)
    if colon != -1:
        return col, rest[colon + 1 :].strip(WS)
    if entry is not None:
        return entry, rest
    return None


def _after_indicators(stripped: str, indent: int) -> tuple[int, str, int | None]:
    """What follows the `- ` and `? ` that a line begins with: its column, the text, and the column of the last one.

    `stripped` is the line without its indentation, `indent` long. With no `- ` or `? `,
    the column of the last is None.
    """
    end = INDICATORS_RE.match(stripped).end()
    if not end:
        return indent, stripped, None
    return indent + end, stripped[end:], indent + len(stripped[:end].rstrip(WS)) - 1


def _char_name(ch: str) -> str:
    """A character as a message names it: `a no-break space (U+00A0)`."""
    try:
        name = unicodedata.name(ch).lower()
    except ValueError:
        name = "next line character" if ch == "\x85" else "control character"
    return f"{'an' if name[:1] in 'aeiou' else 'a'} {name} (U+{ord(ch):04X})"


def _code(ch: str) -> str:
    """One character as a message quotes it: `@`, or `` ` `` for a backquote."""
    return "`` ` ``" if ch == "`" else f"`{ch}`"


def _odd_space(s: str) -> str | None:
    """`begins with` or `ends with` and a character, when `s` has white space at an end that YAML keeps.

    YAML takes off spaces and tabs only: a no-break space or U+3000 at either end is part of
    the key or the value, where str.strip() would take it off.
    """
    for where, ch in (("begins", s[:1]), ("ends", s[-1:])):
        if ch and ch.isspace() and ch not in WS:
            return f"{where} with {_char_name(ch)}"
    return None


def _not_text(v: str, flow: bool = False) -> tuple[bool, str] | None:
    """What YAML makes of `v`, a value out of quotes that begins with one of NOT_TEXT; or None.

    (True, what) when YAML reads it, though not as the text written: `what` is the sentence
    of NOT_TEXT, as in `is a list, not text`. (False, what) when YAML cannot read it: `what`
    says how it begins, as in "begins with `[WIP]` and goes on after it". `v` is the value
    without the white space around it, and does not go on below its line. `flow` is true for
    an entry of a one-line `[...]` or `{...}`, where `|` and `>` begin no value.
    """
    first = v[:1]
    if first not in NOT_TEXT:
        return None
    word = re.match(r"[^ \t]*", v).group()
    if first in "[{":
        end = _flow_end(v)
        rest = v[end + 1 :].lstrip(WS) if end is not None else ""
        if rest and not rest.startswith("#"):
            return False, f"begins with `{_as_written(v[: end + 1])}` and goes on after it"
    elif first in "&*":
        # An anchor's or an alias's name is made of letters, digits, `_` and `-` (libyaml's rule).
        size = next((n for n, ch in enumerate(v[1:]) if ch not in NAME_CHARS), len(v) - 1)
        after = v[1 + size : 2 + size]
        if not size or after not in ("", " ", "\t", ":", "?", *((",", "]", "}") if flow else ())):
            return False, f"begins with `{word}`"
    elif first == "!":
        tag = re.match(r"!(?:<[^\s>]*>|[0-9A-Za-z_\-;/?:@&=+$.%!~*'()]*)", v).group()
        if v[len(tag) : len(tag) + 1] not in ("", " ", "\t", *((",",) if flow else ())):
            return False, f"begins with `{word}`"
    elif flow or not BLOCK_TEXT_RE.fullmatch(v):
        # `|` and `>` open a block of text only at the end of a line, and only out of brackets.
        return False, f"begins with `{word}`"
    return True, NOT_TEXT[first]


def _requoted(v: str) -> str:
    """`v`, a value that begins with a quote and goes on after its closing quote, in single quotes.

    The text meant is taken to be what is between the first and the last character when both
    are the same quote (`'Shor's algorithm'`), and the whole of `v` otherwise (`"Fix" it`).
    In single quotes a `'` is written `''`, and nothing else is read in any other way.
    """
    text = v[1:-1] if len(v) >= 2 and v[-1] == v[0] else v
    return "'" + text.replace("'", "''") + "'"


def _text_problem(key: str, val: str) -> str | None:
    """Why YAML would not read `val`, a text key's value on its line, as the text written; or None.

    `val` is what follows the colon, without the spaces and tabs around it. It does not begin
    with one of NOT_TEXT, nor go on below its line. A comment after it is reported as a comment.
    """
    if val[0] in ("\"", "'"):
        end = _quote_end(val)
        rest = val[end + 1 :].lstrip(WS) if end is not None else ""
        if rest and not rest.startswith("#"):
            return (
                f"YAML cannot read a value that goes on after its closing quote: put the value of `{key}` in single "
                f"quotes, with each `'` in it written `''`, as in `{_as_written(_requoted(val))}`"
            )
        if end is None:
            return None
        text = strip_quotes(val[: end + 1])
        odd = _odd_space(text)
        if odd:
            return f"the value of `{key}` {odd}, which YAML keeps as part of the value: remove it"
        return _control_said(f"the value of `{key}`", text, val)
    odd = _odd_space(val)
    if odd:
        return f"the value of `{key}` {odd}, which YAML does not take for a space and keeps as part of the value: remove it"
    found = COMMENT_RE.search(val)
    text = val[: found.start()] if found else val
    control = _control_said(f"the value of `{key}`", text, text)
    if control:
        return control
    first, colon = text[:1], _key_colon(text)
    if first in ("-", "?", ":") and text[1:2] in ("", " ", "\t"):
        what = f"begins with `{first}` and a space" if text[1:2] else f"is `{first}` alone"
    elif first in (",", "]", "}", "%", "@", "`"):
        what = f"begins with {_code(first)}"
    elif colon != -1:
        what = "ends with a colon" if colon == len(text) - 1 else "has a colon followed by a space in it"
    else:
        return None
    return f"YAML cannot read a value that {what}: put the value of `{key}` in quotes"


def _entry_said(key: str, raw: str, flow: bool) -> str | None:
    """Why YAML would not read `raw`, one `cites` or `submissions` entry, as the text written; or None.

    `raw` is an entry of a one-line `[...]` when `flow`, with the white space around it, else
    the text of a `- ` item. A comment after it is reported as a comment, and a quote or a
    bracket that the line does not close as such.
    """
    e = raw.strip(WS)
    if not e:
        return None
    first = e[0]
    if first in ("\"", "'"):
        end = _quote_end(e)
        rest = e[end + 1 :].lstrip(WS) if end is not None else ""
        if not rest or rest.startswith("#"):
            if end is None:
                return None
            text = strip_quotes(e[: end + 1])
            odd = _odd_space(text)
            if odd:
                return f"the `{key}` entry `{e}` {odd}, which YAML keeps as part of the entry: remove it"
            return _control_said(f"the `{key}` entry `{_as_written(e)}`", text, e)
        if rest.startswith(":") and (flow or rest[1:2] in ("", " ", "\t")):
            # `["a":b]`, or `- "a": b`: in brackets a `:` right after a closing quote ends a key, as in JSON.
            return f"to YAML the `{key}` entry `{e}` is a mapping, not text: put the whole entry in quotes"
        return (
            f"YAML cannot read the `{key}` entry `{e}`, which goes on after its closing quote: put the entry in single "
            f"quotes, with each `'` in it written `''`, as in `{_as_written(_requoted(e))}`"
        )
    reading = _not_text(e, flow)
    if reading is not None:
        if not reading[0]:
            return f"YAML cannot read a `{key}` entry that {reading[1]}: put the entry in quotes"
        return (
            f"to YAML a `{key}` entry that begins with `{first}` {reading[1]}: write the entry as text, in "
            f"quotes if the `{first}` belongs to it"
        )
    odd = _odd_space(e)
    if odd:
        return f"the `{key}` entry `{e.strip()}` {odd}, which YAML does not take for a space and keeps as part of the entry: remove it"
    found = COMMENT_RE.search(e)
    text = e[: found.start()] if found else e
    control = _control_said(f"the `{key}` entry", text, text)
    if control:
        return control
    spaced = text[1:2] in ("", " ", "\t")
    if first == "?" and (flow or spaced):
        return (
            f"to YAML a `{key}` entry that begins with `?` is a mapping, not text: write the entry as text, in quotes "
            "if the `?` belongs to it"
        )
    if first == "-" and spaced and not flow:
        return (
            f"to YAML a `{key}` entry that begins with `-` and a space is a list, not text: write the entry as text, "
            "in quotes if the `-` belongs to it"
        )
    if first in ("%", "@", "`") or (flow and (first == ":" or (first == "-" and spaced))) or (not flow and first in (",", "]", "}")):
        return f"YAML cannot read a `{key}` entry that begins with {_code(first)}: put the entry in quotes"
    colon = _key_colon(text)
    if colon != -1 and colon == len(text) - 1 and not (flow and raw.rstrip(WS) != raw):
        # `[x:]`: libyaml stops at a colon followed by a bracket or a comma. (`[x: ]` is a mapping.)
        return f"YAML cannot read the `{key}` entry `{text}`, which ends with a colon: put the entry in quotes"
    if colon != -1:
        said = f"to YAML the `{key}` entry `{text}` is a mapping, not text, for its colon is followed by a space: "
        glued = text[:colon] + ":" + text[colon + 1 :].lstrip(WS)
        if flow:
            # Out of quotes, YAML readers built on libyaml before 0.2.2 cannot read a colon in brackets at all.
            quoted = "'" + glued.replace("'", "''") + "'"
            return f"{said}put the entry in quotes, as in `{quoted}`, and keep the space only if it belongs to the entry"
        return f"{said}write it without the space, as `{glued}`, or in quotes if the space belongs to it"
    return None


def _entry_problem(key: str, entries: list[str], idx: int, line: str, flow: bool) -> str | None:
    """What to say when an unquoted `cites` or `submissions` entry is not text to YAML, or None.

    `[a]` is a list to YAML, `{a: b}`, `? a` and, in a one-line list, `a: b` are mappings, and
    `&a x`, `*a` or `!!str x` carry an anchor, an alias or a tag; the builder would take the
    characters for a citation key or an ID. `entries` are those of line `idx`: the entries
    of a one-line `[...]` when `flow`, else the text of one `- ` item.
    """
    if key not in ("cites", "submissions"):
        return None
    for entry in entries:
        said = _entry_said(key, entry, flow)
        if said:
            return f"line {idx} (`{_as_written(line)}`): {said}"
    return None


def _key_not_read(idx: int, key: str, as_read: str) -> str:
    """What to say about the key `key` on line `idx`, which the builder would read as `as_read` written plainly."""
    said = f"line {idx}: the builder does not read the key `{key}` as `{as_read}`: "
    odd = next((ch for ch in key if ch.isspace() and ch not in WS), None)
    if odd is not None:
        return f"{said}it holds {_char_name(odd)}, which YAML reads as part of the key: write the key as `{as_read}`"
    if key[:1] in ("!", "&"):
        return f"{said}write the key as `{as_read}`, without the anchor or tag in front of it"
    return f"{said}write the key as `{as_read}`, in lower case"


def _left_below(line: str, first: tuple[str, int, str | None, bool] | None = None) -> tuple[str, int, str | None, bool] | None:
    """What a frontmatter line leaves for a line below it that is indented further, as YAML reads it.

    ("plain", col, name, top) when the line ends with a plain value of a key or an entry: a
    line indented further than col, the column of that key or `-`, goes on that value.
    ("empty", col, name, top) when it ends with a key or a `-` with nothing after it but an
    anchor, a tag or a comment: such a line begins its value. `name` is the key, or None for
    a `-` (or a `?`); `top` is true for a key at the start of its line. None when the line
    ends with a value in quotes or brackets, a block of text, an alias, a comment after a
    value, or neither a key nor an entry. `first` is what was left for this line when it
    begins such a value (see _read_frontmatter): a line that is neither a key nor an entry is
    then that value, of the key or `-` above it.
    """
    stripped = line.strip(WS)
    col, rest, entry = _after_indicators(stripped, _indent(line))
    colon = _key_colon(rest)
    top = False
    if colon != -1:
        value, name = rest[colon + 1 :].strip(WS), strip_quotes(_without_properties(rest[:colon].strip(WS)))
        top = entry is None and col == 0
    elif entry is not None:
        col, value, name = entry, rest, None
    elif first is not None:
        col, value, name = first[1], stripped, first[2]
    else:
        return None
    bare = _without_properties(value)
    if not bare or bare[0] == "#":
        return "empty", col, name, top
    if bare[0] in "\"'[{|>*" or COMMENT_RE.search(value):
        return None
    return "plain", col, name, top


def _goes_on_plain(line: str, col: int) -> bool:
    """True when YAML reads `line` as more of a plain value whose key or `-` is at column `col`.

    The line is indented further than `col`. YAML cannot read it when a tab indents it to
    `col` or less, or when it holds a `:` followed by white space or at its end: there libyaml
    ends the value and finds a key where none may be.
    """
    if "\t" in line[: col + 1]:
        return False
    text = line.strip(WS)
    found = COMMENT_RE.search(text)
    return re.search(r":(?:[ \t]|$)", text[: found.start()] if found else text) is None


def _has_value_said(key: str, value: str) -> str:
    """What to say when `cites`, `submissions` or `relations` has a value on its line and more lines below it."""
    return (
        f"`{key}:` has the value {value!r} on its own line and more lines below it, so that value is not read; write "
        "every entry as a `- ` item below the key, or all of them in brackets on the key's line"
    )


def _goes_on_said(idx: int, line: str, at: int, key: str, name: str | None, top: bool) -> str:
    """What to say about line idx, which YAML reads as more of a plain value on line `at`.

    The value is that of `key`, the key at the start of line `at` (`top`), which takes one
    text value; of an entry of `key` (`name` None); or of the key `name` in an entry under `key`.
    """
    said = f"line {idx} (`{_as_written(line)}`) is indented further than "
    if name is None:
        said += f"the `-` on line {at}, so YAML reads it as more of the `{key}` entry on that line: write the entry on one line"
        if line.lstrip(WS)[:1] == "-":
            said += f", or, if this line is an entry of its own, put its `-` as far in as the one on line {at}"
        return said
    if top:
        return f"{said}line {at}, so YAML reads it as more of the value of `{key}` on that line: write {_right_form(key)}"
    return (
        f"{said}the key `{name}` on line {at}, so YAML reads it as more of the value of `{name}` on that line: "
        f"write `{name}: <value>` on one line"
    )


def _control_said(what: str, text: str, written: str) -> str | None:
    """What to say when `text`, the value of `what` as YAML reads `written`, holds a control character; or None."""
    found = next((m for m in CONTROL_RE.finditer(text) if m.group() not in OTHER_BREAKS or m.group() not in written), None)
    if found is None:
        return None
    said = (
        f"{what} holds the control character U+{ord(found.group()):04X}, which the builder does not take in a value "
        "it reads: remove it"
    )
    if written[:1] == '"' and "\\" in written:
        said += " (in double quotes a backslash begins an escape, as `\\0` for U+0000: write `\\\\` for a backslash, or use single quotes)"
    return said


def _relation_value_said(key: str, v: str, flow: bool = False) -> str | None:
    """Why YAML would not read `v`, a relation's `rel` or `target` on its line, as the text written; or None.

    `v` is the value as written, without the white space around it; it does not go on below
    its line, and a comment after it is reported as a comment.
    """
    if not v:
        return None
    if v[0] in ("\"", "'"):
        end = _quote_end(v)
        rest = v[end + 1 :].lstrip(WS) if end is not None else ""
        if rest and not rest.startswith("#"):
            return (
                f"YAML cannot read a `{key}` that goes on after its closing quote: put the `{key}` in single quotes, "
                f"with each `'` in it written `''`, as in `{_as_written(_requoted(v))}`"
            )
        if end is None:
            return None
        text = strip_quotes(v[: end + 1])
        odd = _odd_space(text)
        if odd:
            return f"the `{key}` {odd}, which YAML keeps as part of the value: remove it"
        return _control_said(f"the `{key}`", text, v)
    reading = _not_text(v, flow)
    if reading is not None:
        if not reading[0]:
            return f"YAML cannot read a `{key}` that {reading[1]}: put the `{key}` in quotes"
        return (
            f"to YAML a `{key}` that begins with `{v[0]}` {reading[1]}, and a relation's `{key}` is one text value: "
            f"write it as text, in quotes if the `{v[0]}` belongs to it"
        )
    found = COMMENT_RE.search(v)
    text = (v[: found.start()] if found else v).rstrip(WS)
    odd = _odd_space(text)
    if odd:
        return f"the `{key}` {odd}, which YAML does not take for a space and keeps as part of the value: remove it"
    return _control_said(f"the `{key}`", text, v)


def _marker_cut_short(line: str) -> bool:
    """True when `---` is followed on its line by a line separator that is not a line feed."""
    return line.rstrip() != "---" and any(piece.rstrip() == "---" for piece in line.splitlines())


def _misplaced_frontmatter(lines: list[str]) -> str | None:
    """What is wrong when a page's frontmatter does not start on line 1, or None.

    Such a page is read as plain Markdown and loses its id, title, role, status
    and every reference, without a word. Two `---` rules with no line between them
    that begins with a key the builder reads are not taken for frontmatter, and
    are left alone.
    """
    first = next((idx for idx, line in enumerate(lines) if line.strip()), None)
    if first is None or lines[first].strip() != "---" or (first == 0 and lines[0].rstrip() == "---"):
        return None
    close = next((idx for idx in range(first + 1, len(lines)) if lines[idx].strip() == "---"), None)
    if close is None or not any(
        line[:1] not in (" ", "\t") and _named(line.strip(WS)) in READ_KEYS for line in lines[first + 1 : close]
    ):
        return None
    where = f"the first `---` is on line {first + 1}"
    fixes = []
    if first:
        where += f", after {first} blank line(s)"
        fixes.append("remove the blank line(s) above it")
    if lines[first].rstrip() != "---":
        where += ", and is indented"
        fixes.append("write the `---` at the start of its line")
    return (
        f"{where}, so the frontmatter (lines {first + 1} to {close + 1}) is not read and the page has no id, "
        f"title, role, status or references: frontmatter must start on line 1, so {' and '.join(fixes)}"
    )


def _never_closed(lines: list[str]) -> str | None:
    """What to say when line 1 is `---` and no line `---` ends the frontmatter, or None.

    The page is then read as plain Markdown, as Jekyll and Hugo read it. That is said when the
    lines below look like frontmatter, up to the first line of text that cannot be part of it,
    and one of them begins with a key the builder reads. A page that only opens with a rule is
    left alone.
    """
    keyed = dots = indented = None
    block_at: int | None = None
    for idx in range(1, len(lines)):
        line = lines[idx]
        stripped, indent = line.strip(WS), _indent(line)
        if block_at is not None:
            if not stripped or indent > block_at:
                continue
            block_at = None
        if not stripped or stripped.startswith("#"):
            continue
        if indent or stripped.startswith("- ") or stripped == "-":
            if stripped == "---" and indented is None:
                indented = idx
        elif DOC_END_RE.fullmatch(stripped):
            dots = idx if dots is None else dots
        elif _key_colon(stripped) == -1:
            break  # a line of text: closed above it, the frontmatter would have ended there
        elif _named(stripped) in READ_KEYS and keyed is None:
            keyed = idx
        node = _node_value(stripped, indent)
        if node is not None and BLOCK_TEXT_RE.fullmatch(_without_properties(node[1])):
            block_at = node[0]
    if keyed is None:
        return None
    if dots is not None:
        return (
            f"line {dots + 1} (`...`) ends frontmatter in some YAML tools but not here, and no line `---` ends it, "
            "so the page's frontmatter is not read: write `---` in its place"
        )
    if indented is not None:
        return (
            f"line {indented + 1} (`---`) is indented, so it does not end the frontmatter, and the page's "
            "frontmatter is not read: write the `---` that ends it at the start of its line"
        )
    return (
        "the frontmatter that line 1 opens is never closed, so it is not read and the page has no id, title, "
        "role, status or references: end it with a line `---`"
    )


def _collection_said(idx: int, line: str, collection: str) -> str:
    """What to say about line idx, a list or a mapping in brackets or braces where a key belongs."""
    what = "mapping" if collection[0] == "{" else "list"
    where = (" in braces" if what == "mapping" else " in brackets") if _goes_on_below(collection) else " on one line"
    return (
        f"line {idx} (`{_as_written(line)}`) is a {what}{where}, which the builder does not read: write one "
        "`key: value` to a line"
    )


def _unread_line(key: str, line: str) -> str:
    return f"the line {line!r} under `{key}:` is not a list item, so it is not read; begin each entry with `- `"


def _entry_key_again(idx: int, line: str, name: str) -> str:
    """What to say about a `rel` or `target` written again in one relations entry (YAML keeps the last)."""
    return (
        f"line {idx} (`{_as_written(line)}`): `{name}` is written again in this relations entry, so only "
        "the last is read; keep one"
    )


def _written_again(key: str, times: int) -> str:
    """What to say about a key the builder reads that is written `times` times: only the last is read."""
    fix = f"write all its entries under one `{key}:`" if key in LIST_KEYS else "keep one"
    if times == 2:
        return f"`{key}:` appears twice, so only the second is read; {fix}"
    return f"`{key}:` appears {times} times, so only the last is read; {fix}"


def parse_frontmatter(text: str, problems: list[str] | None = None) -> tuple[dict[str, Any], str]:
    """Parse restricted YAML frontmatter without external dependencies.

    Returns the page's metadata and its body. The metadata is a Frontmatter: a
    plain mapping whose `problems` say what the reader could not take as
    written; `problems`, when given, receives the same sentences. A leading
    U+FEFF is ignored, and a line ends at a line feed or a carriage return only
    (see split_lines).

    The reader knows `key: value`, `key: [a, b]`, and `- item` lines under a
    key, where an item is text, `{ k: v }`, or `k: v` followed by indented
    `k: v` lines. It follows what YAML reads as one value: a block of text
    (`key: |`) and a value in quotes or brackets that goes on below its line,
    at any depth. For the keys this script reads it names each thing it would
    otherwise drop or misread: a line under `cites`, `submissions` or
    `relations` that is none of these, a value on such a key's line with more
    lines below it, a key written twice, a comment after a value, a value YAML
    does not read as the text written, and the like.
    """
    meta, body = _read_frontmatter(text)
    if problems is not None:
        problems.extend(meta.problems)
    return meta, body


def _read_frontmatter(text: str) -> tuple[Frontmatter, str]:
    meta = Frontmatter()
    problems = meta.problems
    lines = split_lines(text)
    if lines and lines[0].startswith("﻿"):
        lines[0] = lines[0][1:]
    # The `---` that opens or ends frontmatter starts its line: an indented one is text in a value.
    if not lines or lines[0].rstrip() != "---":
        if lines and _marker_cut_short(lines[0]):
            problems.append(
                "line 1: `---` is followed on the same line by a line separator that is not a line feed, "
                "so the page's frontmatter is not read: end the line with a line feed"
            )
        misplaced = _misplaced_frontmatter(lines)
        if misplaced:
            problems.append(misplaced)
        return meta, text
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].rstrip() == "---":
            end_idx = idx
            break
    cut_short = None
    for idx in range(1, len(lines) if end_idx is None else end_idx):
        if _marker_cut_short(lines[idx]):
            cut_short = idx
            problems.append(
                f"line {idx + 1}: `---` is followed on the same line by a line separator that is not a line "
                "feed, so it does not close the frontmatter: end the line with a line feed"
            )
            break
    if end_idx is None:
        never = _never_closed(lines) if cut_short is None else None
        if never:
            problems.append(never)
        return meta, text

    fm_lines = lines[1:end_idx]
    body = "\n".join(lines[end_idx + 1 :])
    if fm_lines and fm_lines[0].startswith("﻿"):
        # libyaml takes a byte order mark at the start of the YAML it reads for no part of it.
        fm_lines[0] = fm_lines[0][1:]
    for idx, line in enumerate(fm_lines):
        # libyaml and Psych end the line there, and may read what follows as a key of its own.
        found = next((ch for ch in line if ch in OTHER_BREAKS), None)
        if found is not None and idx + 1 != cut_short:
            problems.append(
                f"line {idx + 2} holds {_char_name(found)}, which libyaml, Ruby's Psych and other YAML 1.1 readers "
                "take for the end of a line, and YAML 1.2 readers do not: replace it with a space or a line feed"
            )
        if idx and line.startswith("\ufeff") and line[1:].strip(WS)[:1] not in ("", "#"):
            # libyaml counts it there as one more column of indentation (in a value that goes on from the line
            # above, as part of that value), and this reader does not: it would take a key right after it for a
            # key at the start of the line.
            problems.append(
                f"line {idx + 2} begins with a byte order mark (U+FEFF), which YAML reads there as one more column "
                "of indentation, or as part of a value that goes on from the line above: remove it"
            )
    current_key: str | None = None  # the key at the start of a line above, without quotes
    key_value = ""  # the value on the current key's line, as written
    has_value = False  # the current key has a value on its own line
    block_at: int | None = None  # the column of the key or `-` whose block of text the lines below are part of
    after_value = False  # the current key is one the builder does not read, with a whole value on its line
    open_value: _OpenValue | None = None  # a value that goes on below its line, as far as it has been read
    open_at = 0  # the line on which that value begins
    open_top = False  # that value is the current key's own, not that of an entry or a key under it
    open_said = False  # that value has been reported, so a key the builder reads inside it needs no sentence
    unread_under: set[str | None] = set()  # keys (None: before any key) reported for a line nothing reads
    written: dict[str, int] = {}  # read key -> times written so far
    again_at: dict[str, int] = {}  # read key written more than once -> index of its sentence in `problems`
    # What the last line read leaves for a line below it that is indented further (see _left_below): the rest
    # of a plain value, or the value of a key or a `-` with nothing after it. Line `below_at` left it, and
    # `below_said` is true when that line, or the value it leaves, has been reported.
    below: tuple[str, int, str | None, bool] | None = None
    below_at = 0
    below_said = False
    # The column of a key or a `-`, in what a key the builder reads holds, whose value is on the lines below
    # it: the builder does not read them, and follows them only for a quote or a bracket they leave open.
    # With `skip_seq`, a `- ` line at that column is one of them too (a list under that key).
    skip_at: int | None = None
    skip_seq = False
    entry: dict[str, str] | None = None  # a `- key: value` entry, whose other keys may be on the lines below it
    last_entry: dict[str, str] | None = None  # the last relation read
    dropped: list[dict[str, str]] = []  # relations reported here, which are not passed on

    def comment(found: bool, idx: int) -> None:
        if found:
            problems.append(f"line {idx + 2} (`{_as_written(fm_lines[idx])}`): {COMMENT_AFTER_VALUE}")

    def drop(relation: dict[str, str] | None) -> None:
        # A relation that cannot be read as written is reported here, and is not passed on to be checked again.
        if relation is not None and not any(relation is d for d in dropped):
            dropped.append(relation)

    def go_on(
        stripped: str, indent: int, idx: int, said: bool, first: tuple[str, int, str | None, bool] | None = None
    ) -> None:
        """When line idx begins a key or an entry whose value goes on below, follow the value.

        `first` is what `below` held when line idx begins the value of a key or a `-` above it
        with nothing after it: a line that is neither a key nor an entry is then that value.
        """
        nonlocal block_at, open_value, open_at, open_top, open_said
        node = _node_value(stripped, indent)
        if node is None:
            if first is None:
                return
            node = (first[1], stripped)
        bare = _without_properties(node[1])
        if BLOCK_TEXT_RE.fullmatch(bare):
            block_at = node[0]
        elif _goes_on_below(bare):
            open_value, open_at, open_top, open_said = _OpenValue(bare), idx + 2, False, said

    def leave(idx: int, first: tuple[str, int, str | None, bool] | None, start: int) -> None:
        nonlocal below, below_at, below_said
        below = None if open_value is not None or block_at is not None else _left_below(fm_lines[idx], first)
        below_at, below_said = idx + 2, len(problems) > start

    def entry_key(idx: int, k: str, v: str) -> None:
        """Check `v`, the value of the key `k` on line idx, in the entry `entry` of the current key."""
        line = fm_lines[idx]
        bare_v = _without_properties(v.strip(WS))
        if bare_v.startswith("#"):
            bare_v = ""  # `rel: # comment`: no value, and the comment is YAML's
        if BLOCK_TEXT_RE.fullmatch(bare_v) or _goes_on_below(bare_v):
            # A block of text, or a value that goes on below its line: the builder reads neither in an entry.
            if current_key in LIST_KEYS:
                said = (
                    _goes_on_below_said(bare_v, "value", _right_form(current_key))
                    if _goes_on_below(bare_v)
                    else f"to YAML a value that begins with `{bare_v[0]}` {NOT_TEXT[bare_v[0]]}: write "
                    f"{_right_form(current_key)}"
                )
                problems.append(f"line {idx + 2} (`{_as_written(line)}`): {said}")
                if current_key == "relations":
                    drop(entry)
            go_on(line.strip(WS), _indent(line), idx, current_key in READ_KEYS)
            return
        if bare_v:
            comment(_has_comment(v), idx)
        name = strip_quotes(k.strip(WS))
        written_v = v.strip(WS)
        if current_key == "relations" and name in ("rel", "target") and written_v and not written_v.startswith("#"):
            # `target: !` or `rel: &r`: to YAML an anchor or a tag alone is no text, and the value is empty.
            said = _relation_value_said(name, written_v)
            if said:
                problems.append(f"line {idx + 2} (`{_as_written(line)}`): {said}")
                drop(entry)

    i = 0
    while i < len(fm_lines):
        raw = fm_lines[i]
        if open_value is None and raw.startswith("\ufeff") and raw[1:].strip(WS)[:1] in ("", "#"):
            # libyaml passes over a byte order mark at the start of a line: before nothing or a comment, the line
            # is blank or a comment line. (Before more, it is reported above.)
            raw = raw[1:]
        stripped = raw.strip(WS)
        indent = _indent(raw)
        if open_value is not None:
            # The rest of a value that an earlier line opened with a quote or a bracket: YAML reads every
            # line up to the closing one as part of it, wherever the line starts and whatever it holds.
            named = "" if indent or stripped.startswith("- ") else _named(stripped)
            if named in READ_KEYS and not open_said:
                # At the start of its line it looks like a key, and most often the value was meant to end
                # on its own line.
                problems.append(
                    f"line {i + 2} (`{_as_written(raw)}`) is inside the value that line {open_at} opens with a "
                    f"quote or a bracket, so `{named}` is not read: close that value on line {open_at}"
                )
            if open_value.feed("\n" + raw):
                open_value = None
                if open_top:
                    after_value = current_key not in READ_KEYS
            below = None
            i += 1
            continue
        if block_at is not None:
            # A line of a block of text (`notes: |`): YAML reads it as text, a `#` or a `---` in it too, up
            # to a line that is indented no further than the key or the `-` that the block belongs to.
            if not stripped or indent > block_at:
                i += 1
                continue
            block_at = None
        if not stripped:
            i += 1
            continue
        if stripped.startswith("#"):
            # A comment on a line of its own ends a plain value that goes on over lines (YAML cannot read a
            # line after it that would go on that value), and changes nothing else.
            if below is not None and below[0] == "plain":
                below = None
            i += 1
            continue
        if (
            below is not None
            and below[0] == "plain"
            and indent > below[1]
            and stripped != "---"
            and _goes_on_plain(raw, below[1])
        ):
            # YAML reads the line as more of the plain value above it: text, whatever it holds, and no key,
            # entry, quote or bracket (`- Demo2026` with `- Knuth1997` indented further below it is one entry).
            if skip_at is None and not below_said and current_key in READ_KEYS:
                if below[3] and current_key in LIST_KEYS:
                    # `cites: Demo2026`, and `- Knuth1997` indented below it.
                    if current_key not in unread_under:
                        unread_under.add(current_key)
                        problems.append(_has_value_said(current_key, key_value))
                    meta[current_key] = []
                else:
                    problems.append(_goes_on_said(i + 2, raw, below_at, current_key, below[2], below[3]))
                below_said = True
                if current_key == "relations" and below[2] in ("rel", "target"):
                    drop(last_entry)
            if COMMENT_RE.search(stripped):
                below = None  # a comment ends the value
            i += 1
            continue
        first = None
        if below is not None and below[0] == "empty" and (
            indent > below[1]
            or (indent == below[1] and below[2] is not None and (stripped == "-" or stripped.startswith("- ")))
        ):
            first = below  # line i begins the value of the key or the `-` on line below_at
        start = len(problems)
        if skip_at is not None:
            if indent > skip_at or (skip_seq and indent == skip_at and (stripped == "-" or stripped.startswith("- "))):
                go_on(stripped, indent, i, True, first)
                leave(i, first, start)
                i += 1
                continue
            skip_at = None
        if first is not None and not first[3] and current_key in READ_KEYS:
            # The value of a bare `-`, or of a key in an entry, is on the lines below it, where the builder does
            # not read it: in an entry of `cites`, `submissions` or `relations`, that is said once.
            if not below_said and current_key in LIST_KEYS:
                at_line = fm_lines[below_at - 2]
                if first[2] is None:
                    problems.append(
                        f"line {below_at} (`{_as_written(at_line)}`): the entry is on the line(s) below its `-`, "
                        "which the builder does not read: write the entry on the line of its `-`"
                    )
                elif current_key == "relations" and first[2] in ("rel", "target"):
                    problems.append(
                        f"line {below_at} (`{_as_written(at_line)}`): the value of `{first[2]}` is on the line(s) "
                        f"below it, which the builder does not read: write `{first[2]}: <value>` on one line"
                    )
                    drop(last_entry)
            skip_at, skip_seq = first[1], first[2] is not None
            continue  # line i again, as a line of that value

        if indent or stripped.startswith("- "):
            # An indented `cites: [A]` under no key, or under a key that already has a value, is no part of
            # anything the builder reads: it would be dropped. Under `author:` with nothing after the colon
            # it is part of a mapping under `author`, and that is none of the builder's business.
            named = "" if stripped.startswith("- ") else _named(stripped)
            # Below a key the builder does not read, with a value on its line, an indented line is the rest of
            # that value to YAML (or a line YAML cannot read): it begins no key or entry.
            follow = not after_value
            said = current_key in READ_KEYS
            # `    target: x` below `  - rel: cites`: another key of that entry. (YAML wants it at the column
            # of `rel`; the builder takes it at any indentation.)
            sibling = (
                entry is not None
                and not stripped.startswith("- ")
                and stripped != "-"
                and raw.startswith(("  ", "\t"))
                and _key_colon(stripped) != -1
            )
            if not sibling:
                entry = None
            if stripped == "---" and (current_key is None or current_key in READ_KEYS):
                # Below a key the builder does not read, YAML reads it as part of that key's value.
                problems.append(
                    f"line {i + 2} (`---`) is indented, so it does not end the frontmatter: if the frontmatter "
                    "ends there, write the `---` at the start of its line; if not, remove it"
                )
                unread_under.add(current_key)
            elif current_key is None:
                # Before any key, YAML takes an indented line for the start of the frontmatter.
                bare = _without_properties(stripped)
                if named in READ_KEYS or re.match(r"\?(?:[ \t]|$)", stripped):
                    problems.append(
                        f"line {i + 2} (`{_as_written(raw)}`) is indented and comes before any key, so "
                        + (f"`{named}` is not read" if named in READ_KEYS else "it is not read")
                        + ": write the key at the start of the line"
                    )
                elif bare[:1] in ("[", "{") and _key_colon(bare) == -1:
                    problems.append(_collection_said(i + 2, raw, bare))
                if not stripped.startswith("- ") and _key_colon(bare) == -1 and _goes_on_below(bare):
                    # `"` or `[` alone: the lines below are in that value, up to the one that closes it.
                    open_value, open_at, open_top, open_said = _OpenValue(bare), i + 2, False, len(problems) > start
                else:
                    go_on(stripped, indent, i, False, first)
            elif sibling:
                colon = _key_colon(stripped)
                k, v = stripped[:colon], stripped[colon + 1 :]
                assert entry is not None
                name = strip_quotes(k.strip(WS))
                if current_key == "relations" and name in ("rel", "target") and name in entry:
                    problems.append(_entry_key_again(i + 2, raw, name))
                    drop(entry)
                entry[name] = strip_quotes(v)
                entry_key(i, k, v)
            else:
                if after_value and named in READ_KEYS:
                    problems.append(
                        f"line {i + 2} (`{_as_written(raw)}`) is indented below `{current_key}:`, which already has "
                        f"a value, so `{named}` is not read: write the key at the start of the line"
                    )
                if current_key in LIST_KEYS and has_value and current_key not in unread_under:
                    # `cites: [Demo2026]`, and `- Knuth1997` below it.
                    unread_under.add(current_key)
                    problems.append(_has_value_said(current_key, key_value))
                if not isinstance(meta.get(current_key), list):
                    meta[current_key] = []
                item_str = stripped[2:].strip(WS) if stripped.startswith("- ") else ""
                item_bare = _without_properties(item_str)
                if item_bare and not item_bare.startswith("#"):
                    if _goes_on_below(item_bare):
                        # `- "Knuth` with `1997"` on the line below, or `- { rel: cites,` with `target: x }`.
                        if not follow:
                            meta[current_key].append(strip_quotes(item_str))
                        else:
                            if current_key in LIST_KEYS:
                                problems.append(
                                    f"line {i + 2} (`{_as_written(raw)}`): "
                                    + _goes_on_below_said(item_bare, "entry", _right_form(current_key))
                                )
                            if current_key != "relations":
                                meta[current_key].append(strip_quotes(item_str))
                            open_value, open_at, open_top, open_said = _OpenValue(item_bare), i + 2, False, said
                    elif _key_colon(item_bare) != -1:
                        # `- rel: cites`; not `- https://example.org/x` or `- eprint:2025/055`, which are text, nor
                        # `- { rel: cites, target: x }`. (`- { rel: cites }: x` is a mapping with that key, as in YAML.)
                        colon = _key_colon(item_bare)
                        k, v = item_bare[:colon], item_bare[colon + 1 :]
                        entry = {strip_quotes(k.strip(WS)): strip_quotes(v)}
                        meta[current_key].append(entry)
                        if current_key == "relations":
                            last_entry = entry
                        entry_key(i, k, v)
                    elif item_bare.startswith("{") and current_key not in ("relations", "cites", "submissions"):
                        # `- { since: 2026-12-01 }` under `status`: a mapping, as YAML reads it (`{x}` is {x: ''}).
                        end = _flow_end(item_bare)
                        assert end is not None  # the entry does not go on below
                        stray = []
                        mapping = parse_inline_map(item_bare[: end + 1], stray)
                        for part in stray:
                            mapping.setdefault(strip_quotes(part), "")
                        meta[current_key].append(mapping)
                        comment(_has_comment(stripped[1:]), i)
                    elif item_bare.startswith("{") and current_key == "relations":
                        end = _flow_end(item_bare)
                        assert end is not None  # the entry does not go on below
                        inner, rest = item_bare[1:end], item_bare[end + 1 :]
                        stray: list[str] = []
                        relation = parse_inline_map(item_bare[: end + 1], stray)
                        meta[current_key].append(relation)
                        last_entry = relation
                        glued = [s for s in stray if s.split(":", 1)[0].strip(WS).lower() in ("rel", "target")]
                        if glued:
                            # `{ rel:cites, ... }`: to YAML a key `rel:cites` with no value.
                            problems.append(
                                f"line {i + 2}: relations entry `{_as_written(item_bare)}` has "
                                f"{' and '.join(f'`{s}`' for s in glued)}, which YAML reads as a key with no value, "
                                "for a colon ends a key only when a space follows it: put a space after the colon"
                            )
                        elif stray:
                            # Most often the rest of a value with a comma in it: the value was cut at the comma.
                            problems.append(
                                f"line {i + 2}: relations entry `{_as_written(item_bare)}` has "
                                f"{' and '.join(f'`{s}`' for s in stray)} after a comma, which is not `key: value`: a "
                                "comma ends a value in the one-line form. Put the value in quotes, write a comma inside "
                                "a value as %2C, or put `rel:` and `target:` on two lines"
                            )
                        if rest.strip(WS) and not _has_comment(rest):
                            problems.append(
                                f"line {i + 2} (`{_as_written(raw)}`): YAML cannot read an entry that goes on after its "
                                f"closing brace: write {_right_form(current_key)}"
                            )
                        parts = split_commas(inner)
                        comment(any(_part_has_comment(p, True) for p in parts) or _has_comment(rest), i)
                        names: list[str] = []
                        for part in parts:
                            p = part.strip(WS)
                            colon = _flow_key_colon(p)
                            name = strip_quotes(p[:colon].strip(WS)) if colon != -1 else ""
                            if name in ("rel", "target") and name in names:
                                problems.append(_entry_key_again(i + 2, raw, name))
                                drop(relation)
                                break
                            names.append(name)
                            if name in ("rel", "target"):
                                found = _relation_value_said(name, p[colon + 1 :].strip(WS), flow=True)
                                if found:
                                    problems.append(f"line {i + 2} (`{_as_written(raw)}`): {found}")
                                    drop(relation)
                                    break
                    else:
                        meta[current_key].append(strip_quotes(item_str))
                        comment(_has_comment(stripped[1:]), i)
                        found = _entry_problem(current_key, [item_str], i + 2, raw, flow=False)
                        if found:
                            problems.append(found)
                        if follow:
                            go_on(stripped, indent, i, said)
                elif (stripped == "-" or stripped.startswith("- ")) and current_key not in TEXT_KEYS:
                    # An empty entry (`-`, `- # comment`, `- &anchor`). When its value is on the lines below the
                    # `-`, that is followed above.
                    pass
                else:
                    if current_key in LIST_KEYS:
                        problems.append(_unread_line(current_key, stripped))
                    elif current_key in TEXT_KEYS and current_key not in unread_under:
                        # Not part of the value: the rest of a value that was broken over two lines, or a
                        # list or mapping under a key that takes one text value.
                        unread_under.add(current_key)
                        if first is not None and first[3] and not stripped.startswith("-") and _key_colon(stripped) == -1:
                            problems.append(
                                f"line {i + 2} (`{_as_written(raw)}`): the value of `{current_key}` is on the line "
                                f"below it, which the builder does not read: write {_right_form(current_key)}"
                            )
                        else:
                            problems.append(
                                f"line {i + 2} (`{_as_written(raw)}`) is indented under `{current_key}` and is not "
                                f"read: write {_right_form(current_key)}"
                            )
                    if follow:
                        go_on(stripped, indent, i, said, first)
        else:
            entry = None
            collection = _without_properties(stripped)
            colon = _key_colon(raw)
            if collection[:1] in ("[", "{") and _key_colon(collection) == -1:
                # `{title: x, status: verified}`: YAML reads the keys, and the builder reads one key to a line.
                problems.append(_collection_said(i + 2, raw, collection))
                if _goes_on_below(collection):
                    open_value, open_at, open_top, open_said = _OpenValue(collection), i + 2, False, True
            elif re.match(r"---[ \t]", stripped):
                # `--- {title: x}`: YAML begins another document there, which holds what follows.
                problems.append(
                    f"line {i + 2} (`{_as_written(raw)}`) begins with `---`, which YAML reads as the start of "
                    "another document: write one `key: value` to a line, without the `---`"
                )
            elif DOC_END_RE.fullmatch(stripped):
                # Jekyll and Pandoc end frontmatter there; the builder goes on to the line `---`.
                problems.append(
                    f"line {i + 2} (`...`) ends frontmatter in some YAML tools but not here: if the frontmatter ends "
                    "there, write `---` in its place; if not, remove it"
                )
            elif colon != -1:
                written_key = raw[:colon].strip(WS)
                key = strip_quotes(written_key)  # YAML reads `"title": x` as the key title
                after_colon = raw[colon + 1 :]
                val = after_colon.strip(WS)
                bare = _without_properties(val)
                if bare.startswith("#"):
                    # `cites:  # entries below`: a comment, and no value. (Only an anchor or a tag comes before it.)
                    val, bare, after_colon = val[: len(val) - len(bare)].strip(WS), "", ""
                current_key, key_value = key, val
                has_value = bare != ""
                header = BLOCK_TEXT_RE.fullmatch(bare) is not None
                opened = not header and _goes_on_below(bare)
                if header:
                    block_at = 0
                if opened:
                    # A value may go on below, in quotes or brackets that its line leaves open.
                    open_value, open_at, open_top, open_said = _OpenValue(bare), i + 2, True, key in READ_KEYS
                # For a key the builder does not read, with a whole value on its line, nothing may be nested below
                # it. An anchor or a tag alone (`meta: &m`) is not a value: the value is on the lines below. (While
                # a value is open, its lines are read at the top of the loop, and this is set again where it closes.)
                after_value = key not in READ_KEYS and has_value and not header and not opened
                as_read = _named(raw)
                if key not in READ_KEYS and as_read in READ_KEYS:
                    problems.append(_key_not_read(i + 2, written_key, as_read))
                if written_key.startswith("*"):
                    # `*k: x`: YAML reads the key as the value that the anchor `&k` names, perhaps `title`.
                    problems.append(
                        f"line {i + 2} (`{_as_written(raw)}`): the key is an alias, which YAML reads as the value it "
                        "names, and the builder does not: write the key itself"
                    )
                if key == "<<":
                    # A merge key: Psych and other YAML 1.1 readers put the keys of that mapping in the frontmatter.
                    problems.append(
                        f"line {i + 2} (`{_as_written(raw)}`): YAML 1.1 readers such as Ruby's Psych merge the keys of "
                        "the mapping named here into the frontmatter, and the builder does not: write the keys out"
                    )
                if key in READ_KEYS:
                    written[key] = written.get(key, 0) + 1
                    if written[key] > 1:
                        # One sentence per key, however many times it is written: the last one is read.
                        again = _written_again(key, written[key])
                        if key in again_at:
                            problems[again_at[key]] = again
                        else:
                            again_at[key] = len(problems)
                            problems.append(again)
                if not has_value and (val == "" or key in LIST_KEYS):
                    # A list key with an anchor or a tag alone (`cites: &c`) has its entries on the lines below.
                    meta[key] = []
                elif key in LIST_KEYS:
                    meta[key] = []
                    if opened:
                        unread_under.add(key)
                        problems.append(
                            f"line {i + 2} (`{_as_written(raw)}`): " + _goes_on_below_said(bare, "value", _right_form(key))
                        )
                    elif header:
                        # `cites: |`: the lines below are a block of text, not entries.
                        unread_under.add(key)
                        problems.append(
                            f"line {i + 2} (`{_as_written(raw)}`): to YAML a value that begins with `{bare[0]}` "
                            f"{NOT_TEXT[bare[0]]}, and `{key}` takes a list: write {_right_form(key)}"
                        )
                    elif bare[0] == "[" and _flow_end(bare) == len(bare) - 1:
                        meta[key] = parse_inline_list(bare)
                        parts = split_commas(bare[1:-1])
                        comment(any(_part_has_comment(p, False) for p in parts), i)
                        found = _entry_problem(key, parts, i + 2, raw, flow=True)
                        if found:
                            problems.append(found)
                    else:
                        # A value that is not a list is reported by resolve_references, with advice about a comment.
                        meta[key] = strip_quotes(bare)
                elif key in TEXT_KEYS:
                    meta[key] = strip_quotes(val)
                    found = None
                    if opened:
                        # `title: "Sums and` with `bounds: a survey"` on the next line: YAML reads one title, and the
                        # line below is not a key. The builder reads a text value on its key's line only.
                        found = _goes_on_below_said(bare, "value", _right_form(key))
                        if bare[0] in ("\"", "'"):
                            found += f"; if the `{bare[0]}` is part of the value, put the whole value in quotes of the other kind"
                    elif val[0] in NOT_TEXT and not (val[0] == "[" and _flow_end(val) == len(val) - 1):
                        # `status: { value: verified }`, `title: &t Sums` or `licence: >`: YAML does not read the value
                        # as the text that is written, and that text is not signed in its place.
                        reading = _not_text(val)
                        assert reading is not None
                        if reading[0]:
                            found = (
                                f"to YAML a value that begins with `{val[0]}` {reading[1]}, and `{key}` takes one text "
                                f"value: write `{key}: <value>` on one line, in quotes if the `{val[0]}` belongs to it"
                            )
                        else:
                            found = f"YAML cannot read a value that {reading[1]}: put the value of `{key}` in quotes"
                    elif val[0] == "[":
                        # A list, which resolve_references reports: the key takes one text value.
                        meta[key] = parse_inline_list(val)
                        comment(any(_part_has_comment(p, False) for p in split_commas(val[1:-1])), i)
                    else:
                        found = _text_problem(key, val)
                        if found is None:
                            comment(_has_comment(after_colon), i)
                    if found:
                        unread_under.add(key)
                        problems.append(f"line {i + 2} (`{_as_written(raw)}`): {found}")
                elif val.startswith("[") and val.endswith("]") and not opened:
                    meta[key] = parse_inline_list(val)
                    comment(any(_part_has_comment(p, False) for p in split_commas(val[1:-1])), i)
                else:
                    meta[key] = strip_quotes(val)
                    if not opened and not header:
                        comment(_has_comment(after_colon), i)
            elif stripped == "-" and current_key in TEXT_KEYS and meta.get(current_key) == []:
                # `title:` and then `-` at the start of the next line: YAML reads a list as the title.
                if current_key not in unread_under:
                    unread_under.add(current_key)
                    problems.append(
                        f"line {i + 2} (`-`) is under `{current_key}` and is not read: write {_right_form(current_key)}"
                    )
            elif stripped != "-" and current_key in LIST_KEYS:
                problems.append(_unread_line(current_key, stripped))
                go_on(stripped, indent, i, True)
            elif stripped != "-" and current_key not in unread_under:
                # `status verified` without its colon, or the rest of a title broken onto a line of its own:
                # not YAML, and what it holds is lost. One sentence for the lines below one key.
                unread_under.add(current_key)
                problems.append(
                    f"line {i + 2} (`{_as_written(raw)}`) is not `key: value`, so it is not read: write the key and "
                    "its colon, and keep a value on one line"
                )
                go_on(stripped, indent, i, True)
        leave(i, first, start)
        i += 1

    if dropped and isinstance(meta.get("relations"), list):
        meta["relations"] = [r for r in meta["relations"] if not any(r is d for d in dropped)]
    return meta, body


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
    elif p == hub_negatives.UNACCEPTED_PATH:
        # Per-submission rows captured from Yukon, like data/submissions.json (docs/03 §4.3).
        role, atype, mtype, lic = "lineage-data", "dataset", "application/json", "CC0-1.0"
    elif p == hub_negatives.REGISTER_PATH:
        # The hub's register of what it rules out, a companion of data/leads.json.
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

    if isinstance(meta.get("role"), str) and meta["role"] in PAGE_ROLES:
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


def in_yukon_namespace(rel_name: str) -> bool:
    """True for a URI under the guide's own relation namespace, written with https or with http.

    That namespace holds the seven typed relations and nothing else. A URI in it
    that is not exactly one of them (`.../rel/depends-on`, `.../rel/Bounds`, or a
    typed relation written with http) would be signed as a relation this guide
    never defined, so it is refused. A hub's own relation needs a URI of its own.
    """
    return rel_name.strip().lower().startswith((YUKON_REL_NS, YUKON_REL_NS_HTTP))


def relation_names(rel_name: str) -> tuple[str, str] | None:
    """(`describes` rel, RDF predicate IRI) for a relation named in page frontmatter.

    * A typed Yukon relation is its URI under YUKON_REL_NS in both places.
    * `related` stays the registered name in a link and is dct:relation in the graph.
    * Any other name in the IANA registry stays that name in a link and is the
      registry's IRI for it in the graph.
    * An http(s) or urn URI is used as it is in both.

    Anything else returns None: a bare word that IANA has not registered is not a
    relation a `describes` link may carry, and it has no IRI to expand to. So does
    a URI with a character an IRI cannot hold (IRI_UNSAFE_RE), and any other URI
    under YUKON_REL_NS (see in_yukon_namespace).
    """
    name = rel_name.strip()
    if name.startswith(YUKON_REL_NS) and name[len(YUKON_REL_NS) :] in TYPED_RELATIONS:
        name = name[len(YUKON_REL_NS) :]
    if name in TYPED_RELATIONS:
        return YUKON_REL_NS + name, YUKON_REL_NS + name
    if in_yukon_namespace(name):
        return None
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
        if n.full:
            # The note says which submission it is about: the entry must be the beginning of that UUID.
            prefixes = [ref] if len(ref) >= MIN_SHORT_ID and n.full.startswith(ref) else []
        else:
            prefixes = [p for p in (_shared_prefix(ref, k) for k in n.names) if p]
        if prefixes:
            found.append((n, max(prefixes, key=len)))
    return found


def _frontmatter_errors(path: str, fm: dict[str, Any]) -> list[str]:
    """What stops the build in one page's frontmatter before any reference is looked up.

    These are the reader's own problems (see Frontmatter) and a key that must be one
    text value and is a list or a mapping. A key with nothing after its colon has no
    value and is left alone.
    """
    errors = [f"{path}: {problem}" for problem in getattr(fm, "problems", ())]
    for key in TEXT_KEYS:
        value = fm.get(key)
        if value is None or isinstance(value, str) or value == []:
            continue
        errors.append(
            f"{path}: `{key}` is {value!r}, which is not one text value: write {_right_form(key)}, "
            "with no list or mapping under it"
        )
    return errors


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

    An entry that cannot be read as written is an error too, never passed over:
    a key that is not a list, a relation that is not a mapping of `rel` and
    `target`, and whatever the frontmatter reader reported (_frontmatter_errors).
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
        if len(names) == 2 and all(UUID_RE.match(n) for n in names):
            refs.errors.append(
                f"{r['path']}: the file is named by the submission {names[1]} and declares `id: {declared}`. "
                "A case study is about one submission: rename the file or correct the id, so that the two agree"
            )
        notes.append(_SubmissionNote(r["path"], r["content"], names, next((n for n in names if UUID_RE.match(n)), None)))

    ledger_ids = sorted(ledger) if ledger else []
    generated: list[str] = []  # one line for each relation whose target is a file this script writes

    def paths_of(records: list[dict[str, Any]]) -> str:
        return ", ".join(sorted(r["path"] for r in records))

    for r in file_records:
        path = r["path"]
        fm = frontmatters.get(path, {})
        out: list[Link] = []
        kept: set[Link] = set()  # the links in `out`, for a look-up that does not grow with the page

        def keep(link: Link) -> None:
            # A `describes` statement is about bytes, so a file with the same bytes as this page is this page.
            if link.path == path or (link.content is not None and link.content == r["content"]):
                refs.self_references.append({"page": path, "field": link.field, "reference": link.reference})
                refs.own.setdefault(path, []).append(link)
            elif link not in kept:
                kept.add(link)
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
            # `- cryptoeprint: 2025/055`, with a space after the colon, is a mapping, as YAML reads it.
            refs.errors.append(
                f"{path}: {name} entry {entry!r} is a mapping to YAML, not text, so it cannot be looked up: write the "
                "entry as text, with no space after a colon in it (`- cryptoeprint:2025/055`), or in quotes"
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

        refs.errors.extend(_frontmatter_errors(path, fm))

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
                            f"study its whole UUID as `id:`. {CAPTURED_TWICE}"
                        )
                        continue
                keep(Link("submissions", sid, rel, rel, path=note.path, content=note.content))
            else:
                listed: list[str] = []
                if ledger:
                    # Listed under this ID, or under one that is the beginning of the other (written short).
                    hits = [u for u in ledger_ids if u == ref or _shared_prefix(ref, u)]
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
            other = sorted(str(k) for k in edge if k not in ("rel", "target"))
            if any(k.startswith("{") for k in other):
                refs.errors.append(
                    f"{path}: relations entry {edge!r} is not read as `{{ rel: ..., target: ... }}`, because "
                    "something follows its closing brace: put nothing after the `}`"
                )
                continue
            if other:
                # `path:` for `target:`, `Rel:` or `type:` for `rel:`, or the rest of a value that a comma cut.
                refs.errors.append(
                    f"{path}: relations entry {edge!r} has {', '.join(repr(k) for k in other)} besides `rel` and "
                    "`target`, the only keys that are read (in lower case). If that is the rest of a value with a "
                    "comma in it, the comma cut the value short: put the value in quotes, write the comma as %2C, "
                    "or put `rel:` and `target:` on two lines"
                )
                continue
            rel_name = str(edge.get("rel", "related")).strip() or "related"
            target = edge.get("target")
            target = target.strip() if isinstance(target, str) else ""
            named = relation_names(rel_name)
            # The relation is checked before the target, so that an entry with neither right says both.
            if named is None and in_yukon_namespace(rel_name):
                refs.errors.append(
                    f"{path}: relation '{rel_name}' is a URI under {YUKON_REL_NS}, which holds only the typed "
                    f"relations ({', '.join(sorted(TYPED_RELATIONS))}); write one of those by its name, and give "
                    "a relation of your own a URI of your own"
                )
            elif named is None:
                refs.errors.append(
                    f"{path}: relation '{rel_name}' is not one of the typed relations "
                    f"({', '.join(sorted(TYPED_RELATIONS))}), not a name in the IANA Link Relations registry, "
                    "and not a usable http(s) or urn URI, so a `describes` link cannot carry it and the graph has "
                    "no predicate for it; use one of those, `related`, or the full URI of your own relation"
                )
            if not target:
                refs.errors.append(
                    f"{path}: relations entry {edge!r} has no target, so it is not read. Give it one, as in "
                    f"{RELATION_FORM}, or remove it"
                )
            if named is None or not target:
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
                if problem == "generated-file":
                    generated.append(
                        f"{path}: relations '{target}' is a file this script writes after the graph, so no link "
                        "can name it and the entry keeps a logical ID; every annotation links to the inventory already"
                    )

        if out:
            refs.links[path] = out

    # Two listed submissions that share their first eight characters cannot both be `submissions/<id8>.md`.
    # A listed ID may be a UUID or the beginning of one (eight characters or more); an ID that is the
    # beginning of another is that submission, written short. Other IDs (`baseline-...`) are not compared.
    by_id8: dict[str, list[str]] = defaultdict(list)
    for uid in ledger_ids:
        if SHORTENED_UUID_RE.match(uid):
            by_id8[uid[:8]].append(uid)
    for id8, spelled in sorted(by_id8.items()):
        uids = sorted(u for u in spelled if not any(v != u and v.startswith(u) for v in spelled))
        if len(uids) > 1:
            refs.notes.append(
                f"submissions {', '.join(uids)} share the prefix '{id8}': name their case studies by a longer "
                f"prefix or the whole UUID, declare the whole UUID as `id:`, and cite the whole UUID. {CAPTURED_TWICE}"
            )
    refs.notes.extend(generated)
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

        # What is already in the node, for a look-up that does not grow with the page.
        added: set[tuple[str, str]] = set()

        def add(key: str, iri: str) -> None:
            if (key, iri) not in added:
                added.add((key, iri))
                node.setdefault(key, []).append({"@id": iri})

        edges: list[dict[str, str]] = []
        edges_seen: set[tuple[str, str]] = set()
        for link in references.links.get(path, []):
            add(_predicate_key(link.predicate), link.iri)
            if link.field == "submissions":
                add("prov:wasDerivedFrom", link.iri)
            elif link.field == "relations":
                edge = {"rel": "related" if link.rel == "related" else link.predicate, "target": link.iri}
                if (edge["rel"], edge["target"]) not in edges_seen:
                    edges_seen.add((edge["rel"], edge["target"]))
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
    """The submission IDs a frontier or lineage file lists (lower case), or None for any other file.

    The rows of data/unaccepted.json are lineage data too: a page may cite a failed submission.
    """
    if not isinstance(parsed, dict):
        return None
    schema = str(parsed.get("schema", ""))
    if schema.startswith("yukon-commons-submissions/"):
        rows, key = parsed.get("nodes"), "id"
    elif schema.startswith("yukon-commons-frontier/"):
        rows, key = parsed.get("accepted_submissions"), "submission_id"
    elif schema.startswith("yukon-commons-unaccepted/"):
        rows, key = parsed.get("rows"), "submission_id"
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


# ------------------------------------------------- what a build is made from

INVENTORY_SCHEMA = "yukon-commons-inventory/1"
# RFC 3986 "unreserved" characters, in segments separated by a slash.
CHALLENGE_RE = re.compile(r"[A-Za-z0-9._~-]+(?:/[A-Za-z0-9._~-]+)*")
# How `commons publish --json` reports a publish that was committed (a dry run says false).
COMMITTED_RE = re.compile(r'"committed"\s*:\s*true')
# The dry run of the edition statement, which publish-commands.sh keeps beside the receipts.
PREFLIGHT_RECEIPT = "preflight-edition.json"


class ArgumentError(ValueError):
    """An argument names something no edition can be built from. Nothing is written."""


def _shown(value: Any) -> str:
    """A JSON value as one short piece of text for a message."""
    text = json.dumps(value)
    return text if len(text) <= 80 else text[:77] + "..."


def check_challenge(challenge: str) -> None:
    """Refuse a challenge slug that cannot stand in a URN as it is.

    The slug is written into every logical ID without escaping (see logical_id),
    and jsonld.js and PyLD drop a triple whose IRI has a space.
    """
    if not CHALLENGE_RE.fullmatch(challenge):
        raise ArgumentError(
            f"--challenge {challenge!r} is not a Yukon challenge slug. Write it as names separated by '/', each made "
            "of ASCII letters and digits, '-', '.', '_' and '~' (for example eigenlabs/shrincspl-us). It goes into every "
            "logical ID as it is, and a space or another character there loses links when the graph is read as JSON-LD."
        )


def check_out_drafts(out_drafts: Path) -> None:
    """Refuse a drafts directory in which a publish step has already been signed.

    publish-commands.sh keeps each step's output in receipts/, as <step>.json or,
    when it was stopped before the receipt was put in place, as <step>.partial,
    and it skips a step whose receipt holds. These are the receipts of the drafts
    that were signed, and a build here would write over those drafts.

    The script also checks the authorized predecessor in the publication
    store, including when this receipts folder is new. If only authored or describes
    steps were signed, it signs the new drafts, and what was signed from the old
    ones and the new ones do not repeat stays in the store, in no edition. Then
    the refusal says to finish that edition with its own script and the same
    receipts folder, or to build again into a new directory.

    Once the edition step is signed, that edition must never be signed again: a
    build of it run with a new drafts directory or a new receipts folder would
    sign a second edition statement with the same predecessor and fork the
    collection. Then the refusal says so, and that a correction goes into the
    next edition.

    The dry run of the edition statement signs nothing, and neither does any
    other output that does not report a committed publish. Receipts that the
    script was told to keep elsewhere (its RECEIPTS variable) are not seen here.
    """
    receipts = out_drafts / "receipts"
    if not receipts.is_dir():
        if receipts.is_symlink() or receipts.exists():
            # publish-commands.sh could keep no receipt there and would stop at its start, after this script
            # wrote the drafts: say so now.
            raise ArgumentError(
                f"{receipts} is not a folder, so publish-commands.sh could keep no receipt there, and this script "
                f"cannot tell whether a step of {out_drafts} is signed. Nothing was written. "
                "Restore the original receipts and check the signing store before resuming. Signing a competing edition can fork the collection."
            )
        return

    def unreadable(what: Path, exc: OSError) -> ArgumentError:
        return ArgumentError(
            f"{what} cannot be read ({exc.strerror or exc}), so this script cannot tell whether a step of "
            f"{out_drafts} is signed. Nothing was written. Make it readable and check the store first. "
            "Signing a competing edition can fork the collection."
        )

    try:
        entries = sorted(receipts.iterdir())
    except OSError as exc:
        raise unreadable(receipts, exc) from exc
    signed: list[str] = []
    for entry in entries:
        if entry.suffix not in (".json", ".partial") or entry.name == PREFLIGHT_RECEIPT:
            continue
        try:
            # A pipe would keep this read waiting for ever, and a device could have no end.
            if not stat.S_ISREG(entry.stat().st_mode):
                raise ArgumentError(
                    f"{entry} is not a file, so this script cannot tell whether a step of {out_drafts} is signed. "
                    "Nothing was written. Restore the original receipts and check the signing store before resuming. Signing a competing edition can fork the collection."
                )
            text = entry.read_bytes().decode("utf-8", errors="replace")
        except OSError as exc:
            raise unreadable(entry, exc) from exc
        if COMMITTED_RE.search(text):
            signed.append(entry.name)
    rehearsal = (
        "Receipts of a rehearsal in a scratch store count as well, because this script cannot tell which store a "
        "receipt is from."
    )
    # The receipt of the edition step, under the names publish-commands.sh reads for another edition's:
    # edition-<12 hex>.json and its copy edition.json (edition.json alone from a script built before the step was
    # named by its draft's digest), and the .partial output of either.
    edition = [name for name in signed if name in ("edition.json", "edition.partial") or name.startswith("edition-")]
    if edition:
        raise ArgumentError(
            f"the edition in {out_drafts} is signed: {receipts} holds the receipt of its edition statement "
            f"({edition[0]}). Nothing was written. Never sign that edition again: a build of it run with a new "
            "--out-drafts directory or a new receipts folder would sign a second edition statement with the same "
            "predecessor and fork the collection. Put a correction in the next edition: build it into a new "
            f"--out-drafts directory with --prev-edition and --prev-inventory. {rehearsal}"
        )
    if signed:
        more = f" and {len(signed) - 1} more" if len(signed) > 1 else ""
        raise ArgumentError(
            f"part of {out_drafts} is signed: {receipts} holds the receipt of a committed step ({signed[0]}{more}). "
            "Nothing was written. To finish that edition, run its own publish-commands.sh again with the same "
            f"receipts folder, {receipts}: it skips what is signed. Preserve those drafts. Check the store for "
            f"an existing approval before considering a replacement. Signing a competing edition can fork the collection. {rehearsal}"
        )


@dataclass(frozen=True)
class PreviousInventory:
    """What an incremental build takes from the inventory of the edition before it."""

    digest: str  # of the file's bytes: the new inventory supersedes it
    tag: str | None
    contents: dict[str, str]  # path to content digest
    roles: dict[str, str]  # path to role, for the rows that give one
    # path to the row of a file its contributor signed (a row with "author"): its content, author, type,
    # media type and licence. The next edition finds the file by its content and checks it against the store.
    contributed: dict[str, dict[str, str]] = field(default_factory=dict)
    rows: dict[str, dict[str, Any]] = field(default_factory=dict)


def verify_predecessor(store: Path, collection: str, edition: str, digest: str | None) -> None:
    """Check even genesis and full builds, which have no inventory to compare."""
    try:
        report = hub_inventory.run_commons_report(store, collection, os.getenv("COMMONS"))
        view = report.get("resource_view")
        if not isinstance(view, dict):
            raise ArgumentError(f"no resource_view for collection {collection}")
        if view.get("resource") != collection:
            raise ArgumentError(f"expected collection {collection}, got resource_view.resource {view.get('resource')!r}")
        if view.get("current") != edition:
            raise ArgumentError(
                f"expected predecessor {edition}, got resource_view.current {view.get('current')!r} for {collection}. "
                "Check for an existing approval before rebuilding. Signing a competing edition can fork the collection."
            )
        if digest is None:
            return
        selection = hub_inventory.selection_from_report(report)
        if selection.edition != edition:
            raise ArgumentError(f"expected inventory of {edition}, got membership for {selection.edition}")
        expected = hub_inventory.inventory_digest_of(selection)
    except hub_inventory.InventoryError as exc:
        raise ArgumentError(f"cannot verify predecessor {edition} for {collection} in {store}: {exc}") from exc
    if expected != digest:
        raise ArgumentError(f"--prev-inventory digest {digest} differs from {expected} selected by {edition}")


def read_previous_inventory(path: Path, collection: str) -> PreviousInventory:
    """Read --prev-inventory, or raise ArgumentError saying why it is not the previous edition's inventory.

    An incremental build decides from this file alone which files are published
    again, what each of them supersedes and which unchanged pages are annotated
    again, and it publishes the new inventory as superseding this file's digest.
    So the file has to be an inventory in this guide's layout for the same
    collection, with a path and a sha256 digest in every row. A row's `role` is
    optional (see moved_links).
    """
    what = f"--prev-inventory {path}"
    remedy = "Pass the inventory.json of the edition named by --prev-edition, saved from the store by its digest."
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ArgumentError(f"{what} cannot be read ({exc.strerror or exc}). {remedy}") from exc
    if not raw.strip():
        raise ArgumentError(f"{what} is empty. {remedy}")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise ArgumentError(f"{what} is not UTF-8 text ({exc.reason} at byte {exc.start}). {remedy}") from exc
    except (ValueError, RecursionError) as exc:
        raise ArgumentError(f"{what} is not JSON ({exc}). {remedy}") from exc
    if not isinstance(obj, dict):
        raise ArgumentError(f"{what} is not a JSON object. {remedy}")
    if obj.get("schema") != INVENTORY_SCHEMA:
        declared = f"it declares {_shown(obj['schema'])}" if "schema" in obj else "it declares none"
        raise ArgumentError(
            f"{what} does not have the schema {INVENTORY_SCHEMA} ({declared}), so it is not an inventory this script "
            f"wrote. {remedy} If that edition has no such inventory, leave --prev-inventory out: every file is then "
            "published again."
        )
    if obj.get("collection") != collection:
        raise ArgumentError(
            f"{what} is the inventory of collection {_shown(obj.get('collection'))}, not of --collection {collection}. {remedy}"
        )
    files = obj.get("files")
    if not isinstance(files, list) or not files:
        raise ArgumentError(f'{what} has no list of files under "files". {remedy}')
    contents: dict[str, str] = {}
    roles: dict[str, str] = {}
    contributed: dict[str, dict[str, str]] = {}
    for idx, row in enumerate(files):
        if not isinstance(row, dict) or not isinstance(row.get("path"), str) or not row["path"]:
            raise ArgumentError(f'{what}: files[{idx}] is not an object with a text "path". {remedy}')
        row_path = row["path"]
        if not isinstance(row.get("content"), str) or not DIGEST_RE.fullmatch(row["content"]):
            raise ArgumentError(
                f'{what}: files[{idx}] ({_shown(row_path)}) has no "content" of the form sha256:<64 hex digits>. {remedy}'
            )
        if row_path in contents:
            raise ArgumentError(
                f"{what} lists {_shown(row_path)} twice (the second time as files[{idx}]), so it does not say which "
                f"bytes that path had. {remedy}"
            )
        contents[row_path] = row["content"]
        if isinstance(row.get("role"), str):
            roles[row_path] = row["role"]
        if "author" in row:
            taken = {key: row.get(key) for key in ("author", "type", "media_type", "licence")}
            if not (
                isinstance(taken["author"], str)
                and SIGNER_ID_RE.match(taken["author"])
                and taken["type"] in AUTHORED_TYPES
                and isinstance(taken["media_type"], str)
                and taken["media_type"].strip()
                and isinstance(taken["licence"], str)
                and taken["licence"].strip()
            ):
                raise ArgumentError(
                    f'{what}: files[{idx}] ({_shown(row_path)}) has an "author", but not with it a signer ID of the form '
                    f'{SIGNER_ID_FORMS}, an inventory "type", a "media_type" and a "licence", which the row of a file '
                    f"its contributor signed carries. {remedy}"
                )
            contributed[row_path] = {"content": row["content"], **taken}
    tag = obj.get("tag")
    return PreviousInventory(sha256_bytes(raw), tag if isinstance(tag, str) else None, contents, roles, contributed,
                             {row["path"]: row for row in files})


@dataclass(frozen=True)
class Contribution:
    """A staged file its contributor signed, as an edition takes it: under their `authored` statement alone."""

    author: str  # the signer ID of that statement
    statement: str  # its ID: the signer's latest `authored` statement about these bytes
    type: str
    media_type: str
    licence: str


@dataclass
class StoreView:
    """What a build reads from the hub store (--store). Nothing in the store is written."""

    # blob digest -> signer -> [(seq, statement ID, body)] of every `authored` statement about those bytes,
    # whether or not it chains in its signer's log
    claims: dict[str, dict[str, list[tuple[int, str, dict[str, Any]]]]] = field(default_factory=dict)
    actors: dict[str, str] = field(default_factory=dict)
    # signer -> statement ID -> (seq, prev, merges, kind) of every statement read; seq is -1 where the line
    # cannot be placed in a log (no whole-number seq, or a prev or merges of the wrong type)
    logs: dict[str, dict[str, tuple[int, str | None, tuple[str, ...], str]]] = field(default_factory=dict)
    # Contributor recall policy needs both the retraction and its target.
    retractions: dict[str, dict[str, str]] = field(default_factory=dict)
    # this hub's keys: the signer of the collection's genesis and the keys its controllers name. A key that signs
    # an `edition` of the collection is none of them: commons reads an edition by any other key as unauthorized.
    hub_signers: set[str] = field(default_factory=set)
    hub_identities: set[str] = field(default_factory=set)
    verified_actors: dict[str, str | None] = field(default_factory=dict)
    placed: dict[str, set[str]] = field(default_factory=dict)
    genesis_held: bool = False


class StoreUnreadable(Exception):
    """A folder or a statement file under the store's statements/ that this build cannot read."""


def read_store(store_dir: Path, collection: str) -> StoreView:
    """Read the store's statements: who signed `authored` for which bytes, what they retracted, and this hub's keys.

    A file under statements/ that is not a statement read here is passed over: `commons fsck`,
    the hub's check and the auditor report it. A folder or file that cannot be read raises StoreUnreadable.
    """
    view = StoreView()
    root = store_dir / "statements"
    if not root.is_dir():
        return view

    def listed(folder: Path) -> list[Path]:
        try:
            return sorted(folder.iterdir())
        except OSError as exc:
            raise StoreUnreadable(f"{folder}: {exc.strerror or exc}") from exc

    for signer_dir in listed(root):
        if not signer_dir.is_dir():
            continue
        for sp in listed(signer_dir):
            if not sp.is_file() or not HEX64_RE.match(sp.name):
                continue
            try:
                raw = sp.read_bytes()
            except OSError as exc:
                raise StoreUnreadable(f"{sp}: {exc.strerror or exc}") from exc
            try:
                st = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError, RecursionError):
                continue
            if not isinstance(st, dict) or not isinstance(st.get("signer"), str) or not isinstance(st.get("body"), dict):
                continue
            kind, signer, body = st.get("kind"), st["signer"], st["body"]
            if sp.name in view.logs.get(signer, {}):
                continue  # the same statement filed twice
            seq, prev, merges = st.get("seq"), st.get("prev"), st.get("merges", [])
            placeable = (
                isinstance(seq, int) and not isinstance(seq, bool) and seq >= 0
                and (prev is None or isinstance(prev, str))
                and isinstance(merges, list) and all(isinstance(m, str) for m in merges)
            )
            view.logs.setdefault(signer, {})[sp.name] = (
                seq if placeable else -1,
                prev if placeable else None,
                tuple(merges) if placeable else (),
                kind if isinstance(kind, str) else "",
            )
            if kind == "authored":
                content = body.get("content")
                digest = content.get("digest") if isinstance(content, dict) else None
                if isinstance(digest, str) and DIGEST_RE.match(digest):
                    actor = st.get("x_actor_v1")
                    if st.get("rc") == "rc/2":
                        # An invalid rc/2 act must never fall back to a raw key claim.
                        crit = st.get("crit")
                        identity = actor.get("identity") if isinstance(actor, dict) else None
                        view.actors[sp.name] = (
                            identity if isinstance(identity, str) and isinstance(crit, list)
                            and "x_identity_v1" in crit else ""
                        )
                    view.claims.setdefault(digest, {}).setdefault(signer, []).append(
                        (seq if placeable else -1, sp.name, body)
                    )
            elif kind == "retracts" and isinstance(body.get("of"), str):
                view.retractions.setdefault(signer, {})[sp.name] = body["of"]
            elif kind == "genesis" and sp.name == collection:
                view.genesis_held = True
                view.hub_signers.add(signer)
                # A controller is a signer ID, or an object that names one under "key" (an identity is no signer).
                for key in body.get("controllers") if isinstance(body.get("controllers"), list) else []:
                    if isinstance(key, dict) and isinstance(key.get("identity"), str):
                        view.hub_identities.add(key["identity"])
                    key = key.get("key") if isinstance(key, dict) else key
                    if isinstance(key, str):
                        view.hub_signers.add(key)
    return view


def placed_lines(log: dict[str, tuple[int, str | None, tuple[str, ...], str]]) -> set[str]:
    """The IDs of a signer's statements that chain to the start of their log (seq 0) through `prev` and `merges`.

    Any other statement of theirs is `detached`: commons counts no licence or other default from it until the
    lines it follows are held (research-commons wire format §7).
    """
    placed: set[str] = set()
    for sid, (seq, prev, merges, _kind) in sorted(log.items(), key=lambda item: item[1][0]):
        if seq == 0:
            chains = prev is None and not merges
        else:
            chains = (
                seq > 0 and prev in placed and log[prev][0] == seq - 1
                and all(m in placed and log[m][0] < seq for m in merges)
            )
        if chains:
            placed.add(sid)
    return placed


def hub_actor(view: StoreView, store: Path, signer: str, sid: str) -> str | None:
    """Only a counted act with a verified grant can speak for an identity controller."""
    identity = view.actors.get(sid)
    if not identity or identity not in view.hub_identities or not HEX64_RE.fullmatch(sid):
        return None
    if sid not in view.verified_actors:
        try:
            report = hub_inventory.run_commons_report(store, sid, os.getenv("COMMONS"))
        except hub_inventory.InventoryError:
            # An unverified actor cannot clear the foreign-claim guard.
            return None
        actor = report.get("actor")
        eligible = (
            report.get("statement") == sid and report.get("signer") == signer
            and report.get("kind") == "authored" and report.get("status") == "valid"
            and report.get("line") == "chained" and report.get("counted") == "counted"
            and isinstance(actor, dict) and actor.get("state") == "eligible"
            and actor.get("identity") == identity
        )
        view.verified_actors[sid] = identity if eligible else None
    return view.verified_actors[sid]


def claims_for_hub(
    view: StoreView, store: Path, digest: str
) -> tuple[set[str], dict[str, set[str]]]:
    """Return other signers and live amendment tips per controller identity for one blob."""
    others: set[str] = set()
    claims: dict[str, set[str]] = defaultdict(set)
    replaced: dict[str, set[str]] = defaultdict(set)
    for signer, entries in view.claims.get(digest, {}).items():
        for _, sid, body in entries:
            if sid not in view.actors:
                if signer not in view.hub_signers:
                    others.add(signer)
                continue
            if signer not in view.placed:
                view.placed[signer] = placed_lines(view.logs[signer])
            # Commons displays a retraction beside the claim. Only an explicit
            # amendment supersedes an identity claim (claims model, section 13).
            if sid not in view.placed[signer]:
                continue
            identity = hub_actor(view, store, signer, sid)
            if identity is None:
                others.add(signer)
                continue
            claims[identity].add(sid)
            marker = body.get("x_identity_v1")
            if isinstance(marker, dict) and isinstance(marker.get("amends"), list):
                replaced[identity].update(t for t in marker["amends"] if isinstance(t, str))
    return others, {identity: ids - replaced[identity] for identity, ids in claims.items()}


def line_history(log: dict[str, tuple[int, str | None, tuple[str, ...], str]], sid: str) -> set[str]:
    """Every statement of the signer's log that `sid` follows through `prev` and `merges`."""
    seen: set[str] = set()
    todo = [sid]
    while todo:
        _seq, prev, merges, _kind = log[todo.pop()]
        for nxt in ((prev,) if prev is not None else ()) + merges:
            if nxt in log and nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return seen


def authored_terms(body: dict[str, Any]) -> str:
    """What an edition takes from an `authored` statement, as one comparable string: its type, media type,
    licence and availability, whatever JSON values they hold."""
    content = body.get("content") if isinstance(body.get("content"), dict) else {}
    return json.dumps(
        [body.get("type"), content.get("media_type"), body.get("licence"), body.get("availability")],
        sort_keys=True, default=str,
    )


def take_contribution(
    head: str, digest: str, store_dir: Path, view: StoreView, credited: str | None = None
) -> tuple[Contribution | None, str | None]:
    """The contributor's `authored` statement for a staged file, or why an edition cannot take the file as it is.

    `head` names the file in a message. `credited` is the signer an earlier edition took these bytes under.
    """
    signers = view.claims.get(digest, {})
    if not signers:
        if credited is not None:
            return None, (
                f"{head}: the store at {store_dir} holds no `authored` statement for its bytes ({digest}), and the "
                f"previous edition took them under {credited}'s. Pass the hub store checkout, pulled."
            )
        return None, (
            f"{head}: the store at {store_dir} holds no `authored` statement for its bytes ({digest}). Merge the "
            "contributor's pull request and pull it into that clone, and stage the file byte for byte as they signed it."
        )
    if len(signers) > 1:
        ours = ", one of them this hub's own key" if view.hub_signers & set(signers) else ""
        return None, (
            f"{head}: {len(signers)} signers claim its bytes ({', '.join(sorted(signers))}{ours}), so a reader shows "
            "its authorship as `contested` (research-commons KNOWN-LIMITS L-01) and an edition cannot take it as one "
            "contributor's. Write the page in the hub's words instead (docs/05, What Was Sent to the Hub)."
        )
    ((signer, statements),) = signers.items()
    if signer in view.hub_signers or any(hub_actor(view, store_dir, signer, sid) for _, sid, _ in statements):
        return None, (
            f"{head}: the only `authored` statement for its bytes is this hub's own ({signer}), so it is no "
            "contribution. Build it without --contributed."
        )
    if credited is not None and signer != credited:
        return None, (
            f"{head}: the previous edition took its bytes under {credited}'s `authored` statement, and the store holds "
            f"{signer}'s alone. Pass the hub store checkout, pulled."
        )
    log = view.logs.get(signer, {})
    cut = sorted(sid for sid, (_seq, _prev, _merges, kind) in log.items() if kind in ("revoke_key", "rotate_key"))
    if cut:
        return None, (
            f"{head}: the log of its contributor {signer} holds a `revoke_key` or `rotate_key` statement "
            f"({', '.join(cut)}), which changes which of their statements count, and this build does not read that. "
            "Write the page in the hub's words instead (docs/05, What Was Sent to the Hub)."
        )
    placed = placed_lines(log)
    # A contributor's recall is a hub admission decision. A detached notice
    # needs reconciliation before the hub can safely take the file.
    ids = {sid for _seq, sid, _body in statements}
    recalls = {rid: target for rid, target in view.retractions.get(signer, {}).items() if target in ids}
    retracted = sorted({target for rid, target in recalls.items() if rid in placed})
    if retracted:
        return None, (
            f"{head}: its contributor {signer} retracted their `authored` statement for it ({', '.join(retracted)}), "
            "which asks that it be recalled. Leave it out of this edition."
        )
    if recalls:
        return None, (
            f"{head}: detached `retracts` by {signer} ({', '.join(sorted(recalls))}). "
            "Pull the missing log history and check the recall before including this contribution."
        )
    detached = sorted(sid for _seq, sid, _body in statements if sid not in placed)
    if detached:
        return None, (
            f"{head}: {signer}'s `authored` statement for its bytes ({', '.join(detached)}) does not chain to the "
            "start of their log in this store (`detached`), so a reader counts no licence from it. Their earlier "
            "statements are missing: merge the pull request that carries them first."
        )
    # A statement is current unless a later `authored` statement of theirs for these bytes follows it. On a forked
    # log each branch can hold one, and a term on which they differ reads as `contested` (claims model §5.1).
    histories = {sid: line_history(log, sid) for _seq, sid, _body in statements}
    current = [item for item in statements if not any(item[1] in seen for sid, seen in histories.items() if sid != item[1])]
    if len({authored_terms(body) for _seq, _sid, body in current}) > 1:
        return None, (
            f"{head}: {signer}'s log forks, and its branches give these bytes different terms "
            f"({', '.join(sorted(sid for _seq, sid, _body in current))}), so a reader shows them as `contested`. "
            "They settle it with one more `authored` statement for the bytes that names the other branch in `merges`."
        )
    _seq, sid, body = max(current, key=lambda item: (item[0], item[1]))
    content = body.get("content") if isinstance(body.get("content"), dict) else {}
    atype, mtype, lic, avail = body.get("type"), content.get("media_type"), body.get("licence"), body.get("availability")
    problems: list[str] = []
    if not SIGNER_ID_RE.match(signer):
        problems.append(f"its signer {_shown(signer)} is not a signer ID of the form {SIGNER_ID_FORMS}")
    if atype not in AUTHORED_TYPES:
        problems.append(f"its type is {_shown(atype)}, and an inventory row takes one of {', '.join(AUTHORED_TYPES)}")
    if not isinstance(mtype, str) or len(mtype.strip()) < 3:
        problems.append(f"its media type is {_shown(mtype)}")
    if not isinstance(lic, str) or len(lic.strip()) < 2 or lic.strip() == "NOASSERTION":
        problems.append(f"its licence is {_shown(lic)}, and a file the hub republishes needs one declared (R6)")
    if not (isinstance(avail, dict) and avail.get("obtainable") is True and avail.get("redistribution") == "permitted"):
        problems.append(
            f'its availability is {_shown(avail)}, not {{"obtainable": true, "redistribution": "permitted"}}, '
            "so the hub cannot serve it (R7)"
        )
    if not (store_dir / "blobs" / "sha256" / digest[len("sha256:") :]).is_file():
        problems.append("the store does not hold its bytes under blobs/sha256/")
    if problems or not isinstance(atype, str) or not isinstance(mtype, str) or not isinstance(lic, str):
        return None, (
            f"{head}: the current `authored` statement for it, {sid} by {signer}, does not let an edition take the "
            "file as it is: " + "; ".join(problems) + "."
        )
    return Contribution(signer, sid, atype, mtype, lic), None


def earlier_build_note(out_drafts: Path) -> str | None:
    """What to say when a build stops and `out_drafts` still holds the script of an earlier build."""
    script = out_drafts / "publish-commands.sh"
    if not script.is_file():
        return None
    return (
        f"note: {script} and the drafts beside it come from an earlier build: they no longer match the staging tree, "
        "or they match a tree that this build has just refused. Do not run that script. Correct what is reported "
        "above and run this builder again, which replaces them."
    )


def stopped(out_drafts: Path) -> int:
    """The exit status of a build that the staged tree stopped. Nothing in `out_drafts` was written or deleted."""
    note = earlier_build_note(out_drafts)
    if note:
        print(note, file=sys.stderr)
    return 1


# The publisher runs away from the guide checkout. Check the live collection
# report with jq, even for an offline plan or a new receipts directory.
CHECK_CURRENT = r"""
if length != 1 or (.[0].resource_view | type) != "object" then
  error("expected one collection report for \($collection)")
else .[0] end
| if has("exit") and .exit != 0 then error("commons reported exit \(.exit)") else .resource_view end
| if .resource != $collection then
    error("expected collection \($collection), got \(.resource | tojson)")
  else . end
| [(.membership.members // [])[] | select(.by == "content" and .member_role == "inventory") | .member] as $held
| if .current != $previous then
    error("expected predecessor \($previous), got resource_view.current \(.current | tojson). "
          + "Current inventories \($held | tojson). "
          + (if $held == [$planned] then
               "This inventory is already selected. Check the approval and receipts before doing anything else."
             else "Signing a competing edition can fork the collection." end))
  elif $digest != "" and $held != [$digest] then
    error("expected previous inventory \($digest) for \($previous), got \($held | tojson)")
  else true end
""".strip()


def generate_publish_script(
    staging_dir: Path,
    drafts_dir: Path,
    plan: dict[str, Any],
    attribution: str,
    redistribution: str = "restricted",
    *,
    listed: list[tuple[str, str]],
) -> str:
    """Write the ordered `commons publish` commands for one edition.

    The script can be run again after it stops part-way. A step whose receipt
    names statements this store already holds is skipped, so a finished step is
    not signed again. That includes a step `commons` finished while the shell
    was being stopped: its output is still there as <step>.partial, and the next
    run takes it as the receipt.

    The one step that was running when the script was cut off can still be
    signed a second time, when `commons` committed it and was stopped before it
    reported that. The store then holds two identical statements (the same kind
    and body, at two sequence numbers; for an `authored` step, which also signs
    a `holds` statement, two such pairs), which `commons fsck` and
    `commons verify` accept.

    Each step signs one file: an `authored` step a staged file, a `describes`
    step or the edition step a draft in `drafts_dir`, which this reads for its
    digest. The script holds the SHA-256 the build gave each file. Before it
    signs anything it checks every file that a step still to be done signs, and
    it checks each one again just before its step: a file that changed or is
    missing stops it (guide issue #15). When earlier runs signed part of the
    edition, it says how many steps they signed and does not advise a new build:
    the edition is finished with the bytes the build listed. An `authored` step
    is named by its file's digest, and a `describes` step and the edition step
    by their draft's, so a receipt counts only for what it was made for. The
    edition's receipt is also kept as edition.json in the receipts folder, where
    docs/05 reads the approval ID.

    The script stops before signing anything if its receipts folder holds the
    receipt of another edition statement: each edition needs a folder of its own.
    It reads the statement that receipt names from the store and compares its
    predecessors with those of the edition draft: the same predecessors make it
    another build of this edition, which must not be signed twice.

    The script checks the current predecessor and any previous inventory in
    the publication store before signing and again before edition approval.
    It first dry-runs the edition statement, so an edition too large to
    sign is refused before any other statement is signed. After the last step it
    checks that the store holds the bytes of every file in `listed`, the (path,
    digest) of each file the edition lists, the inventory among them.
    """
    avail = json.dumps({"obtainable": True, "redistribution": redistribution}, separators=(",", ":"))

    def short(digest: str) -> str:
        return digest[len("sha256:") :][:12]

    authored = [
        (f"authored-{idx:04d}-{short(item['content'])}", item)
        for idx, item in enumerate(plan["publish_blobs"], start=1)
    ]
    # A draft's step is named by its digest: the receipt of an earlier draft with the same number and path is
    # not this draft's receipt.
    draft_bytes = {drel: (drafts_dir / drel).read_bytes() for drel in [*plan["describes_drafts"], "edition.json"]}
    draft_digest = {drel: sha256_bytes(data) for drel, data in draft_bytes.items()}
    # The edition draft's predecessors, written as `commons` writes them in a signed statement.
    predecessors = json.dumps(
        json.loads(draft_bytes["edition.json"])["body"]["predecessors"], separators=(",", ":")
    )
    describes = [
        (f"describes-{Path(drel).name.split('-', 1)[0]}-{short(draft_digest[drel])}", drel)
        for drel in plan["describes_drafts"]
    ]
    edition_step = f"edition-{short(draft_digest['edition.json'])}"
    steps = [name for name, _item in authored] + [name for name, _drel in describes] + [edition_step]
    # The file each step signs, as the script names it, and the SHA-256 the build gave it.
    inputs = (
        [(name, f'"$STAGING"/{shlex.quote(item["path"])}', item["content"]) for name, item in authored]
        + [(name, f'"$DRAFTS"/{shlex.quote(drel)}', draft_digest[drel]) for name, drel in describes]
        + [(edition_step, '"$DRAFTS"/edition.json', draft_digest["edition.json"])]
    )
    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        "",
        "# Run from inside the hub store checkout (directory holding rc-store).",
        "# Tier 1 (bare key):  COMMONS_KEY=~/.commons-keys/<hub>.key bash publish-commands.sh",
        "# Tier 2 (rc/2 ID):   COMMONS_KEY=~/.commons-keys/<hub>-worker.key IDENTITY_ID=<id> GRANT_ID=<grant> bash publish-commands.sh",
        "#",
        "# It signs each file as the build wrote it. Before it signs anything, and again just",
        "# before each step, it checks the file's SHA-256 against the build's, and it stops if a",
        "# file changed or is missing. Change nothing in the staging tree or the drafts until it has",
        "# finished. Once part of the edition is signed, put a changed file back and run it again.",
        "# Its receipts are this edition's alone: it stops before signing anything if the receipts",
        "# folder holds the receipt of another edition statement. Give each edition a folder of its own.",
        "#",
        "# COMMONS_ALLOW_WARNINGS=1 signs the edition even when the dry run of it warns. Leave it",
        "# unset: a warning there usually means the edition would be signed and would not become the",
        "# resource's current edition. Verify the new approval directly to detect an orphan.",
        "# Only the value 1 turns the stop off. Unset, empty and 0 all stop, and any other value is",
        "# refused rather than read as 1. The stop is on the dry run of the edition alone: a warning on",
        "# a step that is already signed is reported and the run goes on, because a signed statement",
        "# cannot be unsigned without forking the key's log (research-commons#336).",
        "#",
        "# Safe to run again after it stops: a finished step is skipped by its receipt and is",
        "# not signed again. The one step that was running when the script was cut off (a closed",
        "# terminal, Ctrl-C, a kill) can be signed a second time: the store then holds two",
        "# identical statements, which `commons fsck` and `commons verify` accept.",
        "# Do not run build_edition_staging.py again with this directory as --out-drafts once a",
        "# step is signed: it refuses, because the receipts here are those of the drafts that were signed.",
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
        "# One run at a time: a second run would take the first one's unfinished output for a missing",
        "# receipt and sign its step again. A run that stops removes the lock, unless it is killed outright.",
        'if ! mkdir "$RECEIPTS/.lock" 2>/dev/null; then',
        '  if [ -e "$RECEIPTS/.lock" ] || [ -L "$RECEIPTS/.lock" ]; then',
        '    echo "error: $RECEIPTS/.lock is there: another run of this script is signing, or one was killed before it could remove it. Nothing was signed. If no other run is going on, remove $RECEIPTS/.lock and run this script again." >&2',
        "  else",
        '    echo "error: cannot write in $RECEIPTS, so nothing was signed: make it a folder this script can write in, or set RECEIPTS to one, and run this script again" >&2',
        "  fi",
        "  exit 1",
        "fi",
        'trap \'rmdir "$RECEIPTS/.lock" 2>/dev/null || true\' EXIT',
        "",
        "# Each step's receipt goes to <step>.json, and its output is kept as <step>.partial until it is one.",
        "# An `authored` step is named by the SHA-256 of its file, and a `describes` step and the edition",
        "# step by that of their draft, so a receipt counts only for the file or draft it was made for.",
        "STEPS=(",
        *[f"  {shlex.quote(name)}" for name in steps],
        ")",
        f"EDITION_STEP={edition_step}",
        "# The predecessors of the edition draft, as a signed edition statement in the store writes them.",
        f"PREDECESSORS={shlex.quote(predecessors)}",
        "",
        "# What to do about a file that is not the one the build listed: while no step of this edition is signed,",
        "# build again; once one is, finish the edition with the bytes the build listed.",
        'BUILD_AGAIN="Build again and run the publish-commands.sh that build writes, or put back what the build wrote and run this script again (docs/05, When Something Goes Wrong)."',
        'PUT_BACK="Put back the bytes the build listed and run this script again to finish this edition; a change you want goes into the next edition (docs/05, When Something Goes Wrong)."',
        "",
        "# step_input <step>: set FILE to the file the step signs, and DIGEST to the SHA-256 the build gave it.",
        "step_input() {",
        '  case "$1" in',
        *[f"    {name}) FILE={path}; DIGEST={digest} ;;" for name, path, digest in inputs],
        '    *) echo "error: this script has no step $1" >&2; exit 1 ;;',
        "  esac",
        "}",
        "",
        "# Each file the edition lists, by its SHA-256 and its path: once the edition is signed, the store",
        "# has to hold the bytes of every one of them.",
        "LISTED=(",
        *[f"  {digest} {shlex.quote(path)}" for path, digest in listed],
        ")",
        "",
        "# check_receipt <file>: stop before anything is signed if <file> is there but is no file this script can",
        "# read. It would be taken for a missing receipt and its step signed again: a folder, or a link to one, on",
        "# every run, since the step's output is moved into it. A pipe would keep the script waiting for ever.",
        "check_receipt() {",
        '  local f="$1"',
        '  if [ -L "$f" ] && [ ! -e "$f" ]; then',
        '    echo "error: $f is a link to $(readlink "$f"), which this script cannot open: it is missing, or a folder on the way to it cannot be entered. Nothing was signed. If the step was signed in an earlier run, put its receipt where the link points, or fix the permissions of the folders on the way; if not, remove the link. Then run this script again." >&2',
        "    exit 1",
        "  fi",
        '  if [ -e "$f" ] && [ ! -f "$f" ]; then',
        '    echo "error: $f is not a file, so nothing was signed. If it is a folder, or a link to one, that holds a .partial file of this step, an earlier run moved the step\'s receipt there: put that file at $f in its place. If not, remove $f. Then run this script again." >&2',
        "    exit 1",
        "  fi",
        '  if [ -f "$f" ] && [ ! -r "$f" ]; then',
        '    echo "error: $f cannot be read, so nothing was signed: make it readable and run this script again." >&2',
        "    exit 1",
        "  fi",
        "}",
        'for name in "${STEPS[@]}"; do',
        '  check_receipt "$RECEIPTS/$name.json"',
        '  check_receipt "$RECEIPTS/$name.partial"',
        "done",
        "# The edition's receipt is kept at edition.json as well, where docs/05 reads the approval ID.",
        'check_receipt "$RECEIPTS/edition.json"',
        'if [ -e "$RECEIPTS/preflight-edition.json" ] && [ ! -f "$RECEIPTS/preflight-edition.json" ]; then',
        '  echo "error: $RECEIPTS/preflight-edition.json is not a file, so nothing was signed: remove it and run this script again." >&2',
        "  exit 1",
        "fi",
        "",
        "# The SHA-256 of a file, with sha256sum or shasum, whichever is installed.",
        "if command -v sha256sum > /dev/null 2>&1; then",
        "  SHA256=(sha256sum)",
        "elif command -v shasum > /dev/null 2>&1; then",
        "  SHA256=(shasum -a 256)",
        "else",
        '  echo "error: neither sha256sum nor shasum is installed, so this script cannot check that each file it signs is the one the build listed. Nothing was signed. Install either one and run this script again." >&2',
        "  exit 1",
        "fi",
        "",
        "# same_bytes <a> <b>: true when both are files this script can read, with the same SHA-256.",
        "same_bytes() {",
        "  local a b",
        '  [ -f "$1" ] && [ -r "$1" ] && [ -f "$2" ] && [ -r "$2" ] || return 1',
        '  a=$("${SHA256[@]}" < "$1") && b=$("${SHA256[@]}" < "$2") || return 1',
        '  [ "${a%% *}" = "${b%% *}" ]',
        "}",
        "",
        'command -v jq >/dev/null || { echo "error: jq is required to read publish receipts" >&2; exit 1; }',
        '',
        'check_predecessor() {',
        '  local report',
        f'  if ! report=$("$COMMONS" verify {plan["collection"]} --json); then',
        f'    echo "error: commons could not verify collection {plan["collection"]} for predecessor {plan["prev_edition"]}. Check the store before resuming." >&2',
        '    exit 1',
        '  fi',
        f'  if ! jq -se --arg collection {plan["collection"]} --arg previous {plan["prev_edition"]} \\',
        f'      --arg digest {shlex.quote(plan["previous_inventory"] or "")} --arg planned {plan["inventory_digest"]} \\',
        f'      {shlex.quote(CHECK_CURRENT)} <<< "$report" >/dev/null; then',
        '    echo "error: publication stopped. Preserve the drafts, receipts and store. See docs/05, When Something Goes Wrong." >&2',
        '    exit 1',
        '  fi',
        '}',
        '',
        '# Parse the whole receipt before returning any IDs. A failed parse is not a refusal.',
        'receipt_ids() {',
        '  jq -ser \'select(length == 1) | .[0] | select(type == "object" and .committed == true)',
        '          | select(has("warnings") == false or (.warnings | type == "array"))',
        '          | .statements | select(type == "array" and length > 0)',
        '          | select(all(.[]; type == "object" and (.statement | type == "string" and test("^[0-9a-f]{64}$"))))',
        '          | .[].statement\' "$1"',
        '}',
        '',
        'receipt_error() {',
        '  echo "error: cannot confirm a completed step from $1. Preserve the drafts and receipts and reconcile with the signing store before retrying." >&2',
        '  exit 1',
        '}',
        '',
        'receipt_holds() {',
        '  local file="$1" sid ids',
        '  [ -e "$file" ] || return 1',
        '  # Only interrupted output can be empty or an explicit refusal. Never retry ambiguous output.',
        '  if ! ids=$(receipt_ids "$file" 2>/dev/null); then',
        '    if [[ "$file" == *.partial ]] && { [ ! -s "$file" ] ||',
        '        jq -se \'length == 1 and .[0].committed == false\' "$file" >/dev/null 2>&1; }; then',
        '      return 1',
        '    fi',
        '    receipt_error "$file"',
        '  fi',
        '  for sid in $ids; do',
        '    ls statements/*/"$sid" >/dev/null 2>&1 || receipt_error "$file"',
        '  done',
        '}',
        '',
        "# step_done <step>: true when the step's receipt holds, or the output it left as <step>.partial does.",
        "step_done() {",
        '  receipt_holds "$RECEIPTS/$1.json" || receipt_holds "$RECEIPTS/$1.partial"',
        "}",
        "",
        "# input_is_built <step>: true when the file the step signs has the SHA-256 the build gave it. It sets",
        "# FILE and DIGEST, and GOT to the file's SHA-256 now, or to nothing if it is missing or cannot be read.",
        "input_is_built() {",
        "  local out",
        '  step_input "$1"',
        '  GOT=""',
        '  if [ -f "$FILE" ] && [ -r "$FILE" ] && out=$("${SHA256[@]}" < "$FILE"); then',
        '    GOT="sha256:${out%% *}"',
        "  fi",
        '  [ "$GOT" = "$DIGEST" ]',
        "}",
        "",
        "# said_input: one line on how the file input_is_built last looked at differs from the build's.",
        "said_input() {",
        '  if [ -z "$GOT" ]; then',
        '    echo "  $FILE: missing, or not a file this script can read (the build listed $DIGEST)"',
        "  else",
        '    echo "  $FILE: its SHA-256 is $GOT, and the build listed $DIGEST"',
        "  fi",
        "}",
        "",
        "# can_write <file>: stop before commons runs if its output cannot be written to <file>.",
        "can_write() {",
        '  : > "$1" || { echo "error: cannot write $1, so commons was not run" >&2; exit 1; }',
        "}",
        "",
        'warnings_in() {',
        '  jq -e \'(.warnings // []) | length > 0\' "$1" >/dev/null',
        '}',
        '',
        "# run_step <name> <command...>: run one publish and keep its JSON output as the receipt. The steps run in",
        "# the order of STEPS, and STEP_NO counts them: the ones before this one are signed.",
        "STEP_NO=0",
        "run_step() {",
        '  local name="$1"; shift',
        "  STEP_NO=$((STEP_NO + 1))",
        '  if receipt_holds "$RECEIPTS/$name.json"; then',
        '    echo "skip $name (already published)"',
        "    return 0",
        "  fi",
        "  # An earlier run was stopped after commons had finished this step and before its output",
        "  # was put in place as the receipt. The output names statements the store holds: keep it.",
        '  if receipt_holds "$RECEIPTS/$name.partial"; then',
        '    mv "$RECEIPTS/$name.partial" "$RECEIPTS/$name.json"',
        '    echo "skip $name (finished in an earlier run; its receipt was put in place)"',
        "    return 0",
        "  fi",
        "  # The file is checked again just before commons reads it: it can have changed since the script started.",
        '  if ! input_is_built "$name"; then',
        '    echo "error: a file changed while this script was running, so $name and the steps after it were not signed:" >&2',
        "    said_input >&2",
        '    if [ "$STEP_NO" -eq 1 ]; then',
        '      echo "No step of this edition is signed. $BUILD_AGAIN" >&2',
        "    else",
        '      echo "The steps before it are signed, $((STEP_NO - 1)) of the edition\'s ${#STEPS[@]}. $PUT_BACK" >&2',
        "    fi",
        "    exit 1",
        "  fi",
        '  # Another publisher may have advanced the collection while we signed the files.',
        '  if [ "$name" = "$EDITION_STEP" ]; then check_predecessor; fi',
        "  local rc=0",
        '  can_write "$RECEIPTS/$name.partial"',
        '  "$@" > "$RECEIPTS/$name.partial" || rc=$?',
        '  if [ "$rc" -ne 0 ]; then',
        '    echo "error: commons stopped at $name with exit status $rc. Its stdout follows; its stderr, if any, is above." >&2',
        '    awk 1 "$RECEIPTS/$name.partial" >&2 || true',
        '    echo "Run this script again once the cause is fixed: the steps that are done are skipped." >&2',
        '    exit "$rc"',
        "  fi",
        '  # After a successful exit, even empty stdout is ambiguous. Keep that evidence on retry.',
        '  if [ ! -s "$RECEIPTS/$name.partial" ]; then',
        '    mv "$RECEIPTS/$name.partial" "$RECEIPTS/$name.json"',
        '    receipt_error "$RECEIPTS/$name.json"',
        '  fi',
        '  receipt_holds "$RECEIPTS/$name.partial" || receipt_error "$RECEIPTS/$name.partial"',
        '  if warnings_in "$RECEIPTS/$name.partial"; then',
        '    echo "warning: commons finished $name with warnings. Its answer follows." >&2',
        '    awk 1 "$RECEIPTS/$name.partial" >&2 || true',
        "  fi",
        '  mv "$RECEIPTS/$name.partial" "$RECEIPTS/$name.json"',
        '  echo "done $name"',
        "}",
        "",
        "# another_edition <receipt>: stop before anything is signed, and say whose receipt it is. The edition",
        "# statement it names, read from this store, has the predecessors of this edition's draft when it is",
        "# another build of this edition, which must not be signed twice.",
        "another_edition() {",
        '  local sid="" st place=""',
        '  for sid in $(receipt_ids "$1" 2>/dev/null); do',
        '    for st in statements/*/"$sid"; do',
        '      if [ -f "$st" ] && [ -r "$st" ]; then',
        '        place=$(jq -ce \'.body.predecessors\' "$st" 2>/dev/null) || place=""',
        "        break 2",
        "      fi",
        "    done",
        "  done",
        '  if [ -n "$place" ] && [ "$place" = "$PREDECESSORS" ]; then',
        '    echo "error: $1 is the receipt of another build of this edition, so nothing was signed. The edition statement it names, $sid, has the same predecessor as this edition and is signed: do not sign this one. Publish any change this build makes as the next edition (docs/05, When Something Goes Wrong)." >&2',
        '  elif [ -n "$place" ]; then',
        '    echo "error: $1 is the receipt of another edition, so nothing was signed: the edition statement it names, $sid, has another predecessor than this edition. Each edition keeps its receipts in a folder of its own: run this script again with RECEIPTS set to a new folder, or unset for $DRAFTS/receipts (docs/05, When Something Goes Wrong)." >&2',
        "  else",
        '    echo "error: $1 is the receipt of another edition statement, so nothing was signed. This script cannot read that statement from this store, so it cannot tell whether it is another build of this edition, which must not be signed twice, or another edition. Pull the store branch into this checkout and run this script again: it then says which. If the store branch does not hold that statement, the receipt is from another store: run this script again with RECEIPTS set to a new folder, or unset for $DRAFTS/receipts (docs/05, When Something Goes Wrong)." >&2',
        "  fi",
        "  exit 1",
        "}",
        "",
        "# One edition per receipts folder. The receipt of another edition statement here means that the",
        "# folder's other receipts can be that edition's, and that this run would sign a second edition",
        "# statement from it: stop before anything is signed.",
        'for f in "$RECEIPTS"/edition.json "$RECEIPTS"/edition.partial "$RECEIPTS"/edition-*.json "$RECEIPTS"/edition-*.partial; do',
        '  [ -f "$f" ] || continue',
        '  if [ ! -r "$f" ]; then',
        '    echo "error: $f cannot be read, so this script cannot tell whether it is the receipt of another edition statement. Nothing was signed: make it readable and run this script again." >&2',
        '    exit 1',
        '  fi',
        "  # A refusal on stderr alone leaves this step's stdout empty.",
        '  if [ "$f" = "$RECEIPTS/$EDITION_STEP.partial" ] && [ ! -s "$f" ]; then continue; fi',
        '  if ! committed=$(jq -ser \'select(length == 1) | .[0].committed | select(type == "boolean") | tostring\' "$f" 2>/dev/null); then',
        '    echo "error: cannot determine whether $f records a signed edition. Preserve the receipts and check the store before retrying." >&2',
        '    exit 1',
        '  fi',
        '  [ "$committed" = true ] || continue',
        '  case "$f" in "$RECEIPTS/$EDITION_STEP".json | "$RECEIPTS/$EDITION_STEP".partial)',
        '    if ! receipt_ids "$f" >/dev/null 2>&1; then',
        '      echo "error: invalid statement IDs in $f. Preserve the receipts and check the store before retrying." >&2',
        '      exit 1',
        '    fi',
        '    continue ;;',
        '  esac',
        "  # A copy of this edition's own receipt.",
        '  if [ "$f" = "$RECEIPTS/edition.json" ] && { same_bytes "$f" "$RECEIPTS/$EDITION_STEP.json" || same_bytes "$f" "$RECEIPTS/$EDITION_STEP.partial"; }; then',
        '    continue',
        '  fi',
        '  another_edition "$f"',
        "done",
        "",
        "# Before anything is signed: the file of each step still to be done has to be the one the build listed.",
        "# What earlier runs signed is counted from the receipts.",
        "signed=0",
        "changed=0",
        'report=""',
        'for name in "${STEPS[@]}"; do',
        '  if step_done "$name"; then',
        "    signed=$((signed + 1))",
        '  elif ! input_is_built "$name"; then',
        '    report="$report$(said_input)',
        '"',
        "    changed=$((changed + 1))",
        "  fi",
        "done",
        'if [ "$changed" -gt 0 ]; then',
        '  if [ "$changed" -eq 1 ]; then',
        '    files="this file is not the one the build listed"',
        "  else",
        '    files="these files are not the ones the build listed"',
        "  fi",
        '  if [ "$signed" -eq 0 ]; then',
        '    echo "error: $files, so nothing was signed:" >&2',
        "    printf '%s' \"$report\" >&2",
        '    echo "$BUILD_AGAIN" >&2',
        "  else",
        '    echo "error: $files, so this run signed none of the steps left:" >&2',
        "    printf '%s' \"$report\" >&2",
        '    echo "Earlier runs signed $signed of the edition\'s ${#STEPS[@]} steps, and their receipts are in $RECEIPTS. $PUT_BACK" >&2',
        "  fi",
        "  exit 1",
        "fi",
        "",
        "# Preflight: refuse now, before anything is signed, if the edition statement is over the",
        "# 65,536-byte limit (research-commons#333). A dry run writes nothing to the store.",
        f"# commons 9acf988 and later also report the exact size, and this script keeps {SIZE_MARGIN_BYTES} bytes clear",
        "# of the limit. An older commons (v1.0.0-rc.1) refuses an edition over the limit but does not",
        "# report the size, so only the builder's count stands for the margin.",
        'if ! step_done "$EDITION_STEP"; then',
        "  # bash 3.2 gives a program it cannot run with its output redirected the exit status 1, as if it refused.",
        '  if ! command -v "$COMMONS" > /dev/null 2>&1; then',
        '    echo "error: cannot run $COMMONS (not found, or not a program), so nothing was signed: set COMMONS to the commons program, or put commons on PATH." >&2',
        "    exit 1",
        "  fi",
        '  can_write "$RECEIPTS/preflight-edition.json"',
        '  if ! "$COMMONS" publish --key "$COMMONS_KEY" ${ACTOR_ARGS[@]+"${ACTOR_ARGS[@]}"} \\',
        '    --draft "$DRAFTS/edition.json" --dry-run --json > "$RECEIPTS/preflight-edition.json"; then',
        '    echo "error: commons refused the dry run of the edition statement, so nothing was signed." >&2',
        '    echo "Its stdout follows; its stderr, if any, is above." >&2',
        '    awk 1 "$RECEIPTS/preflight-edition.json" >&2 || true',
        "    exit 1",
        "  fi",
        '  # 9acf988 reports the pair on the edition. Accept a top-level pair too, but never',
        '  # mix fields across objects. Only an answer with neither field can be unsized.',
        "  if ! PRE_SIZE=$(jq -ser '",
        '      def size: type == "number" and . >= 0 and . <= 9007199254740991 and . == floor;',
        '      select(length == 1) | .[0]',
        '      | select(.dry_run == true and .committed == false)',
        '      | select(has("warnings") == false or (.warnings | type == "array"))',
        '      | select(has("statements") == false or (.statements | type == "array" and length == 1 and .[0].kind == "edition"))',
        '      | [., .statements[]?] | map(select(has("signed_bytes") or has("signed_bytes_limit")))',
        '      | if length == 0 then "unsized"',
        '        elif all(.[]; (.signed_bytes | size) and (.signed_bytes_limit | size)) then',
        '          map([(.signed_bytes | floor), (.signed_bytes_limit | floor)]) | unique | select(length == 1) | .[0] | @tsv',
        '        else empty end\' "$RECEIPTS/preflight-edition.json"); then',
        '    echo "error: invalid edition dry-run receipt. Stopping before signing any further steps." >&2',
        '    exit 1',
        '  fi',
        '  if warnings_in "$RECEIPTS/preflight-edition.json"; then',
        '    echo "warning: commons accepted the edition dry run with warnings. Full receipt in $RECEIPTS/preflight-edition.json" >&2',
        '    jq -c \'.warnings[]\' "$RECEIPTS/preflight-edition.json" >&2',
        '    case "${COMMONS_ALLOW_WARNINGS:-0}" in',
        '    1)',
        '      echo "COMMONS_ALLOW_WARNINGS=1 is set: signing in spite of the warnings." >&2',
        '      ;;',
        '    0)',
        '      if [ "$signed" -gt 0 ]; then',
        '        echo "error: $signed steps already signed. Keep the same drafts and receipts. Do not rebuild." >&2',
        '      else',
        '        echo "error: nothing was signed." >&2',
        '      fi',
        '      echo "Check --prev-edition against resource_view.current in commons show <collection> --json." >&2',
        '      if [ "$signed" -eq 0 ]; then',
        '        echo "Build the drafts again if the predecessor is wrong." >&2',
        '      fi',
        '      echo "Set COMMONS_ALLOW_WARNINGS=1 only if you intend to sign despite these warnings." >&2',
        '      exit 1',
        '      ;;',
        '    *)',
        '      echo "error: COMMONS_ALLOW_WARNINGS must be 1, 0 or unset. Received [$COMMONS_ALLOW_WARNINGS]" >&2',
        '      exit 2',
        '      ;;',
        '    esac',
        '  fi',
        '  read -r PRE_BYTES PRE_LIMIT <<< "$PRE_SIZE"',
        '  if [ "$PRE_SIZE" = unsized ]; then',
        '    echo "preflight ok: commons accepted the dry run. It does not report the size (commons 9acf988 and later do);"',
        f'    echo "the builder counted at least {plan["estimated_edition_bytes"]} of {SIGNED_STRING_LIMIT} signed bytes for a bare-key signer."',
        f'  elif [ $((PRE_BYTES + {SIZE_MARGIN_BYTES})) -gt "$PRE_LIMIT" ]; then',
        '    echo "error: the edition statement would be $PRE_BYTES of $PRE_LIMIT signed bytes. It is signed later, at a" >&2',
        '    echo "higher sequence number, and can be a few bytes larger: too close to the limit to start signing." >&2',
        "    exit 1",
        "  else",
        '    echo "preflight ok: the edition statement is $PRE_BYTES of $PRE_LIMIT signed bytes"',
        "  fi",
        "  check_predecessor",
        "fi",
        "",
    ]

    for name, item in authored:
        if item["path"] not in plan.get("amendments", {}):
            continue
        lines.extend([f'{name.replace("-", "_")}_amend=()', 'if [ -n "${IDENTITY_ID:-}" ]; then',
                      '  case "$IDENTITY_ID" in'])
        for identity, sid in plan["amendments"][item["path"]].items():
            lines.append(f'    {shlex.quote(identity)}) {name.replace("-", "_")}_amend=(--amends {sid}) ;;')
        lines.extend(['    *) echo "error: Tier 2 amendment needs a matching earlier identity claim. Build with --store." >&2; exit 1 ;;',
                      '  esac', 'fi'])

    for name, item in authored:
        cmd_parts = [
            f'run_step {name} "$COMMONS" publish --key "$COMMONS_KEY" ${{ACTOR_ARGS[@]+"${{ACTOR_ARGS[@]}}"}}',
            "--kind authored",
            f'--content "$STAGING"/{shlex.quote(item["path"])}',
            f"--type {shlex.quote(item['type'])}",
            f"--media-type {shlex.quote(item['media_type'])}",
            f"--licence {shlex.quote(item['licence'])}",
            '--availability "$AVAIL"',
            '--attribution "$ATTRIB"',
            f"--description {shlex.quote(item['path'] + ' · ' + item['title'])}",
        ]
        if item["path"] in plan.get("amendments", {}):
            var = name.replace("-", "_") + "_amend"
            cmd_parts.append(f'${{{var}[@]+"${{{var}[@]}}"}}')
        if "shelf_life_days" in item:
            cmd_parts.append(f"--replication protocol --shelf-life-days {item['shelf_life_days']}")
        if item.get("supersedes"):
            cmd_parts.append(f"--supersedes {shlex.quote(item['supersedes'])}")
        cmd_parts.append("--json")
        lines.append(" \\\n  ".join(cmd_parts))
        lines.append("")

    if plan.get("contributed"):
        lines.append("# Taken as their contributors signed them: this hub signs no `authored` statement for these.")
        for item in plan["contributed"]:
            lines.append(f"#   {json.dumps(item['path'])} by {json.dumps(item['author'])}")
        lines.append("")
    lines.append("# Describes statements are always raw-key (no --as / --grant in rc/2 fixed-root-v1).")
    for name, drel in describes:
        lines.append(
            f'run_step {shlex.quote(name)} "$COMMONS" publish --key "$COMMONS_KEY" --draft "$DRAFTS"/{shlex.quote(drel)} --json'
        )
    lines.append("")
    lines.append("# Curated collection edition approval (uses --as/--grant in Tier 2).")
    lines.append(
        f'run_step {edition_step} "$COMMONS" publish --key "$COMMONS_KEY" ${{ACTOR_ARGS[@]+"${{ACTOR_ARGS[@]}}"}} '
        '--draft "$DRAFTS/edition.json" --json'
    )
    lines += [
        "",
        "# The edition's receipt is kept at edition.json as well, where docs/05 reads the approval ID.",
        'if ! { rm -f "$RECEIPTS/edition.json.tmp" && cat "$RECEIPTS/$EDITION_STEP.json" > "$RECEIPTS/edition.json.tmp" &&',
        '  mv -f "$RECEIPTS/edition.json.tmp" "$RECEIPTS/edition.json"; }; then',
        '  echo "error: the edition is signed and its receipt is $RECEIPTS/$EDITION_STEP.json, but this script could not copy it to $RECEIPTS/edition.json, where docs/05 reads the approval ID: copy it there." >&2',
        "  exit 1",
        "fi",
        'approval=$(receipt_ids "$RECEIPTS/$EDITION_STEP.json")',
        'echo "approval statement: $approval"',
        "",
        "# After the last step: the store has to hold the bytes of every file the edition lists.",
        "missing=0",
        'report=""',
        "i=0",
        'while [ "$i" -lt "${#LISTED[@]}" ]; do',
        '  if [ ! -f "blobs/sha256/${LISTED[$i]#sha256:}" ]; then',
        '    report="$report  ${LISTED[$((i + 1))]} (${LISTED[$i]})',
        '"',
        "    missing=$((missing + 1))",
        "  fi",
        "  i=$((i + 2))",
        "done",
        'if [ "$missing" -gt 0 ]; then',
        '  if [ "$missing" -eq 1 ]; then',
        '    echo "error: the edition is signed, and the store holds no blob for this file it lists:" >&2',
        "  else",
        '    echo "error: the edition is signed, and the store holds no blob for these files it lists:" >&2',
        "  fi",
        "  printf '%s' \"$report\" >&2",
        '  echo "A reader cannot read a file whose blob the store does not hold, and the auditor fails on it. Do not commit. Bring each blob into this store, a contributed file\'s with the merge of its pull request, and run this script again: it signs nothing more (docs/05, When Something Goes Wrong)." >&2',
        "  exit 1",
        "fi",
        "",
    ]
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
        help="64-char hex predecessor edition ID: `commons show <collection> --json` "
        "-> resource_view.current, which is not the approval statement ID beside it "
        "(defaults to --collection for edition-001)",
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
        default="NOASSERTION",
        help="SPDX licence for prose pages that do not set `licence` in frontmatter (default: NOASSERTION). "
        "The licence is the rights holder's decision: use NOASSERTION until the hub owner has confirmed one",
    )
    parser.add_argument(
        "--licence-data",
        default="NOASSERTION",
        help="SPDX licence for data files, the semantic graph and the inventory (default: NOASSERTION)",
    )
    parser.add_argument(
        "--redistribution",
        choices=("permitted", "restricted"),
        default="restricted",
        help="availability.redistribution disclosed on every authored statement (default: restricted)",
    )
    parser.add_argument(
        "--refresh-annotations",
        action="store_true",
        help="Draft a `describes` statement for every file, changed or not. Use it once on a hub whose "
        "earlier editions were compiled before unchanged pages were re-annotated (one statement per file)",
    )
    parser.add_argument(
        "--contributed",
        action="append",
        default=[],
        metavar="PATH",
        help="A staged file its contributor signed, published as it is (repeatable; its path inside --staging-dir). "
        "This hub signs no `authored` statement for it: the edition takes it under the contributor's own, which "
        "--store has to hold, and its inventory row names the contributor's signer ID as its author. A later "
        "edition finds it again by its bytes in --prev-inventory, without this option (docs/03-hub-standard.md, 4.4)",
    )
    parser.add_argument(
        "--store",
        type=Path,
        default=None,
        help="Check the current predecessor and any --prev-inventory with commons verify before writing drafts. "
        "The hub store checkout (the directory holding rc-store), with the contributors' pull requests merged "
        "and pulled. Pass it on every build: a new or changed file whose bytes a key other than the hub's has signed "
        "is then taken only with --contributed, and never signed by this hub. The hub's keys are the signer of the "
        "collection's genesis and the keys its controllers name. Needed with --contributed, and when "
        "--prev-inventory lists a file its contributor signed. Nothing in it is written",
    )
    parser.add_argument(
        "--out-drafts",
        required=True,
        type=Path,
        help="Output directory for rc-store/1 drafts. Use a new one for each edition: a directory in which "
        "publish-commands.sh has signed a step is refused",
    )
    parser.add_argument("--allow-page-licences", action="store_true",
                        help="Confirm explicit page licences while --licence-prose is NOASSERTION")
    parser.add_argument("--shelf-life-days", type=int, default=7, metavar="N",
                        help="Capture shelf life in days (default 7, use 365 once closed)")
    args = parser.parse_args(argv)
    if not 1 <= args.shelf_life_days <= MAX_SAFE_INT:
        print("error: --shelf-life-days must be a positive safe integer", file=sys.stderr)
        return 2

    if not HEX64_RE.fullmatch(args.collection):
        print(f"error: --collection must be 64 lowercase hex characters: {args.collection}", file=sys.stderr)
        return 2
    try:
        check_challenge(args.challenge)
    except ArgumentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.prev_inventory is not None and args.prev_edition is None:
        print(
            "error: --prev-inventory needs --prev-edition. Without it the new edition would name the "
            "collection genesis as its predecessor and skip the edition the inventory came from. "
            "Pass --prev-edition <collection id> only if you mean to branch from genesis.",
            file=sys.stderr,
        )
        return 2
    # Not `or`: --prev-edition "" (an unset ${PREV_EDITION_ID}) would then silently fall back to the
    # collection and branch the new edition from genesis, which is the fault of yukon-hub-guide#44 by
    # another road. Only leaving the flag out asks for the genesis default.
    prev_edition = args.collection if args.prev_edition is None else args.prev_edition
    if not HEX64_RE.fullmatch(prev_edition):
        print(f"error: --prev-edition must be 64 lowercase hex characters: {prev_edition}", file=sys.stderr)
        return 2
    if args.contributed and args.store is None:
        print(
            "error: --contributed needs --store, the hub store checkout that holds the contributors' `authored` "
            "statements: without them this build cannot tell who signed the files, or under which licence.",
            file=sys.stderr,
        )
        return 2
    if args.store is not None and not (args.store / "rc-store").is_file():
        print(f"error: --store {args.store} holds no rc-store file: pass the hub store checkout.", file=sys.stderr)
        return 2
    view: StoreView | None = None
    if args.store is not None:
        try:
            view = read_store(args.store, args.collection)
        except StoreUnreadable as exc:
            print(
                f"error: cannot read {exc}: every statement under --store has to be readable, or this build cannot "
                "tell who signed which bytes.",
                file=sys.stderr,
            )
            return 2
        if not view.genesis_held:
            print(
                f"error: --store {args.store} does not hold the genesis statement of the collection {args.collection}, "
                "which names this hub's keys: pass the store checkout of this hub, pulled.",
                file=sys.stderr,
            )
            return 2

    staging_dir: Path = args.staging_dir
    if not staging_dir.is_dir():
        print(f"error: staging directory does not exist: {staging_dir}", file=sys.stderr)
        return 2

    # Every exit with status 2 comes before anything is written or deleted, in the staging
    # directory and in --out-drafts.
    prev_map: dict[str, str] = {}
    prev_roles: dict[str, str] = {}
    prev_contributed: dict[str, dict[str, str]] = {}
    prev_inv_digest: str | None = None
    prev_rows: dict[str, dict[str, Any]] = {}
    try:
        check_out_drafts(args.out_drafts)
        if args.prev_inventory is not None:
            previous = read_previous_inventory(args.prev_inventory, args.collection)
            prev_map, prev_roles, prev_inv_digest = previous.contents, previous.roles, previous.digest
            prev_contributed = previous.contributed
            prev_rows = previous.rows
            if args.store is None:
                print("note: predecessor inventory unchecked offline. The publisher verifies it before signing.", file=sys.stderr)
            if previous.tag == args.tag:
                print(
                    f"warning: --prev-inventory {args.prev_inventory} carries the tag '{previous.tag}', which is the "
                    "tag being built. It has to be the inventory of the edition named by --prev-edition, saved from "
                    "the store by its digest. If it is the inventory an earlier run of this build left in the staging "
                    "directory, files that changed since the last edition are taken for unchanged and are not published.",
                    file=sys.stderr,
                )
        if args.store is not None:
            verify_predecessor(args.store, args.collection, prev_edition, prev_inv_digest)
    except ArgumentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if prev_contributed and view is None:
        print(
            f"error: --prev-inventory lists {len(prev_contributed)} file(s) that contributors signed (rows with an "
            '"author"). Pass --store, the hub store checkout, so this build can find them by their bytes and check '
            "them against the store again.",
            file=sys.stderr,
        )
        return 2
    if args.prev_inventory is None and prev_edition != args.collection:
        print(
            "warning: --prev-edition is given without --prev-inventory, so this build cannot tell what that edition "
            "held: every file will be published again, and none will supersede its earlier version. If that edition "
            f"has an inventory.json with the schema {INVENTORY_SCHEMA}, save it from the store by its digest and pass "
            "it as --prev-inventory: only new and changed files are then published, each superseding the version "
            "before it."
            + ("" if view is not None else " Pass --store as well: without it, this build cannot tell which files contributors signed."),
            file=sys.stderr,
        )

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
        return stopped(args.out_drafts)

    if any(p in prev_map for p in hub_negatives.DATA_PATHS) and not any(p in rel_paths for p in hub_negatives.DATA_PATHS):
        print(
            f"warning: --prev-inventory {args.prev_inventory} lists the negative results "
            f"({', '.join(p for p in hub_negatives.DATA_PATHS if p in prev_map)}), and the staging directory has neither "
            f"{' nor '.join(hub_negatives.DATA_PATHS)}: this edition stops publishing them. docs/03 §4.3 asks every "
            "edition to carry them; the builder of the hub's own data has to write them again.",
            file=sys.stderr,
        )

    frontmatters: dict[str, dict[str, Any]] = {}
    file_records: list[dict[str, Any]] = []
    bibliography_keys: set[str] | None = None
    ledger: dict[str, list[str]] | None = None
    data_licences: dict[str, str] = {}
    refused: set[str] = set()  # data files this loop already reported, which the negatives check does not report again
    unread: set[str] = set()  # those of them it could not decode or parse, which the schema check does not report again

    for rel in rel_paths:
        full = staging_dir / rel
        raw = full.read_bytes()
        fm: dict[str, Any] = {}
        body = ""
        if rel.endswith(".md"):
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                errors.append(not_utf8(rel, exc))
                text = ""
            # What the reader could not take as written is reported once, by resolve_references.
            fm, body = parse_frontmatter(text)
            frontmatters[rel] = fm
            if isinstance(fm.get("role"), str) and fm["role"] in DATA_ROLES:
                errors.append(
                    f"{rel}: `role: {fm['role']}` is the role of a data file, not of a page: use one of "
                    f"{', '.join(sorted(PAGE_ROLES))}, or leave `role:` out"
                )
            validate_markdown_links(staging_dir, rel, body, errors)
        elif rel.endswith((".json", ".jsonld")):
            reported = len(errors)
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
                if (rel in hub_data.SCHEMAS or rel in hub_negatives.DATA_PATHS) and isinstance(parsed, dict):
                    if isinstance(parsed.get("licence"), str):
                        data_licences[rel] = parsed["licence"]
            except UnicodeDecodeError as exc:
                errors.append(not_utf8(rel, exc))
                unread.add(rel)
            except json.JSONDecodeError as exc:
                errors.append(f"{rel}: invalid JSON ({exc})")
                unread.add(rel)
            except ValueError as exc:  # such as an integer longer than Python converts (4300 digits)
                errors.append(f"{rel}: cannot be read as JSON ({exc})")
                unread.add(rel)
            except RecursionError:
                errors.append(f"{rel}: nested too deeply to be read")
                unread.add(rel)
            if len(errors) > reported:
                refused.add(rel)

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

    # Files a contributor signed: the edition takes them under the contributor's `authored` statement, and
    # this hub signs none for them (docs/03 §4.4, Credit). A file an earlier edition took that way is found by
    # its bytes, wherever it is staged now, and checked against the store again. With --store, no other new or
    # changed file whose bytes a key other than the hub's has signed is signed by this hub.
    contributed: dict[str, Contribution] = {}
    by_path = {rec["path"]: rec for rec in file_records}
    credited = {row["content"]: row["author"] for row in prev_contributed.values()}
    for path in sorted(set(args.contributed) - set(by_path)):
        errors.append(
            f"--contributed {path}: no such file in the staging directory (give its path inside --staging-dir, "
            "as the inventory lists it)"
        )
    if view is not None and args.store is not None:
        for rec in file_records:
            path, digest = rec["path"], rec["content"]
            if path in args.contributed or digest in credited:
                head = f"--contributed {path}" if path in args.contributed else f"{path} (a contribution in the previous edition)"
                taken, problem = take_contribution(head, digest, args.store, view, credited.get(digest))
                if problem:
                    errors.append(problem)
                elif taken is not None:
                    contributed[path] = taken
            elif prev_map.get(path) != digest:
                others = sorted(claims_for_hub(view, args.store, digest)[0])
                if others:
                    errors.append(
                        f"{path}: its bytes ({digest}) carry an `authored` statement by {', '.join(others)}, and this "
                        "hub signs none for bytes another key has signed: their authorship would read as `contested`. "
                        f"Pass --contributed {path} to take it as they signed it, or write the page in the hub's words "
                        "(docs/05, What Was Sent to the Hub)."
                    )
    for path, taken in sorted(contributed.items()):
        declared = frontmatters.get(path, {}).get("licence")
        if isinstance(declared, str) and declared.strip() and declared.strip() != taken.licence:
            errors.append(
                f"{path}: its frontmatter says `licence: {declared.strip()}`, and its contributor signed it under "
                f"{taken.licence}. A contributed file cannot be edited, so it cannot be taken as it is."
            )
        by_path[path].update(type=taken.type, media_type=taken.media_type, licence=taken.licence, author=taken.author)

    for rec in file_records:
        path, licence = rec["path"], rec["licence"]
        if path in data_licences and data_licences[path] != licence:
            errors.append(f"{path}: declared licence {data_licences[path]!r} differs from planned {licence!r}")
        if path in contributed or path not in frontmatters or licence == args.licence_prose:
            continue
        if getattr(frontmatters[path], "problems", ()):
            continue  # resolve_references reports the malformed declaration below
        override = f"{path}: page licence {licence!r} overrides --licence-prose {args.licence_prose!r}"
        if args.licence_prose == "NOASSERTION" and not args.allow_page_licences:
            errors.append(override + ". Confirm the terms with --allow-page-licences or remove the override.")
        else:
            print(f"note: {override}", file=sys.stderr)

    # Resolve every page's cites / submissions / relations once. The graph and the
    # annotations are both written from this, and an ambiguous reference stops the build.
    references = resolve_references(args.challenge, file_records, frontmatters, bibliography_keys, ledger)
    errors.extend(references.errors)

    # The negative results are checked before anything is signed; the auditor runs the same checks. A data file
    # this build already refused (not UTF-8, not JSON, an integer past 2^53 - 1) is reported once, above.
    negatives, negatives_checked = hub_negatives.check(rel_paths, lambda rel: (staging_dir / rel).read_bytes(), strict=True)
    errors.extend(
        message for rule, message, detail in negatives
        if not (rule in ("negatives-json-invalid", "negatives-schema-invalid") and detail.get("path") in refused)
    )
    # So are the other data files, against their schemas: one line per problem. A file the loop above could not
    # read as JSON is reported there once; one it refused for a number is still checked here, a repeated key included.
    data_found, data_checked = hub_data.check(rel_paths, lambda rel: (staging_dir / rel).read_bytes(), strict=True)
    errors.extend(
        message for rule, message, detail in data_found
        if not (rule == "data-json-invalid" and detail.get("path") in unread)
    )

    if errors:
        for err in errors:
            print(f"validation error: {err}", file=sys.stderr)
        return stopped(args.out_drafts)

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

    attribution = args.attribution if args.attribution is not None else (
        "Curated Yukon Research Commons Hub. Each file’s statement declares its licence. "
        "Cited papers and Yukon submissions remain under their respective authors' terms."
    )
    amendments: dict[str, dict[str, str]] = {}
    for rec in file_records:
        path = rec["path"]
        if path in contributed:
            continue
        if rec["role"] in ("frontier-data", "lineage-data", "priorities-data"):
            rec["shelf_life_days"] = args.shelf_life_days
        rec["redistribution"] = args.redistribution
        rec["attribution_digest"] = sha256_bytes(attribution.encode("utf-8"))
        if prev_map.get(path) != rec["content"]:
            continue
        old = prev_rows[path]
        # A disclosure amendment carries forward the earlier artifact lineage.
        if old.get("supersedes") and old["supersedes"] != rec["content"]:
            rec["supersedes"] = old["supersedes"]
        fields = ("licence", "media_type", "type", "title", "redistribution", "shelf_life_days", "attribution_digest")
        if all(old.get(key) == rec.get(key) for key in fields):
            continue
        # Older inventories omit some disclosures. Refresh once instead of assuming the missing terms.
        amendments[path] = {}
        if view is not None:
            others, tips = claims_for_hub(view, args.store, rec["content"])
            if others:
                print(f"validation error: {path}: cannot amend bytes another signer claims or whose actor "
                      "Commons cannot verify", file=sys.stderr)
                return stopped(args.out_drafts)
            for identity, live in tips.items():
                if len(live) != 1:
                    print(f"validation error: {path}: reconcile concurrent identity claims first", file=sys.stderr)
                    return stopped(args.out_drafts)
                amendments[path][identity] = next(iter(live))

    # Generate inventory.json (lists every reading file except inventory.json itself)
    inventory_obj: dict[str, Any] = {
        "schema": INVENTORY_SCHEMA,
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
    inventory_digest = sha256_bytes(inventory_bytes)

    # The inventory is checked against its schema before it is written: a --tag or --captured-at it does not
    # take, or a staged path, title or licence it does not allow, stops the build here.
    inventory_found, _declared = hub_data.file_findings(hub_data.INVENTORY_PATH, inventory_bytes, strict=True)
    if inventory_found:
        for _rule, message, _detail in inventory_found:
            print(f"validation error: {message}", file=sys.stderr)
        return stopped(args.out_drafts)

    # The two files this build writes are the hub's own: no other key may have signed their bytes either.
    if view is not None:
        claimed = [
            f"{rel}: its bytes ({digest}) carry an `authored` statement by {', '.join(others)}, and this hub signs "
            "none for bytes another key has signed. Change any staged file and build again."
            for rel, digest, before in (
                ("data/semantic-graph.jsonld", graph_digest, prev_map.get("data/semantic-graph.jsonld")),
                ("inventory.json", inventory_digest, prev_inv_digest),
            )
            if digest != before and (others := sorted(claims_for_hub(view, args.store, digest)[0]))
        ]
        if claimed:
            for err in claimed:
                print(f"validation error: {err}", file=sys.stderr)
            return stopped(args.out_drafts)
    graph_path.parent.mkdir(parents=True, exist_ok=True)
    graph_path.write_bytes(graph_bytes)
    inventory_path.write_bytes(inventory_bytes)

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
        return stopped(args.out_drafts)

    out_drafts: Path = args.out_drafts
    describes_dir = out_drafts / "describes"
    describes_dir.mkdir(parents=True, exist_ok=True)
    for old_file in describes_dir.glob("*.json"):
        old_file.unlink()

    (out_drafts / "edition.json").write_bytes(canonical_json_bytes(edition_draft))

    # Determine which blobs are new or changed relative to --prev-inventory. A contributed file is never
    # signed here, changed or not: its contributor's `authored` statement stands alone.
    publish_blobs: list[dict[str, Any]] = []
    skipped_unchanged: list[str] = []
    taken_as_signed: list[dict[str, Any]] = []
    changed_paths: set[str] = set()
    for r in file_records:
        unchanged = prev_map.get(r["path"]) == r["content"]
        if not unchanged:
            changed_paths.add(r["path"])
        if r["path"] in contributed:
            taken = contributed[r["path"]]
            taken_as_signed.append(
                {"path": r["path"], "content": r["content"], "author": taken.author, "statement": taken.statement, "unchanged": unchanged}
            )
        elif unchanged and r["path"] not in amendments:
            skipped_unchanged.append(r["path"])
        else:
            publish_blobs.append(r)
    if prev_inv_digest != inventory_digest:
        publish_blobs.append(inv_rec)
        changed_paths.add(inv_rec["path"])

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
    # --refresh-annotations adds every other file. `reannotated` keeps its meaning: the unchanged
    # files whose links moved. `refreshed` are the unchanged files only the flag asked for.
    refreshed: list[str] = []
    if args.refresh_annotations:
        refreshed = [path for path, _ in all_describes if path not in annotate]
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
        "amendments": amendments,
        "previous_inventory": prev_inv_digest,
        "predecessor_checked": args.store is not None,
        "contributed": taken_as_signed,
        "describes_drafts": emitted_describes,
        "reannotated": [{"path": path, "because": reannotated[path]} for path in sorted(reannotated)],
        "refresh_annotations": args.refresh_annotations,
        "references": reference_summary(references),
        "edition_draft": "edition.json",
    }
    (out_drafts / "publish-plan.json").write_bytes(canonical_json_bytes(plan))

    if amendments:
        print(f"Disclosure amendments for unchanged files: {len(amendments)}. Review amendments in publish-plan.json.")
    # Every file the edition lists: the script checks at its end that the store holds each one's bytes.
    listed = [(inv_rec["path"], inv_rec["content"])] + [(r["path"], r["content"]) for r in file_records]
    script_text = generate_publish_script(staging_dir, out_drafts, plan, attribution, args.redistribution, listed=listed)
    script_path = out_drafts / "publish-commands.sh"
    script_path.write_text(script_text, encoding="utf-8")
    os.chmod(script_path, 0o755)

    print(
        f"Compiled {len(all_members)} edition members (inventory={inventory_digest}, "
        f"new/changed blobs={len(publish_blobs)}, unchanged reused={len(skipped_unchanged)}, "
        f"describes drafts={len(emitted_describes)})."
    )
    if taken_as_signed:
        print(
            f"Taken as their contributors signed them, with no `authored` statement by this hub: {len(taken_as_signed)} "
            'file(s) (see "contributed" in publish-plan.json).'
        )
    if reannotated:
        print(
            f"Re-annotated {len(reannotated)} unchanged file(s) because a file they link to changed or was added, "
            'or a file they may have linked to went away or was edited (see "reannotated" in publish-plan.json).'
        )
    if args.refresh_annotations:
        print(
            f"--refresh-annotations: {len(refreshed)} unchanged file(s) are annotated again only because of this flag "
            '("refresh_annotations" is true in publish-plan.json).'
        )
    print(f"Negative results: {negatives_checked}.")
    print(f"Data files: {data_checked}.")
    for line in reference_report(references):
        print(line, file=sys.stderr)
    print(
        f"Edition statement: at least {estimated_bytes} of {SIGNED_STRING_LIMIT} bytes for a bare-key signer "
        "(one more byte per extra digit of the signer's sequence number). "
        "publish-commands.sh dry-runs the edition before signing anything, and checks the exact size "
        "when commons reports it (9acf988 and later)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

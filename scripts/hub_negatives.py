#!/usr/bin/env python3
"""The negative results of a Yukon Commons Hub edition (docs/03 §4.3).

Pure Python 3 standard library. Imported by build_edition_staging.py, which runs these checks on the
staged tree before anything is signed, and by verify_hub_and_wiki.py, which runs them on a signed
edition. A hub that builds its editions with its own generator runs the same checks on its staged tree
before it signs:

    python3 scripts/hub_negatives.py --staging-dir STAGING

An edition carries its negative results in three files that come together: `data/unaccepted.json`
(`yukon-commons-unaccepted/1`), `data/negatives.json` (`yukon-commons-negatives/1`) and the index
`negatives/README.md`. New captures pair the outcomes with `data/submission-credits.json`.
The checks:

  * outcomes, register and index are all present, with public credits checked when supplied;
  * each data file declares a `schema` this guide reads at its path, is valid against that schema
    (formats included), and holds no number that is not an integer; data/unaccepted.json gives
    `run_logs_source` when a row has a failure label or an excerpt;
  * submission IDs, class IDs, class pages and register IDs are unique, and no row is also listed in
    data/frontier.json, where an ID and a beginning of it at least 8 characters long name the same
    submission;
  * every row's class is declared, every decided row's class has a page, every class page and case
    study the data names is a file of the edition, and each class's `rows` is its count;
  * a class with a page holds only decided rows, and a `refuted-negative` class only rows with an
    official value;
  * the register has one `outcome-class` entry for each class with a page, with the same page, status
    and count, and an entry for every page under `negatives/` but the index; the leads it names are
    in data/leads.json;
  * the frontmatter `status` of each page under negatives/ that states a class or a register entry is
    the status the data gives it (`unaccepted-lead` for a page that only links results reported
    elsewhere), and so is the status a lead's page declares; a limit inside a lead has the lead's
    state in data/leads.json;
  * the index links every class page.

An edition with none of the three data files has not adopted them. That fails nothing here: an edition signed
before docs/03 §4.3 cannot change, and the auditor reads those too. For the same reason the auditor
does not check a data file whose `schema` is not one this guide reads at its path, and says so; the
builder and the command line refuse it, because the paths are reserved for these formats.
When present, data/submission-credits.json must match the outcome IDs, statuses and metadata.
A listing comparison with submission_credits.py checks the public handles before publication.
"""

from __future__ import annotations

import argparse
import bisect
import datetime as dt
import json
import posixpath
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hub_inventory import InventoryError, load_json_unique  # noqa: E402

UNACCEPTED_PATH = "data/unaccepted.json"
CREDITS_PATH = "data/submission-credits.json"
CREDIT_METADATA = ("challenge", "captured_at", "licence", "rights_notice")
REGISTER_PATH = "data/negatives.json"
INDEX_PATH = "negatives/README.md"
LEADS_PATH = "data/leads.json"
FRONTIER_PATH = "data/frontier.json"
DATA_PATHS = (UNACCEPTED_PATH, REGISTER_PATH)
SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"
# The schema file for each `schema` value a data file may declare at its path. A published version is never
# tightened: a change that would refuse a file it accepts gets a new version and a new file, added here, so
# that a signed edition is always read against the version it declares. The same holds for check(): a check
# added later applies only to files that declare a newer version.
SCHEMAS = {
    CREDITS_PATH: {"yukon-commons-submission-credits/1": "submission-credits.schema.json"},
    UNACCEPTED_PATH: {"yukon-commons-unaccepted/1": "unaccepted.schema.json"},
    REGISTER_PATH: {"yukon-commons-negatives/1": "negatives.schema.json"},
}
SCHEMA_FILES = {
    UNACCEPTED_PATH: "unaccepted.schema.json", REGISTER_PATH: "negatives.schema.json",
    CREDITS_PATH: "submission-credits.schema.json",
}  # the current version
UNDECIDED = ("received", "validating", "review")  # the statuses Yukon has not decided (schemas/unaccepted.schema.json)
MIN_ID = 8  # the shortest beginning of a submission ID that a row may give (schemas/unaccepted.schema.json)
MAX_SAFE_INT = 9007199254740991  # 2^53 - 1
MAX_QUOTED = 5  # problems quoted in one message; the rest are counted
NOT_ADOPTED = (
    "the edition has no data/unaccepted.json, data/negatives.json or data/submission-credits.json. docs/03 §4.3 asks every edition "
    "to carry its negative results; an edition without them fails nothing"
)

# The keywords of JSON Schema 2020-12 that the guide's schemas use. A schema that uses another one
# would be read wrongly, so it stops the check instead (the tests read every schema with this list).
KEYWORDS = {
    "$schema", "$id", "title", "description", "type", "const", "enum", "required", "properties",
    "additionalProperties", "items", "minItems", "minLength", "maxLength", "pattern", "format",
    "minimum", "maximum", "oneOf", "allOf", "if", "then",
}
DATE_TIME_RE = re.compile(
    r"^([0-9]{4})-([0-9]{2})-([0-9]{2})[Tt]([0-9]{2}):([0-9]{2}):([0-9]{2})(\.[0-9]+)?([Zz]|[+-][0-9]{2}:[0-9]{2})\Z"
)
DATE_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})\Z")
URI_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:\S+\Z")
TEMPLATE_EXPRESSION_RE = re.compile(r"\{[^{}\s]+\}")
# A Markdown link, with link text that may hold one level of brackets or escaped characters; an image is not a link.
MD_LINK_RE = re.compile(r"(?<!!)\[(?:[^\[\]\\]|\\.|\[(?:[^\[\]\\]|\\.)*\])*\]\(([^)]+)\)")
MD_REF_DEF_RE = re.compile(r"^ {0,3}\[[^\]]+\]:[ \t]*(\S+)", re.M)
HTML_LINK_RE = re.compile(r"<a\s[^>]*?\bhref\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.I)
INLINE_CODE_RE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", re.S)
HTML_COMMENT_RE = re.compile(r"<!--.*?(?:-->|\Z)", re.S)  # one that is never closed runs to the end, as a browser reads it
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
LIST_ITEM_RE = re.compile(r"^\s*([-*+]|[0-9]+[.)])\s")
SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
STATUS_LINE_RE = re.compile(r"^status:[ \t]*(.*?)[ \t]*$")

Finding = tuple[str, str, dict[str, Any]]


# ------------------------------------------------------------------------- schema


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_integer(value: Any) -> bool:
    return _is_number(value) and (isinstance(value, int) or value.is_integer())


TYPES: dict[str, Callable[[Any], bool]] = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "number": _is_number,
    "integer": _is_integer,
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def _format_ok(name: str, value: str) -> bool:
    """Whether a string is of a format the schemas name. A format not listed here is not checked."""
    if name == "uri":
        return bool(URI_RE.match(value))
    if name == "uri-template":
        filled = TEMPLATE_EXPRESSION_RE.sub("x", value)
        return "{" not in filled and "}" not in filled and bool(URI_RE.match(filled))
    if name == "date-time":
        m = DATE_TIME_RE.match(value)
        if m is None:
            return False
        year, month, day, hour, minute, second = (int(part) for part in m.groups()[:6])
        offset = m.group(8)
        if offset not in ("Z", "z") and (int(offset[1:3]) > 23 or int(offset[4:6]) > 59):
            return False  # RFC 3339 offsets run from -23:59 to +23:59
    elif name == "date":
        m = DATE_RE.match(value)
        if m is None:
            return False
        year, month, day = (int(part) for part in m.groups())
        hour = minute = second = 0
    else:
        return True
    try:
        dt.datetime(year, month, day, hour, minute, min(second, 59))  # 60 is a leap second
    except ValueError:
        return False
    return True


_PATTERNS: dict[str, re.Pattern[str]] = {}


def _pattern(pattern: str) -> re.Pattern[str]:
    """A schema `pattern` as JSON Schema reads it: a final `$` is the end of the string, not a line end."""
    if pattern not in _PATTERNS:
        text = pattern
        if text.endswith("$") and not text.endswith("\\$"):
            text = text[:-1] + r"\Z"
        _PATTERNS[pattern] = re.compile(text)
    return _PATTERNS[pattern]


def schema_problems(schema: dict[str, Any], value: Any, where: str = "$") -> list[str]:
    """Where `value` breaks `schema`, one line each. An empty list is a pass.

    It reads the part of JSON Schema 2020-12 the guide's schemas use (KEYWORDS), and checks
    the formats `date-time`, `date`, `uri` and `uri-template`. Another keyword raises ValueError.
    """
    unknown = set(schema) - KEYWORDS
    if unknown:
        raise ValueError(f"{where}: schema keyword(s) {sorted(unknown)} are not read by hub_negatives.py")
    if "type" in schema:
        wanted = [schema["type"]] if isinstance(schema["type"], str) else schema["type"]
        if not any(TYPES[name](value) for name in wanted):
            return [f"{where}: is {_kind(value)}, not {' or '.join(wanted)}"]
    problems: list[str] = []
    if "const" in schema and not _same(value, schema["const"]):
        problems.append(f"{where}: is {_short(value)}, not {_short(schema['const'])}")
    if "enum" in schema and not any(_same(value, option) for option in schema["enum"]):
        problems.append(f"{where}: {_short(value)} is not one of {_short(schema['enum'], 120)}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", len(value)):
            problems.append(f"{where}: has {len(value)} characters, outside {schema.get('minLength', 0)} to {schema.get('maxLength', 'any')}")
        if "pattern" in schema and not _pattern(schema["pattern"]).search(value):
            problems.append(f"{where}: {_short(value)} does not match {schema['pattern']}")
        if "format" in schema and not _format_ok(schema["format"], value):
            problems.append(f"{where}: {_short(value)} is not a {schema['format']}")
    if _is_number(value) and not (schema.get("minimum", value) <= value <= schema.get("maximum", value)):
        problems.append(f"{where}: {value} is outside {schema.get('minimum', 'any')} to {schema.get('maximum', 'any')}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            problems.append(f"{where}: has {len(value)} items, fewer than {schema['minItems']}")
        if "items" in schema:
            for idx, item in enumerate(value):
                problems += schema_problems(schema["items"], item, f"{where}[{idx}]")
    if isinstance(value, dict):
        problems += [f"{where}: has no {name!r}" for name in schema.get("required", []) if name not in value]
        properties = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for name, item in value.items():
            if name in properties:
                problems += schema_problems(properties[name], item, f"{where}.{name}")
            elif extra is False:
                problems.append(f"{where}: has {name!r}, which the schema does not allow")
            elif isinstance(extra, dict):
                problems += schema_problems(extra, item, f"{where}.{name}")
    if "oneOf" in schema and sum(1 for option in schema["oneOf"] if not schema_problems(option, value, where)) != 1:
        problems.append(f"{where}: {_short(value)} is not exactly one of the allowed forms")
    for part in schema.get("allOf", []):
        problems += schema_problems(part, value, where)
    if "if" in schema and "then" in schema and not schema_problems(schema["if"], value, where):
        problems += schema_problems(schema["then"], value, where)
    return problems


def _same(a: Any, b: Any) -> bool:
    """JSON equality: `true` is not `1`."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    return a == b


def _kind(value: Any) -> str:
    """What a JSON value is, for a message."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "a boolean"
    if isinstance(value, int):
        return "an integer"
    if isinstance(value, float):
        return "a number" if value.is_integer() else "a number with a fraction"
    if isinstance(value, str):
        return "a string"
    return "an array" if isinstance(value, list) else "an object" if isinstance(value, dict) else type(value).__name__


def _short(value: Any, limit: int = 60) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def not_integers(value: Any, where: str = "$") -> list[str]:
    """Every number in `value` that is not an integer JSON can carry exactly (docs/03 §6.3)."""
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, float):
        return [f"{where}: {value!r} is not an integer: write integers, and an exact value that is not one as a decimal string"]
    if isinstance(value, int):
        return [] if abs(value) <= MAX_SAFE_INT else [f"{where}: {value} is beyond 2^53 - 1: write it as a decimal string"]
    if isinstance(value, list):
        return [line for idx, item in enumerate(value) for line in not_integers(item, f"{where}[{idx}]")]
    if isinstance(value, dict):
        return [line for key, item in value.items() for line in not_integers(item, f"{where}.{key}")]
    return []


def load_schema(path: str, declared: str | None = None) -> dict[str, Any]:
    """The guide's schema for one of the data files: the version `declared` names, or the current one."""
    name = SCHEMAS[path][declared] if declared is not None else SCHEMA_FILES[path]
    return json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))


# ------------------------------------------------------------------------- pages


def markdown_links(text: str, page: str) -> set[str]:
    """The edition paths a Markdown page links to, outside code. Anchors and queries are dropped.

    It reads inline links, reference definitions and HTML `<a href>`, after it has taken out fenced code
    (a fence closes only with the character that opened it, at least as many times), indented code after
    a blank line, inline code spans and HTML comments. Write the index's links as plain Markdown links.
    """
    kept: list[str] = []
    fence: tuple[str, int] | None = None
    previous_blank, previous_text = True, ""
    in_indented = False
    for line in text.splitlines():
        m = FENCE_RE.match(line)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= fence[1] and not line.strip()[len(m.group(1)):].strip():
                fence = None
            continue
        if m and not (m.group(1)[0] == "`" and "`" in line.strip()[len(m.group(1)):]):
            fence = (m.group(1)[0], len(m.group(1)))
            continue
        indented = line.startswith(("    ", "\t"))
        if indented and line.strip() and (in_indented or (previous_blank and not LIST_ITEM_RE.match(previous_text) and not previous_text.startswith((" ", "\t")))):
            in_indented = True
            continue
        if line.strip():
            in_indented = False
            previous_text = line
        previous_blank = not line.strip()
        kept.append(line)
    clean = HTML_COMMENT_RE.sub(" ", INLINE_CODE_RE.sub(" ", "\n".join(kept)))
    raws =[m.group(1) for m in MD_LINK_RE.finditer(clean)] + [m.group(1) for m in MD_REF_DEF_RE.finditer(clean)]
    raws += [m.group(1) if m.group(1) is not None else m.group(2) for m in HTML_LINK_RE.finditer(clean)]
    found: set[str] = set()
    for raw in raws:
        target = raw.strip()
        if target.startswith("<") and ">" in target:
            target = target[1 : target.index(">")]
        else:
            target = target.split()[0] if target.split() else ""
        target = urllib.parse.unquote(target.split("#", 1)[0].split("?", 1)[0])
        if not target or SCHEME_RE.match(target) or target.startswith("/"):
            continue
        found.add(posixpath.normpath(posixpath.join(posixpath.dirname(page), target)))
    return found


def frontmatter_status(raw: bytes) -> str | None:
    """The `status` of a page's frontmatter, or None when the page has no frontmatter or no status in it."""
    lines = raw.decode("utf-8", "replace").lstrip("\ufeff").split("\n")
    if not lines or lines[0].rstrip("\r") != "---":
        return None
    for line in lines[1:]:
        line = line.rstrip("\r")
        if line == "---":
            return None
        m = STATUS_LINE_RE.match(line)
        if m:
            value = m.group(1)
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            return value
    return None


# --------------------------------------------------------------------------- checks


def _listed(items: list[str]) -> str:
    shown = ", ".join(items[:MAX_QUOTED])
    return shown + (f" and {len(items) - MAX_QUOTED} more" if len(items) > MAX_QUOTED else "")


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _repeats(values: Iterable[str]) -> list[str]:
    seen: dict[str, int] = {}
    for value in values:
        seen[value] = seen.get(value, 0) + 1
    return [f"{value} ({times} times)" for value, times in seen.items() if times > 1]


def _overlap(ids: Iterable[str], others: Iterable[str]) -> list[str]:
    """The IDs of `ids` that name a submission of `others`: the same ID, without regard to case, or one of the two
    a beginning of the other at least MIN_ID characters long."""
    known = {other.lower() for other in others if len(other) >= MIN_ID}
    ordered = sorted(known)
    out: list[str] = []
    for sid in ids:
        low = sid.lower()
        at = bisect.bisect_left(ordered, low)
        if (at < len(ordered) and ordered[at].startswith(low)) or any(low[:n] in known for n in range(MIN_ID, len(low))):
            out.append(sid)
    return out


def _read_json(path: str, paths: set[str], read: Callable[[str], bytes | None]) -> Any:
    """Another data file of the edition, parsed, or None when it is absent or cannot be read."""
    if path not in paths:
        return None
    raw = read(path)
    if raw is None:
        return None
    try:
        return load_json_unique(raw, path)
    except (InventoryError, RecursionError):
        return None


def check(paths: Iterable[str], read: Callable[[str], bytes | None], strict: bool = False) -> tuple[list[Finding], str]:
    """Check an edition's negative results. Returns (findings, what was checked).

    `paths` are the edition's files: the inventory's paths, or the staged tree's. `read(path)` returns
    a file's bytes, or None when they cannot be had (the auditor reports a file the store does not hold
    on its own). Each finding is (rule, message, detail), where `detail` holds `path`, the file the
    finding is about, and may hold `count`, `expected` and `actual`. An edition with none of the three data files
    gets no finding. With `strict` (the builder and the command line), a data file whose `schema` this
    guide does not read at its path is a finding; without it (the auditor), that file is not checked.
    """
    paths = set(paths)
    found: list[Finding] = []
    present = [p for p in (*DATA_PATHS, CREDITS_PATH) if p in paths]
    if not present:
        return found, f"not checked: {NOT_ADOPTED}"

    docs: dict[str, Any] = {}
    unread: list[str] = []
    other_schema: list[str] = []
    adopted = False  # a data file in a format this guide reads is present, or one that cannot be read
    for p in present:
        raw = read(p)
        if raw is None:
            unread.append(p)
            adopted = True
            continue
        try:
            doc = load_json_unique(raw, p)
        except InventoryError as exc:
            found.append(("negatives-json-invalid", str(exc), {"path": p}))
            adopted = True
            continue
        except RecursionError:
            found.append(("negatives-json-invalid", f"{p} is nested too deeply to be read as JSON", {"path": p}))
            adopted = True
            continue
        declared = doc.get("schema") if isinstance(doc, dict) else None
        if not (isinstance(declared, str) and declared in SCHEMAS[p]):
            other_schema.append(f"{p} (schema {_short(declared)})")
            if strict:
                found.append((
                    "negatives-schema-unknown",
                    f"{p} declares the schema {_short(declared)}; this path is reserved for {', '.join(sorted(SCHEMAS[p]))} "
                    "(docs/03 §4.3), whatever builds the edition",
                    {"path": p},
                ))
            continue
        adopted = True
        try:
            problems = schema_problems(load_schema(p, declared), doc) + not_integers(doc)
        except RecursionError:
            found.append(("negatives-json-invalid", f"{p} is nested too deeply to be checked", {"path": p}))
            continue
        if not problems and p == UNACCEPTED_PATH and doc.get("run_logs_source") is None and any(
            row.get("failure_label") is not None or row.get("failure_excerpt") is not None for row in doc["rows"]
        ):
            # The schema says so, and cannot check it: a label or an excerpt comes with what it was read from.
            problems = ["$.run_logs_source: is null or left out, and rows carry a failure_label or failure_excerpt (docs/03 §4.3)"]
        if problems:
            found.append((
                "negatives-schema-invalid",
                f"{p} does not match schemas/{SCHEMAS[p][declared]} ({len(problems)} problem(s)): {'; '.join(problems[:MAX_QUOTED])}"
                + (" ..." if len(problems) > MAX_QUOTED else ""),
                {"path": p, "count": len(problems)},
            ))
            continue
        docs[p] = doc
    if not adopted:
        return found, "not checked: this guide does not read the schema of " + ", ".join(other_schema)

    for p in (UNACCEPTED_PATH, REGISTER_PATH, INDEX_PATH):
        if p not in paths:
            found.append((
                "negatives-file-missing",
                f"{p} is missing: {UNACCEPTED_PATH}, {REGISTER_PATH} and {INDEX_PATH} come together (docs/03 §4.3)",
                {"path": p},
            ))
    index = read(INDEX_PATH) if INDEX_PATH in paths else None
    if INDEX_PATH in paths and index is None:
        unread.append(INDEX_PATH)

    said: list[str] = []
    unaccepted, register = docs.get(UNACCEPTED_PATH), docs.get(REGISTER_PATH)
    credits = docs.get(CREDITS_PATH)
    if credits is not None:
        said.append(f"{CREDITS_PATH} ({len(credits['rows'])} rows)")
        if unaccepted is not None:
            # Compare whole IDs and statuses, never order or a shared short prefix.
            def outcomes(doc: dict[str, Any]) -> dict[str, str]:
                return {row["submission_id"].lower(): row["status"] for row in doc["rows"]}

            credited = outcomes(credits)
            if len(credited) != len(credits["rows"]):
                found.append(("negatives-id-duplicate", f"{CREDITS_PATH} repeats a submission ID", {"path": CREDITS_PATH}))
            if credited != outcomes(unaccepted) or any(credits[k] != unaccepted[k] for k in CREDIT_METADATA):
                found.append((
                    "negatives-register-mismatch",
                    f"{CREDITS_PATH} and {UNACCEPTED_PATH} disagree on submission IDs, statuses or capture metadata",
                    {"path": CREDITS_PATH},
                ))
    classes: dict[str, dict[str, Any]] = {}
    statuses: list[tuple[str, str, str]] = []  # (page, the status the data gives it, who gives it)
    if unaccepted is not None:
        rows, declared_classes = unaccepted["rows"], unaccepted["classes"]
        said.append(f"{UNACCEPTED_PATH} ({_count(len(rows), 'row', 'rows')} in {_count(len(declared_classes), 'class', 'classes')})")
        twice = _repeats(row["submission_id"].lower() for row in rows)
        if twice:
            found.append(("negatives-id-duplicate", f"{UNACCEPTED_PATH} lists a submission more than once: {_listed(twice)}", {"path": UNACCEPTED_PATH, "count": len(twice)}))
        twice = _repeats(c["id"] for c in declared_classes)
        if twice:
            found.append(("negatives-id-duplicate", f"{UNACCEPTED_PATH} declares a class more than once: {_listed(twice)}", {"path": UNACCEPTED_PATH, "count": len(twice)}))
        twice = _repeats(c["page"] for c in declared_classes if c["page"] is not None)
        if twice:
            found.append((
                "negatives-id-duplicate",
                f"{UNACCEPTED_PATH} gives more than one class the same page: {_listed(twice)}; each class with a page has its own",
                {"path": UNACCEPTED_PATH, "count": len(twice)},
            ))
        frontier = _read_json(FRONTIER_PATH, paths, read)
        if isinstance(frontier, dict) and str(frontier.get("schema", "")).startswith("yukon-commons-frontier/") and isinstance(frontier.get("accepted_submissions"), list):
            accepted = [str(x.get("submission_id", "")) for x in frontier["accepted_submissions"] if isinstance(x, dict)]
            both = sorted(set(_overlap((row["submission_id"] for row in rows), accepted)))
            if both:
                found.append((
                    "negatives-id-duplicate",
                    f"{UNACCEPTED_PATH} lists submissions that {FRONTIER_PATH} lists too, by the same ID or a beginning of it: "
                    f"{_listed(both)}; a submission is in one of the two files",
                    {"path": UNACCEPTED_PATH, "count": len(both)},
                ))
        for c in declared_classes:
            classes.setdefault(c["id"], c)
        held: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            held.setdefault(row["outcome_class"], []).append(row)
        for name in sorted(held):
            decided = [row["submission_id"] for row in held[name] if row["status"] not in UNDECIDED]
            if name not in classes:
                found.append((
                    "negatives-class-without-page",
                    f"{UNACCEPTED_PATH}: {len(held[name])} row(s) are in class {name!r}, which `classes` does not declare "
                    f"(first: {held[name][0]['submission_id']})",
                    {"path": UNACCEPTED_PATH, "count": len(held[name])},
                ))
            elif decided and classes[name]["page"] is None:
                found.append((
                    "negatives-class-without-page",
                    f"{UNACCEPTED_PATH}: class {name!r} has no page and holds {len(decided)} decided row(s) (first: {decided[0]}); "
                    "only rows that are still `received`, `validating` or in `review` may be in a class without a page",
                    {"path": UNACCEPTED_PATH, "count": len(decided)},
                ))
        for name, c in classes.items():
            count = len(held.get(name, []))
            if c["rows"] != count:
                found.append((
                    "negatives-class-count-mismatch",
                    f"{UNACCEPTED_PATH}: class {name!r} says `rows: {c['rows']}`, and {count} row(s) are in it",
                    {"path": UNACCEPTED_PATH, "expected": str(count), "actual": str(c["rows"])},
                ))
            if c["page"] is not None and c["page"] not in paths:
                found.append((
                    "negatives-path-missing",
                    f"{UNACCEPTED_PATH}: the page of class {name!r}, {c['page']}, is not a file of the edition",
                    {"path": UNACCEPTED_PATH},
                ))
            if c["page"] is not None:
                pending = [row["submission_id"] for row in held.get(name, []) if row["status"] in UNDECIDED]
                if pending:
                    found.append((
                        "negatives-undecided-on-page",
                        f"{UNACCEPTED_PATH}: class {name!r} has a page and holds {len(pending)} row(s) Yukon has not decided "
                        f"(first: {pending[0]}); a row that is still `received`, `validating` or in `review` is data only, in a class without a page",
                        {"path": UNACCEPTED_PATH, "count": len(pending)},
                    ))
                statuses.append((c["page"], c["status"], f"class {name!r} of {UNACCEPTED_PATH}"))
            if c["status"] == "refuted-negative":
                unsettled = [
                    row["submission_id"] for row in held.get(name, [])
                    if row["status"] not in UNDECIDED
                    and not (isinstance(row.get("official"), dict) and any(v is not None for v in row["official"].values()))
                ]
                if unsettled:
                    found.append((
                        "negatives-status-unsupported",
                        f"{UNACCEPTED_PATH}: class {name!r} is `refuted-negative`, and {len(unsettled)} of its rows carry no official "
                        f"value (first: {unsettled[0]}); a class is refuted only when the platform's outcome settles its claim, as a "
                        "verified score that did not beat the best settles the claim to beat it (docs/03 §4.3)",
                        {"path": UNACCEPTED_PATH, "count": len(unsettled)},
                    ))
        studies = sorted({row["case_study"] for row in rows if row.get("case_study") and row["case_study"] not in paths})
        if studies:
            found.append((
                "negatives-path-missing",
                f"{UNACCEPTED_PATH}: rows name case studies that are not files of the edition: {_listed(studies)}",
                {"path": UNACCEPTED_PATH, "count": len(studies)},
            ))
        pages = {c["page"]: name for name, c in classes.items() if c["page"] is not None}
        if index is not None:
            linked = markdown_links(index.decode("utf-8", "replace"), INDEX_PATH)
            missing = [f"{name} ({page})" for page, name in sorted(pages.items()) if page not in linked]
            if missing:
                found.append((
                    "negatives-index-missing-class",
                    f"{INDEX_PATH} does not link the page of every outcome class: {_listed(missing)}",
                    {"path": INDEX_PATH, "count": len(missing)},
                ))

    if register is not None:
        entries = register["negatives"]
        said.append(f"{REGISTER_PATH} ({_count(len(entries), 'entry', 'entries')})")
        twice = _repeats(e["id"] for e in entries)
        if twice:
            found.append(("negatives-id-duplicate", f"{REGISTER_PATH} has an entry `id` more than once: {_listed(twice)}", {"path": REGISTER_PATH, "count": len(twice)}))
        gone = sorted({e["page"] for e in entries if e["page"] not in paths})
        if gone:
            found.append((
                "negatives-path-missing",
                f"{REGISTER_PATH}: entries name pages that are not files of the edition: {_listed(gone)}",
                {"path": REGISTER_PATH, "count": len(gone)},
            ))
        named = {e["page"] for e in entries}
        unlisted = sorted(
            p for p in paths
            if p.startswith("negatives/") and p.endswith(".md") and p != INDEX_PATH and p not in named
        )
        if unlisted:
            found.append((
                "negatives-register-gap",
                f"{REGISTER_PATH} has no entry for these pages under negatives/: {_listed(unlisted)}",
                {"path": REGISTER_PATH, "count": len(unlisted)},
            ))
        leads = _read_json(LEADS_PATH, paths, read)
        if isinstance(leads, dict) and isinstance(leads.get("leads"), list):
            state = {x.get("id"): x.get("state") for x in leads["leads"] if isinstance(x, dict)}
            strays = [f"{e['id']}: {lead}" for e in entries for lead in e["leads"] if lead not in state]
            if strays:
                found.append((
                    "negatives-register-mismatch",
                    f"{REGISTER_PATH}: entries name leads that {LEADS_PATH} does not list: {_listed(strays)}",
                    {"path": REGISTER_PATH, "count": len(strays)},
                ))
            differ = [
                f"{e['id']} ({e['status']}; lead {lead} is {state[lead]})"
                for e in entries if e["kind"] == "lead-limit" for lead in e["leads"] if lead in state and state[lead] != e["status"]
            ]
            if differ:
                found.append((
                    "negatives-register-mismatch",
                    f"{REGISTER_PATH}: a limit inside a lead keeps the lead's state, and these entries give another: {_listed(differ)}",
                    {"path": REGISTER_PATH, "count": len(differ)},
                ))
        for e in entries:
            if e["kind"] not in ("outcome-class", "reported"):
                statuses.append((e["page"], e["status"], f"entry {e['id']!r} of {REGISTER_PATH}"))
        # A page that links a result reported elsewhere has that entry's status only when nothing else states it:
        # the index, a class page or a dead end of the hub's own may link one too.
        stated = {page for page, _status, _who in statuses} | {e["page"] for e in entries if e["kind"] == "outcome-class"}
        for e in entries:
            if e["kind"] == "reported" and e["page"] not in stated:
                statuses.append((e["page"], e["status"], f"entry {e['id']!r} of {REGISTER_PATH}"))
        if unaccepted is not None:
            by_class: dict[str, list[dict[str, Any]]] = {}
            for e in entries:
                if e["kind"] == "outcome-class":
                    by_class.setdefault(e["outcome_class"], []).append(e)
            twice = [f"{name} ({_count(len(found_for), 'entry', 'entries')})" for name, found_for in sorted(by_class.items()) if len(found_for) > 1]
            if twice:
                found.append(("negatives-id-duplicate", f"{REGISTER_PATH} has more than one entry for a class: {_listed(twice)}", {"path": REGISTER_PATH, "count": len(twice)}))
            absent = sorted(name for name, c in classes.items() if c["page"] is not None and name not in by_class)
            if absent:
                found.append((
                    "negatives-register-gap",
                    f"{REGISTER_PATH} has no `outcome-class` entry for these classes, which have a page: {_listed(absent)}",
                    {"path": REGISTER_PATH, "count": len(absent)},
                ))
            for name, found_for in sorted(by_class.items()):
                entry, c = found_for[0], classes.get(name)
                if c is None or c["page"] is None:
                    why = "does not declare it" if c is None else "gives it no page"
                    found.append((
                        "negatives-register-mismatch",
                        f"{REGISTER_PATH}: entry {entry['id']!r} is about class {name!r}, and {UNACCEPTED_PATH} {why}",
                        {"path": REGISTER_PATH},
                    ))
                    continue
                differ = [
                    f"{field} {entry[field]!r} where the class has {c[key]!r}"
                    for field, key in (("page", "page"), ("status", "status"), ("rows", "rows"))
                    if entry[field] != c[key]
                ]
                if differ:
                    found.append((
                        "negatives-register-mismatch",
                        f"{REGISTER_PATH}: entry {entry['id']!r} disagrees with class {name!r} of {UNACCEPTED_PATH}: {'; '.join(differ)}",
                        {"path": REGISTER_PATH},
                    ))

    # The status a page's frontmatter declares is signed into its annotation's tags, and an agent triages by it.
    seen: set[tuple[str, str]] = set()
    for page, wanted, who in statuses:
        if (page, wanted) in seen or page not in paths or page == INDEX_PATH:
            continue
        seen.add((page, wanted))
        raw = read(page)
        if raw is None:
            continue
        have = frontmatter_status(raw)
        if have != wanted and (have is not None or page.startswith("negatives/")):
            found.append((
                "negatives-page-status-mismatch",
                f"{page} has " + (f"`status: {have}`" if have is not None else "no `status`") + f" in its frontmatter, and {who} gives it {wanted!r}",
                {"path": page},
            ))
    if index is not None:
        said.append(INDEX_PATH)
    summary = (", ".join(said) or "nothing") + " checked"
    if other_schema:
        summary += "; not checked, since this guide does not read its schema: " + ", ".join(other_schema)
    if unread:
        summary += f"; not read, since the store does not hold it: {', '.join(unread)}"
    return found, summary


# --------------------------------------------------------------------- command line


def warn_missing_credits(paths: Iterable[str], previous: bool = False) -> None:
    """Preserve historical validation while making a new capture's missing credits visible."""
    paths = set(paths)
    if CREDITS_PATH not in paths and (previous or UNACCEPTED_PATH in paths):
        reason = "was present in the previous inventory and is now missing" if previous else "is absent"
        print(
            f"warning: {CREDITS_PATH} {reason}. For a new capture, add public submission credits "
            "and compare them with the listing before signing (docs/03 §4.3).",
            file=sys.stderr,
        )


def staged_paths(root: Path) -> list[str]:
    """The files of a staged tree, as relative paths, without hidden ones (as the builder reads it)."""
    out: list[str] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if rel.startswith(".") or "/." in rel:
            continue
        out.append(rel)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Check the negative results of a staged edition (docs/03 §4.3) before it is signed: the checks "
        "build_edition_staging.py runs, for a hub that builds its editions with its own generator."
    )
    ap.add_argument("--staging-dir", required=True, type=Path, help="the staged tree of the edition")
    args = ap.parse_args(argv)
    root = args.staging_dir
    if not root.is_dir():
        print(f"error: --staging-dir {root} is not a directory", file=sys.stderr)
        return 2
    paths = staged_paths(root)
    found, said = check(paths, lambda rel: (root / rel).read_bytes(), strict=True)
    if not found:
        warn_missing_credits(paths)
    for rule, message, _detail in found:
        print(f"validation error: {message} [{rule}]", file=sys.stderr)
    print(f"Negative results: {said}." if not found else f"Negative results: {len(found)} problem(s); sign nothing.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

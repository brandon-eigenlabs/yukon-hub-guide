#!/usr/bin/env python3
"""The data files of a Yukon Commons Hub edition, checked against their schemas (docs/03 §4).

Pure Python 3 standard library. Imported by build_edition_staging.py, which checks the staged data files,
and the inventory it is about to write, before anything is written, and by verify_hub_and_wiki.py, which
checks those of a signed edition. The schema reader is hub_negatives.schema_problems.

The files, each at its path in the edition and in the format of its schema in schemas/:

  * inventory.json (yukon-commons-inventory/1);
  * data/frontier.json (yukon-commons-frontier/1 or /2), data/submissions.json (yukon-commons-submissions/1 or /2),
    data/leads.json (yukon-commons-leads/1) and data/bibliography.json (yukon-commons-bibliography/1).

Each file declares its schema version in `schema` and is read against that version, formats included.
Each place a file breaks its schema is one finding, which gives the JSON path. A file that cannot be read as
JSON with unique keys is one finding: hub_inventory.load_json_unique reads it, and refuses `NaN` and `Infinity`,
which RFC 8259 does not allow. The two files of the negative results are hub_negatives.py's.

The guide asks for the four data files (docs/05 Steps 1 and 2), but no rule makes an edition without one
fail: a file the edition does not have is named in the summary, and gets no finding. The inventory is
always there: the builder writes it, and the auditor reads it before it gets here.

hub_negatives.not_integers is not run here. The schemas type the fields the guide keeps exact as integers
or decimal strings, and floats belong in `*_float64` display fields (docs/03 §6.3), such as `metrics_float64`
in data/frontier.json.

The auditor does not check a file whose `schema` is not one this guide reads at its path, and says so: an
edition signed before these checks may hold a file of another format there, and a signed edition cannot
change. The builder refuses one.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hub_inventory import INVENTORY_PATH, InventoryError, load_json_unique  # noqa: E402
from hub_negatives import SCHEMA_DIR, Finding, _short, schema_problems  # noqa: E402

FRONTIER_PATH = "data/frontier.json"
SUBMISSIONS_PATH = "data/submissions.json"
LEADS_PATH = "data/leads.json"
BIBLIOGRAPHY_PATH = "data/bibliography.json"
DATA_PATHS = (FRONTIER_PATH, SUBMISSIONS_PATH, LEADS_PATH, BIBLIOGRAPHY_PATH)
# The schema file for each `schema` value a file may declare at its path. As for the negative results
# (hub_negatives.SCHEMAS), a published version is never tightened: a change that would refuse a file it
# accepts gets a new version and a new file, added here, so that a signed edition is always read against
# the version it declares.
SCHEMAS = {
    INVENTORY_PATH: {"yukon-commons-inventory/1": "inventory.schema.json"},
    FRONTIER_PATH: {
        "yukon-commons-frontier/1": "frontier.schema.json",
        "yukon-commons-frontier/2": "frontier-v2.schema.json",
    },
    SUBMISSIONS_PATH: {
        "yukon-commons-submissions/1": "submissions.schema.json",
        "yukon-commons-submissions/2": "submissions-v2.schema.json",
    },
    LEADS_PATH: {"yukon-commons-leads/1": "leads.schema.json"},
    BIBLIOGRAPHY_PATH: {"yukon-commons-bibliography/1": "bibliography.schema.json"},
}
ROW_RE = re.compile(r"^\$\.files\[([0-9]+)\]")


def load_schema(path: str, declared: str) -> dict[str, Any]:
    """The guide's schema for the file at `path`, in the version `declared` names."""
    return json.loads((SCHEMA_DIR / SCHEMAS[path][declared]).read_text(encoding="utf-8"))


def _row_of(problem: str, doc: dict[str, Any]) -> str:
    """An inventory problem inside a row, with that row's whole path: the builder reports it before the inventory
    exists. schema_problems shortens a long value, so a problem with the path itself gets it back whole."""
    m = ROW_RE.match(problem)
    rows = doc.get("files")
    if m is None or not isinstance(rows, list) or int(m.group(1)) >= len(rows):
        return problem
    row = rows[int(m.group(1))]
    if not (isinstance(row, dict) and isinstance(row.get("path"), str)):
        return problem
    path, shortened = json.dumps(row["path"], ensure_ascii=False), f"{m.group(0)}.path: {_short(row['path'])} "
    if problem.startswith(shortened):
        return f"{m.group(0)}.path: {path} {problem[len(shortened):]}"
    return problem if path in problem else f"{problem} (the row of {path})"


def _track_problems(doc: dict[str, Any]) -> list[str]:
    """Check relationships inside an already well-typed /2 frontier."""
    problems = []
    tracks = {}
    benchmarks = set()
    modes = set()
    for pos, track in enumerate(doc["tracks"]):
        name, benchmark = track["name"], track["benchmark_id"]
        if name in tracks:
            problems.append(f"$.tracks[{pos}].name: repeated track")
        if benchmark in benchmarks:
            problems.append(f"$.tracks[{pos}].benchmark_id: repeated benchmark")
        tracks[name] = benchmark
        benchmarks.add(benchmark)
        modes.add("pareto" if track["direction"] == "pareto" else "scalar")
    expected = "mixed" if len(modes) > 1 else next(iter(modes))
    if doc["mode"] != expected:
        problems.append(f"$.mode: the track directions require {expected!r}")
    seen = set()
    for pos, row in enumerate(doc["accepted_submissions"]):
        if tracks.get(row["track"]) != row["benchmark_id"]:
            problems.append(f"$.accepted_submissions[{pos}]: unknown track and benchmark pair")
        if row["submission_id"] in seen:
            problems.append(f"$.accepted_submissions[{pos}].submission_id: repeated submission")
        seen.add(row["submission_id"])
    return problems


def file_findings(path: str, raw: bytes, strict: bool = False) -> tuple[list[Finding], str | None]:
    """The findings about the file at `path`, one of SCHEMAS, whose bytes are `raw`.

    The second item says what the file declares when this guide does not read that at its path, and is None
    otherwise. Without `strict` (the auditor), such a file gets no finding; with it (the builder), it gets one.
    A file that cannot be read gets one `data-json-invalid` finding: hub_inventory.load_json_unique raises
    InventoryError for whatever it cannot read, and RecursionError for nesting deeper than Python follows.
    """
    try:
        doc = load_json_unique(raw, path)
    except InventoryError as exc:
        return [("data-json-invalid", str(exc), {"path": path})], None
    except RecursionError:
        return [("data-json-invalid", f"{path} is nested too deeply to be read as JSON", {"path": path})], None
    declared = doc.get("schema") if isinstance(doc, dict) else None
    if not (isinstance(declared, str) and declared in SCHEMAS[path]):
        said = "no `schema`" if declared is None else f"the schema {_short(declared)}"
        if not strict:
            return [], said
        return [(
            "data-schema-unknown",
            f"{path} declares {said}; at this path this guide reads {', '.join(sorted(SCHEMAS[path]))} "
            "(docs/03 §4), whatever builds the edition",
            {"path": path},
        )], said
    try:
        problems = schema_problems(load_schema(path, declared), doc)
        if not problems and declared == "yukon-commons-frontier/2":
            problems = _track_problems(doc)
        if not problems and declared == "yukon-commons-submissions/2":
            seen = set()
            for pos, row in enumerate(doc["nodes"]):
                if row["id"] in seen:
                    problems.append(f"$.nodes[{pos}].id: repeated submission")
                seen.add(row["id"])
    except RecursionError:
        return [("data-json-invalid", f"{path} is nested too deeply to be checked", {"path": path})], None
    if path == INVENTORY_PATH:
        problems = [_row_of(problem, doc) for problem in problems]
    return [
        ("data-schema-invalid", f"{path} does not match schemas/{SCHEMAS[path][declared]}: {problem}", {"path": path})
        for problem in problems
    ], None


def check(paths: Iterable[str], read: Callable[[str], bytes | None], strict: bool = False) -> tuple[list[Finding], str]:
    """Check the files of SCHEMAS that an edition holds. Returns (findings, what was checked).

    `paths` are the edition's files: the inventory's paths (and inventory.json, for the auditor), or the staged
    tree's. `read(path)` returns a file's bytes, or None when they cannot be had (the auditor reports a file the
    store does not hold on its own). Each finding is (rule, message, detail), where `detail` holds `path`, the
    file the finding is about. With `strict` (the builder), a file whose `schema` this guide does not read at
    its path is a finding; without it (the auditor), that file is not checked.
    """
    paths = set(paths)
    found: list[Finding] = []
    checked: list[str] = []
    absent: list[str] = []
    other: list[str] = []
    unparsed: list[str] = []
    unread: list[str] = []
    for path in SCHEMAS:
        if path not in paths:
            if path in DATA_PATHS:
                absent.append(path)
            continue
        raw = read(path)
        if raw is None:
            unread.append(path)
            continue
        here, declared = file_findings(path, raw, strict)
        found += here
        if declared is not None:
            other.append(f"{path} ({declared})")
        elif any(rule == "data-json-invalid" for rule, _message, _detail in here):
            unparsed.append(path)
        else:
            checked.append(path)
    said: list[str] = []
    if checked:
        said.append(f"{', '.join(checked)} checked against {'its schema' if len(checked) == 1 else 'their schemas'}")
    if absent:
        said.append(f"not in the edition: {', '.join(absent)}")
    if other:
        said.append(f"not checked, since this guide does not read {'its schema' if len(other) == 1 else 'their schemas'}: {', '.join(other)}")
    if unparsed:
        said.append(f"not checked, since {'it cannot' if len(unparsed) == 1 else 'they cannot'} be read as JSON: {', '.join(unparsed)}")
    if unread:
        said.append(f"not read, since the store does not hold {'it' if len(unread) == 1 else 'them'}: {', '.join(unread)}")
    return found, "; ".join(said)

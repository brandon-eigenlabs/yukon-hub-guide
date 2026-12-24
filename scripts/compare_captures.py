#!/usr/bin/env python3
"""Compare two private, complete Yukon CLI listings of one track. Read only.

Require the benchmark/submissions envelope. Match rows by ID, ignoring object
key order and outer row order only. Print aggregate counts, never input text.
This is a change detector, not a completeness, authorization or schema check.
"""
import os
import json
import sys
from pathlib import Path
from typing import NamedTuple


class Number(NamedTuple):
    # Retain the JSON spelling even above 2**53. A number cannot compare
    # equal to a quoted score, a Boolean or an ordinary JSON array.
    token: str


def unique(pairs):
    obj = {}
    for name, value in pairs:
        if name in obj:
            raise ValueError("duplicate field")
        obj[name] = value
    return obj


def invalid_number(_):
    raise ValueError("non-JSON number")


def text(obj, key):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError("missing identifier or status")
    return value


def check_depth(value, level=1):
    # Python versions differ on nesting accepted by the JSON decoder.
    # Bound container comparisons independently of the parser.
    if isinstance(value, (dict, list)):
        if level > 64:
            raise ValueError("listing nested too deeply")
        for child in value.values() if isinstance(value, dict) else value:
            check_depth(child, level + 1)


def load(path):
    data = json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=unique,
        parse_float=Number,
        parse_int=Number,
        parse_constant=invalid_number,
    )
    if not isinstance(data, dict) or set(data) != {"benchmark", "submissions"}:
        raise ValueError("unexpected listing envelope")
    check_depth(data)
    benchmark = data["benchmark"]
    if not isinstance(benchmark, dict) or not isinstance(data["submissions"], list):
        raise ValueError("invalid listing")
    track = text(benchmark, "id")
    text(benchmark, "name")
    text(benchmark, "status")
    rows = {}
    for row in data["submissions"]:
        if not isinstance(row, dict) or text(row, "benchmarkId") != track:
            raise ValueError("wrong track")
        key = text(row, "id")
        text(row, "status")
        if key in rows:
            raise ValueError("duplicate submission ID")
        rows[key] = row
    return benchmark, rows


def compare(before, after):
    if not before.is_file() or not after.is_file() or before.samefile(after):
        raise ValueError("supply two distinct regular files")
    old, left = load(before)
    new, right = load(after)
    if old["id"] != new["id"]:
        raise ValueError("different tracks")
    return {
        "before_count": len(left),
        "after_count": len(right),
        "benchmark_changed": old != new,
        "added": len(right.keys() - left.keys()),
        "removed": len(left.keys() - right.keys()),
        "changed": sum(left[key] != right[key] for key in left.keys() & right.keys()),
    }


def main(argv=None):
    # No option parser. Even help and stray arguments must never signal a match
    # or echo a private path. Only a complete result can return zero or one.
    try:
        args = sys.argv[1:] if argv is None else argv
        if len(args) != 3 or args[0] != "--":
            raise ValueError("invalid arguments")
        before, after = map(Path, args[1:])
        if not before.is_absolute() or not after.is_absolute():
            raise ValueError("use absolute paths")
        result = compare(before, after)
        changed = any(result[k] for k in ("benchmark_changed", "added", "removed", "changed"))
        line = (json.dumps(result, sort_keys=True) + "\n").encode("ascii")
        if os.write(1, line) != len(line):
            raise OSError("incomplete output")
        return int(changed)
    except Exception:
        # One privacy boundary for argument, decoding, file and output errors.
        # A traceback or exception message can contain a private file name.
        try:
            os.write(2, b"Cannot compare. Use -- and two distinct absolute listing paths. Check inputs and output.\n")
        except OSError:
            pass
        return 2


if __name__ == "__main__":
    sys.exit(main())

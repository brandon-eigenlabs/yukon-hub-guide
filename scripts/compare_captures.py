#!/usr/bin/env python3
"""Compare two private, complete Yukon CLI listings of one track. Read only.

Require the benchmark/submissions envelope. Match rows by ID, ignoring object
key order and outer row order only. Print aggregate counts, never input text.
This is a change detector, not a completeness, authorization or schema check.
"""
import argparse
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
        "benchmark_changed": old != new,
        "added": len(right.keys() - left.keys()),
        "removed": len(left.keys() - right.keys()),
        "changed": sum(left[key] != right[key] for key in left.keys() & right.keys()),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args(argv)
    try:
        result = compare(args.before, args.after)
    except (OSError, ValueError, RecursionError, OverflowError):
        print("Cannot compare. Check distinct readable files, JSON, track and IDs.", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return int(any(result.values()))


if __name__ == "__main__":
    sys.exit(main())

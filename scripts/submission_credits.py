#!/usr/bin/env python3
"""Prepare or compare public outcome credits using the same capture as data/unaccepted.json.

Input listings are private. Select only the in-scope public submissions before running this tool.
The caller confirms the environment, capture date and any requested omissions. This cannot infer
that a field was public, or identify a person behind an account.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable

import hub_negatives as hn
from hub_inventory import InventoryError, load_json_unique


def _validate(doc: Any, path: str) -> None:
    if hn.schema_problems(hn.load_schema(path), doc) or hn.not_integers(doc):
        raise ValueError(f"invalid {path} data, inspect the capture privately")


def project(unaccepted: dict, listings: Iterable[dict]) -> dict:
    """Use only explicit listing fields. Never guess a credit from free text or a partial ID."""
    _validate(unaccepted, hn.UNACCEPTED_PATH)
    by_id: dict[str, dict] = {}
    for listing in listings:
        if not isinstance(listing, dict) or not isinstance(listing.get("submissions"), list):
            raise ValueError("expected a Yukon listing with a submissions array")
        for item in listing["submissions"]:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                raise ValueError("listing row has no submission ID")
            key = item["id"].lower()
            if key in by_id:
                raise ValueError("duplicate listing ID")
            by_id[key] = item

    credits = []
    for outcome in unaccepted["rows"]:
        uid = outcome["submission_id"]
        original = by_id.pop(uid.lower(), None)
        if original is None or original.get("status") != outcome["status"]:
            raise ValueError("missing or repeated submission ID, or different status")
        if outcome.get("benchmark_id") is not None and outcome["benchmark_id"] != original.get("benchmarkId"):
            raise ValueError("different benchmark ID")
        if "solverUsername" not in original or "coauthors" not in original:
            raise ValueError("missing public credit fields, check the listing format")
        credits.append({
            "submission_id": uid, "status": outcome["status"],
            "submitted_by": original["solverUsername"], "coauthors": original["coauthors"],
        })
    if any(row.get("status") != "accepted" for row in by_id.values()):
        raise ValueError("an in-scope unaccepted submission is missing from the outcome data")
    doc = {
        "schema": "yukon-commons-submission-credits/1",
        **{key: unaccepted[key] for key in hn.CREDIT_METADATA},
        "source": hn.load_schema(hn.CREDITS_PATH)["properties"]["source"]["const"],
        "rows": credits,
    }
    _validate(doc, hn.CREDITS_PATH)
    return doc


def _keyed(doc: dict) -> dict:
    """Keep metadata, spelling and coauthor order. Only row order and UUID case can vary."""
    by_id = {}
    for row in doc["rows"]:
        uid = row["submission_id"].lower()
        if uid in by_id:
            raise ValueError("duplicate submission ID in credits")
        by_id[uid] = {**row, "submission_id": uid}
    return {**doc, "rows": by_id}


def render(doc: dict) -> str:
    metadata = json.dumps({k: v for k, v in doc.items() if k != "rows"}, indent=2)
    rows = ",\n".join("    " + json.dumps(row) for row in doc["rows"])
    return metadata[:-2] + ',\n  "rows": [\n' + rows + "\n  ]\n}\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unaccepted", type=Path, required=True, help="staged data/unaccepted.json")
    parser.add_argument("--listing", type=Path, action="append", required=True, help="private public-field export, repeat for each track")
    parser.add_argument("--check", type=Path, help="compare with a prepared file instead of printing JSON")
    args = parser.parse_args()
    try:
        inputs = (load_json_unique(path.read_bytes(), "listing") for path in args.listing)
        doc = project(load_json_unique(args.unaccepted.read_bytes(), "outcomes"), inputs)
        if args.check:
            actual = load_json_unique(args.check.read_bytes(), "credits")
            _validate(actual, hn.CREDITS_PATH)
            if _keyed(actual) != _keyed(doc):
                print("submission credits differ from the supplied capture", file=sys.stderr)
                return 1
        else:
            sys.stdout.write(render(doc))
    except (InventoryError, OSError, RecursionError):
        print("cannot read or parse a unique-key JSON input or write credits", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"cannot prepare submission credits: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

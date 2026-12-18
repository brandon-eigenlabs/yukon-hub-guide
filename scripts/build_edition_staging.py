#!/usr/bin/env python3
"""Compile a staged Yukon Commons Hub wiki directory into signed-ready rc-store/1 drafts.

Pure Python 3 standard library (no external dependencies).

Validates:
  - Relative Markdown links resolve inside --staging-dir.
  - JSON/JSON-LD files contain no integers outside I-JSON bounds (|n| <= 2^53 - 1).
  - JSON-LD files do not hardcode mutable github.com/.../blob/wiki @id URLs.

Generates inside --staging-dir:
  - data/semantic-graph.jsonld (with portable urn:rc:sha256:<hex> @ids)
  - inventory.json (mapping every other reading file path to sha256, role, type, licence)

Emits into --out-drafts:
  - edition.json (curated collection edition draft listing inventory.json + all files)
  - describes/*.json (signed-ready describes drafts using RFC 8288 "url"/"content"/"resource")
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
from pathlib import Path
from typing import Any

MAX_SAFE_INT = 9007199254740991  # 2^53 - 1 (I-JSON / RFC 7493)
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
GITHUB_WIKI_ID_RE = re.compile(r"https?://github\.com/[^/]+/[^/]+/blob/wiki")
MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(([^)]+)\)")
YUKON_REL_NS = "https://w3id.org/research-commons/yukon/rel/"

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


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse restricted YAML frontmatter without external dependencies."""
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
            i += 1
            continue

        if ":" in raw:
            key, val = raw.split(":", 1)
            key = key.strip()
            val = val.strip()
            current_key = key
            if val == "":
                meta[key] = []
            elif val.startswith("[") and val.endswith("]"):
                meta[key] = parse_inline_list(val)
            else:
                meta[key] = strip_quotes(val)
        i += 1

    return meta, body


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


def build_semantic_graph(
    challenge: str,
    collection: str,
    tag: str,
    captured_at: str,
    file_records: list[dict[str, Any]],
    frontmatters: dict[str, dict[str, Any]],
    licence: str = "CC0-1.0",
) -> dict[str, Any]:
    path_to_digest = {r["path"]: r["content"] for r in file_records}
    slug_to_digest: dict[str, str] = {}
    for r in file_records:
        fm = frontmatters.get(r["path"], {})
        slug = fm.get("id") or Path(r["path"]).stem
        slug_to_digest[str(slug)] = r["content"]

    graph_nodes: list[dict[str, Any]] = []
    for r in file_records:
        path = r["path"]
        digest = r["content"]
        fm = frontmatters.get(path, {})
        node: dict[str, Any] = {
            "@id": f"urn:rc:{digest}",
            "@type": "skos:Concept" if r["role"] == "concept" else "schema:DigitalDocument",
            "dct:title": r["title"],
            "rc:path": path,
            "rc:role": r["role"],
            "rc:mediaType": r["media_type"],
            "dct:license": r["licence"],
            "rc:challenge": challenge,
        }
        if fm.get("status"):
            node["rc:status"] = fm["status"]

        cites = fm.get("cites")
        if isinstance(cites, list) and cites:
            cite_refs = []
            for ck in cites:
                target_digest = path_to_digest.get(f"papers/{ck}.md") or slug_to_digest.get(str(ck))
                if target_digest:
                    cite_refs.append({"@id": f"urn:rc:{target_digest}"})
                else:
                    cite_refs.append({"@id": f"urn:rc:yukon:{challenge}:paper:{ck}"})
            node["yukon:cites"] = cite_refs

        subs = fm.get("submissions")
        if isinstance(subs, list) and subs:
            sub_refs = []
            for sid in subs:
                short = str(sid)[:8]
                target_digest = path_to_digest.get(f"submissions/{short}.md") or slug_to_digest.get(str(sid))
                if target_digest:
                    sub_refs.append({"@id": f"urn:rc:{target_digest}"})
                else:
                    sub_refs.append({"@id": f"urn:rc:yukon:{challenge}:submission:{sid}"})
            node["prov:wasDerivedFrom"] = sub_refs

        rels = fm.get("relations")
        if isinstance(rels, list) and rels:
            typed_edges: list[dict[str, str]] = []
            for edge in rels:
                if not isinstance(edge, dict):
                    continue
                rel_name = str(edge.get("rel", "related")).strip()
                target = str(edge.get("target", "")).strip()
                if not target:
                    continue
                target_digest = path_to_digest.get(target) or slug_to_digest.get(target)
                target_iri = f"urn:rc:{target_digest}" if target_digest else f"urn:rc:yukon:{challenge}:ref:{target}"
                rel_uri = f"{YUKON_REL_NS}{rel_name}" if rel_name in TYPED_RELATIONS else rel_name
                typed_edges.append({"rel": rel_uri, "target": target_iri})
            if typed_edges:
                node["rc:relations"] = typed_edges

        graph_nodes.append(node)

    return {
        "@context": {
            "schema": "https://schema.org/",
            "dct": "http://purl.org/dc/terms/",
            "skos": "http://www.w3.org/2004/02/skos/core#",
            "prov": "http://www.w3.org/ns/prov#",
            "rc": "https://w3id.org/research-commons/vocab#",
            "yukon": YUKON_REL_NS,
        },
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


def build_describes_drafts(
    challenge: str,
    collection: str,
    inventory_digest: str,
    all_records: list[dict[str, Any]],
    frontmatters: dict[str, dict[str, Any]],
) -> list[tuple[str, dict[str, Any]]]:
    path_to_digest = {r["path"]: r["content"] for r in all_records}
    slug_to_digest = {
        str(frontmatters.get(r["path"], {}).get("id") or Path(r["path"]).stem): r["content"]
        for r in all_records
    }
    commons_digest = path_to_digest.get("COMMONS.md")
    bib_paths = ["data/bibliography.json", "data/bibliography.bib", "data/bibliography.csl.json"]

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

        if path in bib_paths:
            for alt in bib_paths:
                if alt != path and alt in path_to_digest:
                    links.append({"rel": "alternate", "content": path_to_digest[alt]})

        cites = fm.get("cites")
        if isinstance(cites, list):
            for ck in cites:
                td = path_to_digest.get(f"papers/{ck}.md") or slug_to_digest.get(str(ck))
                if td and td != digest:
                    links.append({"rel": f"{YUKON_REL_NS}cites", "content": td})

        subs = fm.get("submissions")
        if isinstance(subs, list):
            for sid in subs:
                short = str(sid)[:8]
                td = path_to_digest.get(f"submissions/{short}.md") or slug_to_digest.get(str(sid))
                if td and td != digest:
                    links.append({"rel": f"{YUKON_REL_NS}derives-from", "content": td})

        rels = fm.get("relations")
        if isinstance(rels, list):
            for edge in rels:
                if not isinstance(edge, dict):
                    continue
                rel_name = str(edge.get("rel", "related")).strip()
                target = str(edge.get("target", "")).strip()
                if not target:
                    continue
                rel_val = f"{YUKON_REL_NS}{rel_name}" if rel_name in TYPED_RELATIONS else rel_name
                if target.startswith(("http://", "https://")):
                    # Wire schema internal/wire/schema.go:405 uses "url" (never "href")
                    links.append({"rel": rel_val, "url": target})
                else:
                    td = path_to_digest.get(target) or slug_to_digest.get(target)
                    if td and td != digest:
                        links.append({"rel": rel_val, "content": td})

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
    prev_inv_digest: str | None = None
    if args.prev_inventory is not None:
        raw_prev = args.prev_inventory.read_bytes()
        prev_inv_digest = sha256_bytes(raw_prev)
        prev_obj = json.loads(raw_prev.decode("utf-8"))
        for entry in prev_obj.get("files", []):
            prev_map[entry["path"]] = entry["content"]

    errors: list[str] = []
    # Validate any pre-existing semantic-graph.jsonld too before overwriting
    existing_graph = staging_dir / "data" / "semantic-graph.jsonld"
    if existing_graph.is_file():
        try:
            g_obj = json.loads(existing_graph.read_text(encoding="utf-8"))
            check_ijson_bounds(g_obj, "data/semantic-graph.jsonld", errors)
        except json.JSONDecodeError as exc:
            errors.append(f"data/semantic-graph.jsonld: invalid JSON ({exc})")

    rel_paths = collect_staged_files(staging_dir)
    if not rel_paths:
        print(f"error: no files found in staging directory {staging_dir}", file=sys.stderr)
        return 1

    frontmatters: dict[str, dict[str, Any]] = {}
    file_records: list[dict[str, Any]] = []

    for rel in rel_paths:
        full = staging_dir / rel
        raw = full.read_bytes()
        fm: dict[str, Any] = {}
        body = ""
        if rel.endswith(".md"):
            text = raw.decode("utf-8")
            fm, body = parse_frontmatter(text)
            frontmatters[rel] = fm
            validate_markdown_links(staging_dir, rel, body, errors)
        elif rel.endswith((".json", ".jsonld")):
            try:
                parsed = json.loads(raw.decode("utf-8"))
                check_ijson_bounds(parsed, rel, errors)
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
    )
    emitted_describes: list[str] = []
    idx = 1
    for path, draft in all_describes:
        if path not in changed_paths:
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
    print(
        f"Edition statement: at least {estimated_bytes} of {SIGNED_STRING_LIMIT} bytes for a bare-key signer "
        "(one more byte per extra digit of the signer's sequence number). "
        "publish-commands.sh confirms the exact size with a dry run before signing."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

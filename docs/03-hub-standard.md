# 03 — The Yukon Commons Hub Standard

This specification defines the canonical naming, Git layout, directory structure, schemas, disclosures, and graph conventions for turning any [Yukon](https://www.yukon.org) competition into a Research Commons (`rc-store/1`) Hub.

---

## 1. Repository Naming, Scope, and GitHub Topics

- **Repository Name:** Always **`<challenge-slug>-commons-hub`** (always include the `-commons-hub` suffix; e.g., `shrincspl-us-commons-hub`, `hermite-svp-commons-hub`, `consensus-fast-commons-hub`).
- **Multi-Track Scope:** Create **one hub per Yukon challenge**, even for schema-v2 multi-track (`<setter>/<challenge>/<track>`) and schema-v3 indexed (`dim-2..1024`) challenges. Record track scope inside `COMMONS.md` and per-row in `data/frontier.json` / `data/submissions.json`. Only use `<challenge>-<track>-commons-hub` if a single track is permanently curated as an independent project.
- **GitHub Topics:**
  - Always set **`research-commons-hub`** (used by `github.com/topics/research-commons-hub` to discover hubs) and **`yukon`**.
  - Add 3–5 domain/toolchain topics (e.g., `lean4`, `riscv`, `reed-solomon`, `byzantine-agreement`, `lattice-cryptography`).

---

## 2. Two-Branch Architecture & Paired Annotated Tags

Because `rc-store/1` stores content under extensionless `blobs/sha256/<64-hex>` paths (which GitHub does not render as Markdown or Mermaid) and `hub check` forbids extra data paths on the store branch (H-31/H-32), every Yukon Commons Hub maintains **two strictly separated branches**:

| Branch | Role | Contents & Rules |
|---|---|---|
| **Store branch** (`next` during `1.0.0-rc.x`; `main` once `commons v1.0.0` releases) | Canonical, signed `rc-store/1` data hub | Initialized from one clean baseline commit using [`templates/hub-control-plane/`](../templates/hub-control-plane/) (do not inherit upstream template dev history). Holds ONLY `rc-store`, `hub-policy.json`, `.gitattributes`, `.gitignore`, `.github/`, `docs/ISSUE-AND-PR-PROCESS.md`, `README.md`, `blobs/sha256/*`, and `statements/*/*`. Data commits and control-plane commits are strictly separated (H-32). |
| **`wiki` branch** (orphan branch) | Human-browsable rendered mirror | 100% **byte-identical** projection of the current edition's endorsed blobs at the exact paths declared in `inventory.json` (plus `inventory.json` itself). Zero unsigned or extra files. Rendered deterministically with [`scripts/render_wiki_tree.py`](../scripts/render_wiki_tree.py) and checked with [`scripts/verify_hub_and_wiki.py`](../scripts/verify_hub_and_wiki.py). |

### Paired Annotated Edition Tags

For every published collection edition (`001`, `002`, …), create two **annotated** Git tags:
- **`edition-NNN`** pointing to the store-branch data commit containing the edition approval.
- **`wiki-NNN`** pointing to the corresponding byte-identical commit on the orphan `wiki` branch.

Use this exact machine-readable stanza in **both** tag messages so historical edition verification works offline in a 10-line shell script (and sidesteps [`research-commons#325`](https://github.com/research-common/research-commons/issues/325)):

```text
<Challenge Title> Commons Hub, edition NNN (captured YYYY-MM-DDTHH:MM:SSZ)

Collection <64-hex-genesis-id>
Edition <64-hex-edition-id>
Approval <64-hex-edition-statement-id>
Inventory sha256:<64-hex-inventory-digest>
Store <40-hex-store-commit>
Reader <40-hex-wiki-commit>
```

---

## 3. Control Plane & `hub-policy.json` Defaults

Copy all files from [`templates/hub-control-plane/`](../templates/hub-control-plane/) into the store branch's initial baseline commit:

- **`.gitattributes` (Mandatory):**
  ```gitattributes
  blobs/**       binary
  statements/**  -text -merge
  rc-store       -text
  ```
- **`.gitignore` (Mandatory):** Ignore `/journal/`, `/quarantine/`, `/retained/`, `/tmp/`, `/cache/`, `/local/`, `*.key`, `*.pem`, `.env`, `.env.*`, `.DS_Store`.
- **`hub-policy.json` (Explicit Limits, Never `{}`):**
  ```json
  {
    "blobs": "stored",
    "limits": {
      "blob_bytes": 16777216
    },
    "not_served": [],
    "policy": "rc-hub-policy/1",
    "selection": {
      "refuse_incomplete": true
    },
    "series": {
      "refuse_premature_freeze": true
    }
  }
  ```
  16 MiB comfortably fits large multi-track Pareto frontier snapshots while staying well below GitHub's 100 MiB file ceiling ([`#321`](https://github.com/research-common/research-commons/issues/321)).
- **`.github/workflows/hub-check.yml` (Hardened):**
  - Triggers on both `pull_request_target` and `push` for `branches: [main, next]`.
  - Pins `TOOL_REF` (`60eab7694d0139f4589a48de874fce1e8c75d974` for `1.0.0-rc.1` `next`) and all GitHub Actions by full 40-char SHA, with `persist-credentials: false` and `cache: false`.
  - Fails closed (`exit 2`) if `$BASE` is non-zero and unreachable (blocking force-push `Audit`-mode downgrades, [`#318`](https://github.com/research-common/research-commons/issues/318)).
  - Parses `commons hub check ... --json` (`internal/cli/gatereport.go`) and fails CI if `.objects[].labels[]` contains `unreferenced`, `FORK`, or `detached`, or if any `rc/2` `.actor.state` is `denied` or `unknown`.

---

## 4. Canonical `wiki` Tree Layout & Frontmatter

Every blob on the `wiki` branch follows an **atomic one-blob-per-entity layout** so unchanged papers, concepts, and submission notes keep stable SHA-256 digests across editions:

```text
README.md                            # Wiki front door: headline metrics, quick calculation/hook, navigation
COMMONS.md                           # 1.0 COMMONS-TEMPLATE.md contract: R1–R14 rubric, evidence boundaries, R13 recovery
inventory.json                       # Signed path <-> sha256 <-> role <-> type <-> licence manifest (schema: inventory.schema.json)
overview/
  00-contract-and-thresholds.md      # Benchmark contract, resource ceilings, exact threshold math, Mermaid concept map
  01-frontier-chronicle.md           # Narrative evolution of algorithmic eras and milestone jumps
data/
  bibliography.json                  # Canonical annotated bibliography + theorem/Lean locators + transfer status
  bibliography.bib                   # BibTeX export (linked via rel="alternate")
  bibliography.csl.json              # CSL-JSON export (linked via rel="alternate")
  frontier.json                      # Accepted/promoted Yukon standings (scalar or multi-track Pareto; exact decimal strings)
  submissions.json                   # Submission provenance DAG (verified Yukon dependencies vs editorial links)
  leads.json                         # Structured open hypotheses, proof/test obligations, and stop criteria
  semantic-graph.jsonld              # Portable JSON-LD graph minted with urn:rc:sha256:<hex> @ids
concepts/<slug>.md                   # Atomic concept pages (1 concept per blob)
papers/<citekey>.md                  # Atomic primary-source notes (exact theorem locators + what transfers vs breaks)
submissions/<id8>.md                 # Atomic case studies for milestone, Pareto-optimal, or instructive submissions
leads/<slug>.md                      # Atomic hypotheses with concrete tests and stop criteria
negatives/<slug>.md                  # Quantified negative results, measured regressions, and counterexamples
```

*(Optional directories like `experiments/<slug>.md` + `data/<exp>.json` are allowed for isolating synthetic micro-models as in `consensus-fast` and use `role: "report"` / `"dataset"`.)*

### Standard YAML Frontmatter for Atomic Wiki Pages

Every `.md` file under `overview/`, `concepts/`, `papers/`, `submissions/`, `leads/`, and `negatives/` should begin with this restricted YAML frontmatter (parsed cleanly by [`scripts/build_edition_staging.py`](../scripts/build_edition_staging.py) with zero external dependencies):

```yaml
---
id: wots-plus-c-grinding
title: "Zero-Checksum WOTS+C Grinding and Cycle Budgets"
role: concept
status: verified
licence: CC-BY-4.0
cites: [huelsing2022sphincsplusc, ren2026bgscc]
submissions: [35dcd5a9-0000-0000-0000-000000000000]
relations:
  - { rel: bounds, target: overview/00-contract-and-thresholds.md }
---
```

Allowed `status` values: `verified`, `active-lead`, `proof-obligation`, `refuted-negative`, `unaccepted-lead`, `meta`.

---

## 5. Controlled `edition` `member.role` Vocabulary & `inventory.json`

Keep **`member.role`** semantic and let the signed **`inventory.json`** blob supply the bijective `path ↔ sha256` mapping:

| `member.role` | Path Pattern(s) | `authored.type` | Default `media_type` | Default `licence` |
|---|---|---|---|---|
| `contract` | `COMMONS.md` | `report` | `text/markdown` | `CC-BY-4.0` |
| `inventory` | `inventory.json` | `dataset` | `application/json` | `CC0-1.0` |
| `guide` | `README.md`, `*/README.md` | `synthesis` | `text/markdown` | `CC-BY-4.0` |
| `overview` | `overview/*.md` | `synthesis` | `text/markdown` | `CC-BY-4.0` |
| `bibliography` | `data/bibliography.{json,bib,csl.json}` | `dataset` | `application/json`, `application/x-bibtex`, `application/vnd.citationstyles.csl+json` | `CC0-1.0` |
| `frontier-data` | `data/frontier.json` (and optional `.csv`) | `dataset` | `application/json` (`text/csv`) | `CC0-1.0` |
| `lineage-data` | `data/submissions.json` | `dataset` | `application/json` | `CC0-1.0` |
| `leads-data` | `data/leads.json` | `dataset` | `application/json` | `CC0-1.0` |
| `semantic-graph` | `data/semantic-graph.jsonld` | `dataset` | `application/ld+json` | `CC0-1.0` |
| `concept` | `concepts/*.md` | `synthesis` | `text/markdown` | `CC-BY-4.0` |
| `paper-note` | `papers/*.md` | `synthesis` | `text/markdown` | `CC-BY-4.0` |
| `submission-note` | `submissions/*.md` | `synthesis` | `text/markdown` | `CC-BY-4.0` |
| `lead` | `leads/*.md` | `synthesis` | `text/markdown` | `CC-BY-4.0` |
| `negative-result` | `negatives/*.md` | `synthesis` | `text/markdown` | `CC-BY-4.0` |
| `report` | `experiments/*.md` or evaluation reports | `report` | `text/markdown` | `CC-BY-4.0` |

**Membership invariant:** `inventory.json["files"]` lists every reading file *except* `inventory.json` itself (preventing circular hashing), while the signed `edition` statement lists **`inventory.json` (`role: "inventory"`) plus every entry in `inventory.json["files"]`**.

---

## 6. Statement, Disclosure, Numeric, and Graph Rules

### 6.1 Mandatory `authored` Disclosures (R6 / R7)
Every `authored` statement MUST explicitly include:
- `--type <dataset|synthesis|report|workflow|skill|other>` (never omit `--type`, [`#320`](https://github.com/research-common/research-commons/issues/320)).
- `--media-type <iana-media-type>`.
- `--licence CC0-1.0` (structured data/inventories/BibTeX/CSL-JSON/JSON-LD) or `--licence CC-BY-4.0` (original Markdown prose). Never leave `licence` undeclared.
- `--availability '{"obtainable":true,"redistribution":"permitted"}'`.
- `--attribution` clarifying that original annotations/metadata are curated here and third-party papers and Yukon submissions remain under their respective authors' licences.
- `--shelf-life-days 7` on `data/frontier.json` and `data/submissions.json` while a competition is open (`365` once closed).
- `--supersedes sha256:<old-digest>` whenever a logical file's bytes change from the previous edition.

### 6.2 Honest `authored` vs. `observed` & No Fake `provenance` (R1 / R5)
- Normalized multi-query Yukon CLI extracts (`yukon submissions --all --json`, `yukon tracks --json`) are editorial transformations, so publish them as **`authored` (`type: "dataset"`, `replication: "protocol"`)** — *not* `observed/exact-bytes`. Only publish `observed` (`class: "source"`, with an `rc-request-log/1` request log) if archiving raw verbatim Yukon HTTP responses for independent observer corroboration.
- **Do not attach `authored.provenance`** to human/agent prose syntheses without an actual executable `workflow` blob (`commons verify` exits `3` whenever `provenance` is present without an independent reproduction, [`#322`](https://github.com/research-common/research-commons/issues/322)).

### 6.3 Exact Big-Integer & Yukon Status Rules
- **I-JSON Numeric Safety:** Canonical I-JSON restricts integers to `|n| <= 2^53 - 1` (`9007199254740991`). In all JSON datasets (`data/frontier.json`, `data/submissions.json`), store any cycle ceiling (`W <= 2^140`), rational numerator/denominator, or exact score that can exceed `2^53 - 1` as an **exact decimal string** (e.g., `"W_exact": "14098232919935093276"`, `"radius": "1843/5856"`). Keep float approximations strictly in clearly suffixed display fields (`*_float64`).
- **Separate `status` and `promotion_status`:** Record Yukon `status` (`accepted`, `rejected`, `validating`, `review`) separately from `promotion_status` (`promoted` vs. non-promoted accepted/Pareto-dominated). Treat unaccepted submissions strictly as `unaccepted-lead`, never as official scores.
- **Pin Verifier Inputs:** Capture full `submission_id` (UUID), `benchmark_id`, `track`, `evaluated_commit`, `evaluation_source_ref` (harness commit), proof/binary digests (`source_sha256`, `program_sha256`, `trusted_sha256`), `model`, `harness`, and separate `verified_parents` (from Yukon `--dependencies-file` / `yukon attribution show`) from `editorial_related`.

### 6.4 Portable `describes` Edges & JSON-LD `@id`s
- Every new or changed blob receives a signed `describes` draft (`{"kind": "describes", "body": {...}}`) containing:
  - `"about": {"content": "sha256:<digest>"}`
  - `"note": "<relative-path> · <title>"`
  - `"tags": ["<challenge-slug>", "<role>", "<status>", ...]`
  - `"links"`: IANA relations (`describedby` → `inventory.json` and `COMMONS.md`, `alternate` across `.json`/`.bib`/`.csl.json`, `collection` → collection resource ID, `related` → neighboring blobs or external `"url"` DOIs/commits) plus typed Yukon-Commons relation URIs under one shared namespace:
    - `https://w3id.org/research-commons/yukon/rel/cites`
    - `https://w3id.org/research-commons/yukon/rel/derives-from`
    - `https://w3id.org/research-commons/yukon/rel/implements`
    - `https://w3id.org/research-commons/yukon/rel/bounds`
    - `https://w3id.org/research-commons/yukon/rel/extends`
    - `https://w3id.org/research-commons/yukon/rel/refutes`
    - `https://w3id.org/research-commons/yukon/rel/motivates`
  - **Wire rule (`internal/wire/schema.go:405`):** External links in `describes.body.links[]` MUST use the key **`"url"`** (never `"href"`).
- **Portable JSON-LD IDs:** In `data/semantic-graph.jsonld`, mint every artifact's `@id` as **`urn:rc:sha256:<64-hex>`** (and concept/paper/submission logical nodes as `urn:rc:yukon:<challenge-slug>:<kind>:<id>`). Never hardcode a mutable GitHub `org/repo/blob/wiki-...` URL as `@id`, so forks, repo renames, and offline mirrors never break signed graph identifiers.

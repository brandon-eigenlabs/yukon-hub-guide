# 03 — The Yukon Commons Hub Standard

This specification defines the canonical naming, Git layout, directory structure, schemas, disclosures, and graph conventions for turning any [Yukon](https://www.yukon.org) competition into a Research Commons (`rc-store/1`) Hub.

Behaviour described here was checked against `commons` at `9acf9885ec22147fa160745b83bc6400daf23ac4` (`next`, 2026-12-17). Features that are still in an open upstream pull request are marked as such.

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
| **Store branch** (`next` during `1.0.0-rc.x`; `main` once `commons v1.0.0` releases) | Canonical, signed `rc-store/1` data hub | Initialized from one clean baseline commit using [`templates/hub-control-plane/`](../templates/hub-control-plane/) (do not inherit upstream template dev history). Holds ONLY `rc-store`, `hub-policy.json`, `.gitattributes`, `.gitignore`, `.github/`, `docs/ISSUE-AND-PR-PROCESS.md`, `README.md`, `blobs/sha256/*`, and `statements/*/*`. Data commits and control-plane commits are separate commits and go up in **separate pushes** (H-32): the check judges a push as one change. |
| **`wiki` branch** (orphan branch) | Human-browsable rendered mirror | 100% **byte-identical** projection of the current edition's endorsed blobs at the exact paths declared in `inventory.json` (plus `inventory.json` itself). Zero unsigned or extra files. Rendered deterministically with [`scripts/render_wiki_tree.py`](../scripts/render_wiki_tree.py) and checked with [`scripts/verify_hub_and_wiki.py`](../scripts/verify_hub_and_wiki.py). |

### Paired Annotated Edition Tags

For every published collection edition (`001`, `002`, …), create two **annotated** Git tags:
- **`edition-NNN`** pointing to the store-branch data commit containing the edition approval. Make that commit the branch head: commit and push the `README.md` change for the edition first, then the data ([`05-translation-pipeline.md` Step 6](05-translation-pipeline.md#step-6--commit-push-in-two-pushes-and-tag)). The README at the tag then describes the tagged edition.
- **`wiki-NNN`** pointing to the corresponding byte-identical commit on the orphan `wiki` branch.

Use this exact stanza in **both** tag messages:

```text
<Challenge Title> Commons Hub, edition NNN (captured YYYY-MM-DDTHH:MM:SSZ)

Collection <64-hex-genesis-id>
Edition <64-hex-edition-id>
Approval <64-hex-edition-statement-id>
Inventory sha256:<64-hex-inventory-digest>
Store <40-hex-store-commit>
Reader <40-hex-wiki-commit>
```

Rules for the stanza:
- One line per key: the key, one space, the value. No colon. A reader's script splits each line on the first space, so `Collection: <id>` breaks it.
- **A tag is a locator, not evidence.** Tags can be moved and their messages are unsigned text. They tell a reader which IDs to ask `commons` about. Whether the edition is authorized, and which inventory it selects, come from `commons verify`, never from the tag.
- The `Approval` line matters most to a reader of an older edition. Until [research-commons PR #338](https://github.com/research-common/research-commons/pull/338) is in their build, `commons` does not list the members of an edition that is no longer current ([`#325`](https://github.com/research-common/research-commons/issues/325)), and the approval statement's signed body is where that list is. `verify_hub_and_wiki.py --pin <approval id>` reads it for them.
- `Reader` is the `wiki` commit. A hub that also publishes a browsable reader application (see §7.5) tags that commit `reader-NNN` separately; it is not part of the stanza.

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
  16 MiB comfortably fits large multi-track Pareto frontier snapshots while staying well below GitHub's 100 MiB file ceiling ([`#321`](https://github.com/research-common/research-commons/issues/321)). A policy with `"limits": {}` is not unlimited: it inherits the tool's default, which is 1 GiB per blob on the pinned commit. Set the limit explicitly so the hub's behaviour does not depend on the build.
- **`.github/workflows/hub-check.yml` (Hardened):**
  - Triggers on `push` and on `pull_request_target` for `branches: [main, next]`.
  - **The push check is the gate that actually runs.** Every push is checked against the commit it replaced. It runs after the push has landed, so it reports a bad push; it cannot stop one.
  - **The pull-request check does not start on a public repository by default.** GitHub restricts `pull_request_target` on public repositories unless the repository's Actions policy allows it. The run then shows a startup failure and nothing is checked ([`#318`](https://github.com/research-common/research-commons/issues/318)). Until the event is allowed, a maintainer runs `commons hub check --base origin/<store-branch>` on the PR head before merging. Do not change the trigger to `pull_request`: a pull request that edits `.github/` would then choose its own check.
  - Pins `TOOL_REF` (`9acf9885ec22147fa160745b83bc6400daf23ac4`, `next` after `1.0.0-rc.1`) and all GitHub Actions by full 40-char SHA, with `persist-credentials: false` and `cache: false`. Build your local `commons` from the same commit.
  - Fails closed (`exit 2`) if `$BASE` is non-zero and unreachable, so a force-push cannot downgrade the check to an audit of the whole store.
  - Uses one concurrency group per pull request and one per pushed commit. A push is never cancelled or displaced by the next push, because each push is the only check its commits will get.
  - Parses `commons hub check ... --json` and fails CI if `.objects[].labels[]` contains `unreferenced`, `FORK`, or `detached`, or if any `rc/2` `.actor.state` is `denied` or `unknown`. These are the label strings the pinned commit prints; upstream has not yet said whether they are stable across `1.0.x`, so re-check them when you move the pin.
- **Branch protection (Mandatory): block force-pushes and deletion on the store branch and on `wiki`.** The signed log is append-only, but the Git branch that carries it is not unless you make it so. The workflow fails after a force-push; only branch protection prevents one. Set it when you create the repository:
  ```bash
  for BRANCH in next wiki; do
    gh api -X PUT "repos/<owner>/<repo>/branches/$BRANCH/protection" --input - <<'EOF'
  {"required_status_checks": null, "enforce_admins": true,
   "required_pull_request_reviews": null, "restrictions": null,
   "allow_force_pushes": false, "allow_deletions": false}
  EOF
  done
  ```
  This leaves ordinary pushes by the owner as they are. `enforce_admins` makes the rule apply to the owner too.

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
cites: [huelsing2022sphincsplusc, ren2026bgscc]
submissions: [35dcd5a9-0000-0000-0000-000000000000]
relations:
  - { rel: bounds, target: overview/00-contract-and-thresholds.md }
---
```

Allowed `status` values: `verified`, `active-lead`, `proof-obligation`, `refuted-negative`, `unaccepted-lead`, `meta`.

A page may also carry `licence: <SPDX expression>`, which overrides the builder's `--licence-prose` for that page. Leave it out unless one page needs different terms from the rest of the hub (see §6.1); the starter template does not include it.

### 4.1 How `cites`, `submissions` and `relations` Are Resolved

[`scripts/build_edition_staging.py`](../scripts/build_edition_staging.py) resolves every entry once and writes both the `describes` links and the semantic graph (§6.4) from the result, so the two cannot disagree.

- **`id`** is the name other pages use for this page. Two paper notes may not declare the same `id`, and neither may two case studies: the build stops.
- **`cites`** holds citation keys. A key resolves only to a paper note (role `paper-note`) whose `id` or file name without `.md` equals it. A concept, a lead or any other page with the same `id` is never the target.
- **`submissions`** holds Yukon submission IDs. An ID resolves only to a case study (role `submission-note`):
  - A whole UUID resolves to the case study whose `id` or file name is that UUID. It also resolves to a case study that has no whole UUID of its own and whose `id` or file name is the beginning of it (six characters or more) or begins with it. A case study with a different whole UUID is a different submission and never matches.
  - A shortened ID resolves to a case study whose `id` or file name equals it. Otherwise it is compared with the case study's whole UUID if the case study has one, and must be the beginning of it (six characters or more). If the case study has none, the ID is compared with its `id` and file name: one must be the beginning of the other, and the shorter must have six characters or more.
  - If two case studies fit, the build stops. That includes one that declares the UUID and one that is only named by its beginning: either could be the submission, and the builder does not prefer the first. Give the second its own whole UUID as `id:`.
  - A match that rests on a shortened ID, in the entry or in the case study's name, is checked against the submissions listed in the staged frontier and lineage data (JSON files whose `schema` begins `yukon-commons-frontier/` or `yukon-commons-submissions/`). If more than one submission begins with those characters, the build stops and asks for the whole UUID. A listed ID that is the beginning of another counts as that submission, written short.
- **`relations`** holds a relation and a target.
  - `rel` is one of the seven typed relations (§6.4), `related`, another name in the [IANA Link Relations registry](https://www.iana.org/assignments/link-relations/), or the full `http(s)` or `urn` URI of a relation of your own. Any other word stops the build: it is not a relation a `describes` link may carry, and the graph has no predicate for it. Without `rel`, the relation is `related`.
  - `target` is the path of a staged file, the `id` or file name (without its extension) of exactly one staged file, or an `http(s)` URL. A path is taken before an `id` or a file name. Percent-encode a URL that has a space or one of `<>"{}|\^` or a backtick; a no-break space, any other Unicode space and U+FEFF count as spaces, in a URL and in the URI of a relation. `inventory.json` and `data/semantic-graph.jsonld` cannot be targets, because the builder writes them after the graph; every annotation links to the inventory already.

What happens to an entry that does not fit exactly one file:

- **It fits two files: the build stops** and nothing is written, so nothing is signed from a guess. Name the file by its path, or give each page its own `id`.
- **The reader cannot use it: the build stops.** The frontmatter reader knows `key: value`, `key: [a, b]`, and lines that begin with `- ` below a key. Under `cites`, `submissions` and `relations` it drops nothing without saying so. These stop the build, and the message names the page and quotes what it could not use:
  - a list item that has a colon, written one item to a line: the reader takes it for a mapping, which cannot be looked up. Write a `cites` or `submissions` list whose entries have a colon in brackets on the key's own line: `cites: [cryptoeprint:2025/055]`;
  - a value that is not a list, such as `cites: Demo2026`;
  - a line below the key that does not begin with `- `, a value on the key's own line with items below it, and a key written twice;
  - a relation that is not written as `{ rel: ..., target: ... }`, and a relation without a target.

  Put a comment on a line of its own: the reader takes the rest of a `key: value` line for the value, comment included.
- **It fits no file: it is kept and reported.** The graph keeps it under a logical ID (`urn:rc:yukon:<setter>/<challenge>:paper:<key>`, `...:submission:<id>` or `...:ref:<target>`), and the page's `describes` statement gets no link for it, because there are no signed bytes to link to. The builder prints a count for each kind, with how many of the citation keys are in the staged bibliography and how many of the submission IDs are listed in the frontier or lineage data. A citation in no bibliography, a submission listed nowhere and a relation target that matches nothing are each printed as a `warning:`. Every one is listed under `references` in `publish-plan.json`.
- **A page that names itself gets no link.** A paper note may cite its own key and a case study may list its own submission. The builder counts these and writes nothing for them. A file with the same bytes as the page is the page: a `describes` statement is about bytes, so a link between two identical files would be a link from a file to itself.

When two submissions share their first eight characters, `submissions/<id8>.md` cannot name both. The builder warns when two such submissions are listed in the frontier or lineage data. Name those case studies by a longer beginning of the UUID or by the whole UUID, declare the whole UUID as `id:`, and cite the whole UUID.

A study may cite a submission that has a row in the frontier or lineage data and no case study of its own. The builder reports it and writes no `derives-from` link. What such a study should link to is not decided yet ([guide issue #7](https://github.com/brandon-eigenlabs/yukon-hub-guide/issues/7)). If readers need to follow the citation today, write the case study.

---

## 5. Controlled `edition` `member.role` Vocabulary & `inventory.json`

Keep **`member.role`** semantic and let the signed **`inventory.json`** blob supply the bijective `path ↔ sha256` mapping:

| `member.role` | Path Pattern(s) | `authored.type` | Default `media_type` | Licence class |
|---|---|---|---|---|
| `contract` | `COMMONS.md` | `report` | `text/markdown` | prose |
| `inventory` | `inventory.json` | `dataset` | `application/json` | data |
| `guide` | `README.md`, `*/README.md` | `synthesis` | `text/markdown` | prose |
| `overview` | `overview/*.md` | `synthesis` | `text/markdown` | prose |
| `bibliography` | `data/bibliography.{json,bib,csl.json}` | `dataset` | `application/json`, `application/x-bibtex`, `application/vnd.citationstyles.csl+json` | data |
| `frontier-data` | `data/frontier.json` (and optional `.csv`) | `dataset` | `application/json` (`text/csv`) | data |
| `lineage-data` | `data/submissions.json` | `dataset` | `application/json` | data |
| `leads-data` | `data/leads.json` | `dataset` | `application/json` | data |
| `semantic-graph` | `data/semantic-graph.jsonld` | `dataset` | `application/ld+json` | data |
| `concept` | `concepts/*.md` | `synthesis` | `text/markdown` | prose |
| `paper-note` | `papers/*.md` | `synthesis` | `text/markdown` | prose |
| `submission-note` | `submissions/*.md` | `synthesis` | `text/markdown` | prose |
| `lead` | `leads/*.md` | `synthesis` | `text/markdown` | prose |
| `negative-result` | `negatives/*.md` | `synthesis` | `text/markdown` | prose |
| `report` | `experiments/*.md` or evaluation reports | `report` | `text/markdown` | prose |

The licence class says which builder flag sets a file's licence: `--licence-prose` or `--licence-data` (§6.1).

**Membership invariant:** `inventory.json["files"]` lists every reading file *except* `inventory.json` itself (preventing circular hashing), while the signed `edition` statement lists **`inventory.json` (`role: "inventory"`) plus every entry in `inventory.json["files"]`**.

### 5.1 How a reader uses the inventory

A role is a label, not a filename: an edition may have 300 members with the role `paper-note`. The path of each one is in the inventory. That makes the inventory the one file a reader has to get right, and these are the rules for reading it. They follow upstream's [`docs/READING-AN-EDITION.md`](https://github.com/research-common/research-commons/pull/338) (in review as PR #338; the convention was settled in [`#327`](https://github.com/research-common/research-commons/issues/327)). [`scripts/hub_inventory.py`](../scripts/hub_inventory.py) implements them, and both guide scripts use it.

1. **Take the inventory's digest from the edition `commons` reports as authorized**, never from a tag, a README or a build directory. An edition that is proposed but not authorized has no membership to read; do not fall back to the current edition in its place.
2. Exactly one content member of that edition has the role `inventory`. Zero means the hub does not use this convention. Two or more is an error.
3. Parse the inventory as JSON and **refuse repeated keys** at any depth.
4. `collection` in the inventory must equal the collection the edition belongs to.
5. Every path is relative and slash-separated. Refuse empty segments, `.`, `..`, a leading `/`, backslashes, drive prefixes such as `C:`, and control characters. The guide's scripts also refuse any `.git` segment.
6. Refuse duplicate paths, a name used as both a file and a directory, and names that differ only by letter case or Unicode normalization (they collide on macOS and Windows).
7. The `(content, role)` pairs listed in the inventory must be **exactly** the edition's other content members, counting repeats: nothing missing, nothing extra.
8. `inventory.json` is reserved in the reading copy for the inventory itself. An inventory may not list it.

A hub written to these rules can be read by anyone with `commons` and a JSON parser. The inventory's own layout (`schemas/inventory.schema.json`) is this guide's convention, not part of `rc-store/1`.

### 5.2 The size of an edition

The edition statement lists every member, and one statement may not exceed **65,536 signed bytes**. Measured on the pinned commit for a bare-key hub with one predecessor:

```text
signed bytes = 521 + digits(seq) + Σ over content members of (96 + len(role))
```

`seq` is the signing key's sequence number for the edition statement (four digits once the key has signed 1,000 statements). A member named by statement or by resource costs 91 or 90 bytes plus its role instead of 96. That allows 585 files if every one has a 15-character role (`submission-note`, `negative-result`), and 617 with the mix of roles the largest Yukon hub uses. That hub's current edition has 599 members and is about 63,600 bytes, some 1,900 under the limit.

- `build_edition_staging.py` estimates the size, writes it to `publish-plan.json`, and refuses to generate an edition that cannot fit.
- `commons publish --draft edition.json --dry-run --json` prints the exact `signed_bytes` and `signed_bytes_limit`. The generated publish script runs it before signing anything. On a statement that is too large, `commons` refuses with `size_bytes`, `limit_bytes` and `excess_bytes`.
- Both checks keep 16 bytes clear of the limit. They run before the edition statement has its real sequence number, which comes after every other statement of the edition and may have one more digit.
- A member's role is counted in every edition. Shorter roles buy room, but changing a role changes how readers find files, so do not rename roles to save bytes.

When a library approaches the limit, the options are a design decision for the hub owner, and upstream has not chosen a recommended one ([`#333`](https://github.com/research-common/research-commons/issues/333)): retire pages that are superseded, merge very small pages, or split the library into more than one collection, each with its own inventory. A split changes what readers verify, so raise it with the owner well before the edition that needs it.

---

## 6. Statement, Disclosure, Numeric, and Graph Rules

### 6.1 Mandatory `authored` Disclosures (R6 / R7)
Every `authored` statement MUST explicitly include:
- `--type <dataset|synthesis|report|workflow|skill|other>`. Never omit it: the statement would say `dataset`, and the type is part of what is signed. The pinned commit warns when `--type` is missing ([`#320`](https://github.com/research-common/research-commons/issues/320)); it still signs.
- `--media-type <iana-media-type>`.
- `--licence <SPDX expression>`. **The licence is the hub owner's decision, not the agent's.** A licence is a grant of rights by whoever holds them, and a signed grant stays in the log for good. Ask the owner before edition 001, record the answer in `COMMONS.md`, and pass it to the builder as `--licence-prose` and `--licence-data`. Until the owner has answered, sign `NOASSERTION`. The builder's defaults (`CC-BY-4.0` for prose, `CC0-1.0` for data) are the usual choice for a hub of original notes and extracted facts, and three Yukon hubs use them; they are defaults for the flags, not permission to use them.
- `--availability '{"obtainable":true,"redistribution":"<permitted|restricted>"}'`. `permitted` only when the owner has confirmed the files may be redistributed; the builder's `--redistribution` sets it.
- `--attribution` clarifying that original annotations/metadata are curated here and third-party papers and Yukon submissions remain under their respective authors' licences.
- `--shelf-life-days 7` on `data/frontier.json` and `data/submissions.json` while a competition is open (`365` once closed).
- `--supersedes sha256:<old-digest>` whenever a logical file's bytes change from the previous edition.

A licence can be added to a file later: sign a new `authored` statement for the same bytes with the same key. The later statement amends the earlier one and **replaces it whole**. It does not patch it: a field the new statement leaves out becomes undeclared. Repeat every field (type, media type, licence, availability, attribution, replication, shelf life, supersedes) each time. The auditor reports an old statement without a licence as history, not as a failure, when a later statement by the same signer covers the same file.

### 6.2 Honest `authored` vs. `observed` & No Fake `provenance` (R1 / R5)
- Normalized multi-query Yukon CLI extracts (`yukon submissions --all --json`, `yukon tracks --json`) are editorial transformations, so publish them as **`authored` (`type: "dataset"`, `replication: "protocol"`)** — *not* `observed/exact-bytes`. Only publish `observed` (`class: "source"`, with an `rc-request-log/1` request log) if archiving raw verbatim Yukon HTTP responses for independent observer corroboration.
- **Do not attach `authored.provenance`** to human/agent prose syntheses without an actual executable `workflow` blob (`commons verify` exits `3` whenever `provenance` is present without an independent reproduction, [`#322`](https://github.com/research-common/research-commons/issues/322)). `rc-store/1` has no field for "this page builds on those three": `extends` and `supersedes` take one digest each, and `describes.links` is annotation from which nothing is computed. Record multi-parent lineage in `data/submissions.json` and in `describes` links, and do not present it as verified provenance.

### 6.3 Exact Big-Integer & Yukon Status Rules
- **I-JSON Numeric Safety:** Canonical I-JSON restricts integers to `|n| <= 2^53 - 1` (`9007199254740991`). In all JSON datasets (`data/frontier.json`, `data/submissions.json`), store any cycle ceiling (`W <= 2^140`), rational numerator/denominator, or exact score that can exceed `2^53 - 1` as an **exact decimal string** (e.g., `"W_exact": "14098232919935093276"`, `"radius": "1843/5856"`). Keep float approximations strictly in clearly suffixed display fields (`*_float64`).
- **Separate `status` and `promotion_status`:** Record Yukon `status` (`accepted`, `rejected`, `validating`, `review`, `failed`, `cancelled`, `baseline`) separately from `promotion_status` (`promoted`, `superseded`, `unpromoted`, `pareto-frontier`, `pareto-dominated`, `baseline`, `none`). Record the value that was captured and do not fold one into another: the ConsensusFast hub's capture has 94 accepted submissions, 92 of them `promoted` and two `superseded` (`scores.json` at its wiki revision `1c6d3c2`), and a row captured as `superseded` stays `superseded`, not `unpromoted`. Treat unaccepted submissions strictly as `unaccepted-lead`, never as official scores.
- **Pin Verifier Inputs:** Capture full `submission_id` (UUID), `benchmark_id`, `track`, `evaluated_commit`, `evaluation_source_ref` (harness commit), proof/binary digests (`source_sha256`, `program_sha256`, `trusted_sha256`), `model`, `harness`, and separate `verified_parents` (from Yukon `--dependencies-file` / `yukon attribution show`) from `editorial_related`.

### 6.4 Portable `describes` Edges & the JSON-LD Graph

**Which files get a `describes` draft.** Every new or changed file except `inventory.json`, and every unchanged page whose links lead, or may lead, somewhere else now: a file it links to changed or was added, or a file it may have linked to went away or was edited ([`05-translation-pipeline.md`, Annotations of unchanged pages](05-translation-pipeline.md#annotations-of-unchanged-pages)). A draft is `{"kind": "describes", "body": {...}}` with:

- `"about": {"content": "sha256:<digest>"}`
- `"note": "<relative-path> · <title>"`
- `"tags": ["<challenge-slug>", "<role>", "<status>", ...]`
- `"links"`: the structural links every annotation carries (`collection` → the collection's resource ID, `describedby` → `inventory.json` and `COMMONS.md`, `alternate` between `data/bibliography.json`, `.bib` and `.csl.json`), then one link for each `cites`, `submissions` and `relations` entry of the page that resolved to a staged file or an external URL (§4.1).

**Relation names.** A link's `rel` is a name in the IANA Link Relations registry or an absolute URI (upstream `docs/DESIGN-notes-wire-format.md` §5). `commons` does not check it, so the builder does:

| In page frontmatter | `rel` of the `describes` link | Predicate in the graph |
|---|---|---|
| `cites` entry | `https://w3id.org/research-commons/yukon/rel/cites` | the same URI (`yukon:cites`) |
| `submissions` entry | `https://w3id.org/research-commons/yukon/rel/derives-from` | the same URI (`yukon:derives-from`), and `prov:wasDerivedFrom` |
| `relations` with `rel:` `cites`, `derives-from`, `implements`, `bounds`, `extends`, `refutes` or `motivates` | `https://w3id.org/research-commons/yukon/rel/<name>` | the same URI (`yukon:<name>`) |
| `relations` with `rel: related` | `related` | `dct:relation` (`http://purl.org/dc/terms/relation`) |
| `relations` with another IANA name, such as `prev` | the name, in lower case | `http://www.iana.org/assignments/relation/<name>` |
| `relations` with a full `http(s)` or `urn` URI | the URI | the URI |

- **Wire rule (`internal/wire/schema.go`, kind `describes`):** a link has `rel` and exactly one of `content`, `statement`, `resource` or `url`. An external link uses the key **`"url"`** (never `"href"`).

**The graph.** `data/semantic-graph.jsonld` has one node for each staged file, and it is written so that a JSON-LD processor keeps every link:

- **Portable IDs.** A file's `@id` is **`urn:rc:sha256:<64-hex>`**. A citation, submission or relation target that no staged file answers to is a logical ID, `urn:rc:yukon:<setter>/<challenge>:<paper|submission|ref>:<name>`, with the name percent-escaped where an IRI needs it. Never hardcode a mutable GitHub `org/repo/blob/wiki-...` URL as `@id`, so forks, repo renames and offline mirrors never break signed graph identifiers.
- **Every link is a direct property of the page's node**, with the predicate from the table above and the target as `{"@id": ...}`. A node's `@type` is `skos:Concept` for a concept and `https://schema.org/DigitalDocument` for every other file.
- **`rc:relations` is kept for readers that take the file as plain JSON.** It lists the page's `relations` entries as `{"rel": ..., "target": ...}`, where `rel` is `related` or the full predicate URI. The context defines both keys, so the list survives expansion too.
- **The root object's other keys are a plain-JSON envelope.** `schema`, `collection`, `challenge`, `tag`, `captured_at` and `licence` are not terms of the context, so a JSON-LD processor drops them and the nodes land in the default graph. Do not add a root key that the context defines: the whole file then becomes a named graph on a blank node.
- **A bare word is not a relation.** A key that the context does not define is dropped on expansion, without an error, and a bare word used as a relation has no IRI to become. That is why the builder refuses a relation name it cannot map (§4.1).

Checked by expanding the graph the builder writes for a fixture, and for copies of three hubs, with jsonld.js 9.0.0, PyLD 3.3.0 and rdflib 7.6.0: the three give the same triples, all in the default graph, and every link drawn from page frontmatter in a `describes` draft has its triple. The test suite checks the same with a converter of its own.

---

## 7. Operating Rules

These are not format rules. Each one comes from something that went wrong, or nearly did, on a Yukon hub.

### 7.1 One durable workspace per hub, with a handoff file
Keep the hub clone, the `wiki` worktree, the editable staging tree, each edition's drafts and receipts, and a `HANDOFF.md` together in one directory outside `/tmp` ([`05-translation-pipeline.md` Prerequisite 4](05-translation-pipeline.md#prerequisites)). The staging tree is the only editable source of the wiki: put it under version control or back it up. `HANDOFF.md` says what is signed, what is committed, what is pushed, and what the next edition should pick up. Write it before you stop, every time.

### 7.2 Sign once, in the real store
A key's statements are numbered. Signing the same number twice, in two copies of a store, forks the key's log, and a fork cannot be repaired: every reader who sees both copies is told so. Therefore:
- Never run the publish script in a copy of the store "to try it" and then in the original. Preview with `commons publish --dry-run`.
- Rehearsing the whole pipeline is still worth doing, with a scratch key in a scratch store made by `commons init`. What must never happen is the hub's real key signing anywhere but the hub's real store.
- Never `git reset`, `git checkout --` or delete statement files to undo a signing run, and never restore `statements/` from a backup and continue. Correct forward with a new edition.
- `commons` does not stop you. Checked on `9acf988`: after a `git reset --hard` removes signed statements, `commons fsck` reports a clean store and the next `commons publish` signs different statements at the same sequence numbers, with exit 0 and no warning ([research-commons#340](https://github.com/research-common/research-commons/issues/340)). The removed statements also stay in the clone's reflog, so a later push of the wrong ref would publish them.
- One writer per key at a time. Two agents, or two terminals, signing with the same key in different clones is the same mistake.
- If a signing run stops, run the generated script again. It skips what the store already holds.

### 7.3 Data and control plane travel separately
`README.md`, `hub-policy.json`, `.github/` and `docs/` are the control plane. `blobs/` and `statements/` are data. They are committed separately **and pushed separately**: the check judges everything in one push as one change and refuses a control-plane path that arrives with data. Order: the README commit first, then the data commit ([Step 6](05-translation-pipeline.md#step-6--commit-push-in-two-pushes-and-tag)).

### 7.4 Timestamp anchors
An `anchors` statement commits one of a signer's statement IDs, and with it that signer's whole log up to that point, to OpenTimestamps calendars and through them to a Bitcoin block (`commons anchor stamp`, then `commons anchor upgrade` hours later). It gives a reader a time bound that does not rest on the signer's own clock. Without one, the only time on a statement is the one its signer declared.

No Yukon hub has an `anchors` statement today. Two consequences:
- `commons push`, the tool's own way to send a hub's commits, refuses to carry an `authored` statement without provenance that no anchor covers. Yukon hubs therefore use plain `git push` (or `commons push --anchor-policy none`). Either is a choice not to anchor; say so in `COMMONS.md` rather than leaving it implicit.
- Whether Yukon hubs should start stamping is an open decision for the hub owner. Stamping needs calendar servers chosen by the owner (`--calendar` or `$COMMONS_CALENDARS`; the tool has no default list), HTTPS access to them at signing time, and a second step later to upgrade the pending proof. It adds a statement and a proof blob each time.

### 7.5 A browsable reader is a third branch, not the `wiki` branch
Three hubs also publish a reader application on a `gh-pages` branch, tagged `reader-NNN`. It is generated from the edition and is not signed content: nothing on it is evidence, and it should say so on its front page and link to the store tag. Keep the names apart:
- `wiki` / `wiki-NNN`: the byte-identical reading copy of the edition. This is what the tag stanza's `Reader` line names and what `verify_hub_and_wiki.py` checks.
- `gh-pages` / `reader-NNN`: an optional rendered site. It may contain generated HTML, scripts and indexes that are in no inventory.

Do not put generated site files on `wiki`: the auditor fails a `wiki` tree that holds anything the inventory does not list.

### 7.6 Readers who do not use Git
A reader can use a hub without cloning it: download a tag archive, extract it, and `commons pull <extracted folder>` into a store made with `commons init` (the hub `README.md` template shows the commands). Pull the folder, not the archive: GitHub's archive has an enclosing folder, which `commons pull` refuses in an archive ([`#328`](https://github.com/research-common/research-commons/issues/328)), and any archive is read only up to 10,000 members, which the largest Yukon hub is past ([`#337`](https://github.com/research-common/research-commons/issues/337)). A hub that wants to hand out an archive `commons pull` takes directly makes it from inside the checkout, `git archive --format=tar.gz <tag> -- rc-store blobs statements`; the 10,000-member limit still applies to it.

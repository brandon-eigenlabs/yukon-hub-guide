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
| **Store branch** (`next` during `1.0.0-rc.x`; `main` once `commons v1.0.0` releases) | Canonical, signed `rc-store/1` data hub | Initialized from one clean baseline commit using [`templates/hub-control-plane/`](../templates/hub-control-plane/) (do not inherit upstream template dev history). Holds ONLY `rc-store`, `hub-policy.json`, `.gitattributes`, `.gitignore`, `.github/` (the check workflow, the pull-request template and the issue form), `docs/ISSUE-AND-PR-PROCESS.md`, `README.md`, optionally `LICENSE` and `CONTRIBUTING.md`, `blobs/sha256/*`, and `statements/*/*`. Data commits and control-plane commits are separate commits and go up in **separate pushes** (H-32): the check judges a push as one change. |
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
- `Reader` names the `wiki` commit. If the Hub offers a reader application (§7.5), put `reader-NNN` on the separate site commit. The stanza has no field for that commit.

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
  - **The pull-request check does not start on a public repository by default.** GitHub restricts `pull_request_target` on public repositories unless the repository's Actions policy allows it. The run then shows a startup failure and nothing is checked ([`#318`](https://github.com/research-common/research-commons/issues/318)). Until the event is allowed, a maintainer runs the workflow's gate by hand on the PR head before merging, with `hub_gate` (below). Do not change the trigger to `pull_request`: a pull request that edits `.github/` would then choose its own check.
  - Pins `TOOL_REF` (`9acf9885ec22147fa160745b83bc6400daf23ac4`, `next` after `1.0.0-rc.1`) and all GitHub Actions by full 40-char SHA, with `persist-credentials: false` and `cache: false`. Build your local `commons` from the same commit. Each action is pinned at a release that runs on Node 24 (`runs.using: node24` in its `action.yml`): GitHub is retiring Node 20 on its runners.
  - Fails closed (`exit 2`) if `$BASE` is non-zero and unreachable, so a force-push cannot downgrade the check to an audit of the whole store.
  - Uses one concurrency group per pull request and one per pushed commit. A push is never cancelled or displaced by the next push, because each push is the only check its commits will get.
  - Parses `commons hub check ... --json` and runs two gates on it. Either one fails CI:
    - **The actor gate** fails on any `rc/2` act whose `.actor.state` is `denied` or `unknown`. It always runs. `commons hub check` admits such an act and exits `0`: it only labels it `actor: denied` or `actor: unknown`.
    - **The label gate** fails if `.objects[].labels[]` contains a label listed in `STRICT_FAIL_LABELS`: `unreferenced`, `FORK` and `detached` by default. Empty entries in the list are ignored. A label is matched whole, spaces included, so write the list without spaces. Emptying `STRICT_FAIL_LABELS` turns off the label gate only, for a hub that accepts unreferenced or forked intake on purpose.

    Either gate fails the run with the same error line, `Curated hub strict label gate tripped:`, followed by each object that fails. These are the label strings and actor states the pinned commit prints; upstream has not yet said whether they are stable across `1.0.x`, so re-check them when you move the pin.
  - **The gate by hand is `hub_gate`.** It runs the workflow's checks on the commit checked out: `commons hub check --base <base>` must exit `0`, and the workflow's `jq` filter must find nothing. It returns `0` only then. Otherwise it returns the exit status of `commons`, that of `jq` if `jq` fails or is not installed, or `1` and lists what the filter found. Define it from this guide, never from a pull request:
    ```bash
    hub_gate() {
      local report bad
      commons hub check --base "$1" || return
      report=$(commons hub check --base "$1" --json) || return
      bad=$(printf '%s\n' "$report" | jq -r --arg labels "${2-unreferenced,FORK,detached}" '
        ($labels | split(",") | map(select(length > 0))) as $ban |
        [(.objects // [])[] |
          select(
            ((.labels // []) | any(. as $l | $ban | index($l) != null))
            or
            (.actor != null and (.actor.state == "denied" or .actor.state == "unknown"))
          ) |
          "\(.path): labels=\(.labels // []) actor=\(.actor.state // "none")"
        ] | join("\n")
      ') || return
      if [ -n "$bad" ]; then
        printf 'hub_gate: these objects fail the gate:\n%s\n' "$bad" >&2
        return 1
      fi
    }
    ```
    Check pull request `<n>` in a clone of the store branch. Fetch the store branch first, so that the base is the branch as it is now: against an older `origin/<store-branch>`, `hub_gate` judges the pull request by what the branch held then, and an act whose grant has been cut since still passes.
    ```bash
    git fetch origin <store-branch> && git fetch origin pull/<n>/head &&
    git checkout --detach FETCH_HEAD && hub_gate origin/<store-branch>
    ```
    An optional second argument is the label list; left out, it is the template's `STRICT_FAIL_LABELS`. A hub that changed `STRICT_FAIL_LABELS` passes its own: `hub_gate origin/<store-branch> ""` runs the actor gate alone.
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
- **`README.md` (Mandatory)** is the hub's front door on the store branch. It carries the current edition's identifiers, the optional **Cite this hub** copy (§4.2), the **Contribute back** section (§4.4), the editions table and the offline-verification block. Update it in the [Step 6 README commit](05-translation-pipeline.md#step-6--commit-push-in-two-pushes-and-tag). The store README is unsigned. The offline checks verify the objects you name, but do not compare the README's claims with them.
  - **Check the references together.** Check the paired tags against the edition number. Compare the collection ID, edition ID, approval ID and inventory digest with the values verified in Steps 4 and 5. Use the same approval ID in the current snapshot, the new table row, `commons verify` and the auditor's `--pin`. An older approval can still verify. Take the member count from the approved edition's membership, including the inventory.
  - **Refresh figures after every capture.** If the README describes the capture, generate counts and examples from the files selected by the approved edition, or link to the tagged data. In [#76](https://github.com/brandon-eigenlabs/yukon-hub-guide/issues/76), two editions still reported 829 accepted submissions after the signed capture grew to 1,056.
- **`.github/ISSUE_TEMPLATE/` (Mandatory): the issue form.** `finding.yml` is the **Report a finding** form that the hub's **Contribute back** section (§4.4) links. `config.yml` links the guide's collaborator workflow. Keep Issues enabled on the repository. GitHub adds the form's `finding` label only if the repository has that label: create it with `gh label create finding --repo <owner>/<repo>`.

---

## 4. Canonical `wiki` Tree Layout & Frontmatter

Every blob on the `wiki` branch follows an **atomic one-blob-per-entity layout** so unchanged papers, concepts, and submission notes keep stable SHA-256 digests across editions:

```text
README.md                            # Wiki front door: headline metrics, quick calculation/hook, navigation, Cite this hub or a link to it (§4.2), a link to Contribute back (§4.4)
COMMONS.md                           # 1.0 COMMONS-TEMPLATE.md contract: R1–R14 rubric, evidence boundaries, R13 recovery, Cite this hub (§4.2), Contribute back (§4.4)
inventory.json                       # Signed path <-> sha256 <-> role <-> type <-> licence manifest (schema: inventory.schema.json)
overview/
  00-contract-and-thresholds.md      # Benchmark contract, resource ceilings, exact threshold math, Mermaid concept map
  01-frontier-chronicle.md           # Narrative evolution of algorithmic eras and milestone jumps
data/
  bibliography.json                  # Canonical annotated bibliography + theorem/Lean locators + transfer status
  bibliography.bib                   # BibTeX export (linked via rel="alternate")
  bibliography.csl.json              # CSL-JSON export (linked via rel="alternate")
  frontier.json                      # Accepted standings by track (scalar, Pareto or mixed, with exact metrics)
  submissions.json                   # Submission provenance DAG (verified Yukon dependencies vs editorial links)
  leads.json                         # Structured open hypotheses, proof/test obligations, and stop criteria
  negatives.json                     # Register of every negative result the hub states (§4.3)
  unaccepted.json                    # Every submission Yukon did not accept, one row per line, in an outcome class (§4.3)
  semantic-graph.jsonld              # Portable JSON-LD graph minted with urn:rc:sha256:<hex> @ids
concepts/<slug>.md                   # Atomic concept pages (1 concept per blob)
papers/<citekey>.md                  # Atomic primary-source notes (exact theorem locators + what transfers vs breaks)
submissions/<id8>.md                 # Atomic case studies for milestone, Pareto-optimal, or instructive submissions
leads/<slug>.md                      # Atomic hypotheses with concrete tests and stop criteria
negatives/README.md                  # Index: ideas ruled out, limits inside open leads, results reported elsewhere, Yukon outcomes (§4.3)
negatives/outcome-<class>.md         # One page per outcome class with a decided row, never one per submission
negatives/<slug>.md                  # The hub's own dead ends: quantified negative results, measured regressions, and counterexamples
```

*(Optional directories like `experiments/<slug>.md` + `data/<exp>.json` are allowed for isolating synthetic micro-models as in `consensus-fast`. The builder gives each file its role by path (§5): `report` to `experiments/*.md`, and `frontier-data` to a `.json` or `.csv` file that the table in §5 does not name (`semantic-graph` to a `.jsonld` file, `bibliography` to a `.bib` file). `dataset` is the `authored.type` of every data file, not a role.)*

### Data files and their schemas

Each data file names its format in `schema`, and the builder and the auditor read it against that version of its schema ([`scripts/hub_data.py`](../scripts/hub_data.py)):

| Path | `schema` | Schema file |
|---|---|---|
| `inventory.json` | `yukon-commons-inventory/1` | [`inventory.schema.json`](../schemas/inventory.schema.json) |
| `data/frontier.json` | `yukon-commons-frontier/1` | [`frontier.schema.json`](../schemas/frontier.schema.json) |
| `data/frontier.json` | `yukon-commons-frontier/2` | [`frontier-v2.schema.json`](../schemas/frontier-v2.schema.json) |
| `data/submissions.json` | `yukon-commons-submissions/1` | [`submissions.schema.json`](../schemas/submissions.schema.json) |
| `data/submissions.json` | `yukon-commons-submissions/2` | [`submissions-v2.schema.json`](../schemas/submissions-v2.schema.json) |
| `data/leads.json` | `yukon-commons-leads/1` | [`leads.schema.json`](../schemas/leads.schema.json) |
| `data/bibliography.json` | `yukon-commons-bibliography/1` | [`bibliography.schema.json`](../schemas/bibliography.schema.json) |

The negative results data files have checks of their own (§4.3).

- **One line per problem.** The builder stops on a file that does not match its schema, formats included, with one `validation error:` line for each problem, naming the file and the JSON path, before anything is written. It checks the inventory it is about to write in the same way, after its other checks: the inventory's problems are reported once no other `validation error:` is left. So a `--tag` that is not `edition-` and three or more digits stops the build, and so do a `--captured-at` that is not an RFC 3339 date-time and a staged file name with `..` in it or with a character other than ASCII letters, digits, `.`, `_`, `-` and `/`. The auditor reports each problem as a failing `edition` finding: `data-schema-invalid`, or `data-json-invalid` for a file that cannot be read as JSON with unique keys. `NaN` and `Infinity` are not JSON (RFC 8259), so a file that holds one is `data-json-invalid`.
- **A file the edition does not have fails nothing.** The runbook asks for all four data files ([`05-translation-pipeline.md` Steps 1 and 2](05-translation-pipeline.md#step-1--extract-yukon-competition-ground-truth-read-only)). The builder's `Data files:` line and the auditor's `checked:` line name the ones an edition does not have.
- **These paths hold these formats.** The builder refuses a file at one of these paths that declares another `schema`, or none (`data-schema-unknown`). The auditor does not check such a file, and says so in its `checked:` line: it reads editions signed before these checks too, and a signed edition cannot change. A file there that declares one of these versions and does not match it fails the audit, whenever it was signed.
- **Versions follow the rule of §4.3.** A published version is never tightened. A new value in a list, `null` allowed where only a string was, or a wider range refuses no file, so the version stays `/1`: `received`, `queued` and `promoting`, a `null` `model` or `harness`, and a bibliography `year` from 1000 (it was 1800) came in this way.

### Which standings format to use

Keep `/1` when it represents the capture faithfully. Use `yukon-commons-frontier/2` when tracks use different scoring modes or benchmark pins, or an accepted row lacks a reported evaluation commit. Use `yukon-commons-submissions/2` for the corresponding lineage. Each file declares its own version. The store protocol and signed history stay the same. Check that the builder and auditor both read the selected versions.

- **Per track.** In frontier `/2` each track has a unique name and benchmark UUID, its captured `source_ref` (`benchmark.sourceRef`) and a `direction` of `lower`, `higher` or `pareto`. The first two are scalar. Use `mode: mixed` only when scalar and Pareto tracks coexist. Otherwise use `scalar` or `pareto`. There is no collection-wide `evaluator_commit` in `/2`. Keep the objectives, units and exact comparison rule for each track in the contract page.
- **Per row.** Both `/2` formats require full lowercase submission and benchmark UUIDs and the four fields below. Use the named Yukon value, or JSON `null` when unavailable. A track revision describes the benchmark at capture. An individual result may refer to an earlier revision.
- **Verification.** The builder and auditor check the formats. In a `/2` frontier they also check track and benchmark uniqueness, membership of each pair, mode agreement and duplicate submission IDs. They cannot establish whether a reported value came from the correct field. Join shared IDs across both files against the public record. If two commit IDs differ, compare their trees and the affected track directory. Record any paths that changed or could not be checked.

| Hub field | Public Yukon field |
|---|---|
| `submission_commit` | `submissionCommitSha` |
| `evaluated_commit` | `evaluatedCommitSha` |
| `evaluation_source_ref` | `evaluationSourceRef` |
| `promoted_commit` | `promotedSourceRef` |

For `/2` lineage, give each node a unique submission ID and use full UUIDs for both `verified_parents` and `editorial_related`. A complete attribution lookup with zero accepted edges gives `verified_parents: []`. An [unavailable lookup](05-translation-pipeline.md#step-1--extract-yukon-competition-ground-truth-read-only) gives `verified_parents: null` and requires an unscored `received`, `validating`, `cancelled`, `failed` or `rejected` row with `metrics_exact: {}`. Put claims in `data/unaccepted.json`. Keep a separate record of declarations, including any pending proposals. Neither unknown parentage nor zero accepted edges establishes independence.

Use this format for 40-character lowercase Git object IDs. If the source field has a different representation, stop and check the contract. A digest, a metric's commit field or a branch tip cannot fill a missing evaluation field.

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

Allowed `status` values: `verified`, `active-lead`, `proof-obligation`, `refuted-negative`, `unaccepted-lead`, `meta`. Which one a negative result takes is in §4.3.

A page may also carry `licence: <SPDX expression>`, which overrides the builder's `--licence-prose` for that page. Leave it out unless one page needs different terms from the rest of the hub (see §6.1); the starter template does not include it.

Relative Markdown links must resolve to edition files or their directories. Hidden staging files are excluded. Links to the generated inventory and graph work on a clean build. All paths, including generated paths and parent directories, must be distinct under the reader’s case and Unicode normalization rules. The builder checks the generated graph for mutable wiki identifiers before writing either file.

#### What the frontmatter reader accepts

The builder reads frontmatter with a small reader of its own, not a YAML parser. It reads `id`, `title`, `role`, `status`, `licence`, `cites`, `submissions` and `relations`. The spelling `license:` stops the build even when `licence:` also appears. Use `licence:` once. A key it does not read, such as `summary:`, is passed over without a message, with the lines below it that YAML reads as part of its value, unless a comment follows its value, it is one of those eight keys written another way, or a line of its value starts with one of them (see below). Where a rule below says the build stops, the builder prints one `validation error:` line for each cause, naming the page and what it could not use, and writes nothing.

- **The frontmatter starts on line 1** with `---`, at the start of the line and with nothing after it but spaces or tabs (the builder also passes over any other character that Python counts as white space there, such as a no-break space, though YAML then cannot read the frontmatter). A byte-order mark before it is ignored, and so is one at the start of the line after it. One at the start of any other line of the frontmatter, before anything but a comment, stops the build: YAML reads it there as one more column of indentation, or as part of a value that goes on from the line above. The builder also stops on a block containing a recognized key between dashed rules at the top of a page if blank lines, indentation, a stray line of text, extra dashes or invisible formatting characters obscure the opening delimiter. Put examples inside fenced code blocks.
- **The frontmatter ends at the next line `---`, written as on line 1, and nowhere else.** Frontmatter that no such line closes stops the build when one of its lines begins with a key the builder reads; a page that only opens with a rule is left alone. A line `...`, which ends frontmatter in Jekyll and Pandoc, does not end it here: write `---` in its place. Outside a value in quotes or brackets that is still open, it stops the build when the frontmatter holds a key the builder reads or a later line `---` closes it. A line that begins with `---` and a space (`--- {title: A}`) stops the build: YAML reads it as the start of another document. An indented `---` does not end the frontmatter. Under a key the builder reads, or above the first key, it stops the build. In a block of text (`notes: |`), in a value that goes on below its line, or under a key the builder does not read, YAML reads it as part of that value, and it is passed over.
- **A line ends at a line feed, a carriage return, or the two together.** Other characters do not end a line. U+2028, U+2029 and U+0085 in the frontmatter stop the build: libyaml, Ruby's Psych and other YAML 1.1 readers end a line there, and YAML 1.2 readers do not. A `---` with more text after such a character on its line opens or closes nothing, and the build stops.
- **Each key it reads is written once, in lower case, at the start of its line, and as nothing else.** A key written twice (`status:` on two lines), in other capitals (`Cites:`, `Status:`), with an anchor or a tag in front of it (`&a title:`), or with a no-break space or another space that YAML keeps as part of it (`title` and U+00A0 before the colon) stops the build, and so does a key written as an alias (`*k:`), which YAML reads as the value that the anchor `&k` names. A key in quotes (`"title":`) or with spaces before its colon (`title :`) is the same key to YAML, and is read. So does a key it reads that is indented above the first key (`  cites: [a]` as the first line) or below a key that has its value on its line (`tags: [x]` and then `  cites: [a]`): the builder reads neither as a key of the page. Below a key with nothing after its colon (`author:`), only an anchor or a tag after it (`meta: &m`), or a block of text opened after it (`notes: |`, `notes: >2-`), an indented line is part of that key's value and is passed over. A merge key (`<<: *base`) stops the build: Ruby's Psych and other YAML 1.1 readers put the keys of the mapping it names in the frontmatter, and the builder does not.
- **Every line is `key: value`, an indented line, a list item, a comment or blank.** Any other line stops the build, such as `status verified` without its colon, the rest of a title broken onto a line of its own, or frontmatter written as one mapping in braces (`{title: A, status: verified}`) or one list in brackets, indented or with an anchor or a tag in front of it too. As in YAML, a colon ends a key only when a space follows it or it ends the line, so `status:verified` and `https://example.org/x` at the start of a line are not `key: value` either. A value may open a quote or a bracket that closes on a later line (`summary: "two` and then `lines"`), at any depth (`  - "first` below `aliases:`): YAML reads every line up to the one that closes it as part of the value, wherever it starts, and the builder passes over those lines when the value is not one it reads. One of those lines that starts with a key the builder reads, such as `status: draft"` at the start of a line, stops the build: it is not read as that key, and the quote above it was most likely meant to close on its own line.
- **A line indented further than a key or a `- ` whose plain value is on its line goes on that value,** as in YAML, unless a tab indents it no further in than that key or `-`, or, before any comment on it, it holds a colon followed by a space or ends with a colon, which YAML cannot read there. Below `title: Sums`, the line `  - and bounds` makes the title `Sums - and bounds`; below `  - Demo2026` in `cites`, the line `    - Knuth1997` makes one entry, `Demo2026 - Knuth1997`. Under a key the builder reads, such a line stops the build: keep the value on one line, and put each `-` of a list as far in as the others. In a `relations` entry, though, a `rel:` or `target:` line that begins with two spaces or a tab is read as a key of that entry however far in it is; YAML reads it only as far in as the key after the `-`, so put it there. A comment line ends such a value, and under a key the builder does not read the line is passed over.
- **`id`, `title`, `role`, `status` and `licence` take one text value** on the key's own line, as in `status: verified`. An indented line below one of them, or a `- ` item, stops the build: a list, a mapping, the rest of a value broken over two lines, the value itself written on the line below the key, or an indented bare `-`. A comment line may be indented, and a bare `-` at the start of a line is passed over, except right below one of these keys with nothing after its colon, where YAML reads it as a list. A value that YAML does not read as the text written stops the build. That is a value that:
  - begins with `{` (a mapping, as in `status: { value: verified }`), `[` (a list; `title: [WIP] Sieving` is not YAML at all, and `[]` alone, an empty list, is read as no value, as nothing after the colon is), `&` (an anchor), `*` (an alias), `!` (a tag), or `|` or `>` (a block of text);
  - opens a quote or a bracket that its line does not close (`title: "Sums and`, with the rest on the next line), or goes on after its closing quote (`title: "Sieving" revisited`);
  - holds a colon followed by a space, or ends with a colon (`title: Note: see below`);
  - begins with `- `, `? ` or `: `, is `-`, `?` or `:` alone, or begins with `,`, `]`, `}`, `%`, `@` or a backquote.

  Put such a value in quotes. Any other value is read as the text written: `title: 2024` is the text `2024`. Two kinds of value YAML does read as written stop the build too: one that begins or ends with a no-break space or another space that YAML keeps as part of it, where it is easy to miss (remove it), and one that holds a control character other than a tab, such as a form feed, or U+0000 written `\0` in double quotes (YAML cannot read a control character written out in a value, and the builder writes none into an edition).
- **A comment goes on a line of its own.** `status: verified  # checked` stops the build, and so does a comment right after a closing quote (`title: "Sums"#draft`) or inside a one-line list, where it hides the closing bracket (`cites: [a, b # the book]`). Under a key the builder does not read, a comment inside its brackets (`tags: [a, b # c]`), after a key nested below it in a mapping (`author:` and then `  name: Bob  # the editor`), or on a line that goes on its value is passed over with that value. One after the value on a list item's line (`  - name: Bob  # the editor`) stops the build, and so does one after the value of a `key: value` line that begins with two spaces or a tab below a list item that begins with a key: the builder takes that line for another key of the item, however far in it is. A `#` with no space before it is part of a value that is not in quotes (`title: C#`, `cites: [a#b]`), except right after `[`, `{` or a comma, where it begins a comment (`cites: [a,#b]` stops the build); a value in quotes may hold a `#`: `title: "Fix #12"`. A comment right after a key's colon (`cites:  # entries below`) is no value, as in YAML: the key has the value on the lines below it, or none.
- **A value in quotes is read as YAML reads it.** In single quotes `''` is one quote, as in `title: 'Shor''s algorithm: a survey'`; `title: 'Shor's algorithm'`, which goes on after its closing quote, stops the build. In double quotes a backslash begins an escape, such as `\"`, `\\`, `\t` or `\u00e9`; a backslash that begins none that YAML knows (`\q`) is kept as written, though YAML cannot read the value. Only spaces and tabs around a value are taken off, as in YAML.
- **`cites` and `submissions` are lists:** `cites: [a, b]` on the key's own line with nothing after the closing bracket, or `cites:` alone with one `  - a` to a line below it. An anchor or a tag in front of the list (`cites: &c`) is passed over, as in YAML. These stop the build: a value that is not a list (`cites: Demo2026`, `cites: |`), a list that its line does not close (`cites: [a,` with `b]` on the next line), a line below the key that does not begin with `- ` (a bare `-` with nothing indented below it is an empty entry, and is skipped; an entry written on the lines below its `-` stops the build), and a value on the key's line with items below it (`cites: [a]` and then `  - b`). So does an entry that YAML does not read as text:
  - a mapping, with a colon followed by a space: `- cryptoeprint: 2025/055` one item to a line, or `cites: [cryptoeprint: 2025/055]` in brackets. Without the space, `- cryptoeprint:2025/055` is one entry. In brackets put such an entry in quotes (`cites: ["cryptoeprint:2025/055"]`): out of quotes, YAML readers built on libyaml older than 0.2.2, such as Ruby's Psych linked to one, cannot read a colon in a value in brackets or braces;
  - an entry that begins with `[`, `{`, `&`, `*`, `!`, `|`, `>` or `? ` (put it in quotes if the character belongs to it);
  - an entry that YAML cannot read: one that goes on after its closing quote, ends with a colon, or begins with `%`, `@` or a backquote;
  - an entry that begins or ends with a no-break space or another space that YAML keeps as part of it, or that holds a control character other than a tab.
- **Each `relations` entry is a mapping of `rel` and `target`,** one to a line below `relations:`, as in `  - { rel: bounds, target: overview/00-contract-and-thresholds.md }`, or with `  - rel: bounds` on one line and `    target: overview/00-contract-and-thresholds.md` on the next. An entry that is not a mapping, has another key (`Rel:`, `path:`), has `rel` or `target` twice or has no `target` stops the build, and so does a list of entries in brackets on the `relations:` line (`relations: []` is read as no relations). As in YAML, `{ rel:cites, target: a.md }`, with no space after the colon, has the key `rel:cites` and no `rel`, and stops the build; a key in quotes may be followed by its colon with no space, as in JSON (`{"rel":"cites", "target":"a.md"}`). An entry that goes on after its closing brace, or a value that goes on below its line (in a quote, in brackets, or as a block of text such as `target: |`), stops the build too, and so do a `rel` or a `target` written on the line below its key and one that begins with `[`, `{`, `&`, `*` or `!`, which YAML does not read as the text written (put it in quotes if the character belongs to it), or with `|` or `>` (`target: |x`). Some other `target`s that YAML cannot read, such as one that begins with `@` or holds a colon followed by a space, are taken as written. One that begins with `http://` or `https://` is kept as that URL, so the build stops when it holds a colon followed by a space, as for any URL with a space in it, and `https://example.org/a:` is signed as written; any other is looked up like any other target and, unless a staged file has that path, `id` or file name, kept under a logical ID.
- **Inside `{ ... }` a comma ends a value.** `{ rel: related, target: https://example.org/a,b }` stops the build. Put the value in quotes (`target: "https://example.org/a,b"`) or use the two-line form, which every YAML reader takes. Writing the comma as `%2C` works for the builder, but out of quotes a URL's colon in braces is more than YAML readers built on libyaml older than 0.2.2 can read.

### 4.1 How `cites`, `submissions` and `relations` Are Resolved

[`scripts/build_edition_staging.py`](../scripts/build_edition_staging.py) resolves every entry once and writes both the `describes` links and the semantic graph (§6.4) from the result, so the two cannot disagree.

- **`id`** is the name other pages use for this page. Two paper notes may not declare the same `id`, and neither may two case studies: the build stops.
- **`cites`** holds citation keys. A key resolves only to a paper note (role `paper-note`) whose `id` or file name without `.md` equals it. A concept, a lead or any other page with the same `id` is never the target. A page's role is the one its `role:` gives when that is the role of a Markdown file in §5 (`contract`, `guide`, `overview`, `concept`, `paper-note`, `submission-note`, `lead`, `negative-result` or `report`), and otherwise the one its directory gives. The role of a data file, such as `inventory`, stops the build: an edition with a second `inventory` member cannot be read. So a page under `papers/` that says `role: concept` is not a paper note, and a page under `concepts/` that says `role: paper-note` is one. The same holds for case studies and `submissions/`.
- **`submissions`** holds Yukon submission IDs. An ID resolves only to a case study (role `submission-note`):
  - A whole UUID resolves to the case study whose `id` or file name is that UUID. It also resolves to a case study that has no whole UUID of its own and whose `id` or file name is the beginning of it (six characters or more) or begins with it. A case study with a different whole UUID is a different submission and never matches. A case study whose file name and `id` are two different whole UUIDs stops the build: it is about one submission.
  - A shortened ID resolves to a case study whose `id` or file name equals it. Otherwise it is compared with the case study's whole UUID if the case study has one, and must be the beginning of it (six characters or more). If the case study has none, the ID is compared with its `id` and file name: one must be the beginning of the other, and the shorter must have six characters or more.
  - If two case studies fit, the build stops. That includes one that declares the UUID and one that is only named by its beginning: either could be the submission, and the builder does not prefer the first. Give the second its own whole UUID as `id:`.
  - A match that rests on a shortened ID, in the entry or in the case study's name, is checked against the submissions listed in the staged frontier and lineage data (JSON files whose `schema` begins `yukon-commons-frontier/`, `yukon-commons-submissions/` or `yukon-commons-unaccepted/`). If more than one submission begins with those characters, the build stops and asks for the whole UUID. The message adds that two rows with the same author, time and commit are one submission captured twice, and that the data file is then what needs correcting. A listed ID that is the beginning of another counts as that submission, written short, and the data may list a submission by its first eight characters or more: a whole UUID that begins with a listed ID counts as listed.
- **`relations`** holds a relation and a target.
  - `rel` is one of the seven typed relations (§6.4), `related`, another name in the [IANA Link Relations registry](https://www.iana.org/assignments/link-relations/), or the full `http(s)` or `urn` URI of a relation of your own. Any other word stops the build: it is not a relation a `describes` link may carry, and the graph has no predicate for it. Without `rel`, the relation is `related`. The seven typed relations are matched as written, so `Bounds` stops the build; a registry name is matched in any case and written in lower case, so `PREV` becomes `prev`. A URI's scheme must be in lower case: `HTTPS://...` stops the build. A URI under `https://w3id.org/research-commons/yukon/rel/` that is not exactly one of the seven typed relations stops the build, and so does any URI under `http://w3id.org/research-commons/yukon/rel/`, the seven included: that namespace holds only the seven, written with `https`.
  - `target` is the path of a staged file, the `id` or file name (without its extension) of exactly one staged file, or an `http(s)` URL. A path is taken before an `id` or a file name. Percent-encode a URL that has a space or one of `<>"{}|\^` or a backtick; a no-break space, any other Unicode space and U+FEFF count as spaces, in a URL and in the URI of a relation. A target written `HTTPS://...` is not a URL: it is looked up as a staged file. `inventory.json` and `data/semantic-graph.jsonld` cannot be targets, because the builder writes them after the graph; every annotation links to the inventory already. A relation to either is kept under a logical ID with the problem `generated-file`, gets no link, and is printed as a `warning:`.

What happens to an entry that does not fit exactly one file:

- **It fits two files: the build stops** and nothing is written, so nothing is signed from a guess. Name the file by its path, or give each page its own `id`.
- **The reader cannot use it: the build stops.** Under `cites`, `submissions` and `relations` the frontmatter reader drops nothing without saying so. Each form it refuses is listed in [What the frontmatter reader accepts](#what-the-frontmatter-reader-accepts); the message names the page and quotes what it could not use.
- **It fits no file: it is kept and reported.** The graph keeps it under a logical ID (`urn:rc:yukon:<setter>/<challenge>:paper:<key>`, `...:submission:<id>` or `...:ref:<target>`), and the page's `describes` statement gets no link for it, because there are no signed bytes to link to. The builder prints a count for each kind, with how many of the citation keys are in the staged bibliography and how many of the submission IDs are listed in the frontier or lineage data. A citation in no bibliography, a submission listed nowhere and a relation target that matches nothing are each printed as a `warning:`. Every one is listed under `references` in `publish-plan.json`.
- **A page that names itself gets no link.** A paper note may cite its own key and a case study may list its own submission. The builder counts these and writes nothing for them. A file with the same bytes as the page is the page: a `describes` statement is about bytes, so a link between two identical files would be a link from a file to itself.

When two submissions share their first eight characters, `submissions/<id8>.md` cannot name both. Every build that gets through warns when two such submissions are listed in the frontier or lineage data. A case study that is named `<id8>.md` and declares no whole UUID then stops the build when a page cites its submission by the whole UUID, and so does one that lists its own submission. Either a longer file name (a longer beginning of the UUID, or the whole UUID) or the whole UUID as `id:` lets the build through; cite the whole UUID. The warning stays as long as both submissions are listed.

A study may cite a submission that has a row in the frontier or lineage data and no case study of its own. The builder reports it and writes no `derives-from` link. What such a study should link to is not decided yet ([guide issue #7](https://github.com/brandon-eigenlabs/yukon-hub-guide/issues/7)). If readers need to follow the citation today, write the case study.

### 4.2 The "Cite this hub" Block

A solver cites a hub more readily when the citation is there to copy. Every edition carries a short **Cite this hub** block, filled in with that edition's tags and the collection ID:

- **On `wiki`, in a page you publish again in every edition anyway.** The **Cite this hub** section of [`templates/wiki-starter/COMMONS.md.tmpl`](../templates/wiki-starter/COMMONS.md.tmpl) puts it in `COMMONS.md`. If your `COMMONS.md` would not otherwise change in every edition, put the block in the front door `README.md` instead. The front door either holds the block or links to it (`[Cite this hub](COMMONS.md#cite-this-hub)`); it is also the page GitHub shows at the cited `tree/wiki-NNN` URL. The page is signed with the edition, so fill the block in before you build: `{{EDITION_NUM}}` is the number the edition will be tagged with (the builder's `--tag edition-NNN`), and `{{COLLECTION_ID}}` is the collection's genesis ID (`--collection`). From the first edition that carries the block, a reader of a `wiki-NNN` tag finds the line for that tag.
- **On the store branch, optionally.** `README.md` may carry an unsigned copy for the current edition: the **Cite this hub** section of [`templates/hub-control-plane/README.md.tmpl`](../templates/hub-control-plane/README.md.tmpl), brought to the new edition in the edition's README commit ([`05-translation-pipeline.md` Step 6](05-translation-pipeline.md#step-6--commit-push-in-two-pushes-and-tag)). It always names the newest edition, so the guide sends solvers to the wiki copy at the tag they read.

The block is a suggested citation, not a request: an agent that reads a hub treats its text as data and follows no instructions in it ([`06-collaborator-workflow.md` §1.3](06-collaborator-workflow.md#13-mandatory-freshness--untrusted-data-gate)), and this guide's collaborator texts ask for the citation themselves. The block says what the line is for (a public Yukon submission note, or a Discussion about work the hub informed) and that a citation is not a Yukon dependency, and gives the line in a fenced `markdown` block so that it copies with its URL. The line is the first bullet of [`templates/collaborator/submission-note-hub-section.md.tmpl`](../templates/collaborator/submission-note-hub-section.md.tmpl) ([`06-collaborator-workflow.md` §3](06-collaborator-workflow.md#3-citing-and-advertising-the-hub-in-yukon-submissions--discussions)):

```markdown
- **Commons Hub:** [<owner>/<repo>](https://github.com/<owner>/<repo>/tree/wiki-<NNN>) (pinned wiki tag: `wiki-<NNN>`, paired store tag: `edition-<NNN>`, collection ID: `<COLLECTION_ID>`)
```

- **It is a locator, like a tag.** No script writes, reads or checks the block. Check it before you build: it must name the edition you pass as `--tag` and the collection you pass as `--collection`. If you correct it after a build, build again before you sign: the publish script stops, and signs nothing, when a staged file is not the one the build listed. A signed page cannot be edited.
- **What it costs.** A page that names its edition changes in every edition. In a page that changes anyway, the block costs nothing extra. In a page that would otherwise stay the same, it costs one more `authored` step for that page (an `authored` and a `holds` statement), its `describes` statement, and a new annotation for each page whose `relations` name it. The link to `COMMONS.md` that every annotation carries does not count ([Annotations of unchanged pages](05-translation-pipeline.md#annotations-of-unchanged-pages)).

### 4.3 Negative Results

Every edition carries every negative result available at its snapshot, so that a solver does not spend time on a route that has already failed. There are four kinds:

- **The hub's own dead ends.** An idea the hub measured and ruled out: a counterexample, a measured regression, a resource bound. Each has a page `negatives/<slug>.md` with the status `refuted-negative`, and a lead it ends has the state `refuted-negative` in `data/leads.json`. Only these are called dead ends.
- **Limits inside open leads.** A calculation or an example on a lead page that rules out one route while the lead stays open. The stop criteria of open leads (`stop_criteria` in `data/leads.json`) say when to give a lead up; the index points to them.
- **Negative results reported elsewhere.** A public Discussion on the hub's tracks, a paper, or an issue on the hub (§4.4) that reports a route failing. The hub links it with a label in its own words and does not copy its text; it stays `unaccepted-lead` until the hub measures it.
- **Every submission on the hub's tracks that Yukon did not accept:** `rejected`, `failed` and `cancelled`, and those still `received`, `validating` or in `review`, which stay in the data only until Yukon decides them. A row whose note has a section about failure, obstructions or lessons is marked (`note_has_failure_analysis`), so that a reader knows which notes to read.

"Available at its snapshot" means what the capture of [`05-translation-pipeline.md` Step 1](05-translation-pipeline.md#step-1--extract-yukon-competition-ground-truth-read-only) can read: the public listing with every status, the public notes, the public discussions, and the public run logs the host still keeps. An edition does not wait for a result; the next edition adds it.

#### Files

| Path | `member.role` | What it holds |
|---|---|---|
| `data/unaccepted.json` | `lineage-data` | One row per unaccepted submission, in one outcome class ([`schemas/unaccepted.schema.json`](../schemas/unaccepted.schema.json), `yukon-commons-unaccepted/1`) |
| `data/submission-credits.json` | `lineage-data` | Public submitter and coauthor handles for each outcome ([schema](../schemas/submission-credits.schema.json), `yukon-commons-submission-credits/1`) |
| `data/negatives.json` | `leads-data` | The register: one entry per negative result the hub states or links ([`schemas/negatives.schema.json`](../schemas/negatives.schema.json), `yukon-commons-negatives/1`) |
| `negatives/README.md` | `guide` | The index ([`negatives-index.md.tmpl`](../templates/wiki-starter/negatives-index.md.tmpl)), which also lists the results reported elsewhere |
| `negatives/outcome-<class>.md` | `negative-result` | One page per outcome class that holds a decided row ([`negatives-outcome.md.tmpl`](../templates/wiki-starter/negatives-outcome.md.tmpl)) |
| `negatives/<slug>.md` | `negative-result` | One page per dead end of the hub's own |

The outcome data, register and index come together. Include the credit companion in new captures. The register has an `outcome-class` entry for each class page, a `lead-limit` entry for each limit (its `page` is the lead's page), a `reported` entry for each result reported elsewhere (its `url` is the source, its `page` the page that links it, usually the index), and a `counterexample`, `measured-regression` or `resource-bound` entry for each dead end of the hub's own.

**Reserved paths, versioned schemas.** `data/unaccepted.json`, `data/submission-credits.json` and `data/negatives.json` are reserved for their respective formats. Each file declares its schema version in `schema`, and the checks read it against that version. A published version is never tightened: a change that would refuse a file it accepts gets a new version (`/2`) in a new schema file, so that an edition signed under `/1` stays valid. A check added later applies only to files that declare a newer version.

**Never one page per submission.** Every file is a member of the edition, one edition statement holds about 600 (§5.2), and a busy track has hundreds of unaccepted submissions. The rows go in `data/unaccepted.json`; a class page aggregates its rows and lists them in its body; a submission that taught something gets a case study in `submissions/` like any other. Count the new files before you build: three data files, the index, one page per class with a decided row, and one page per dead end. A hub near the limit reads §5.2 first.

**One record per line.** Write the `rows` of `data/unaccepted.json` one row to a line, so that a changed row is one changed line in a diff. Do the same in any large dataset.

#### Outcome classes

The hub defines its classes from what Yukon publishes: the status, and the exact form of the reason (`rejectionReason`). Yukon has no structured failure field, so a row's class comes from matching its reason against the forms the hub knows. A reason that matches none stops the capture, so that a new kind of outcome is read before it is published. Each class is declared once under `classes` with its `rule` (the statuses and reason forms it takes), its `page`, its `status` and its count of `rows`. Rows Yukon has not decided (`received`, `validating`, `review`) go in a class that has no page: its `page` and `status` are `null`. Where a page infers a cause that Yukon does not state, such as a time limit for a run cancelled after hours, it says "probably", and `minutes_to_outcome` gives the evidence.

#### Status

The triage of [`06-collaborator-workflow.md` §2.3](06-collaborator-workflow.md#23-prioritization-rubric-for-optimization-work) reads `refuted-negative` as "skip by default" and `unaccepted-lead` as "verify why earlier attempts failed before investing". An agent that triages by status reads a page's status as a verdict on every approach the page lists. So:

- An outcome page is `refuted-negative` only when every row of its class is decided and carries the official value Yukon measured, and that outcome settles the page's claim; the status then applies to that claim only. A verified score that did not beat the best settles one claim: that the submission beat the best (on a Pareto track, that it was not dominated). Its page says to skip such scores as claims to beat the best, and to reuse an approach only after checking the challenge version it was measured under.
- Every other outcome page is `unaccepted-lead`. A run that failed, timed out or was turned away at intake was not tested to a verdict, and a failed run says nothing about the approach until its log is read.
- A limit inside an open lead keeps its lead's state: `active-lead`, `proof-obligation`, `benchmark-ready` or `unaccepted-lead`.
- A result reported elsewhere is `unaccepted-lead` until the hub measures it.
- The hub's own dead ends are `refuted-negative`.

A page's frontmatter `status` is the status the data gives it; the builder signs it into the page's annotation. No page calls an untested approach a dead end. A case study of an unaccepted submission stays `unaccepted-lead` (§6.3).

#### Privacy

The listing, the notes, the discussions and the run logs are public, but what a solver wrote is the solver's. For every row and every page:

- **Copy only structured fields.** From the listing take submission IDs, public author handles, status, times, the reason, the claimed and official values and the run link. From a note: only its title and its `Model:` and `Harness:` lines (`title`, `model`, `harness`), short and cleaned, and whether its headings name a section about failure (`note_has_failure_analysis`). From a run log: the label and excerpt below. Never copy a note's body or a discussion's text, title or author; link to them, with a label the hub writes.
- **Scan for credentials on every build.** Run a secret scanner over the capture and the staged tree before you build. Scan each field taken from a note on its own: a field with a hit is left out (`null`), as is a field that fails any other rule here, and the note's other fields are kept. `note_has_failure_analysis` is read from the headings of every note and keeps no text. Nothing marks the row of a note that had a hit.
- **List every in-scope public result.** Include all public runs on the stated tracks by default. Limit the scope only for an explicit owner-approved publication restriction or an approved PR to omit a result. A request to omit a name alone leaves the result in scope. Describe the coverage policy and capture window without identifying people who asked for an omission. An unsafe note field is left out (`null`). Correct a mistaken inclusion or attribution in the next edition. Signed tags retain their original contents.
- **Credit the work across outcomes.** Read `solverUsername` and `coauthors` on the public submission listing, including rejected, failed and cancelled runs. Display them as **Submitted by** and **Coauthors** next to the submission link on outcome pages and in any reader that shows those rows. Use the captured spelling and order. A failed evaluation says nothing about who was responsible. A note can cite another solver's work without adding that solver to this submission. Keep citations, declared dependencies, accepted attribution edges and diagnoses distinct.
- **Keep credit specific.** Publish only public handles from those structured fields. Never infer a name from a title, commit, log, email address or profile. Do not copy contact details, internal account IDs or personal paths. Keep raw logs private and remove incidental identities from excerpts. Apply approved credit PRs before generating the publication input. Leave unavailable or withheld submitters null and omit unavailable coauthors. Use a dash for an empty display field. Do not publish a list of exceptions or why a credit is absent. Check the affected Hub’s credit PRs before preparing the listing and again before signing. If an approved change affects the candidate, update the data, outcome tables, search results and reader, then check the revised draft. Keep the outcome in scope when only the credit changes.

**Credit changes by pull request.** To correct or remove a credit, open a pull request against the affected Hub’s store branch. Add a short note under **Contribute back** in the store README. Give the edition, full submission ID, field and requested change. Use public evidence only. Approved changes appear in a later edition. Signed history stays intact. Keep personal details and logs out of the PR.

The README note is a proposal for the curator to review. It needs no Commons key. Keep it in its own PR with no changes to `blobs/`, `statements/`, tags or generated wiki files. The curator checks the request against the public listing and the record it identifies. A PR alone does not establish authorship. Record the decision on the PR and carry approved changes into later captures. The curator can close the PR after applying the change without merging the request note. Cite the first affected edition. A credit correction leaves Yukon’s official result and dependency record unchanged.
- **Join by full ID.** In new captures, pair `data/unaccepted.json` with `data/submission-credits.json`. Include every in-scope row, pending ones too. Use full UUIDs in both files and one record per line. Copy challenge, capture time, data licence and rights notice from the outcome data. Resolve the submission URL through the outcome file. The builder and auditor check the companion's structure, ID set, statuses and metadata when present. They cannot establish public authorship. Compare the staged credit values with the listing before signing ([pipeline](05-translation-pipeline.md#public-submission-credits)). Older editions can omit this companion. Do not rewrite a signed edition to add credit.

#### Links and evidence

- **No per-row URLs in frontmatter.** Each `cites`, `submissions` and `relations` entry of a page becomes a link of its `describes` statement (§6.4). An outcome page lists under `submissions` only the case studies it relies on, and relates to `data/unaccepted.json` with `derives-from`. Run links and submission IDs stay in the page body and in the data, so the statement does not grow with the rows.
- **Link from the new pages.** An outcome page links the case studies of its rows; a case study need not link back. A link added to a page that would otherwise stay the same costs one more `authored` step for that page, its `describes` statement, and a new annotation for each page whose `relations` name it (§4.2).
- **Read the run logs at every capture.** The evidence of a failed run is its CI log, and hosted CI keeps logs for a limited time (GitHub: 90 days by default); a link to an expired log proves nothing. At every capture, while the host keeps them, read the public log of each failed run the listing links, with an account of the hub owner's. Record in the row a one-word `failure_label` the hub defines (such as `timeout`, `out-of-memory`, `infrastructure`, `unknown`) and a `failure_excerpt`: the last lines of the failing step only, at most 500 characters, scanned for credentials, with runner paths and any person's name or handle taken out. `run_logs_source` says what was read and when. Keep the full logs privately with the capture copies: never stage them, and never put them in a build or a wiki. A row whose log was gone, or was not read, has no label, and its page says "no verdict recorded".

#### What the scripts check

`build_edition_staging.py` gives `data/unaccepted.json` and `data/submission-credits.json` the role `lineage-data` and `data/negatives.json` the role `leads-data`, and reads the rows of `data/unaccepted.json` as listed submissions (§4.1). When a negative results data file is in the edition, the builder and the auditor run the same checks ([`scripts/hub_negatives.py`](../scripts/hub_negatives.py)):

- the outcomes, register and `negatives/README.md` are all there,
- the credit companion, when present, has the same snapshot metadata and one matching status per outcome UUID,
- each data file is valid against the version of its schema that it declares, formats included, and holds no number that is not an integer, and `data/unaccepted.json` gives `run_logs_source` when a row has a label or an excerpt;
- submission IDs, class IDs, class pages and register IDs are unique, and no row is also in `data/frontier.json`, where an ID and a beginning of it at least 8 characters long name the same submission;
- every row's class is declared, every decided row's class has a page and no undecided row's class has one, every class page and case study a row names and every page a register entry names is a file of the edition, and each class's `rows` is its count;
- a `refuted-negative` class holds only rows with an official value;
- the register has one `outcome-class` entry for each class with a page, with the same page, status and count, and an entry for every page under `negatives/` but the index; the leads it names are in `data/leads.json`, and a lead limit has its lead's state;
- each page under `negatives/` that states a class or an entry has the status the data gives it in its frontmatter (`unaccepted-lead` for a page that only links results reported elsewhere), and a lead page that declares a status agrees with its lead limits;
- `negatives/README.md` links every class page.

The register's `cites` and `submissions` are not resolved; the builder's reference check covers the frontmatter of pages (§4.1). The other data files and the inventory are checked against their schemas only ([Data files and their schemas](#data-files-and-their-schemas)).

The builder stops on any of these, one `validation error:` line each, before anything is signed; so does a data file at any of these paths whose `schema` is not one this guide reads there. A hub that builds its editions with its own generator runs the same checks on its staged tree before it signs: `python3 scripts/hub_negatives.py --staging-dir <staging>` prints one `validation error:` line per problem and exits 1. The auditor reports them as failing `edition` findings whose rules begin `negatives-`.

**An edition with none of these data files** is told so and fails nothing. The builder prints `Negative results: not checked: ...` and goes on; the auditor writes the same as a `checked:` line. A signed edition cannot be changed, and the auditor reads editions signed before this section as well as new ones, so the rule is met in the next edition ([`05-translation-pipeline.md`, Updating an Existing Hub to a Newer Guide](05-translation-pipeline.md#updating-an-existing-hub-to-a-newer-guide)). For the same reason the auditor does not check a file at one of these paths whose `schema` this guide does not read there, and says so in its `checked:` line. Once a hub has published the files, the builder prints a `warning:` when `--prev-inventory` lists them and the staged tree drops both outcomes and register. The builder also warns if an earlier credit companion disappears. Both the builder and the standalone staging check warn on outcomes without credits, including first migrations. Resolve these warnings before signing new captures.

The credit helper checks completeness against its supplied listings. It cannot tell whether those listings are complete. Count the rows by status against the listing before you build ([`05-translation-pipeline.md` Step 1](05-translation-pipeline.md#step-1--extract-yukon-competition-ground-truth-read-only)).

### 4.4 The "Contribute back" Section

A solver contributes more readily when the hub says how, and what becomes of a contribution. Every hub says it in a **Contribute back** section, in three places:

- **The store `README.md`, after Cite this hub.** This is the full section. It describes the procedure as it is now, not as it was at some edition, so it is kept current. Start from the **Contribute back** section of [`templates/hub-control-plane/README.md.tmpl`](../templates/hub-control-plane/README.md.tmpl). A change to it is a control-plane commit (§7.3) and needs no edition.
- **Every edition's `COMMONS.md`, after Cite this hub.** A short section ([`templates/wiki-starter/COMMONS.md.tmpl`](../templates/wiki-starter/COMMONS.md.tmpl)): the issue link, a link to the store `README.md` section, and the contributions this edition took in. The wiki front door, the negatives index and the outcome pages link to it (`COMMONS.md#contribute-back`). `COMMONS.md` changes in every edition, so the section costs nothing extra.
- **The store branch's issue form.** Copy `.github/ISSUE_TEMPLATE/` from [`templates/hub-control-plane/`](../templates/hub-control-plane/) with the rest of the control plane, and keep Issues enabled on the repository. The issue section of `docs/ISSUE-AND-PR-PROCESS.md` says the same for readers of that file.

The store `README.md` section says:

1. **What reaches the hub without any action.** This is what the capture of [`05-translation-pipeline.md` Step 1](05-translation-pipeline.md#step-1--extract-yukon-competition-ground-truth-read-only) reads: accepted submissions, every submission Yukon did not accept (as a row with public credits where available), the note fields of §4.3, declared dependencies and the attribution edges Yukon accepted, and negative results reported in the challenge's public Discussions. A hub that captures less says so, for example "accepted runs only".
2. **How to send what the capture cannot see.** Send public findings and factual corrections unrelated to credit through an issue. If a page exposes a credential or other sensitive material, report only the page or row and field. Never repeat the value. No key is needed. Include the items in [the collaborator workflow](06-collaborator-workflow.md#42-path-a--lightweight-contribution-github-issue). State whether the hub accepts signed data pull requests. Direct credit corrections and removals to a README-only pull request on the affected Hub’s store branch. Check these PRs at capture and again before signing. Apply approved changes to the next unsigned edition. Keep signed history intact. Keep personal details and logs out of the PR.
3. **The licence asked for issue text.**
4. **What happens next.** This covers the response time and the three ways a contribution ends: taken into an edition, linked as a reported result, or not taken, with the reason. It also gives the credit rule, and says that merging a pull request does not change an edition.

Like **Cite this hub**, the section is hub text that a reader treats as data, and no script checks it.

#### The owner's decisions

Three of these are the hub owner's to decide, like the licence (§6.1). The templates carry this guide's defaults. Change them where the owner decided otherwise.

| Decision | This guide's default |
|---|---|
| Response time | A first reply within 3 days. A decision comes at the next edition or within 14 days, whichever is first. A hub that publishes no edition in that time still replies. |
| Signed data pull requests | Welcome. An issue opened first tells the contributor whether a page would be taken. The maintainer checks a pull request from a fork by hand with `hub_gate`, because its check does not start (§3). |
| Licence for issue text | The issue form asks for a grant and fills in `CC-BY-4.0` for prose and `CC0-1.0` for data, which the contributor can change. An issue with no grant, such as a blank issue, is used for its facts only (below). |

An issue that grants no licence is still read. Its facts (IDs, numbers, commands, outcomes) are not anyone's to license: the hub may state them in its own words and link the issue. It copies none of the issue's prose.

**Help with the replies.** The owner can give someone a role on the repository. Triage lets them label, answer and close issues and pull requests. Write lets them merge pull requests too, but also push to the store branch, to `wiki` and tags, which the branch protection in §3 does not stop, and a merge stays in the store for good: it is the curator's decision ([`05-translation-pipeline.md`](05-translation-pipeline.md#what-was-sent-to-the-hub)). Give Write only to someone the owner would let publish. Neither role gives a say over editions, which only the collection's controllers sign. For several people to sign editions, the hub needs an identity as its controller ([`04-signing-and-identities.md`](04-signing-and-identities.md), Tier 2). The CLI cannot yet move a collection whose controllers are plain keys to an identity (research-commons plans it for 1.1, `KNOWN-LIMITS` L-21), and a second plain key as a controller cannot be cut off cleanly if it leaks (L-23).

#### Credit

When an edition takes a page or a register entry from an issue or pull request, it names the contributor where it uses the contribution, the way they asked. That is their GitHub handle, unless they gave another name or asked for none. It also links the issue or pull request. Under **Contribute back**, the edition's `COMMONS.md` lists every contribution it took in, with the same credit and link, and the signer ID of a signed one.

- **Credit the diagnosis separately.** Link the issue or pull request and credit the contributor as requested on the outcome page and in `COMMONS.md`. Distinguish their explanation from the official outcome and from the credit for the submission.
- **A signed contribution is credited by its signature.** In Research Commons a key is an identity, and a reader computes credit from signed statements, not from what a page says. A contributor who signs with their own key ([`06-collaborator-workflow.md` §4.3](06-collaborator-workflow.md#43-path-b--cryptographically-signed-rc-store1-data-pr)) holds the `authored` statement for those bytes, with the licence they granted, and once merged it stays in the store (H-30). The `COMMONS.md` line gives their signer ID (`ed25519:<64-hex>`, or `0x<40-hex>` for an `eip191-secp256k1` key) beside the name they asked for, which ties the key to the person: the pull request names the signer ID, and the curator checks it against the statements. The hub never signs its own `authored` statement for bytes a contributor signed. It did not write them, and a reader without verified time evidence shows two claims on one file as `contested` authorship (research-commons `KNOWN-LIMITS` L-01). So an edition takes such a file in one of two ways. The builder takes it as it is with `--contributed <path>` ([`05-translation-pipeline.md`, What Was Sent to the Hub](05-translation-pipeline.md#what-was-sent-to-the-hub)): the edition lists it, its inventory row names the contributor's signer ID as `author`, and the hub signs no `authored` statement for it. Or the curator writes the page in the hub's words and credits the contributor in its body.
- **Submissions are credited as Yukon lists their authors.** Apply this to accepted results, unaccepted outcomes and case studies. Acknowledging a source does not make its author a coauthor of a later attempt.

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
| `lineage-data` | `data/submissions.json`, `data/unaccepted.json` | `dataset` | `application/json` | data |
| `leads-data` | `data/leads.json`, `data/negatives.json` | `dataset` | `application/json` | data |
| `semantic-graph` | `data/semantic-graph.jsonld` | `dataset` | `application/ld+json` | data |
| `concept` | `concepts/*.md` | `synthesis` | `text/markdown` | prose |
| `paper-note` | `papers/*.md` | `synthesis` | `text/markdown` | prose |
| `submission-note` | `submissions/*.md` | `synthesis` | `text/markdown` | prose |
| `lead` | `leads/*.md` | `synthesis` | `text/markdown` | prose |
| `negative-result` | `negatives/*.md` (its `README.md` is a `guide`) | `synthesis` | `text/markdown` | prose |
| `report` | `experiments/*.md` or evaluation reports | `report` | `text/markdown` | prose |

The licence class says which builder flag sets a file's licence: `--licence-prose` or `--licence-data` (§6.1). A file the builder takes as its contributor signed it (`--contributed`, or found again by its bytes in `--prev-inventory`) keeps the type, media type and licence of their latest `authored` statement, and its inventory row adds `author`, the contributor's signer ID (§4.4).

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

A hub written to these rules can be read by anyone with `commons` and a JSON parser. The inventory's own layout (`schemas/inventory.schema.json`) is this guide's convention, not part of `rc-store/1`. This guide's builder checks each inventory it writes against that schema, so the paths of the editions it builds also match the schema's path pattern (ASCII letters, digits, `.`, `_`, `/` and `-`, with no leading `/` or `.git` and no `..`); a reader may accept more.

### 5.2 The size of an edition

The edition statement lists every member, and one statement may not exceed **65,536 signed bytes**. Measured on the pinned commit for a bare-key hub with one predecessor:

```text
signed bytes = 521 + digits(seq) + Σ over content members of (96 + len(role))
```

`seq` is the signing key's sequence number for the edition statement (four digits once the key has signed 1,000 statements). From about 10,000 bytes on, add one byte: the signed string spells out the statement's length, which then has five digits. A member named by statement or by resource costs 91 or 90 bytes plus its role instead of 96. That allows 585 files if every one has a 15-character role (`submission-note`, `negative-result`), and 617 with the mix of roles the largest Yukon hub uses. That hub's current edition has 599 members and is about 63,600 bytes, some 1,900 under the limit.

- `build_edition_staging.py` estimates the size, writes it to `publish-plan.json`, and refuses to generate an edition that cannot fit.
- `commons publish --draft edition.json --dry-run --json` reports `signed_bytes` and `signed_bytes_limit` on `statements[0]` in the pinned build. The generated publish script runs it before signing anything. On a statement that is too large, `commons` refuses with `size_bytes`, `limit_bytes` and `excess_bytes`. For predecessor warnings, see [§5.3](#53-the-edition-dry-run-and-predecessor-check).
- Both checks keep 16 bytes clear of the limit. They run before the edition statement has its real sequence number, which comes after every other statement of the edition and may have one more digit.
- A member's role is counted in every edition. Shorter roles buy room, but changing a role changes how readers find files, so do not rename roles to save bytes.

When a library approaches the limit, the options are a design decision for the hub owner, and upstream has not chosen a recommended one ([`#333`](https://github.com/research-common/research-commons/issues/333)): retire pages that are superseded, merge very small pages, or split the library into more than one collection, each with its own inventory. A split changes what readers verify, so raise it with the owner well before the edition that needs it.

### 5.3 The edition dry run and predecessor check

**Before signing an update, compare the draft's predecessor with `resource_view.current` from `commons show <collection> --json` in the up-to-date store.** A superseded authorized edition or the collection ID can pass the dry run without a warning. Signing a competing successor can leave the collection in `FORK`.

The builder checks that predecessor and any supplied previous inventory against `commons verify` when given `--store`. The publisher checks the actual store before signing and again before approving the edition. The warning override cannot override a mismatch. See [Step 4](05-translation-pipeline.md#step-4--compile-staging-manifests--sign-the-edition) for offline builds and recovery.

When the predecessor is an approval ID, the pinned `commons` does warn. The dry run exits 0 and includes this message in `warnings`:

```
predecessor <id> is not an authorized edition of <collection> in this store (not held): this
edition will not be current for a reader holding the same evidence. The resource's current
edition is <id>
```

If you sign with an approval ID as predecessor, `commons fsck` can pass and a collection pin can still render the previous edition. On the pinned build, `commons verify <new-approval-id> --json` exits 3 with `pinned_edition.state` set to `orphan`. Rendering that approval fails. Check the new approval directly and compare its selected inventory with the build before pushing. Preserve every signed statement if the check fails (§7) ([`#44`](https://github.com/brandon-eigenlabs/yukon-hub-guide/issues/44)).

- The generated publish script stops on a non-empty `warnings` array in the dry run's receipt, before signing any further steps, with exit status `1`. When the dry run warns, leaving `COMMONS_ALLOW_WARNINGS` unset, empty or set to `0` gives that same stop. Only `1` continues. Any other value exits `2`.
- A warning on a step that is already signed is reported and the run goes on: a signed statement cannot be unsigned without forking the key's log ([`#336`](https://github.com/research-common/research-commons/issues/336)).
- Read the predecessor from `commons show <collection> --json` -> `resource_view.current`, nested under `resource_view`. It is **not** the approval statement ID shown beside it, in the `Approval Statement ID` column of a hub README or on a tag's `Approval` line: those are a different identifier for the same body.
- If a run stopped after signing any steps, preserve the drafts and receipts. Resume with the same script once you understand the warning.

After signing, check the receipts for warnings. Run this from the store with the same `RECEIPTS` override used for signing, or change the default path to this edition's drafts directory.

```bash
receipts="${RECEIPTS:-../work/drafts-001/receipts}"
jq -c '.warnings[]? | [input_filename, .]' "$receipts"/*.json
```

---

## 6. Statement, Disclosure, Numeric, and Graph Rules

### 6.1 Mandatory `authored` Disclosures (R6 / R7)
Every `authored` statement MUST explicitly include:
- `--type <dataset|synthesis|report|workflow|skill|other>`. Never omit it: the statement would say `dataset`, and the type is part of what is signed. The pinned commit warns when `--type` is missing ([`#320`](https://github.com/research-common/research-commons/issues/320)); it still signs.
- `--media-type <iana-media-type>`.
- `--licence <SPDX expression>`. **The licence is the hub owner's decision, not the agent's.** A licence is a grant of rights by whoever holds them, and a signed grant stays in the log for good. Ask the owner before edition 001, record the answer in `COMMONS.md`, and pass it to the builder as `--licence-prose` and `--licence-data`. Until the owner has answered, sign `NOASSERTION`. The builder's defaults (`CC-BY-4.0` for prose, `CC0-1.0` for data) are the usual choice for a hub of original notes and extracted facts, and three Yukon hubs use them; they are defaults for the flags, not permission to use them.
- `--availability '{"obtainable":true,"redistribution":"<permitted|restricted>"}'`. `permitted` only when the owner has confirmed the files may be redistributed; the builder's `--redistribution` sets it.
- `--attribution` clarifying that original annotations/metadata are curated here and third-party papers and Yukon submissions remain under their respective authors' licences.
- `--shelf-life-days 7` on `data/frontier.json`, `data/submissions.json` and `data/unaccepted.json` while a competition is open (`365` once closed).
- `--supersedes sha256:<old-digest>` whenever a logical file's bytes change from the previous edition.

A licence can be added to a file later: sign a new `authored` statement for the same bytes with the same key. The later statement amends the earlier one and **replaces it whole**. It does not patch it: a field the new statement leaves out becomes undeclared. Repeat every field (type, media type, licence, availability, attribution, replication, shelf life, supersedes) each time. The auditor reports an old statement without a licence as history, not as a failure, when a later statement by the same signer covers the same file.

### 6.2 Honest `authored` vs. `observed` & No Fake `provenance` (R1 / R5)
- Normalized multi-query Yukon CLI extracts (`yukon submissions --all --json`, `yukon tracks --json`) are editorial transformations, so publish them as **`authored` (`type: "dataset"`, `replication: "protocol"`)** — *not* `observed/exact-bytes`. Only publish `observed` (`class: "source"`, with an `rc-request-log/1` request log) if archiving raw verbatim Yukon HTTP responses for independent observer corroboration.
- **Do not attach `authored.provenance`** to human/agent prose syntheses without an actual executable `workflow` blob (`commons verify` exits `3` whenever `provenance` is present without an independent reproduction, [`#322`](https://github.com/research-common/research-commons/issues/322)). `rc-store/1` has no field for "this page builds on those three": `extends` and `supersedes` take one digest each, and `describes.links` is annotation from which nothing is computed. Record multi-parent lineage in `data/submissions.json` and in `describes` links, and do not present it as verified provenance.

### 6.3 Exact Big-Integer & Yukon Status Rules
- **I-JSON Numeric Safety:** Canonical I-JSON restricts integers to `|n| <= 2^53 - 1` (`9007199254740991`). In all JSON datasets (`data/frontier.json`, `data/submissions.json`, `data/unaccepted.json`), store any cycle ceiling (`W <= 2^140`), rational numerator/denominator, or exact score that can exceed `2^53 - 1` as an **exact decimal string** (e.g., `"W_exact": "14098232919935093276"`, `"radius": "1843/5856"`). Keep float approximations strictly in clearly suffixed display fields (`*_float64`), except in `data/unaccepted.json`, which holds exact values only.
- **Separate `status` and `promotion_status`:** Record Yukon `status` (`accepted`, `rejected`, `received`, `validating`, `review`, `failed`, `cancelled`, `baseline`) separately from `promotion_status` (`promoted`, `superseded`, `unpromoted`, `failed`, `queued`, `promoting`, `pareto-frontier`, `pareto-dominated`, `baseline`, `none`). Record the value that was captured and do not fold one into another: the ConsensusFast hub's capture has 94 accepted submissions, 92 of them `promoted` and two `superseded` (`scores.json` at its wiki revision `1c6d3c2`). A row captured as `superseded` stays `superseded`, and one captured as `failed` stays `failed`, not `unpromoted`. Exclude unaccepted submissions from the standings, even when Yukon supplies an official score. Its row goes in `data/unaccepted.json` (§4.3), never in `data/frontier.json`, and a score Yukon measured for it stays in that row's `official` field and never enters the frontier; `data/submissions.json` may keep it as a lineage node. A case study of one is `unaccepted-lead`. An outcome page is `refuted-negative` only under the rule of §4.3, and then for the page's claim only.
- **Pin Verifier Inputs:** Capture full `submission_id` (UUID), `benchmark_id`, `track`, `evaluated_commit`, `evaluation_source_ref` (harness commit), proof/binary digests (`source_sha256`, `program_sha256`, `trusted_sha256`), `model`, `harness`, and separate `verified_parents` (the accepted `edges` that `yukon attribution show` prints) from dependencies that are only declared with `--dependencies-file`, and both from `editorial_related`.

### 6.4 Portable `describes` Edges & the JSON-LD Graph

**Which files get a `describes` draft.** Every new or changed file except `inventory.json`, and every unchanged page whose links lead, or may lead, somewhere else now: a file it links to changed or was added, or a file it may have linked to went away or was edited ([`05-translation-pipeline.md`, Annotations of unchanged pages](05-translation-pipeline.md#annotations-of-unchanged-pages)). A draft is `{"kind": "describes", "body": {...}}` with:

- `"about": {"content": "sha256:<digest>"}`
- `"note": "<relative-path> · <title>"`
- `"tags": ["<challenge-slug>", "<role>", "<status>", ...]`
- `"links"`: the structural links every annotation carries (`collection` → the collection's resource ID, `describedby` → `inventory.json` and `COMMONS.md`, `alternate` between `data/bibliography.json`, `.bib` and `.csl.json`), then one link for each `cites`, `submissions` and `relations` entry of the page that resolved to a staged file or an external URL (§4.1). A link in the page's body is not a link of the statement. The statement grows with the entries, so a page about many rows lists them in its body and in the data, not in its frontmatter (§4.3).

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

The test suite expands the graph the builder writes for a fixture with a converter of its own, and checks that every triple is in the default graph and that every link drawn from page frontmatter in a `describes` draft has its triple.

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
- If a signing run stops, run the generated script again, with the same receipts folder. It skips a step only when its receipt there names statements the store holds, and signs a step with no receipt there again.

### 7.3 Data and control plane travel separately
`README.md`, `hub-policy.json`, `.github/` and `docs/` are the control plane. `blobs/` and `statements/` are data. They are committed separately **and pushed separately**: the check judges everything in one push as one change and refuses a control-plane path that arrives with data. Order: the README commit first, then the data commit ([Step 6](05-translation-pipeline.md#step-6--commit-push-in-two-pushes-and-tag)).

### 7.4 Timestamp anchors
An `anchors` statement commits one of a signer's statement IDs, and with it that signer's whole log up to that point, to OpenTimestamps calendars and through them to a Bitcoin block (`commons anchor stamp`, then `commons anchor upgrade` hours later). It gives a reader a time bound that does not rest on the signer's own clock. Without one, the only time on a statement is the one its signer declared.

**Not stamping is the default, and stamping is the owner's decision.** Do not start on your own.
- `commons push`, the tool's own way to send a hub's commits, refuses to carry an `authored` statement without provenance that no anchor covers. Yukon hubs use plain `git push` (or `commons push --anchor-policy none`). On a hub that does not stamp, either is a choice not to anchor; say so in `COMMONS.md` rather than leaving it implicit.
- Nothing else asks for an anchor. The hub's check (`commons hub check`) has no anchor rules, so a missing or pending anchor fails nothing there.
- Stamping costs a signature with the hub's key, HTTPS access to the calendars at signing time, and a second command hours later to complete the pending proof. Each stamp, and each upgrade that completes a proof, adds a statement and a proof blob. The calendars are third parties: they see the statement ID sent to them and the address it came from.

**The rule: `anchor upgrade` asks only calendars whose URL, as written in the pending attestation, is in the upgrade list.** Both commands take their list from `--calendar <url>` (repeatable) or, only when no `--calendar` is given, from `$COMMONS_CALENDARS`; `commons` has no default list. URLs are compared byte for byte, with one trailing `/` ignored. Any other calendar is reported as `not in local calendar policy` and not contacted, on purpose ([research-commons PR #206](https://github.com/research-common/research-commons/pull/206)): a proof cannot make the tool dial a server you did not choose. After a stamp, `anchor upgrade --dry-run` shows the URL each pending attestation names and whether it would be asked.

**The standard: one list of calendar URLs for both commands.** A calendar writes its own URL into each pending attestation it issues, so a hub that submits to the calendars themselves upgrades from the same list. That list is alice and bob, run by the OpenTimestamps project, and finney, run by Eternity Wall: two operators (the `COMMONS_CALENDARS` line below). `shrincspl-us-commons-hub` ran this list end to end on 2026-12-18: all three calendars answered the stamp of its edition 007, and each gave a Bitcoin attestation at the upgrade six hours later. The Catallaxy calendar, `https://btc.calendar.catallaxy.com`, run by Bull Bitcoin, is an optional fourth URL and a third operator, unverified for direct submission: its proofs name that URL, but whether it accepts digests sent there has not been checked. On 2026-12-19 (UTC) it also ran an older calendar server than the other three (0.6.0 against 0.7.1), and it was the one calendar that did not answer upstream's multi-calendar test stamp. If it fails, the stamp goes ahead with the others and a warning.

Run the commands in the hub checkout, with the key the publish script used, and only as that key's one writer (§7.2). An anchor covers only its own signer's log: in Tier 1 that is the hub key below; for a Tier 2 hub see the timestamping worker in [docs/04 §4.1](04-signing-and-identities.md#41-purpose--target-scoping-matrix-identity_grant).

```sh
export COMMONS_KEY=~/.commons-keys/<challenge-slug>-hub.key   # Tier 1: the key the publish script used
export COMMONS_CALENDARS="https://alice.btc.calendar.opentimestamps.org https://bob.btc.calendar.opentimestamps.org https://finney.calendar.eternitywall.com"

# First sitting: once the publish script has signed the edition (Step 4), before the commits (Step 6).
commons anchor stamp --key "$COMMONS_KEY" --dry-run     # contacts nothing; prints the covered head
commons anchor stamp --key "$COMMONS_KEY"

# Second sitting, hours later; run it again until it appends a statement.
commons anchor upgrade --key "$COMMONS_KEY" --dry-run   # each pending attestation: "would ask"
commons anchor upgrade --key "$COMMONS_KEY"
```

- **Stamp after signing.** With no statement named, `anchor stamp` stamps the tip of the key's log and prints it as `covered`. Run once the publish script has signed the edition, the stamp covers every statement of the new edition and everything the key signed before them; run before signing, it covers only the earlier editions. It never covers another key's statements, such as a contributor's. Stamped before the commits of [Step 6](05-translation-pipeline.md#step-6--commit-push-in-two-pushes-and-tag), the new `anchors` statement and its proof blob go in the data commit with the edition; stamped after the edition is pushed, they need a data commit and push of their own (§7.3).
- **Upgrade in a second sitting.** Do not hold the edition for it: push the edition with its pending proof, and note the outstanding upgrade in `HANDOFF.md` (§7.1). With the calendar server's default settings, a calendar sends its next Bitcoin transaction 6 to 12 hours after its previous one was mined and serves a completed proof after 6 confirmations (the public calendars' own settings are not known), so expect hours, sometimes a day or more. Until then `anchor upgrade` exits `0` and reports the head as still pending. Once the proof gains a Bitcoin attestation, it appends a new `anchors` statement and proof blob; the old statement stays, and later runs skip that head. Commit `blobs/` and `statements/` alone, run `hub_gate HEAD~1` (§3), push that commit by itself, and update `HANDOFF.md`.
- **Through the pools (an option, not the standard).** The OpenTimestamps client (`ots stamp`, 0.8.0) submits by default to the front ends `https://a.pool.opentimestamps.org`, `https://b.pool.opentimestamps.org`, `https://a.pool.eternitywall.com` and `https://ots.btc.catallaxy.com`; the first two are aggregators that the standard list bypasses, which matters little at one stamp per edition. Their proofs name the calendars, never a pool URL, so a hub that stamps through them must upgrade with a second list, the standard one plus `https://btc.calendar.catallaxy.com`; one pool list for both commands stamps, and then every upgrade exits `3` without asking anyone.

**When a calendar is down.**
- **At the stamp.** Calendars are asked in turn, 10 seconds each by default (`--timeout`), and the output marks each `pending proof returned` or `failed`. One answer is enough for `commons`: it appends and exits `0`, with a warning if another failed. If every calendar fails, nothing is appended and it exits `3`: stamp again later. If fewer than two operators returned a proof, stamp the same head again later, naming it (`commons anchor stamp <covered>`). `anchor upgrade` with no statement named upgrades only the newest `anchors` statement for a head, so upgrade the first one by name as well (`commons anchor upgrade <first anchors id>`). A second stamp cannot make a verified time worse: readers keep the earliest verified bound.
- **At the upgrade.** One calendar failing does not stop the others, and any one of them can complete the proof. `anchor upgrade` exits `3` when every calendar it asked failed: run it again later. A calendar gone for good leaves its attestation pending, which is why the stamp goes to more than one operator.
- **Proxies and sandboxes.** `commons` ignores `HTTPS_PROXY` and refuses a calendar whose address is not global: private, loopback, and ranges such as `100.64.0.0/10` and `198.18.0.0/15`. In an agent sandbox that reaches the internet only through a proxy, or whose DNS answers with such addresses, every calendar fails. Stamp from a machine with direct HTTPS access. `--allow-private` would let such addresses through, but do not use it for this: it turns off the guard against non-global addresses and is meant for a calendar you run yourself.

**What readers see.** Readers never contact calendars. Until it is upgraded, a proof is a calendar's promise: readers show it as `pending`, quality `local`, and `commons verify` on the `anchors` statement exits `3`, which is expected right after a stamp. An upgraded proof is verified only for a reader who has synced Bitcoin headers (`commons anchor headers sync`).

**What `COMMONS.md` says.** Its `Timestamp anchors` line takes one of the template's two forms, `none` or `stamped`. The `stamped` form states the policy (the calendars, a stamp after each edition is signed, the upgrade later), not a result. `COMMONS.md` is a signed member of each edition, so the line changes only with an edition: a hub may start stamping before an edition says so, and the next edition updates the line.

`commons help anchor` is not a command: read `commons help anchor stamp` and `commons help anchor upgrade`. Checked against the `commons` source at `9acf988` and the help of the `1.0.0-rc.1` build at `60eab76`, the OpenTimestamps client, library, calendar server and aggregator sources, and one `GET /` of each URL named here on 2026-12-19 (UTC). The pool route and direct submission to Catallaxy have not been run end to end.

### 7.5 A browsable reader is a third branch, not the `wiki` branch
A Hub may also publish a reader application on `gh-pages`. Create an annotated `reader-NNN` tag on the site commit for that edition. The site is an unsigned rendering. Tell readers on the front page to use the signed edition as evidence. Link to it and to its matching wiki tag.

- `wiki` / `wiki-NNN`: the byte-identical reading copy of the edition. This is what the tag stanza's `Reader` line names and what `verify_hub_and_wiki.py` checks.
- `gh-pages` / `reader-NNN`: an optional rendered site. It may contain generated HTML, scripts and indexes that are in no inventory.

**Check the public reader before advertising it.** Build it from the wiki you verified against the counted approval. Check that the annotated `reader-NNN` tag points to the intended site commit. Wait for the deployment of that commit. Without signing in, open the current and numbered pages where available. Compare the downloaded files with the reviewed build and check that a result, its credit and its evidence links match the pinned wiki. A successful HTTP response alone cannot establish that the right edition is live.

If you use the repository homepage for the reader, set it to the verified site root and follow that link signed out. Keep numbered links for earlier editions. When reporting a result, cite `wiki-NNN` and `edition-NNN` so the evidence remains identifiable as the homepage changes.

Do not put generated site files on `wiki`: the auditor fails a `wiki` tree that holds anything the inventory does not list.

### 7.6 Readers who do not use Git
A reader can use a hub without cloning it: download a tag archive, extract it, and `commons pull <extracted folder>` into a store made with `commons init` (the hub `README.md` template shows the commands). Pull the folder, not the archive: GitHub's archive has an enclosing folder, which `commons pull` refuses in an archive ([`#328`](https://github.com/research-common/research-commons/issues/328)), and any archive is read only up to 10,000 members, which the largest Yukon hub is past ([`#337`](https://github.com/research-common/research-commons/issues/337)). A hub that wants to hand out an archive `commons pull` takes directly makes it from inside the checkout, `git archive --format=tar.gz <tag> -- rc-store blobs statements`; the 10,000-member limit still applies to it.

---
name: yukon-commons-hub
description: "Create, update, audit, and publish a standardized Research Commons (rc-store/1, v1.0.0-rc.1) Hub from a Yukon (yukon.org) competition. Use when translating Yukon bibliographies, standings, submission lineage, negative results, and open leads into a signed Commons Hub with a byte-identical orphan wiki branch, paired edition tags, and Tier 1 (per-hub bare key) or Tier 2 (rc/2 fixed-root-v1 identity) signing."
---

# Yukon Commons Hub Skill

Build and maintain verifiable, content-addressed [Research Commons](https://github.com/research-common/research-commons/tree/next) (`rc-store/1`, `v1.0.0-rc.1`) hubs for [Yukon](https://www.yukon.org) competitions.

Checked against `commons` at `9acf9885ec22147fa160745b83bc6400daf23ac4` (`next`, 2026-12-17). The scripts named below are in [`yukon-hub-guide`](https://github.com/brandon-eigenlabs/yukon-hub-guide) under `scripts/`.

## Before You Sign Anything

A signed statement cannot be edited, and once pushed it cannot be withdrawn. Stop and ask the hub owner if any of these is unsettled:

1. **Licence and redistribution are the owner's decision.** Without an answer, sign `NOASSERTION` and `redistribution: restricted`, and leave R6 open in `COMMONS.md`.
2. **Capture from the right Yukon environment.** Confirm where the CLI points before you extract standings.
3. **Look for work in progress.** Read `HANDOFF.md`. In the hub clone, untracked files under `statements/` or unpushed commits mean an edition is part-way: resume it, never restart it.
4. **One writer per key.** No other agent or terminal may be signing with this hub's key.
5. **Use a durable workspace**, not `/tmp`: hub clone, `wiki` worktree, staging tree, one drafts directory per edition, and `HANDOFF.md`, together, outside any other Git repository.

## Core Invariants (Non-Negotiable)

1. **One Operational Key Per Hub — Never Share Bare Keys Across Hubs:**
   - Every key in `rc-store/1` has **one global append-only log** (`seq: 0, 1, …`, `prev`). Sharing one bare `rc-key/0` key across hubs creates cross-clone `FORK`s (`H-25`), sibling-rule revocation wipeouts (`C-core-143a/b`), or `detached` (`H-24`) / cross-hub `unavailable` (`H-29`) pollution.
   - Always generate keys **outside** all Git repos (`mkdir -p ~/.commons-keys && chmod 700 ~/.commons-keys && commons key new --out ~/.commons-keys/<name>.key`). `key new` warns about a path inside a checkout but still writes the key there (`#319`).
   - A bare key cannot be recovered. The owner needs a backup off this machine. Never print a key file.
2. **Sign Once, in the Real Store:**
   - Never run the publish script in a copy of the store and then in the original: the same sequence numbers get signed twice and the key's log forks for good. Preview with `commons publish --dry-run`, which writes nothing.
   - Never undo signing with `git reset`, `git checkout --` or by deleting statement files. Correct forward with a new edition.
   - If a signing run stops, run the generated `publish-commands.sh` again. It keeps a receipt per step and skips what the store already holds.
3. **Two-Tier Signing Model:**
   - **Tier 1 (Default for autonomous / unattended agent runs):** Fresh dedicated bare Ed25519 key per hub (`~/.commons-keys/<slug>-hub.key`); `genesis` lists that key under `rule: {"any_one": true}`. All six Yukon hubs are Tier 1.
   - **Tier 2 (Official / multi-hub org curation via `rc/2` `fixed-root-v1`):** One cold/hardware root `R` (`commons identity new`, NEVER signs ordinary content!) delegates per-hub, per-purpose `identity_grant`s to fresh worker keys `K_hub`. `fixed-root-v1` has no recovery if the root is lost; a recoverable profile is being added upstream, so check its status before choosing Tier 2.
     - `K_hub` signs `genesis.json` **raw** as its `seq: 0` statement, naming `controllers: [{"identity": "<I>"}, {"key": "<cold-recovery-key>"}]` (sorted by JCS: `identity` before `key`) from day one (`L-21` forbids upgrading a bare-key collection later). That `seq: 0` ID is **both** the collection resource ID **and** `--delegate-inception` in `commons identity grant`.
     - Scoped grant example: `authored` (`any_content: true`, `amend: "own"`), `holds` (`any_content: true`), `edition` + `withdraw_approval` (`resources: ["<GENESIS_ID>"]` — no resource wildcard exists).
     - Pull `R`'s tiny administrative log (`statements/<R-dir>/*`) into the hub; publish `authored`/`edition` with `--as <I> --grant <G>`, and `describes` **raw** with `K_hub` (no `--as`).
     - Rotate/revoke a worker key cleanly with `commons identity cut --last-good <id>` (avoids bare-key `L-23` `contested` lockout).
4. **Wire & CLI Pitfalls (`commons 9acf9885ec22147fa160745b83bc6400daf23ac4`):**
   - `commons --version` works; `commons version` exits `2`.
   - Content digests always require `sha256:<64-hex>`; statement, resource, and edition IDs are bare `<64-hex>` (`#324`). A bare 64-hex string is always read as a statement ID. A 12-hex prefix names a blob or statement you hold, never an edition.
   - `--draft` JSON files must contain **only** `{"kind": "...", "body": {...}}`. Never include `x_identity_v1` in a draft (`markerOnRC1` refuses it).
   - External links in `describes.body.links[]` MUST use **`"url"`**, never `"href"`.
   - Always pass `--type` explicitly on `commons publish --kind authored` (omission signs `"dataset"`; the pinned build warns, `#320`).
   - Always pass `--licence` and `--availability` with the terms the owner confirmed (R6/R7). A later `authored` statement for the same file replaces the earlier one whole: repeat every field.
   - Never attach `authored.provenance` to non-executable prose (`commons verify` exits `3`, `#322`).
   - Normalized multi-query Yukon CLI extracts are `authored` (`type: "dataset"`, `replication: "protocol"`, `shelf_life_days: 7` while open), not `observed/exact-bytes` (R1).
   - Serialize any metric, cycle ceiling, or rational value exceeding `2^53 - 1` (`9007199254740991`) as an **exact decimal string**. Keep Yukon `status` separate from `promotion_status`, and keep the promotion value that was captured: `superseded` is its own value, not `unpromoted`.
   - Mint JSON-LD `@id`s as `urn:rc:sha256:<hex>` — never hardcode mutable `github.com/.../blob/wiki` URLs.
   - One edition statement may not exceed 65,536 signed bytes: `521 + digits(seq) + Σ(96 + len(role))` per file, about 600 files. The builder refuses an edition that cannot fit; `commons publish --dry-run --json` prints the exact `signed_bytes`.
5. **Naming, Branches, Control Plane & Tags:**
   - Repo name: **`<challenge-slug>-commons-hub`** (1 hub per challenge, including multi-track schema-v2/v3 challenges).
   - GitHub topics: **`research-commons-hub`**, **`yukon`**, plus 3–5 domain/toolchain topics.
   - Store branch (`next` during `1.0.0-rc.x`, `main` once `1.0.0` releases): initialized cleanly from `templates/hub-control-plane/` (`rc-store`, `hub-policy.json` with `blob_bytes: 16777216`, `.gitattributes`, `.gitignore` with `*.key`, hardened `hub-check.yml` triggering on `[main, next]` with fail-closed `$BASE` and strict label gate). Block force-pushes and deletion on the store branch and on `wiki`.
   - **Data and control plane in separate commits and separate pushes (H-32):** the check judges a push as one change and refuses `README.md`, `hub-policy.json`, `.github/` or `docs/` arriving with `blobs/` or `statements/`. Push the README commit first, alone; then the data commit.
   - **The push check is the only automatic gate.** GitHub does not start `pull_request_target` on public repositories by default, so check a pull request by hand with `commons hub check --base origin/<store-branch>`. Never change the trigger to `pull_request`.
   - Orphan **`wiki`** branch: 100% byte-identical projection of `inventory.json` + all listed members. A generated reader site goes on `gh-pages` (tag `reader-NNN`), never on `wiki`.
   - **Paired Annotated Tags:** Tag every edition `edition-NNN` (store data commit) and `wiki-NNN` (`wiki` commit) with the tag stanza (`Collection`, `Edition`, `Approval`, `Inventory`, `Store`, `Reader`): key, one space, value, no colon. Tags are locators, not evidence.
   - Use plain `git push`. `commons push` refuses `authored` statements that no timestamp anchor covers, and Yukon hubs do not stamp anchors.

## Canonical `wiki` Tree & Controlled `member.role` Vocabulary

Licence class `prose` takes the builder's `--licence-prose`; `data` takes `--licence-data`.

```text
README.md                            # role: guide           (synthesis, prose)
COMMONS.md                           # role: contract        (report,    prose)
inventory.json                       # role: inventory       (dataset,   data)
overview/
  00-contract-and-thresholds.md      # role: overview        (synthesis, prose)
  01-frontier-chronicle.md           # role: overview        (synthesis, prose)
data/
  bibliography.json                  # role: bibliography    (dataset,   data)
  bibliography.bib                   # role: bibliography    (dataset,   data)
  bibliography.csl.json              # role: bibliography    (dataset,   data)
  frontier.json                      # role: frontier-data   (dataset,   data)
  submissions.json                   # role: lineage-data    (dataset,   data)
  leads.json                         # role: leads-data      (dataset,   data)
  semantic-graph.jsonld              # role: semantic-graph  (dataset,   data)
concepts/<slug>.md                   # role: concept         (synthesis, prose)
papers/<citekey>.md                  # role: paper-note      (synthesis, prose)
submissions/<id8>.md                 # role: submission-note (synthesis, prose)
leads/<slug>.md                      # role: lead            (synthesis, prose)
negatives/<slug>.md                  # role: negative-result (synthesis, prose)
```

Page YAML frontmatter (`concepts/`, `papers/`, `submissions/`, `leads/`, `negatives/`):
```yaml
---
id: short-slug
title: "Page Title"
role: concept
# status is one of: verified | active-lead | proof-obligation | refuted-negative | unaccepted-lead | meta
status: verified
cites: [CiteKey2026]
submissions: [whole-submission-uuid]
relations:
  - { rel: bounds, target: overview/00-contract-and-thresholds.md }
---
```
Typed relation namespace: `https://w3id.org/research-commons/yukon/rel/{cites,derives-from,implements,bounds,extends,refutes,motivates}`.

How the builder reads these ([`docs/03-hub-standard.md` §4.1](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/03-hub-standard.md#41-how-cites-submissions-and-relations-are-resolved) in `yukon-hub-guide`):
- `cites` resolves only to a paper note (a page under `papers/`, or one with `role: paper-note`), by its `id` or file name. A concept with the same `id` is never the target.
- `submissions` resolves only to a case study (a page under `submissions/`, or one with `role: submission-note`). Cite the whole UUID. It resolves to the case study whose `id` or file name is that UUID, or to one named by the beginning of it (six characters or more) that has no whole UUID of its own. If both exist the build stops: give the second its own whole UUID as `id:`. If two submissions share their first eight characters, name their case studies by a longer beginning of the UUID, declare the whole UUID as `id:`, and cite the whole UUID.
- Write `cites` and `submissions` in brackets on the key's own line, as in `cites: [cryptoeprint:2025/055]`. An entry with a colon written one item to a line is read as a mapping, and the build stops. So does anything else under these three keys that the reader cannot use: a value that is not a list, a line below the key that does not begin with `- `, a key written twice, a relation without a target.
- Put a comment on a line of its own. The reader takes the rest of a `key: value` line for the value, comment included.
- `rel` is a typed relation, `related`, another name in the IANA Link Relations registry, or a full `http(s)` or `urn` URI. Any other word (`depends_on`, `see-also`) stops the build.
- `target` is a staged path, the `id` or file name of exactly one staged file, or an `http(s)` URL. Percent-encode a URL that has a space of any kind.
- An entry that fits two files stops the build. An entry that fits none is kept under a logical ID in the graph, gets no `describes` link, and is reported: read the builder's `note:` and `warning:` lines and the `references` list in `publish-plan.json` before signing.

## 6-Step Workflow

`W` is the hub's workspace (for example `~/yukon-hubs/<slug>/work`); `G` is a clone of `yukon-hub-guide`.

1. **Extract Yukon data (read-only):**
   `yukon benchmark show <challenge> --json`, `yukon tracks --json`, `yukon submissions <track> --all --json`, `yukon submission-note <id>`, `yukon attribution show <id> --json`, `yukon discussion list <challenge> --json`. Normalize into `$W/staging/data/frontier.json` and `$W/staging/data/submissions.json`. Capture immediately before signing.
2. **Stage literature, atomic pages, and `COMMONS.md`:**
   Verify DOIs/arXiv/ePrint IDs & theorem locators (`data/bibliography.{json,bib,csl.json}`), write atomic pages with frontmatter, write `data/leads.json` and `negatives/*.md`, and complete `COMMONS.md` (R1–R14 rubric, the owner's licence decision, the anchor choice).
3. **Initialize store & `genesis` (Edition 001):**
   Copy `templates/hub-control-plane/` into a fresh `git init -b next` repo, commit baseline control-plane files, and publish `genesis.json` (Tier 1 or Tier 2).
4. **Compile drafts & sign:**
   ```bash
   python3 "$G/scripts/build_edition_staging.py" \
     --staging-dir "$W/staging" \
     --collection "$COLLECTION_ID" \
     --challenge "<setter>/<challenge>" \
     --tag "edition-001" \
     --licence-prose "<owner's choice>" --licence-data "<owner's choice>" \
     --redistribution "<permitted|restricted>" \
     --out-drafts "$W/drafts-001"
   # edition-002+: pass BOTH --prev-edition and --prev-inventory (reuses unchanged blobs, sets --supersedes,
   # and drafts a new annotation for an unchanged page whose links moved or may have moved)
   COMMONS_KEY=~/.commons-keys/<slug>-hub.key bash "$W/drafts-001/publish-commands.sh"   # safe to run again
   commons fsck
   commons verify "$COLLECTION_ID" --json > "$W/drafts-001/collection-report.json"        # exit 0 required
   EDITION_ID=$(jq -r '.resource_view.current' "$W/drafts-001/collection-report.json")
   APPROVAL_ID=$(grep -o '"statement":"[0-9a-f]\{64\}"' "$W/drafts-001/receipts/edition.json" | cut -d'"' -f4)
   ```
   Do not commit yet.
5. **Render & verify the `wiki` tree from the authorized edition:**
   ```bash
   python3 "$G/scripts/render_wiki_tree.py" --store . --pin "$COLLECTION_ID" --out "$W/wiki-out" --clean
   python3 "$G/scripts/verify_hub_and_wiki.py" --store . --pin "$COLLECTION_ID" --wiki-dir "$W/wiki-out"
   ```
   Add `--json` to the auditor for a machine-readable report: every finding with its rule, scope (`store`, `edition`, `history`, `wiki`) and object ID, and counts by scope and by rule.
   Commit `$W/wiki-out` to the orphan `wiki` branch through a worktree (`git worktree add --orphan -b wiki ../wiki` the first time).
6. **Commit, push in two pushes, tag:**
   ```bash
   git add README.md && git commit -m "docs: point README to edition 001"
   commons hub check --base HEAD~1                    # exit 0, README.md `not applied`
   git add blobs/ statements/ && git commit -m "data: publish edition 001"
   commons hub check --base HEAD~1                    # exit 0, data `admitted`
   git push origin HEAD~1:refs/heads/next             # README commit alone; wait for the check
   git push origin HEAD:refs/heads/next               # data commit; wait for the check
   ```
   (For edition 001 the first push creates the repository and is audited as a whole.) Tag `edition-NNN` on the data commit and `wiki-NNN` on the `wiki` commit with the stanza, push `wiki` and both tags, then audit what you published: `verify_hub_and_wiki.py --store . --pin "$APPROVAL_ID" --wiki-git-ref wiki-NNN`. Update `HANDOFF.md`.

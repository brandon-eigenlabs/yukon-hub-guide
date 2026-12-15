---
name: yukon-commons-hub
description: "Create, update, audit, and publish a standardized Research Commons (rc-store/1, v1.0.0-rc.1) Hub from a Yukon (yukon.org) competition. Use when translating Yukon bibliographies, standings, submission lineage, negative results, and open leads into a signed Commons Hub with a byte-identical orphan wiki branch, paired edition tags, and Tier 1 (per-hub bare key) or Tier 2 (rc/2 fixed-root-v1 identity) signing."
---

# Yukon Commons Hub Skill

Build and maintain verifiable, content-addressed [Research Commons](https://github.com/research-common/research-commons/tree/next) (`rc-store/1`, `v1.0.0-rc.1`) hubs for [Yukon](https://www.yukon.org) competitions.

## Core Invariants (Non-Negotiable)

1. **One Operational Key Per Hub — Never Share Bare Keys Across Hubs:**
   - Every key in `rc-store/1` has **one global append-only log** (`seq: 0, 1, …`, `prev`). Sharing one bare `rc-key/0` key across hubs creates cross-clone `FORK`s (`H-25`), sibling-rule revocation wipeouts (`C-core-143a/b`), or `detached` (`H-24`) / cross-hub `unavailable` (`H-29`) pollution.
   - Always generate keys **outside** all Git repos (`mkdir -p ~/.commons-keys && chmod 700 ~/.commons-keys && commons key new --out ~/.commons-keys/<name>.key`). Never write `me.key` in a hub CWD (`#319`).
2. **Two-Tier Signing Model:**
   - **Tier 1 (Default for autonomous / unattended agent runs):** Fresh dedicated bare Ed25519 key per hub (`~/.commons-keys/<slug>-hub.key`); `genesis` lists that key under `rule: {"any_one": true}`.
   - **Tier 2 (Official / multi-hub org curation via `rc/2` `fixed-root-v1`):** One cold/hardware root `R` (`commons identity new`, NEVER signs ordinary content!) delegates per-hub, per-purpose `identity_grant`s to fresh worker keys `K_hub`.
     - `K_hub` signs `genesis.json` **raw** as its `seq: 0` statement, naming `controllers: [{"identity": "<I>"}, {"key": "<cold-recovery-key>"}]` (sorted by JCS: `identity` before `key`) from day one (`L-21` forbids upgrading a bare-key collection later). That `seq: 0` ID is **both** the collection resource ID **and** `--delegate-inception` in `commons identity grant`.
     - Scoped grant example: `authored` (`any_content: true`, `amend: "own"`), `holds` (`any_content: true`), `edition` + `withdraw_approval` (`resources: ["<GENESIS_ID>"]` — no resource wildcard exists).
     - Pull `R`'s tiny administrative log (`statements/<R-dir>/*`) into the hub; publish `authored`/`edition` with `--as <I> --grant <G>`, and `describes` **raw** with `K_hub` (no `--as`).
     - Rotate/revoke a worker key cleanly with `commons identity cut --last-good <id>` (avoids bare-key `L-23` `contested` lockout).
3. **Wire & CLI Pitfalls (`commons 60eab7694d0139f4589a48de874fce1e8c75d974`):**
   - `commons --version` works; `commons version` exits `2`.
   - Content digests always require `sha256:<64-hex>`; statement, resource, and edition IDs are bare `<64-hex>` (`#324`).
   - `--draft` JSON files must contain **only** `{"kind": "...", "body": {...}}`. Never include `x_identity_v1` in a draft (`markerOnRC1` refuses it).
   - External links in `describes.body.links[]` MUST use **`"url"`**, never `"href"` (`internal/wire/schema.go:405`).
   - Always pass `--type` explicitly on `commons publish --kind authored` (omission silently defaults to `"dataset"`, `#320`).
   - Always pass `--licence` (`CC0-1.0` for data/JSON/CSV/BibTeX/CSL-JSON/JSON-LD/inventory; `CC-BY-4.0` for prose `.md`) and `--availability '{"obtainable":true,"redistribution":"permitted"}'` (R6/R7).
   - Never attach `authored.provenance` to non-executable prose (`commons verify` exits `3`, `#322`).
   - Normalized multi-query Yukon CLI extracts are `authored` (`type: "dataset"`, `replication: "protocol"`, `shelf_life_days: 7` while open), not `observed/exact-bytes` (R1).
   - Serialize any metric, cycle ceiling, or rational value exceeding `2^53 - 1` (`9007199254740991`) as an **exact decimal string**. Keep Yukon `status` separate from `promotion_status`.
   - Mint JSON-LD `@id`s as `urn:rc:sha256:<hex>` — never hardcode mutable `github.com/.../blob/wiki` URLs.
4. **Naming, Branches, Control Plane & Tags:**
   - Repo name: **`<challenge-slug>-commons-hub`** (1 hub per challenge, including multi-track schema-v2/v3 challenges).
   - GitHub topics: **`research-commons-hub`**, **`yukon`**, plus 3–5 domain/toolchain topics.
   - Store branch (`next` during `1.0.0-rc.x`, `main` once `1.0.0` releases): initialized cleanly from `templates/hub-control-plane/` (`rc-store`, `hub-policy.json` with `blob_bytes: 16777216`, `.gitattributes`, `.gitignore` with `*.key`, hardened `hub-check.yml` triggering on `[main, next]` with fail-closed `$BASE` and strict label gate).
   - **H-32 Commit Split:** Never mix `blobs/` or `statements/` with `README.md`, `hub-policy.json`, or `.github/` in one commit.
   - Orphan **`wiki`** branch: 100% byte-identical projection of `inventory.json` + all listed members.
   - **Paired Annotated Tags:** Tag every edition `edition-NNN` (store data commit) and `wiki-NNN` (`wiki` commit) with the tag stanza (`Collection`, `Edition`, `Approval`, `Inventory`, `Store`, `Reader`).

## Canonical `wiki` Tree & Controlled `member.role` Vocabulary

```text
README.md                            # role: guide           (synthesis, CC-BY-4.0)
COMMONS.md                           # role: contract        (report,    CC-BY-4.0)
inventory.json                       # role: inventory       (dataset,   CC0-1.0)
overview/
  00-contract-and-thresholds.md      # role: overview        (synthesis, CC-BY-4.0)
  01-frontier-chronicle.md           # role: overview        (synthesis, CC-BY-4.0)
data/
  bibliography.json                  # role: bibliography    (dataset,   CC0-1.0)
  bibliography.bib                   # role: bibliography    (dataset,   CC0-1.0)
  bibliography.csl.json              # role: bibliography    (dataset,   CC0-1.0)
  frontier.json                      # role: frontier-data   (dataset,   CC0-1.0)
  submissions.json                   # role: lineage-data    (dataset,   CC0-1.0)
  leads.json                         # role: leads-data      (dataset,   CC0-1.0)
  semantic-graph.jsonld              # role: semantic-graph  (dataset,   CC0-1.0)
concepts/<slug>.md                   # role: concept         (synthesis, CC-BY-4.0)
papers/<citekey>.md                  # role: paper-note      (synthesis, CC-BY-4.0)
submissions/<id8>.md                 # role: submission-note (synthesis, CC-BY-4.0)
leads/<slug>.md                      # role: lead            (synthesis, CC-BY-4.0)
negatives/<slug>.md                  # role: negative-result (synthesis, CC-BY-4.0)
```

Page YAML frontmatter (`concepts/`, `papers/`, `submissions/`, `leads/`, `negatives/`):
```yaml
---
id: short-slug
title: "Page Title"
role: concept
status: verified          # verified | active-lead | proof-obligation | refuted-negative | unaccepted-lead | meta
licence: CC-BY-4.0
cites: [CiteKey2026]
submissions: [full-or-8char-uuid]
relations:
  - { rel: bounds, target: overview/00-contract-and-thresholds.md }
---
```
Typed relation namespace: `https://w3id.org/research-commons/yukon/rel/{cites,derives-from,implements,bounds,extends,refutes,motivates}`.

## 6-Step Workflow

1. **Extract Yukon data (read-only):**
   `yukon benchmark show <challenge> --json`, `yukon tracks --json`, `yukon submissions <track> --all --json`, `yukon submission-note <id>`, `yukon attribution show <id> --json`, `yukon discussion list <challenge> --json`. Normalize into `staging/data/frontier.json` and `staging/data/submissions.json`.
2. **Stage literature, atomic pages, and `COMMONS.md`:**
   Verify DOIs/arXiv/ePrint IDs & theorem locators (`data/bibliography.{json,bib,csl.json}`), write atomic pages with frontmatter, write `data/leads.json` and `negatives/*.md`, and complete `COMMONS.md` (R1–R14 rubric).
3. **Initialize store & `genesis` (Edition 001):**
   Copy `templates/hub-control-plane/` into a fresh `git init -b next` repo, commit baseline control-plane files, and publish `genesis.json` (Tier 1 or Tier 2).
4. **Compile drafts & publish data commit:**
   ```bash
   python3 scripts/build_edition_staging.py \
     --staging-dir /tmp/<slug>-staging \
     --collection "$COLLECTION_ID" \
     --challenge "<setter>/<challenge>" \
     --tag "edition-001" \
     --out-drafts /tmp/<slug>-drafts
   # Pass --prev-edition and --prev-inventory on edition-002+ to reuse unchanged blobs & set --supersedes
   COMMONS_KEY=~/.commons-keys/<slug>-hub.key bash /tmp/<slug>-drafts/publish-commands.sh
   commons fsck && commons verify "$EDITION_ID" && commons verify "$APPROVAL_ID"
   git add blobs/ statements/ && git commit -m "data: publish edition 001"
   commons hub check --base HEAD~1
   ```
5. **Render & verify orphan `wiki` branch:**
   ```bash
   python3 scripts/render_wiki_tree.py --store . --inventory-digest "$INV_DIGEST" --out /tmp/<slug>-wiki --clean
   python3 scripts/verify_hub_and_wiki.py --store . --inventory-digest "$INV_DIGEST" --wiki-dir /tmp/<slug>-wiki
   ```
   Commit `/tmp/<slug>-wiki` to an orphan `wiki` worktree (`git worktree add --orphan -b wiki ...`).
6. **Commit `README.md` separately & tag paired release:**
   Update store `README.md` with Collection/Edition/Approval/Inventory IDs, commit alone (`commons hub check --base HEAD~1` passes H-33), tag `edition-NNN` + `wiki-NNN` with the standard annotated stanza, and push with topics `research-commons-hub` and `yukon`.

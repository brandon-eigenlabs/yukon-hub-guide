# AGENTS.md — Operating Guide for Yukon Commons Hubs

If you are a coding agent tasked with creating or updating a Research Commons (`rc-store/1`, `v1.0.0-rc.1`) Hub for a [Yukon](https://www.yukon.org) competition, follow this repository's standard verbatim.

---

## 1. Quick Decision Tree

### Signing Tier (See [`docs/04-signing-and-identities.md`](docs/04-signing-and-identities.md))
- **NEVER share one bare signing key (`rc-key/0`) across multiple hubs or parallel sessions.** Each key has one global hash-chained log (`seq: 0, 1, …`); sharing a bare key causes cross-hub `FORK`s (`H-25`), `detached` logs (`H-24`), or cross-hub `unavailable` leakage (`H-29`).
- **Default for autonomous / single-session runs (Tier 1):** Create one fresh Ed25519 key **outside all Git repositories**:
  ```bash
  mkdir -p ~/.commons-keys && chmod 700 ~/.commons-keys
  commons key new --out ~/.commons-keys/<challenge-slug>-hub.key
  ```
- **When curating under a shared human/org identity (Tier 2 — `rc/2` `fixed-root-v1`):**
  1. Never sign ordinary statements with the root key `R`.
  2. Give this hub its own fresh delegate key `K_hub` (`~/.commons-keys/<challenge-slug>-worker.key`).
  3. Sign collection `genesis.json` **raw** (no `--as`, no `x_identity_v1` in draft) as `K_hub`'s `seq: 0` statement, naming `controllers: [{"identity": "<I>"}, {"key": "<cold-recovery-key>"}]` (JCS-sorted!) from day one (`KNOWN-LIMITS L-21` forbids migrating a bare-key collection later).
  4. Request/sign an `identity_grant` from `R` using `--delegate-inception <GENESIS_ID>` and `resources: ["<GENESIS_ID>"]` (via direct signing or `--prepare` / `key sign` / `--complete`).
  5. Pull `R`'s tiny administrative log (`statements/<R-dir>/*`) into the hub; publish `authored`/`edition` with `--as <I> --grant <G>` and `describes` raw with `K_hub`.

---

## 2. Non-Negotiable Protocol Invariants (`commons 1.0.0-rc.1`, `60eab769`)

1. **Repo & Branches:** Name the hub **`<challenge-slug>-commons-hub`**; add GitHub topics `research-commons-hub` and `yukon`. Keep the store branch (`next` during `1.0.0-rc.x`, `main` after `1.0.0`) pure `rc-store/1` initialized cleanly from [`templates/hub-control-plane/`](templates/hub-control-plane/). Render human-readable Markdown strictly on an orphan **`wiki`** branch.
2. **H-32 Commit Separation:** Never mix `blobs/` or `statements/` with `README.md`, `hub-policy.json`, or `.github/` in the same commit or PR.
3. **Mandatory Disclosures (R6 / R7):** Pass `--type`, `--media-type`, `--licence` (`CC0-1.0` for data/JSON/BibTeX/CSL-JSON/JSON-LD/inventory; `CC-BY-4.0` for prose `.md`), and `--availability '{"obtainable":true,"redistribution":"permitted"}'` on every `authored` statement. Never omit `--type` (it silently defaults to `"dataset"`, `#320`).
4. **Honest `authored` vs. `observed` & No Fake `provenance`:** Normalized multi-call Yukon CLI extracts are `authored` (`type: "dataset"`, `replication: "protocol"`, `shelf_life_days: 7` while open). Never attach `authored.provenance` to non-executable prose (`commons verify` exits `3`).
5. **Draft JSON Rules:** `--draft` files contain **only** `{"kind": "...", "body": {...}}`. Never include `x_identity_v1` in a draft (`markerOnRC1` refuses it). External URLs in `describes.body.links[]` use **`"url"`** (never `"href"`).
6. **I-JSON Safe Integers & Portable Graph IDs:** Serialize any score, cycle bound (`W <= 2^140`), or rational component exceeding `2^53 - 1` (`9007199254740991`) as an **exact decimal string**. Mint JSON-LD `@id`s as `urn:rc:sha256:<hex>` — never hardcode mutable `github.com/.../blob/wiki` URLs.
7. **Paired Annotated Tags:** Tag every edition with `edition-NNN` (on the store data commit) and `wiki-NNN` (on the `wiki` branch commit) using the standardized tag stanza (`Collection`, `Edition`, `Approval`, `Inventory`, `Store`, `Reader`).

---

## 3. Standard 6-Step Execution Sequence

1. **Extract Yukon data (read-only):** Run `yukon benchmark show`, `yukon tracks --json`, `yukon submissions --all --json`, `yukon submission-note`, `yukon attribution show`, and `yukon discussion list`. Normalize into `staging/data/frontier.json` and `staging/data/submissions.json` (conforming to [`schemas/`](schemas/)).
2. **Stage atomic wiki & `COMMONS.md`:** Populate `staging/{README.md, COMMONS.md, overview/, data/, concepts/, papers/, submissions/, leads/, negatives/}` using [`templates/wiki-starter/`](templates/wiki-starter/). Verify all DOIs/commits and separate official `status` from `promotion_status`.
3. **Compile manifests & drafts:**
   ```bash
   python3 scripts/build_edition_staging.py \
     --staging-dir /tmp/<slug>-staging \
     --collection "$COLLECTION_ID" \
     --challenge "<setter>/<challenge>" \
     --tag "edition-001" \
     --out-drafts /tmp/<slug>-drafts
   ```
4. **Publish data commit (blobs & statements only):** Run `/tmp/<slug>-drafts/publish-commands.sh` inside the hub checkout, run `commons fsck` + `commons verify` + `commons hub check --base HEAD~1`, and commit **only** `blobs/` and `statements/`.
5. **Render & audit orphan `wiki` branch:**
   ```bash
   python3 scripts/render_wiki_tree.py --store . --inventory-digest "$INV_DIGEST" --out /tmp/<slug>-wiki --clean
   python3 scripts/verify_hub_and_wiki.py --store . --inventory-digest "$INV_DIGEST" --wiki-dir /tmp/<slug>-wiki
   ```
   Commit `/tmp/<slug>-wiki` to the orphan `wiki` branch.
6. **Update `README.md` (separate commit) & push paired tags (`edition-NNN` + `wiki-NNN`):** Confirm `commons hub check --base HEAD~1` exits `0` (H-33 notice only) and push both branches + tags.

For full details, read [`docs/03-hub-standard.md`](docs/03-hub-standard.md), [`docs/04-signing-and-identities.md`](docs/04-signing-and-identities.md), and [`docs/05-translation-pipeline.md`](docs/05-translation-pipeline.md), or install [`skills/yukon-commons-hub/SKILL.md`](skills/yukon-commons-hub/SKILL.md).

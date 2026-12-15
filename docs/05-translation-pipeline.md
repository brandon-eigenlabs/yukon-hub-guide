# 05 — Step-by-Step Translation Pipeline (Yukon → Commons Hub)

This 6-step runbook translates a live or completed Yukon competition (`<setter>/<challenge>`) into a verified, edition-tagged Research Commons Hub (`<challenge-slug>-commons-hub`), and covers incremental updates (`edition-002`, `edition-003`, …).

---

## Prerequisites

1. **`yukon` CLI** (authenticated if needed for private tracks; public reads work unauthenticated).
2. **`commons` CLI (`v1.0.0-rc.1` / `next` at pinned `60eab7694d0139f4589a48de874fce1e8c75d974`):**
   ```bash
   git clone https://github.com/research-common/research-commons.git /tmp/rc-tool
   git -C /tmp/rc-tool checkout --detach 60eab7694d0139f4589a48de874fce1e8c75d974
   (cd /tmp/rc-tool && go build -trimpath -o ~/.local/bin/commons ./cmd/commons)
   commons --version
   ```
   *(Note: use `commons --version`, not `commons version` which exits `2`.)*
3. **Python 3** (standard library only; no `pip install` needed for `scripts/*.py`).
4. **External signing key** outside all Git repositories (see [`04-signing-and-identities.md`](04-signing-and-identities.md)):
   ```bash
   mkdir -p ~/.commons-keys && chmod 700 ~/.commons-keys
   commons key new --out ~/.commons-keys/<challenge-slug>-hub.key
   ```

---

## Step 1 — Extract Yukon Competition Ground Truth (Read-Only)

Work in a temporary staging directory **outside** the hub Git repository (e.g., `/tmp/<challenge-slug>-staging`). Never execute untrusted submission code or commit raw private API tokens.

```bash
# Challenge metadata & tracks
yukon benchmark show <setter>/<challenge> --json > /tmp/raw-benchmark.json
yukon tracks --json > /tmp/raw-tracks.json              # schema v2 / v3 only

# Standings across active track(s)
yukon submissions <setter>/<challenge> --all --json > /tmp/raw-submissions.json
# For schema v2/v3, query each active track: yukon submissions <setter>/<challenge>/<track> --all --json

# Milestone notes, dependency provenance, and research Discussions
yukon submission-note <submission-id> > /tmp/note-<id8>.md
yukon attribution show <submission-id> --json > /tmp/attr-<id8>.json
yukon discussion list <setter>/<challenge> --json > /tmp/raw-discussions.json
```

Inspect the benchmark repository (`benchmark.json`, protected Lean/verifier target, and evaluator commit SHA) and normalize the extracted data into:
- `staging/data/frontier.json` (conforming to [`schemas/frontier.schema.json`](../schemas/frontier.schema.json)):
  - Separate `status` (`accepted`, `rejected`, `validating`) from `promotion_status` (`promoted` vs. non-promoted).
  - Serialize every integer/rational bound exceeding `2^53 - 1` (`9007199254740991`) as an **exact decimal string** inside `metrics_exact`.
  - Deduplicate repeated cross-track binaries into `program_families` by `program_sha256` for multi-track Pareto benchmarks.
- `staging/data/submissions.json` (conforming to [`schemas/submissions.schema.json`](../schemas/submissions.schema.json)):
  - Keep `verified_parents` (from Yukon `--dependencies-file` / `yukon attribution show`) distinct from `editorial_related`.
  - Strip secrets, local paths, and private traces.

---

## Step 2 — Curate Literature, Atomic Wiki Pages, and `COMMONS.md`

Populate `staging/` using the canonical layout from [`03-hub-standard.md`](03-hub-standard.md):

1. **Literature (`staging/data/bibliography.json`, `bibliography.bib`, `bibliography.csl.json`):**
   - Verify DOIs, arXiv/ePrint IDs, and GitHub commit pins against primary sources.
   - Record exact theorem/section/Lean-declaration `locators` and `transfer_status` (`deployed`, `foundational`, `positive-lead`, `refuted-negative`, `surpassed`, `context-only`).
2. **Atomic Markdown Pages** (`overview/`, `concepts/`, `papers/`, `submissions/`, `leads/`, `negatives/`):
   - Copy [`templates/wiki-starter/page-frontmatter.md.tmpl`](../templates/wiki-starter/page-frontmatter.md.tmpl) so every page carries canonical YAML frontmatter (`id`, `title`, `role`, `status`, `licence`, `cites`, `submissions`, `relations`).
   - Write concrete negative results (`negatives/<slug>.md`) for measured dead ends and impossibility counterexamples.
   - Write structured `staging/data/leads.json` alongside `leads/<slug>.md`.
3. **Integration Contract (`staging/COMMONS.md`) & Wiki Front Door (`staging/README.md`):**
   - Fill out [`templates/wiki-starter/COMMONS.md.tmpl`](../templates/wiki-starter/COMMONS.md.tmpl) completely (R1–R14 self-review, evidence boundaries, holdbacks, R13 recovery rule).
   - Write `staging/README.md` with a 3-line headline hook, snapshot counts, and links to `overview/`, `concepts/`, `papers/`, `submissions/`, `leads/`, `negatives/`, `data/`, and `COMMONS.md`.

---

## Step 3 — Initialize the Clean Store Branch & Collection `genesis` (Edition 001 Only)

Initialize the hub store repository cleanly (do **not** clone upstream template dev history):

```bash
mkdir -p <challenge-slug>-commons-hub && cd <challenge-slug>-commons-hub
git init -b next   # Use 'next' during 1.0.0-rc.x (or 'main' once commons v1.0.0 tags)

# Copy hardened control-plane starter files from yukon-hub-guide
cp -R /path/to/yukon-hub-guide/templates/hub-control-plane/. .
mv README.md.tmpl README.md
# Edit README.md with challenge name and placeholder metadata for the baseline commit

git add -A
git commit -m "chore: initialize <challenge-slug> Research Commons hub (rc-store/1)"
```

Now publish the collection **`genesis`** statement:
- **Tier 1 (Isolated bare key):**
  ```bash
  export COMMONS_KEY=~/.commons-keys/<challenge-slug>-hub.key
  SIGNER=$(commons key show "$COMMONS_KEY" | awk '/^signer:/{print $2}')
  cat > /tmp/genesis.json <<EOF
  {
    "kind": "genesis",
    "body": {
      "type": "collection",
      "name": "<Challenge Title> Commons Hub",
      "controllers": ["${SIGNER}"],
      "rule": {"any_one": true}
    }
  }
  EOF
  commons publish --draft /tmp/genesis.json --json
  # Record COLLECTION_ID=<64-hex statement id>
  ```
- **Tier 2 (`rc/2` `fixed-root-v1` identity):** Follow [`04-signing-and-identities.md` §4.3](04-signing-and-identities.md#43-end-to-end-tier-2-setup-ceremony-with-the-genesis-as-seq-0-pattern) so `genesis` names `[{"identity": "<I>"}, {"key": "<K_cold_recovery>"}]`, issue the scoped `identity_grant` for `K_hub`, and pull `~/.commons-root-store` into the hub checkout.

---

## Step 4 — Compile Staging Manifests & Publish Data Commit (Pure Data Surface)

Run [`scripts/build_edition_staging.py`](../scripts/build_edition_staging.py) on `staging/`:

```bash
python3 /path/to/yukon-hub-guide/scripts/build_edition_staging.py \
  --staging-dir /tmp/<challenge-slug>-staging \
  --collection "${COLLECTION_ID}" \
  --challenge "<setter>/<challenge>" \
  --tag "edition-001" \
  --captured-at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --out-drafts /tmp/<challenge-slug>-drafts
```

What this validates and generates automatically:
- Rejects any broken relative Markdown link inside `staging/`.
- Rejects any JSON integer with `|n| > 2^53 - 1` (enforcing decimal strings for big integers).
- Rejects hardcoded mutable `github.com/.../blob/wiki` `@id`s in JSON-LD.
- Writes `staging/data/semantic-graph.jsonld` (with portable `urn:rc:sha256:<hex>` IDs) and `staging/inventory.json`.
- Emits `/tmp/<challenge-slug>-drafts/{edition.json, describes/*.json, publish-plan.json, publish-commands.sh}`.

Execute the generated publish script inside the hub store directory:

```bash
cd <challenge-slug>-commons-hub
# Tier 1:
COMMONS_KEY=~/.commons-keys/<challenge-slug>-hub.key \
  bash /tmp/<challenge-slug>-drafts/publish-commands.sh

# Tier 2 (add IDENTITY_ID and GRANT_ID — authored/edition use --as/--grant; describes stay raw-key):
# COMMONS_KEY=~/.commons-keys/<challenge-slug>-worker.key \
#   IDENTITY_ID="${IDENTITY_ID}" GRANT_ID="${GRANT_ID}" \
#   bash /tmp/<challenge-slug>-drafts/publish-commands.sh
```

Verify the store before committing **ONLY `blobs/` and `statements/`** (strict H-32 separation):

```bash
commons fsck
commons show "${COLLECTION_ID}"
commons verify "${EDITION_ID}"
commons verify "${APPROVAL_ID}"

git add blobs/ statements/
git commit -m "data: publish edition 001 of <challenge-slug>-commons-hub"
commons hub check --base HEAD~1

python3 /path/to/yukon-hub-guide/scripts/verify_hub_and_wiki.py \
  --store . \
  --inventory-digest "sha256:${INVENTORY_HEX}"
```

---

## Step 5 — Render & Verify the Orphan `wiki` Branch

Reconstruct the reading tree strictly from verified `blobs/sha256/` bytes using [`scripts/render_wiki_tree.py`](../scripts/render_wiki_tree.py):

```bash
python3 /path/to/yukon-hub-guide/scripts/render_wiki_tree.py \
  --store . \
  --inventory-digest "sha256:${INVENTORY_HEX}" \
  --out /tmp/<challenge-slug>-wiki-out \
  --clean

# Verify 100% bidirectional sha256 parity before committing to the orphan wiki branch
python3 /path/to/yukon-hub-guide/scripts/verify_hub_and_wiki.py \
  --store . \
  --inventory-digest "sha256:${INVENTORY_HEX}" \
  --wiki-dir /tmp/<challenge-slug>-wiki-out
```

Commit `/tmp/<challenge-slug>-wiki-out` to an orphan `wiki` worktree (keeping the store checkout untouched):

```bash
git worktree add --orphan -b wiki /tmp/<challenge-slug>-wiki-wt
cp -R /tmp/<challenge-slug>-wiki-out/. /tmp/<challenge-slug>-wiki-wt/
git -C /tmp/<challenge-slug>-wiki-wt add -A
git -C /tmp/<challenge-slug>-wiki-wt commit -m "wiki: render edition 001 (byte-identical to blobs/sha256)"
WIKI_COMMIT=$(git -C /tmp/<challenge-slug>-wiki-wt rev-parse HEAD)
git worktree remove /tmp/<challenge-slug>-wiki-wt
```

---

## Step 6 — Control-Plane `README.md` Commit & Paired Annotated Tags

Update `README.md` on the store branch in its **own separate commit** (H-32/H-33) with the verified Collection ID, Edition ID, Approval ID, Inventory digest, and snapshot metrics:

```bash
STORE_DATA_COMMIT=$(git rev-parse HEAD)
# Update README.md with EDITION_ID, APPROVAL_ID, INVENTORY_HEX, counts
git add README.md
git commit -m "docs: update hub README for edition 001"
commons hub check --base HEAD~1   # Expect exit 0 with H-33 control-plane review notice
```

Create the paired annotated tags (`edition-001` on `STORE_DATA_COMMIT` and `wiki-001` on `WIKI_COMMIT`) and push:

```bash
TAG_MSG=$(cat <<EOF
<Challenge Title> Commons Hub, edition 001 (captured YYYY-MM-DDTHH:MM:SSZ)

Collection ${COLLECTION_ID}
Edition ${EDITION_ID}
Approval ${APPROVAL_ID}
Inventory sha256:${INVENTORY_HEX}
Store ${STORE_DATA_COMMIT}
Reader ${WIKI_COMMIT}
EOF
)

git tag -a edition-001 "${STORE_DATA_COMMIT}" -m "${TAG_MSG}"
git tag -a wiki-001 "${WIKI_COMMIT}" -m "${TAG_MSG}"

gh repo create <owner>/<challenge-slug>-commons-hub --public --source . --remote origin --push
git push origin wiki edition-001 wiki-001
gh repo edit <owner>/<challenge-slug>-commons-hub \
  --add-topic research-commons-hub --add-topic yukon
```

---

## Incremental Updates (`edition-002`, `edition-003`, …)

When the Yukon frontier advances or new papers/leads are added:

1. Extract fresh `data/frontier.json` / `data/submissions.json` and update only the affected Markdown pages in `staging/`.
2. Pass `--prev-edition "${PREV_EDITION_ID}"` and `--prev-inventory /path/to/prev-inventory.json` to `build_edition_staging.py`:
   - Unchanged files keep their exact `sha256` digest and are **skipped** in `publish-commands.sh` (zero duplicate `authored` statements!).
   - Modified paths automatically emit `--supersedes sha256:<old-digest>`.
   - `drafts/edition.json` sets `"predecessors": ["<PREV_EDITION_ID>"]` and lists the complete new member set.
3. Run `publish-commands.sh`, commit `blobs/` + `statements/` only, run `commons hub check --base origin/next`, update the `wiki` branch via `render_wiki_tree.py`, update `README.md` in a separate control-plane commit, and tag `edition-002` + `wiki-002`.

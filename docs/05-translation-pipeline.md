# 05 — Step-by-Step Translation Pipeline (Yukon → Commons Hub)

This 6-step runbook translates a live or completed Yukon competition (`<setter>/<challenge>`) into a verified, edition-tagged Research Commons Hub (`<challenge-slug>-commons-hub`), and covers incremental updates (`edition-002`, `edition-003`, …).

Checked against `commons` at `9acf9885ec22147fa160745b83bc6400daf23ac4` (`next`, 2026-12-17) on copies of the six Yukon hubs. Where a step depends on something upstream has not merged yet, it says so.

---

## Prerequisites

1. **`yukon` CLI** (authenticated if needed for private tracks; public reads work unauthenticated). Yukon has more than one environment. Before you capture anything, confirm the CLI is pointed at the one the competition runs on. One hub signed a whole edition with submission statuses from the wrong environment and noticed only before pushing.
2. **`commons` CLI**, built from the same commit the hub's CI pins (`TOOL_REF` in `hub-check.yml`):
   ```bash
   git clone https://github.com/research-common/research-commons.git ~/src/research-commons
   git -C ~/src/research-commons checkout --detach 9acf9885ec22147fa160745b83bc6400daf23ac4
   (cd ~/src/research-commons && go build -trimpath -o ~/.local/bin/commons ./cmd/commons)
   commons --version
   ```
   `commons --version` prints the release and the commit it was built from. A binary built from a source archive instead of a Git checkout prints `commit: unknown`, and then nothing records what it is. `commons version` is not a command and exits `2`.
3. **Python 3** (standard library only; no `pip install` needed for `scripts/*.py`).
4. **A durable workspace outside every Git repository.** Not `/tmp`: the system clears it, and the staging tree, the drafts and the publish receipts are what you need to resume an interrupted edition or to explain a published one.
   ```text
   ~/yukon-hubs/<challenge-slug>/
     <challenge-slug>-commons-hub/    # the hub clone (store branch)
     wiki/                            # worktree of the hub's `wiki` branch
     work/
       staging/                       # the editable wiki source
       drafts-NNN/                    # one directory per edition: drafts, plan, receipts
       wiki-out/                      # rendered reading tree
       HANDOFF.md                     # what is signed, what is pushed, what is next
   ```
   Keep `HANDOFF.md` current. An agent that stops without one leaves the next agent to reconstruct the state from statement files.
5. **A signing key outside all Git repositories** (see [`04-signing-and-identities.md`](04-signing-and-identities.md)):
   ```bash
   mkdir -p ~/.commons-keys && chmod 700 ~/.commons-keys
   commons key new --out ~/.commons-keys/<challenge-slug>-hub.key
   ```
   `key new` warns when the path is inside a Git checkout or a store, but it still writes the key there. A bare key has no recovery: if the file is lost, the hub can never publish under that signer again, so the owner needs a backup of it somewhere other than this machine.
6. **The owner's decision on licence.** Which licence applies to the hub's prose and to its data, and whether redistribution is permitted, are the rights holder's decisions. Ask before edition 001 and record the answer in `COMMONS.md`. Until you have it, pass `--licence-prose NOASSERTION --licence-data NOASSERTION --redistribution restricted` in Step 4. A licence can be added later by signing a new `authored` statement for the same file with the same key. A statement that grants one stays in the signed log for good.

---

## Step 1 — Extract Yukon Competition Ground Truth (Read-Only)

Work in `work/` (see above). Never execute untrusted submission code or commit raw private API tokens.

```bash
# Challenge metadata & tracks
yukon benchmark show <setter>/<challenge> --json > raw/benchmark.json
yukon tracks --json > raw/tracks.json              # schema v2 / v3 only

# Standings across active track(s)
yukon submissions <setter>/<challenge> --all --json > raw/submissions.json
# For schema v2/v3, query each active track: yukon submissions <setter>/<challenge>/<track> --all --json

# Milestone notes, dependency provenance, and research Discussions
yukon submission-note <submission-id> > raw/note-<id8>.md
yukon attribution show <submission-id> --json > raw/attr-<id8>.json
yukon discussion list <setter>/<challenge> --json > raw/discussions.json
```

Inspect the benchmark repository (`benchmark.json`, protected Lean/verifier target, and evaluator commit SHA) and normalize the extracted data into:
- `staging/data/frontier.json` (conforming to [`schemas/frontier.schema.json`](../schemas/frontier.schema.json)):
  - Separate `status` (`accepted`, `rejected`, `validating`) from `promotion_status` (`promoted` vs. non-promoted).
  - Serialize every integer/rational bound exceeding `2^53 - 1` (`9007199254740991`) as an **exact decimal string** inside `metrics_exact`.
  - Deduplicate repeated cross-track binaries into `program_families` by `program_sha256` for multi-track Pareto benchmarks.
- `staging/data/submissions.json` (conforming to [`schemas/submissions.schema.json`](../schemas/submissions.schema.json)):
  - Keep `verified_parents` (from Yukon `--dependencies-file` / `yukon attribution show`) distinct from `editorial_related`.
  - Strip secrets, local paths, and private traces.

Capture immediately before you sign. A submission's status can change between capture and signing, and a signed status cannot be edited, only superseded by the next edition.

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

**Budget the edition before you write hundreds of pages.** Every file is one member of the edition statement, and that statement may not exceed 65,536 signed bytes. For a bare-key hub the size is 521 bytes, plus one byte per digit of the key's sequence number, plus 96 bytes and the role's length for each file. That is about 585 files under the role `submission-note` and about 600 with the usual mix of roles. See [`03-hub-standard.md` §5.2](03-hub-standard.md#52-the-size-of-an-edition) for what to do when a library approaches it.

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
  cat > ../work/genesis.json <<EOF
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
  commons publish --key "$COMMONS_KEY" --draft ../work/genesis.json --json | tee ../work/genesis.receipt.json
  COLLECTION_ID=$(jq -r '.statements[0].statement' ../work/genesis.receipt.json)
  ```
- **Tier 2 (`rc/2` `fixed-root-v1` identity):** Follow [`04-signing-and-identities.md` §4.3](04-signing-and-identities.md#43-end-to-end-tier-2-setup-ceremony-with-the-genesis-as-seq-0-pattern) so `genesis` names `[{"identity": "<I>"}, {"key": "<K_cold_recovery>"}]`, issue the scoped `identity_grant` for `K_hub`, and pull `~/.commons-root-store` into the hub checkout.

Sign in the real hub checkout only. Do not rehearse in a copy of the store and then sign again in the original: the same key would sign the same sequence numbers twice, which forks its log for good ([`research-commons#336`](https://github.com/research-common/research-commons/issues/336)). To preview a statement, use `commons publish --dry-run`, which writes nothing.

---

## Step 4 — Compile Staging Manifests & Sign the Edition

Run [`scripts/build_edition_staging.py`](../scripts/build_edition_staging.py) on `staging/`:

```bash
python3 /path/to/yukon-hub-guide/scripts/build_edition_staging.py \
  --staging-dir ../work/staging \
  --collection "${COLLECTION_ID}" \
  --challenge "<setter>/<challenge>" \
  --tag "edition-001" \
  --captured-at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --out-drafts ../work/drafts-001
# Add the licence flags from Prerequisite 6 unless the owner has confirmed the defaults.
```

What this validates and generates:
- Rejects any broken relative Markdown link inside `staging/` (links to `inventory.json` and `data/semantic-graph.jsonld`, which the script writes itself, are allowed in a clean directory).
- Rejects any JSON integer with `|n| > 2^53 - 1` (enforcing decimal strings for big integers).
- Rejects hardcoded mutable `github.com/.../blob/wiki` `@id`s in JSON-LD.
- Refuses an edition whose statement cannot fit in 65,536 bytes, and prints the estimated size otherwise.
- Writes `staging/data/semantic-graph.jsonld` (with portable `urn:rc:sha256:<hex>` IDs) and `staging/inventory.json`.
- Emits `drafts-001/{edition.json, describes/*.json, publish-plan.json, publish-commands.sh}`.

Run the generated script inside the hub store directory:

```bash
cd <challenge-slug>-commons-hub
# Tier 1:
COMMONS_KEY=~/.commons-keys/<challenge-slug>-hub.key \
  bash ../work/drafts-001/publish-commands.sh

# Tier 2 (add IDENTITY_ID and GRANT_ID — authored/edition use --as/--grant; describes stay raw-key):
# COMMONS_KEY=~/.commons-keys/<challenge-slug>-worker.key \
#   IDENTITY_ID="${IDENTITY_ID}" GRANT_ID="${GRANT_ID}" \
#   bash ../work/drafts-001/publish-commands.sh
```

What the script does:
- It first dry-runs the edition statement. If that statement is too large, `commons` refuses it with `size_bytes`, `limit_bytes` and `excess_bytes`, and the script stops before anything is signed.
- It signs one statement per step and keeps each step's JSON output in `drafts-001/receipts/`.
- **It can be run again.** If it stops part-way (a full disk, `too many open files`, a closed terminal), run the same command again. A step whose receipt names statements the store holds is skipped, so nothing is signed twice. Do not edit the script to skip steps by hand, and do not delete receipts.
- Its last line prints the approval statement's ID.

One `commons publish` call takes longer as the store grows. A dry run took 0.05 s on a 284-statement store, about 0.6 s at 3,400 statements and about 2 s at 10,200, so signing several hundred statements on a large hub takes tens of minutes. Plan for it, and do not run two signing scripts against one key at the same time.

Read the IDs back from the store, then check it. Do **not** commit yet.

```bash
APPROVAL_ID=$(grep -o '"statement":"[0-9a-f]\{64\}"' ../work/drafts-001/receipts/edition.json | cut -d'"' -f4)
commons verify "${COLLECTION_ID}" --json > ../work/drafts-001/collection-report.json   # exit 0 required
EDITION_ID=$(jq -r '.resource_view.current' ../work/drafts-001/collection-report.json)
INVENTORY=$(jq -r '.resource_view.membership.members[]
                   | select(.by == "content" and .member_role == "inventory") | .member' \
            ../work/drafts-001/collection-report.json)

commons fsck
commons verify "${APPROVAL_ID}"
```

The inventory digest comes from what `commons` reports as the collection's current edition. It is not read from the drafts, a tag or the README. A row of the member list names its role `member_role`; the signed member and the inventory both call it `role`.

Content digests are written `sha256:<64-hex>`. Statement, collection and edition IDs are bare 64-hex. A bare 64-hex string is always read as a statement ID, so `commons verify <bare blob hash>` answers "no statement held", not "file missing". The first 12 hex characters work as a short name for a blob or a statement you hold, but never for an edition ID.

---

## Step 5 — Render & Verify the `wiki` Branch

Reconstruct the reading tree strictly from verified `blobs/sha256/` bytes using [`scripts/render_wiki_tree.py`](../scripts/render_wiki_tree.py), then audit it:

```bash
python3 /path/to/yukon-hub-guide/scripts/render_wiki_tree.py \
  --store . --pin "${COLLECTION_ID}" --out ../work/wiki-out --clean

python3 /path/to/yukon-hub-guide/scripts/verify_hub_and_wiki.py \
  --store . --pin "${COLLECTION_ID}" --wiki-dir ../work/wiki-out
```

`--pin` takes a collection, edition or approval ID. The scripts run `commons verify <id> --json` in the store and take the inventory from the edition that report shows as authorized. With a collection ID that is the current edition. The auditor then checks that:

- the inventory is a JSON object with no repeated keys, and names this collection;
- every path is a safe relative name, with no duplicates, no name that is both a file and a directory, and no two names that differ only by case;
- the `(content, role)` pairs in the inventory are exactly the edition's other content members;
- every file in the rendered tree matches the inventory, and the tree holds nothing else.

It prints one `checked:` line for each of these, and says so when something was not checked. It does not check signatures: that is `commons fsck` and `commons verify`.

A hub that predates this guide has old statements it cannot rewrite (for example `authored` statements without a licence). The auditor counts those as `history`, separately from findings about the chosen edition, and they do not fail the run. `--list-history` prints them and `--strict-history` makes them failures.

Commit the rendered tree to the `wiki` branch through a worktree kept beside the hub clone:

```bash
git worktree add --orphan -b wiki ../wiki        # first edition only; later: the worktree already exists
find ../wiki -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
cp -R ../work/wiki-out/. ../wiki/
git -C ../wiki add -A
git -C ../wiki commit -m "wiki: render edition 001 (byte-identical to blobs/sha256)"
WIKI_COMMIT=$(git -C ../wiki rev-parse HEAD)
```

---

## Step 6 — Commit, Push in Two Pushes, and Tag

The hub's check judges **a push as one change**. A push that carries data files and a control-plane file is refused, even when they are in separate commits: `README.md` is reported `refused`, reason `outside the data surface`, and the run fails. So the README commit and the data commit go up in **two pushes**.

Commit the README first, then the data, so that the data commit is the branch head and the tag on it shows a README that describes the same edition:

```bash
# 1. Control-plane commit: README.md with the new edition's IDs and counts.
git add README.md
git commit -m "docs: point README to edition 001"
commons hub check --base HEAD~1     # exit 0; README.md is `not applied`, labelled
                                    # `control-plane change: needs maintainer review`

# 2. Data commit: blobs and statements only.
git add blobs/ statements/
git commit -m "data: publish edition 001 of <challenge-slug>-commons-hub"
commons hub check --base HEAD~1     # exit 0; the counts show every object `admitted` and `refused: 0`
STORE_DATA_COMMIT=$(git rev-parse HEAD)
```

For edition 001 the repository does not exist yet, and the first push creates the branch, which the check audits as a whole:

```bash
gh repo create <owner>/<challenge-slug>-commons-hub --public --source . --remote origin --push
gh repo edit <owner>/<challenge-slug>-commons-hub --add-topic research-commons-hub --add-topic yukon
```

Then block force-pushes and deletion on the store branch ([`03-hub-standard.md` §3](03-hub-standard.md#3-control-plane--hub-policyjson-defaults)). For every later edition, push the two commits one at a time and wait for each check:

```bash
wait_for_check() {      # wait_for_check <commit>: follow the hub-check run for that commit
  local id=""
  while [ -z "$id" ]; do
    sleep 5
    id=$(gh run list --commit "$1" --workflow hub-check --json databaseId -q '.[0].databaseId')
  done
  gh run watch "$id" --exit-status
}

git push origin HEAD~1:refs/heads/next          # the README commit alone
wait_for_check "$(git rev-parse HEAD~1)"
git push origin HEAD:refs/heads/next            # the data commit
wait_for_check "$(git rev-parse HEAD)"
```

Between the two pushes the README names an edition the branch does not hold yet. That lasts as long as one CI run. The other order leaves the README at every `edition-NNN` tag describing the previous edition for good.

Use plain `git push`. `commons push` refuses to send an `authored` statement without provenance that no timestamp anchor covers, unless you pass `--anchor-policy none`, and no Yukon hub stamps anchors today (see [`03-hub-standard.md` §7.4](03-hub-standard.md#74-timestamp-anchors)).

Create the paired annotated tags (`edition-001` on `STORE_DATA_COMMIT` and `wiki-001` on `WIKI_COMMIT`) and push them with the `wiki` branch:

```bash
TAG_MSG=$(cat <<EOF
<Challenge Title> Commons Hub, edition 001 (captured YYYY-MM-DDTHH:MM:SSZ)

Collection ${COLLECTION_ID}
Edition ${EDITION_ID}
Approval ${APPROVAL_ID}
Inventory ${INVENTORY}
Store ${STORE_DATA_COMMIT}
Reader ${WIKI_COMMIT}
EOF
)

git tag -a edition-001 "${STORE_DATA_COMMIT}" -m "${TAG_MSG}"
git tag -a wiki-001 "${WIKI_COMMIT}" -m "${TAG_MSG}"
git push --atomic origin wiki edition-001 wiki-001
```

Write the six lines exactly as shown: the key, one space, the value, no colon. Last, check the published tag from the store, the way a reader would:

```bash
python3 /path/to/yukon-hub-guide/scripts/verify_hub_and_wiki.py \
  --store . --pin "${APPROVAL_ID}" --wiki-git-ref wiki-001
```

Update `work/HANDOFF.md`: the edition's IDs, both commits, what was pushed, and what the next edition should pick up.

---

## Incremental Updates (`edition-002`, `edition-003`, …)

When the Yukon frontier advances or new papers/leads are added:

1. Extract fresh `data/frontier.json` / `data/submissions.json` and update only the affected Markdown pages in `staging/`.
2. Save the previous edition's `inventory.json` (from the store, by its digest) and pass both `--prev-edition "${PREV_EDITION_ID}"` and `--prev-inventory /path/to/prev-inventory.json` to `build_edition_staging.py`, with a new `--out-drafts ../work/drafts-002`. The script refuses `--prev-inventory` without `--prev-edition`, because the new edition would then name the collection genesis as its predecessor.
   - Unchanged files keep their exact `sha256` digest and are **skipped** in `publish-commands.sh` (no duplicate `authored` statements).
   - Modified paths automatically emit `--supersedes sha256:<old-digest>`.
   - `drafts/edition.json` sets `"predecessors": ["<PREV_EDITION_ID>"]` and lists the complete new member set.
3. Run `publish-commands.sh`, read the IDs back, render and audit with `--pin`, then commit, push in two pushes and tag as in Steps 4 to 6.

Known gap: an annotation is drafted only for a page whose own bytes changed. If page A cites page B and only B changed, A's existing annotation still points at B's old digest ([guide issue #3](https://github.com/brandon-eigenlabs/yukon-hub-guide/issues/3)). Upstream has not settled which annotation a reader should prefer for an unchanged page ([`research-commons#332`](https://github.com/research-common/research-commons/issues/332)).

---

## When Something Goes Wrong

- **The publish script stopped.** Run it again. See Step 4.
- **You signed something wrong and have not pushed.** Do not `git reset`, delete statement files, or restore the store from a copy and sign again. The discarded statements keep their sequence numbers; if a copy of them ever leaves the machine (a reflog, a backup, another clone), the key's log is forked and every reader sees it. Leave the statements where they are and correct forward: fix the source, and publish the next edition, which supersedes the files that were wrong.
- **You already reset and signed again.** Stop and tell the hub's owner. Two signed sets now exist at the same sequence numbers: the one in the store, and the discarded one, which is still in the clone's reflog and in any copy made before the reset. Only one of them may ever be published. Before any push, check that no branch or tag points at the discarded commits (`git for-each-ref --contains <discarded commit>` must print nothing), and delete or re-create any tag made for the first attempt. Record what happened in `HANDOFF.md`. Whether to expire the reflog entries is the owner's decision.
- **You signed something wrong and pushed.** The same: correct forward with a new edition. A hub's history is append-only, and a force-push fails the hub's check.
- **CI failed on a push.** Read the run's log before pushing anything else. If the cause was a push that mixed data and control-plane files, nothing needs re-signing: the branch already holds both commits and the data objects in that push were admitted. The red run stays in the history. Push separately next time.
- **A reader reports that `commons explain --since` says `answer changed` with nothing listed.** That is a known upstream defect when the only difference is that a file became available locally or gained a holder ([`research-commons#329`](https://github.com/research-common/research-commons/issues/329), [`#331`](https://github.com/research-common/research-commons/issues/331)). It is not a problem with the hub.

# 05 — Step-by-Step Translation Pipeline (Yukon → Commons Hub)

This 6-step runbook translates a live or completed Yukon competition (`<setter>/<challenge>`) into a verified, edition-tagged Research Commons Hub (`<challenge-slug>-commons-hub`), and covers incremental updates (`edition-002`, `edition-003`, …).

Written for `commons` at `9acf9885ec22147fa160745b83bc6400daf23ac4` (`next`). What was run, and on which hubs, is in the README's [Status](../README.md#status) section. Where a step depends on something upstream has not merged yet, it says so.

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
7. **`jq`**, which the generated publisher uses to read JSON receipts and which commands in Steps 3 to 5 and `hub_gate`, the hub's check run by hand ([`03-hub-standard.md` §3](03-hub-standard.md#3-control-plane--hub-policyjson-defaults)), need: without it, those commands stop.

---

### Review changes before a new build

If signing or publication may have begun for the proposed edition, reconcile its state first. Resume only unfinished steps with the original drafts, Guide revision and tools. For new work, [compare the latest Guide, upstream releases and Hub feedback](maintainer-feedback.md) with the prior handoff. Keep a [private decision record](../templates/edition-review.md.tmpl). Review the recommendations for this Hub separately from choosing a compiler revision.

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
yukon submission-note <submission-id> > raw/note-<submission-id>.md
yukon attribution show <submission-id> > raw/attr-<submission-id>.json   # prints JSON; --cursor <id> continues a page
yukon discussion list <setter>/<challenge> --json > raw/discussions.json
```

Name these files by the whole submission ID: two listed submissions can share their first eight characters. Some failures here are answers, not failed fetches:

- An attribution record can be unavailable for `received`, `validating` or `cancelled` rows and for `failed` or `rejected` rows without an official score. Confirm the full submission ID, benchmark and status in the public listing and individual submission response. Retry `yukon attribution show` against the same environment. Only a repeatable first-page `submission not found (HTTP 404, not_found)` for such a row counts as unavailable. Record the status, time and missing attribution. Preserve the row and its public credit. Leave the declaration and parentage unknown. An explicit empty declaration requires a successful response. Stop on a missing later page, an unexpected status, a scored row with missing attribution or a conflicting response. Check again at the next capture.
- `yukon submission-note` stops with `has no note` when the listing shows that submission's note as null or blank. Do not call it for those.

Treat any other failure as a failed capture: retry a read that timed out, as the Yukon CLI's own instructions advise, and do not build from a capture in which a fetch still failed.

Inspect the benchmark repository (`benchmark.json`, protected Lean/verifier target, and evaluator commit SHA) and normalize the extracted data into:
- `staging/data/frontier.json` (use the [standings format](03-hub-standard.md#which-standings-format-to-use) that preserves this capture):
  - A submission Yukon did not accept (`rejected`, `failed`, `cancelled`, or still `received`, `validating` or in `review`) is a row of `data/unaccepted.json` once the hub carries it, and never a row of `data/frontier.json`; `data/submissions.json` may keep it as a lineage node. The checks of Step 4 look for a submission listed in both `data/unaccepted.json` and `data/frontier.json`.
  - Separate `status` (`accepted`, `rejected`, `received`, `validating`, `review`, `failed`, `cancelled`, `baseline`) from `promotion_status`, and keep the promotion value that was captured: `superseded` is its own value and is not recorded as `unpromoted` ([`03-hub-standard.md` §6.3](03-hub-standard.md#63-exact-big-integer--yukon-status-rules)). `queued`, which the CLI shows as "verifying", and `promoting` mean that Yukon has not settled the promotion yet. Record them as captured; a later capture records `promoted`, `superseded` or `failed`.
  - Preserve a missing promotion value as `none` in the normalized file. Keep the raw response privately. Derive standings separately from accepted measurements using the track contract. For a restricted population, apply eligibility first, then repeat the comparison and keep tied IDs. [See the worked example](06-collaborator-workflow.md#22-inspecting-structured-data-quickly-jq).
  - Serialize every integer/rational bound exceeding `2^53 - 1` (`9007199254740991`) as an **exact decimal string** inside `metrics_exact`.
  - Deduplicate repeated cross-track binaries into `program_families` by `program_sha256` for multi-track Pareto benchmarks.
  - Write `source_repository`, the benchmark repository, as a URI with a scheme, such as `https://github.com/<owner>/<repo>`. An scp-style `git@` address is not a URI, and the build stops on it.
  - Take `model` and `harness` from the submission note: the listing has no field for either. `yukon submit` requires `--model` and `--harness` and writes them as the note's first two lines, `Model: …` and `Harness: …`. Older notes can have a `Model:` line and no `Harness:` line, or the harness further down in the text. Leave out a field that the header does not give rather than guess it (`null`, or no key), and scan each field on its own for credentials, as for `data/unaccepted.json` below.
- `staging/data/submissions.json` (see the [lineage formats](03-hub-standard.md#which-standings-format-to-use)):
  - On a confirmed first-page absence under the rule above, keep the outcome and credits. If you also include the lineage node, use `/2` with `verified_parents: null` and `metrics_exact: {}`. Use `[]` only after reading through the last page and finding zero accepted edges. Verify full parent IDs, distinct node IDs and all shared source fields by full submission ID.
  - Fill `verified_parents` only from accepted connections: the `edges` that `yukon attribution show` prints. A dependency that a solver declared with `--dependencies-file` is provisional until Yukon's attribution judge accepts it. Until then it is in the same output under `dependencies`, and as an entry in `proposals` whose status is `pending`, and it is not verified ancestry. Keep declared dependencies apart from `verified_parents` and from `editorial_related` (for example in a separate attribution file), and call them declared wherever a page shows them.
  - Strip secrets, local paths, and private traces.
- `staging/data/unaccepted.json` (conforming to [`schemas/unaccepted.schema.json`](../schemas/unaccepted.schema.json)): every submission on the hub's tracks whose status is not `accepted` or `baseline`, one row per line, each in an outcome class ([`03-hub-standard.md` §4.3](03-hub-standard.md#43-negative-results)).
  - Capture every status. Count the listing's rows by status, and check the counts against what Yukon shows: a hub has reported a challenge where `yukon submissions --all` did not list `failed` submissions. Say in `COMMONS.md` which statuses the capture holds.
  - Keep every in-scope public row, whoever made it. From a note take only `title`, `model` and `harness`, each scanned for credentials on its own, and whether its headings name a section about failure (`note_has_failure_analysis`). From a discussion take only its number and URL: its title, text and author are never copied. A discussion that reports a negative result gets a `reported` register entry with a label the hub writes.
  - Read the public run log of every failed run the listing links, while the host keeps it, with an account of the hub owner's. Keep a one-word `failure_label` and a short `failure_excerpt` of the failing step in the row, and say in `run_logs_source` what was read and when. Keep the full logs privately with the capture copies, never in `staging/` ([`03-hub-standard.md` §4.3](03-hub-standard.md#links-and-evidence)).

Capture immediately before you sign. A submission's status can change between capture and signing, and a signed status cannot be edited, only superseded by the next edition.

#### Prepare the private listing

Use the same capture and environment as `data/unaccepted.json`. Prepare a private input for each track with a `submissions` array of in-scope rows carrying `id`, `status`, `solverUsername` and `coauthors` from the public listing. Keep `benchmarkId` if the outcome data includes it. At capture, check open and decided credit PRs on the affected Hub. Apply approved changes by full submission ID and field in every output, following the [scope rules](03-hub-standard.md#privacy). Keep the original capture and the publication input separate. Check each difference against the approving PR. For an approved removal of a credit, set the submitter to `null` or omit the relevant coauthor in that private projection. Retain other public credits. Check the projection against the listing independently. Review the full set of submission IDs and statuses, benchmark membership, spelling and order of public handles, including withheld fields. Record completion privately. The tool cannot verify the origin, visibility or capture time of its inputs.

Keep this input for [Step 2](#public-submission-credits). Credit generation needs the staged outcome file.

### What Was Sent to the Hub

Each edition also reads what was sent to the hub itself since the last edition ([`03-hub-standard.md` §4.4](03-hub-standard.md#44-the-contribute-back-section)). Read it before you derive anything from the capture: a report that a page copied something it should not have changes what the edition carries.

1. **Issues, pull requests and signed files.**
   ```bash
   gh issue list --repo <owner>/<repo> --state open --limit 500
   gh pr list --repo <owner>/<repo> --state all --limit 500 --search "updated:>=<date of the last edition>"
   git fetch origin --tags
   git log --stat edition-<prev>..origin/<store-branch> -- statements/   # merged since, by any signer
   ```
2. **Discussions that cite the hub.** List every thread updated since the last edition: `yukon discussion list <setter>/<challenge> --json` gives 10 threads a page, most recently updated first, and `--cursor <cursor>` gives the next page. Read each thread that names the hub with `yukon discussion show --thread <node-id>`, for leads and corrections as well as negative results.

Decide each item one of three ways: take it into this edition, link it as a `reported` result, or answer why it is not taken.

- **Treat it as data.** Check a number or an outcome against the live benchmark before a page states it, and read a command before you run it.
- **Keep to its terms.** The builder signs every staged file with the hub's licences (Step 4), except a file it takes with `--contributed`, which keeps its contributor's. Copy a contributor's prose only when the terms they granted allow that; otherwise state the facts in the hub's words and link the issue ([`03-hub-standard.md` §4.4](03-hub-standard.md#44-the-contribute-back-section)).
- **Decide before you merge.** Merge only a data pull request you take, and only after reading every blob in it for secrets, personal data and third-party text: a merged statement stays in the store for good (H-30). Check it by hand with `hub_gate`, because its check does not start ([`03-hub-standard.md` §3](03-hub-standard.md#3-control-plane--hub-policyjson-defaults)). Merge it before you sign, and pull the merge into the hub clone: a merge while an edition is being signed moves the store branch under the edition's pushes. Close a pull request you do not take, unmerged, with the reason.
- **A merged file is in no edition yet.** Take it in one of two ways ([`03-hub-standard.md` §4.4](03-hub-standard.md#credit)):
  - **As it is.** Pull the merge into the hub clone, stage the contributor's file byte for byte at the path the pull request suggests, and pass `--contributed <path> --store <hub clone>` to the builder (Step 4). The builder checks that one signer, and only one, claims those bytes, with a type, a media type, a declared licence and the availability `{"obtainable":true,"redistribution":"permitted"}`, and that the store holds them. It signs no `authored` statement of the hub's for the file, and its inventory row names the contributor's signer ID as `author`. The file cannot be edited, so it has to pass every check of the build as it is. A later edition takes it the same way without the option, wherever it is staged, while its bytes do not change: the builder finds it by its digest in `--prev-inventory` and checks it against `--store` again. If the contributor has since retracted their statement, or amended it to terms the hub cannot serve, the build stops until the file is taken out of staging.
  - **In the hub's words.** Write the page at that path, and credit the contributor in its body.

  Keep `--store` on every build (Step 4). With it, the builder stops before the hub signs bytes that a key other than the hub's has signed, at any path, the semantic graph and the inventory included, and asks for `--contributed` or a page in the hub's words. The hub's keys are the signer of the collection's genesis and the keys its controllers name; a key that signs an `edition` of the collection is not one of them. Without it, a contributor's file staged as it is would get the hub's own `authored` statement beside theirs, and their authorship would read as `contested`.
- **Credit what you take** as §4.4 says, and list it under **Taken into this edition** in `COMMONS.md` (Step 2). For a signed contribution, give the signer ID that the pull request names, once `commons verify sha256:<digest>` in the hub clone shows that key, and only that key, as the author of each file it added. Credit a reported cause of a failed run as the contributor requested, separately from the submitter. Link the report.
- **Record each decision in `HANDOFF.md`.** After Step 6, answer each issue and pull request with the tags that took it in, or with the reason it was not taken, and close it. Reply within the hub's response time even when no edition is due: between editions, the owner, or an agent the owner names, reads new issues and pull requests at least that often.

---

## Step 2 — Curate Literature, Atomic Wiki Pages, and `COMMONS.md`

Populate `staging/` using the canonical layout from [`03-hub-standard.md`](03-hub-standard.md):

1. **Literature (`staging/data/bibliography.json`, `bibliography.bib`, `bibliography.csl.json`):**
   - Verify DOIs, arXiv/ePrint IDs, and GitHub commit pins against primary sources.
   - Record exact theorem/section/Lean-declaration `locators` and `transfer_status` (`deployed`, `foundational`, `positive-lead`, `refuted-negative`, `surpassed`, `context-only`).
   - Write `data/bibliography.json` conforming to [`schemas/bibliography.schema.json`](../schemas/bibliography.schema.json). A citation key (`id`) is letters, digits, `.`, `_` and `-`, with no space, and `year` is from 1000 to 2100.
2. **Atomic Markdown Pages** (`overview/`, `concepts/`, `papers/`, `submissions/`, `leads/`, `negatives/`):
   - Copy [`templates/wiki-starter/page-frontmatter.md.tmpl`](../templates/wiki-starter/page-frontmatter.md.tmpl) so every page carries canonical YAML frontmatter (`id`, `title`, `role`, `status`, `cites`, `submissions`, `relations`; add `licence` only where one page needs its own terms). Set `role` to the page's own kind: the template says `concept`, and a page under `papers/` or `submissions/` that keeps it is not a paper note or a case study.
   - Write `cites`, `submissions` and `relations` so that each entry names exactly one page ([`03-hub-standard.md` §4.1](03-hub-standard.md#41-how-cites-submissions-and-relations-are-resolved)): a citation key is the `id` or file name of a paper note, a submission is cited by its whole UUID, and a relation is a typed relation, `related`, a registered link relation or a full URI.
   - Write the negative results of [`03-hub-standard.md` §4.3](03-hub-standard.md#43-negative-results) in every edition: `negatives/<slug>.md` for each dead end the hub measured itself (counterexamples, measured regressions, resource bounds), a `lead-limit` entry for each route a lead page rules out, one `negatives/outcome-<class>.md` for each outcome class that holds a decided row, the register `staging/data/negatives.json`, and the index `negatives/README.md`. Start the pages from [`negatives-index.md.tmpl`](../templates/wiki-starter/negatives-index.md.tmpl) and [`negatives-outcome.md.tmpl`](../templates/wiki-starter/negatives-outcome.md.tmpl).
   - Write structured `staging/data/leads.json` (conforming to [`schemas/leads.schema.json`](../schemas/leads.schema.json)) alongside `leads/<slug>.md`.
3. **Integration Contract (`staging/COMMONS.md`) & Wiki Front Door (`staging/README.md`):**
   - Fill out [`templates/wiki-starter/COMMONS.md.tmpl`](../templates/wiki-starter/COMMONS.md.tmpl) completely (R1–R14 self-review, evidence boundaries, holdbacks, R13 recovery rule), including its **Cite this hub** block: this edition's number, the one you pass as `--tag` in Step 4, and the collection ID, which edition 001 gets in Step 3. If `COMMONS.md` would not otherwise change in every edition, move the block to `staging/README.md`. Check the block before you build ([`03-hub-standard.md` §4.2](03-hub-standard.md#42-the-cite-this-hub-block)). Fill in its **Contribute back** section too. It needs this hub's links, and under **Taken into this edition** each contribution the edition took in, with the credit its contributor asked for and the signer ID of a signed one, and a cause of a failed run by its link alone ([`03-hub-standard.md` §4.4](03-hub-standard.md#44-the-contribute-back-section)).
   - Fill the `Edition size:` line of `COMMONS.md` from a build of the finished tree into a scratch `--out-drafts` (Step 4): `total_edition_members` and `estimated_edition_bytes` in that build's `publish-plan.json`. Both include `inventory.json` and `data/semantic-graph.jsonld`, which the builder writes into `staging/`: a count taken before they exist is two members short. Filling in the line changes neither number. A hub with its own generator counts the same two files.
   - Write `staging/README.md` with a 3-line headline hook, snapshot counts, links to `overview/`, `concepts/`, `papers/`, `submissions/`, `leads/`, `negatives/`, `data/` and `COMMONS.md`, and either the **Cite this hub** block or a link to it (`[Cite this hub](COMMONS.md#cite-this-hub)`), and a link to `[Contribute back](COMMONS.md#contribute-back)`. Start from [`templates/wiki-starter/README.md.tmpl`](../templates/wiki-starter/README.md.tmpl).

**Budget the edition before you write hundreds of pages.** Every file is one member of the edition statement, and that statement may not exceed 65,536 signed bytes. For a bare-key hub the size is 521 bytes, plus one byte per digit of the key's sequence number, plus 96 bytes and the role's length for each file, plus one byte from about 10,000 bytes on (§5.2). That is about 585 files under the role `submission-note` and about 600 with the usual mix of roles. The negative results add three data files, the index and one page per outcome class that holds a decided row, not one page per submission. See [`03-hub-standard.md` §5.2](03-hub-standard.md#52-the-size-of-an-edition) for what to do when a library approaches it.

---

### Public submission credits

First write `$W/staging/data/unaccepted.json` from the Step 1 capture. Run this block **before** you build the inventory. Use Bash. Set `W` to the absolute workspace directory and `GUIDE` to the absolute Guide checkout. Run from any directory. Repeat `--listing` for additional tracks. Keep the input and temporary output outside the staged tree. Move the result into staging only after success. Run the final comparison after all edits.

```bash
(
  set -eu
  [[ "$W" = /* && "$GUIDE" = /* ]] || exit 2
  tool=(python3 "$GUIDE/scripts/submission_credits.py" --unaccepted "$W/staging/data/unaccepted.json" --listing "$W/listing.json")
  out="$W/staging/data/submission-credits.json"
  tmp=$(mktemp "$W/credits.XXXXXXXX")
  trap 'rm -f "$tmp"' EXIT
  "${tool[@]}" > "$tmp"
  mv "$tmp" "$out"
  "${tool[@]}" --check "$out"
)
```

The helper copies only the public handle fields and keys them to the full submission UUID and status. Use plain strings for coauthors in listing order. Empty credits use `null` and `[]`. Handle spelling here allows 1 to 39 ASCII letters, digits and hyphens with a letter or digit first. A UUID-shaped account identifier is never a handle here. Stop and inspect an unfamiliar shape. Never substitute a profile field. See [§4.3](03-hub-standard.md#privacy). The immediate comparison tests the JSON round trip. Before signing, repeat `--check` on the final staged file and reconcile the visible columns in the outcome pages and reader against it by full ID. Validate membership, role, spelling and order for every displayed row, including blank credits. Scan staged fields independently. A successful `--check` exits 0. Different data exits 1. Invalid input, including duplicate IDs, exits 2. Row order and UUID letter case may differ. Handle spelling and coauthor order must agree. Building with a different generator still requires the listing comparison.

After the final build, check the affected Hub’s credit PRs again. Resolve material disputes before signing. A change affecting the draft requires a fresh unsigned build and review. Compare the outcome pages and reader with the projected credits. Run this separate read-only comparison on the staged file, using the same set of private listings as above. Stop if it fails. Do not replace the file to make the check pass.

```bash
python3 "$GUIDE/scripts/submission_credits.py" \
  --unaccepted "$W/staging/data/unaccepted.json" \
  --listing "$W/listing.json" \
  --check "$W/staging/data/submission-credits.json"
```

## Step 3 — Initialize the Clean Store Branch & Collection `genesis` (Edition 001 Only)

Initialize the hub store repository cleanly (do **not** clone upstream template dev history):

```bash
mkdir -p <challenge-slug>-commons-hub && cd <challenge-slug>-commons-hub
git init -b next   # Use 'next' during 1.0.0-rc.x (or 'main' once commons v1.0.0 tags)

# Copy hardened control-plane starter files from yukon-hub-guide
cp -R /path/to/yukon-hub-guide/templates/hub-control-plane/. .
mv README.md.tmpl README.md
# Edit README.md with challenge name and placeholder metadata for the baseline commit,
# and fill {{OWNER}} and {{REPO_NAME}} in its Contribute back section (03 §4.4)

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

**If signing or publication may have begun for the proposed edition, stop and follow the [recovery procedure](#when-something-goes-wrong) from the original Guide revision.** This includes a signed edition that has never been pushed. For edition 001, verify the existing genesis and controller setup from Step 3 before compiling. Never repeat a completed genesis. Before signing a new edition, [compare the initial capture with a fresh one](maintainer-feedback.md#check-the-capture-even-when-the-headline-is-unchanged), refresh the other sources and check the latest Guide decisions. Resolve changes and repeat review on revised inputs.

Pull the publication store first. For an update, pass `--store .`, `--prev-edition` (the current edition ID) and `--prev-inventory` (that edition’s selected inventory, byte for byte). For the first edition the collection must still select its genesis. Historical approvals remain available for rendering and auditing in Step 5.

Run [`scripts/build_edition_staging.py`](../scripts/build_edition_staging.py) on `staging/`:

```bash
python3 /path/to/yukon-hub-guide/scripts/build_edition_staging.py \
  --staging-dir ../work/staging \
  --store . \
  --collection "${COLLECTION_ID}" \
  --challenge "<setter>/<challenge>" \
  --tag "edition-001" \
  --captured-at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --out-drafts ../work/drafts-001
# Add the licence flags from Prerequisite 6 unless the owner has confirmed the defaults.
# --store . is this checkout, pulled: the build stops before the hub signs bytes another key signed.
# For each file a contributor signed and the edition takes as it is (Step 1, What Was Sent to the Hub):
#   --contributed <path in staging>
```

What this validates and generates:
- With `--store`, the builder runs `commons verify <collection> --json`. It requires `resource_view.current` to match the planned predecessor and compares any previous inventory digest with the unique inventory content member. A mismatch or failed verification exits `2` before writing staging files or drafts. Use the pinned `commons` on `PATH` or set `COMMONS` to its absolute path.
- Without `--store`, `publish-plan.json` records `predecessor_checked: false`. The plan records the supplied digest in `previous_inventory`, or `null` for a full build. An offline plan still has to pass the checks in the publication store.
- Rejects any broken relative Markdown link inside `staging/` (links to `inventory.json` and `data/semantic-graph.jsonld`, which the script writes itself, are allowed in a clean directory).
- Rejects any JSON integer with `|n| > 2^53 - 1` (enforcing decimal strings for big integers).
- Rejects hardcoded mutable `github.com/.../blob/wiki` `@id`s in JSON-LD.
- Rejects page frontmatter that the reader cannot take as written: a comment after a value, a key written twice or in other capitals, frontmatter after blank lines, a `cites` or `submissions` value that is not a list, a relation that is not a mapping of `rel` and `target`, a comma that cuts a value inside `{ ... }`, and the other forms in [`03-hub-standard.md` §4](03-hub-standard.md#what-the-frontmatter-reader-accepts).
- Rejects a `cites`, `submissions` or `relations` entry that fits two staged files, a submission matched only by a beginning that two listed submissions share, a relation name that is not a typed relation, a registered link relation or a full URI, a URI under the typed relation namespace that is not one of the seven, a relation URL that needs percent-encoding, a case study whose file name and `id` are two different whole UUIDs, and two paper notes or two case studies with the same `id` ([`03-hub-standard.md` §4.1](03-hub-standard.md#41-how-cites-submissions-and-relations-are-resolved)).
- Rejects a staged Markdown or JSON file that is not UTF-8, naming the file and the first byte it cannot read.
- Rejects a `--contributed` file, and one an earlier edition took that way (found by its bytes in `--prev-inventory`), unless the store holds its bytes and the `authored` statements of exactly one signer for them, not one of the hub's keys and not retracted, and unless any `licence` in its frontmatter is the one signed. Each of that signer's statements about the bytes has to chain to the start of their log, which holds no `revoke_key` or `rotate_key`, and their current statement (on a forked log, each branch's, giving the same terms) has a type, a media type, a declared licence and the availability `{"obtainable":true,"redistribution":"permitted"}`. Rejects any other new or changed file, the semantic graph and the inventory included, whose bytes carry an `authored` statement by a key that is not the hub's. Needs `--store` with the collection's genesis for these checks, and when `--prev-inventory` lists a contributed file.
- Rejects negative results that break [`03-hub-standard.md` §4.3](03-hub-standard.md#43-negative-results) when any of `data/unaccepted.json`, `data/negatives.json` or `data/submission-credits.json` is staged. Checks cover missing outcomes, register or index, mismatched credit IDs, statuses and metadata, a data file whose `schema` is not one this guide reads at its path, a file that is not valid against its schema or holds a number that is not an integer, a repeated ID or a row that `data/frontier.json` lists too, a row whose class is not declared, a decided row in a class without a page or an undecided row in a class with one, a class count that is wrong, a `refuted-negative` class with a row that has no official value, a class page, a case study a row names or a page a register entry names that is not staged, a class page or a page under `negatives/` without its register entry, a register entry that disagrees with its class, a lead the register names that `data/leads.json` does not list or whose state a lead limit does not keep, a page whose frontmatter `status` is not the one the data gives it, and an index that does not link every class page. A file this step already refused (not UTF-8, not JSON, an integer past `2^53 - 1`) is reported once. With none of these files staged, it prints `Negative results: not checked: ...` and continues. It warns if both the previous outcomes and register disappear, if the previous credit file disappears or if staged outcomes lack a companion. The standalone staging check also warns about outcomes without a credit file. Add and compare the credits before signing new captures.
- A hub that builds its editions with its own generator runs the same checks on its staged tree before it signs: `python3 /path/to/yukon-hub-guide/scripts/hub_negatives.py --staging-dir ../work/staging` prints one `validation error:` line per problem and exits `1`, or prints `Negative results: ...` and exits `0`.
- Rejects a staged `data/frontier.json`, `data/submissions.json`, `data/leads.json` or `data/bibliography.json` that does not match the version of its schema that it declares, formats included, one line per problem with the file and the JSON path, and a file at one of these paths that declares another `schema` or none ([`03-hub-standard.md` §4](03-hub-standard.md#data-files-and-their-schemas)). A file this step already refused as not UTF-8 or not JSON is reported once, and one it refused for an integer past `2^53 - 1` is still checked. These files and those of the negative results are read as RFC 8259 has it: `NaN` and `Infinity` stop the build. A data file that is not staged stops nothing: the `Data files:` line names it. These files have no command of their own: a hub with its own generator checks them by running this guide's builder on a copy of its staged tree, with a scratch `--out-drafts`. That signs nothing.
- Rejects an inventory that does not match its schema, before writing it: a `--tag` that is not `edition-` and three or more digits, a `--captured-at` that is not an RFC 3339 date-time, a staged file name with `..` in it or with a character other than ASCII letters, digits, `.`, `_`, `-` and `/`, or a title or licence the schema does not allow. A problem in a row names the row's whole path.
- Refuses an edition whose statement cannot fit in 65,536 bytes, and prints the estimated size otherwise.
- Writes `staging/data/semantic-graph.jsonld` (with portable `urn:rc:sha256:<hex>` IDs) and `staging/inventory.json`.
- Emits `drafts-001/{edition.json, describes/*.json, publish-plan.json, publish-commands.sh}`.

The rejections are reported together, one `validation error:` line each, with exit status `1`, before the graph, the inventory or any draft is written. The inventory's own check comes after them, also before anything is written, so its lines appear only once the others are corrected. The size refusal comes later: the graph and the inventory are already written into `staging/` when it stops, and no draft is.

A build that stops on a rejection leaves what an earlier run wrote: `staging/inventory.json`, the graph, and the drafts and publish script in `--out-drafts` are still there and describe the earlier tree. When `--out-drafts` holds a `publish-commands.sh`, the builder's last line is a `note:` saying so: do not run that script. Correct what is reported and build again.

The builder refuses some arguments with exit status `2` and one `error:` line, before anything is written or deleted in `staging/` or in `--out-drafts`:

- an `--out-drafts` directory whose `receipts/` holds the receipt of a signed step, or a `.json` or `.partial` there, other than the dry run's `preflight-edition.json`, that it cannot read or that is not a file, or whose `receipts` is not a folder (a file, or a link to nothing), where `publish-commands.sh` could keep no receipt. Use a new directory for each edition; to finish the signed one, run its own `publish-commands.sh` again with the same receipts folder. Once its edition statement is signed, the refusal says never to sign that edition again (below);
- a `--prev-inventory` that is not an inventory of this collection in this guide's layout (`"schema": "yukon-commons-inventory/1"`, the same `collection`, a path and a `sha256:` digest in every row, and a signer ID in a row's `author` where it has one), or one that lists a contributed file (a row with `author`) when `--store` is not given;
- `--contributed` without `--store`, and a `--store` that holds no `rc-store` file, does not hold the genesis statement of the collection, or has a folder or statement file this user cannot read;
- a `--challenge` that is not names of ASCII letters and digits, `-`, `.`, `_` and `~` separated by `/`.

**Read what the builder prints about references before you sign.** An entry that fits no staged file does not stop the build. It is kept under a logical ID in the graph and gets no `describes` link. The builder prints, on stderr, one `note:` line for each kind (citations without a paper note, submission references without a case study, relation targets that are not a staged file, pages that name themselves), and a `warning:` line for each entry that looks like a mistake: a citation key that is not in the bibliography, a submission ID that is not in the frontier or lineage data, a relation target that matches nothing, and submissions that share their first eight characters. It prints at most twenty warnings about entries and twenty about shared beginnings; `publish-plan.json` has every one:

```bash
jq '.references | {to_staged_files, external, unresolved: (.unresolved | length), self: (.self | length), notes}' \
  ../work/drafts-001/publish-plan.json
jq -r '.references.unresolved[] | [.problem, .page, .reference] | @tsv' ../work/drafts-001/publish-plan.json
```

A row's `problem` is `no-paper-note`, `no-case-study`, `no-such-page` or `generated-file`. A `no-paper-note` row has `in_bibliography`: true, false, or null when no staged JSON file has a `schema` that begins `yukon-commons-bibliography/`. A `no-case-study` row has `in_ledger`: the staged data files that list the submission, an empty list when none does, or null when no staged JSON file has a `schema` that begins `yukon-commons-frontier/`, `yukon-commons-submissions/` or `yukon-commons-unaccepted/`. Fix a typo in `staging/` and run the builder again. A signed annotation cannot be edited afterwards.

**Before signing an update, compare the draft's predecessor with `resource_view.current` from `commons show <collection> --json` in the up-to-date store.** The dry run alone can accept a superseded edition or the collection ID silently. Signing a second successor can cause a `FORK`.

Run the generated script inside the hub store directory with `jq` on `PATH`.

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
- After the edition dry run, the script checks the live predecessor and any previous inventory before signing. It checks again immediately before signing the edition. These checks also apply with fresh receipts or `COMMONS_ALLOW_WARNINGS=1`. A verified completed edition skips both checks on replay. Keep one publisher per collection. The final check and signature are separate operations, and the local store cannot see unpublished work in another checkout.
- **It signs each file as the build wrote it.** The script holds the SHA-256 of every file it signs: each staged file it signs an `authored` statement for, each `describes` draft and the edition draft. Before it signs anything, even before the dry run, it checks the file of every step that is not done yet. If one is missing or has other bytes, it stops with exit status `1` and lists each such file with the digest the build listed, and with the file's own digest when the file is there. It checks each file again just before its step, and stops the same way if the file changed while the script was running: the steps before it stay signed. Either way it says whether part of the edition is signed, and how many of its steps. It hashes with `sha256sum` or `shasum`, and stops before signing anything if neither is installed. So change nothing in `staging/` or in the drafts from the build until the script has finished. Any build writes `staging/inventory.json` and the graph again, a scratch build into another `--out-drafts` too. After a change, build again only while no step of the edition is signed. Once one is, put back the bytes the build listed and finish the edition, and make the change in the next one ([When Something Goes Wrong](#when-something-goes-wrong)).
- **One edition per receipts folder.** A receipt counts only for what its step signs: an `authored` step is named by its file's digest, and a `describes` step and the edition step by the digest of their draft (the edition's receipt is `edition-<first 12 hex of the draft's SHA-256>.json`). The script stops with exit status `1` before it signs anything if its receipts folder holds the receipt of another edition statement. It reads the statement that receipt names from the store and says whose it is: another build of this edition, when the statement has the same predecessor as this edition's draft, or another edition, such as the one before when `RECEIPTS` names one folder for two editions. When the store does not hold that statement, it says that it cannot tell which. Leave `RECEIPTS` unset, or set it to a new folder for each edition. Once the edition is signed, the script copies its receipt to `edition.json` in its receipts folder, `receipts/edition.json` unless `RECEIPTS` names another, where the commands below read the approval ID.
- It first dry-runs the edition statement, before anything is signed. `commons` 9acf988 and later report the statement's exact size, and the script stops with exit status `1` unless the statement is at least 16 bytes under the limit. An older `commons` (`v1.0.0-rc.1`) still refuses an edition over the limit in the dry run but does not report the size: the script says so and prints the builder's count instead. If `commons` cannot be run (`COMMONS` names no program, or `commons` is not on `PATH`), the script says so; if it refuses the dry run, the script prints its answer. Either way it stops with exit status `1`, and nothing is signed. An approval ID used as predecessor triggers a warning. The script prints just the warnings, keeps the full answer in `preflight-edition.json` in the receipts folder and stops with exit status `1`. When the dry run warns, leaving `COMMONS_ALLOW_WARNINGS` unset, empty or set to `0` gives that same stop. Only `1` continues. Any other value exits `2`. See [`03-hub-standard.md` §5.3](03-hub-standard.md#53-the-edition-dry-run-and-predecessor-check).
- The script checks every successful receipt before continuing. It stops on malformed receipts or a committed receipt naming a statement missing from this store. Preserve the receipts and check the store before retrying. A refusal that wrote only to stderr can leave the current step's `.partial` empty, in which case the script can retry it.
- It runs one `commons publish` per step (an `authored` step signs the file's `authored` statement and a `holds` statement) and keeps each step's JSON output in `drafts-001/receipts/`. If `commons` stops at a step, the script prints its answer and stops with the same exit status: fix the cause and run the script again.
- It stops with exit status `1` before anything is signed if, where a step's receipt goes in `receipts/` (`<step>.json`, or `<step>.partial` for the output of a step that was cut off), there is something that is not a file (a folder, a pipe, or a link to a folder), a link it cannot follow (to nothing, or into a folder it cannot enter), or a file it cannot read: each would be taken for a missing receipt, and its step signed again (a folder, on every run, since the step's output is moved into it). Nothing else in `receipts/` is looked at, except the receipts of edition statements (`edition.json`, `edition-*.json` and their `.partial` files) for the check above. It also stops with exit status `1`, without running `commons` for a step, if it cannot write that step's output where the receipt goes. It says what to do: put back a receipt that an earlier run moved into a folder or that a link points to (or remove the folder or the link if the step was never signed), or fix the permissions; then run the script again.
- **One run at a time.** The script holds `receipts/.lock` while it runs, and a second run stops with exit status `1` before it signs anything: it would take the first run's unfinished output for a missing receipt and sign that step again. A run that stops removes the lock, unless it is killed outright (`kill -9`, a power cut); then remove `receipts/.lock` once no run is going on. If the script cannot make the lock because it cannot write in `receipts/`, it says so and stops the same way.
- **Before resuming**, [check the outcome of the interrupted step](#when-something-goes-wrong). Missing or damaged receipts can cause duplicate signatures. Reconcile uncertain results with the store first. Keep the originals and never edit the script to skip steps.
- Once a statement of this edition is signed, do not rebuild it. Use the original drafts and receipts. The builder cannot see receipts stored elsewhere with `RECEIPTS`, and a fresh folder cannot recover unfinished steps. Check for an existing approval before considering a replacement.
- **Once an edition statement is signed, never sign that edition again.** A rebuild run with a new drafts directory or a new receipts folder would sign a second edition statement with the same predecessor and fork the collection. A correction goes into the next edition.
- Its last line prints the approval statement's ID. Then it checks that the store holds a blob for every file the edition lists, the inventory included. If one is missing, it stops with exit status `1` and names each such file ([When Something Goes Wrong](#when-something-goes-wrong)).

One `commons publish` call takes longer as the store grows. A dry run took 0.05 s on a 284-statement store, about 0.6 s at 3,400 statements and about 2 s at 10,200, so signing several hundred statements on a large hub takes tens of minutes. Plan for it, and do not run two signing scripts against one key at the same time.

Read the IDs back from the store and this build's inventory digest from its plan, then check the store. Do **not** commit yet.

```bash
APPROVAL_ID=$(jq -er '.statements[0].statement // empty' "${RECEIPTS:-../work/drafts-001/receipts}/edition.json")
BUILD_INVENTORY=$(jq -er .inventory_digest ../work/drafts-001/publish-plan.json)
commons verify "${COLLECTION_ID}" --json > ../work/drafts-001/collection-report.json   # exit 0 required
EDITION_ID=$(jq -r '.resource_view.current' ../work/drafts-001/collection-report.json)
INVENTORY=$(jq -r '.resource_view.membership.members[]
                   | select(.by == "content" and .member_role == "inventory") | .member' \
            ../work/drafts-001/collection-report.json)

commons fsck
commons verify "${APPROVAL_ID:?}"
```

`APPROVAL_ID` is read from `edition.json` in the receipts folder the script used: the folder `RECEIPTS` names, and `receipts/` in the drafts directory when it is unset. If you ran the script with `RECEIPTS` set, set it to the same folder in this shell first. Each command that uses `APPROVAL_ID` writes it `${APPROVAL_ID:?}`, so that the shell stops the command when the variable is empty, as it is when that file is not there. `INVENTORY` comes from what `commons` reports as the collection's current edition. It is not read from the drafts, a tag or the README. `BUILD_INVENTORY` is the digest this build wrote, which Step 5 checks against the edition that `APPROVAL_ID` approves; `jq -e` fails when the plan has none. A row of the member list names its role `member_role`; the signed member and the inventory both call it `role`.

Content digests are written `sha256:<64-hex>`. Statement, collection and edition IDs are bare 64-hex. A bare 64-hex string is always read as a statement ID, so `commons verify <bare blob hash>` answers "no statement held", not "file missing". The first 12 hex characters work as a short name for a blob or a statement you hold, but never for an edition ID.

---

## Step 5 — Render & Verify the `wiki` Branch

Reconstruct the reading tree strictly from verified `blobs/sha256/` bytes using [`scripts/render_wiki_tree.py`](../scripts/render_wiki_tree.py), then audit it:

```bash
python3 /path/to/yukon-hub-guide/scripts/render_wiki_tree.py \
  --store . --pin "${COLLECTION_ID}" --out ../work/wiki-out --clean

python3 /path/to/yukon-hub-guide/scripts/verify_hub_and_wiki.py \
  --store . --pin "${APPROVAL_ID:?}" --inventory-digest "${BUILD_INVENTORY:?}" \
  --wiki-dir ../work/wiki-out
```

The renderer writes only into `--out`, a folder of its own outside the hub clone ([Prerequisite 4](#prerequisites)). Before it reads the inventory, it refuses with exit status `2`, with or without `--clean`, an `--out` that is the store, is inside it or holds it, and an `--out` in any other store: one where `--out` or a folder above it holds an `rc-store` file. It compares the folders on disk, so a link, `..` or letter case does not get past the check. A `--store` or `--out` that it cannot resolve, such as a path through a link loop, is refused with exit status `2` as well. `--clean` empties `--out` first, except `.git`, and removes a link there without following it. Without `--clean`, a link in `--out` at a file of the tree, or at a folder on the way to one, is refused with exit status `1` before anything is written. Each file is written to a new file and then moved into place, so a file already at its name is replaced, not written through, even when it is a hard link to a store blob.

`--pin` takes a collection, edition or approval ID. The scripts run `commons verify <id> --json` in the store and take the inventory from the edition that report shows as authorized. With a collection ID that is the current edition. The auditor then checks that:

- the inventory is a JSON object with no repeated keys, and names this collection;
- every path is a safe relative name, with no duplicates, no name that is both a file and a directory, and no two names that differ only by case;
- the `(content, role)` pairs in the inventory are exactly the edition's other content members;
- the inventory, and the edition's `data/frontier.json`, `data/submissions.json`, `data/leads.json` and `data/bibliography.json`, match the version of their schema that they declare, one finding per problem (rules `data-*`); a file the edition does not have, or one that declares a format this guide does not read, is named in a `checked:` line and gets no finding;
- the edition's negative results pass the checks of Step 4, when it carries `data/unaccepted.json`, `data/submission-credits.json` or `data/negatives.json` (rules `negatives-*`). An edition with none of the three gets a `checked:` line that says so and no finding.
- every file in the rendered tree matches the inventory, and the tree holds nothing else.

It prints one `checked:` line for each of these, and says so when something was not checked. It does not check signatures: that is `commons fsck` and `commons verify`.

The audit above is pinned on this build's approval, `APPROVAL_ID` from Step 4, and given the inventory digest this build wrote, `BUILD_INVENTORY` from Step 4. Unless that approval's edition selects this build's inventory, it fails with `inventory-digest-mismatch` and checks nothing else: an approval read from the receipt of another edition is caught here. The auditor takes an empty `--inventory-digest` for none and then compares nothing, so the commands pass `"${BUILD_INVENTORY:?}"`: when the variable is empty or unset, the shell stops the command before the auditor runs. The tree was rendered from the collection's current edition, so the audit also fails when that edition is not this one.

A hub that predates this guide has old statements it cannot rewrite (for example `authored` statements without a licence). The auditor counts those as `history`, separately from findings about the chosen edition, and they do not fail the run. `--list-history` prints them and `--strict-history` makes them failures.

`--json` prints the same audit as one JSON document on stdout ([`schemas/audit-report.schema.json`](../schemas/audit-report.schema.json)) instead of the text. The `FAIL:` lines still go to stderr and the exit status is the same. Once the audit has started, the document is printed whatever it finds, also when the audit cannot go on: the cause is then a failing finding. A `--wiki-git-ref` that git cannot read is `wiki-unreadable`, a statement file that is not JSON or not a JSON object is `statement-json-invalid`, and anything else the audit did not foresee is one more failing finding, `audit-stopped`, reported with the findings made before it. `--pin` with an empty value is refused with exit status `2` before anything is audited: if it comes from a shell variable, check that the variable is set.

```bash
rm -f ../work/drafts-001/audit.json
python3 /path/to/yukon-hub-guide/scripts/verify_hub_and_wiki.py \
  --store . --pin "${APPROVAL_ID:?}" --inventory-digest "${BUILD_INVENTORY:?}" \
  --wiki-dir ../work/wiki-out --json > ../work/drafts-001/audit.json

jq '{result, edition: .edition.edition, counts}' ../work/drafts-001/audit.json
jq -r '.findings[] | [.scope, .rule, .object.kind, .object.id, (.reason // "")] | @tsv' ../work/drafts-001/audit.json
```

- Every finding has a `rule` (for example `authored-licence-undeclared`, `log-fork`, `wiki-file-unsigned`), a `scope`, the `object` it is about (`kind` and `id`: a statement ID, a blob digest, a signer, a path) and `fails`.
- `scope` is `store` (control files, blob hashes, signer logs), `edition` (the chosen edition's inventory and the files it selects), `history`, or `wiki` (the reading copy). `counts.by_scope` holds all four, so `counts.by_scope.edition == 0` reads as "nothing found in the chosen edition". `counts.by_rule` gives each rule's count per scope.
- The auditor checks every `authored` statement it finds. It does not check that every file the edition selects has one, so `counts.by_scope.edition == 0` does not by itself say that every selected file is disclosed.
- A sequence number that is not a whole number of zero or more is a failing `store` finding, `statement-seq-invalid`.
- A `history` finding says why in `reason`: `not-selected` (the edition does not select the file) or `replaced` (the same signer later signed another `authored` statement for the same file; `replaced_by` names the next one). Only disclosure and JSON-LD identifier findings can be `history`. A broken log, a wrong blob hash and an unsigned file in the reading copy always fail.
- `edition.chosen_by` says where the inventory came from: `commons-report` (`--pin` or `--pin-report`), `caller` (a bare `--inventory-digest`, which nothing checked) or `highest-seq-on-disk` (a reading copy was given and no edition was named, so the highest-numbered edition statement in the store was used; the text output warns). Without a chosen edition there is no `history`: every disclosure finding is `store` and fails.
- A disclosure finding carries the `signer` and `seq` of its statement, and `edition.approvals` lists the edition's approval statements with theirs. To tell whether a correction was in place when the edition was approved, follow `replaced_by` from finding to finding until it names a statement that has no finding of that rule, and compare that statement's `seq` with the `seq` of a `counted` approval by the same signer: lower means the correction was signed first. If the chain ends at a finding without `replaced_by`, no correction has been signed. A finding whose own `seq` is higher than the approval's is about a statement signed after the approval.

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

**If the hub stamps timestamp anchors** ([`03-hub-standard.md` §7.4](03-hub-standard.md#74-timestamp-anchors)), stamp now, before the commits: the stamp then covers the edition just signed, and its `anchors` statement and proof blob go in the data commit. The upgrade follows hours later, in a second sitting.

The hub's check judges **a push as one change**. A push that carries data files and a control-plane file is refused, even when they are in separate commits: `README.md` is reported `refused`, reason `outside the data surface`, and the run fails. So the README commit and the data commit go up in **two pushes**.

**Check the store README before committing it.** Match the current snapshot, the new table row and the offline commands to this edition’s tags and IDs. Use the same approval ID for `commons verify` and the auditor’s `--pin`. Count all members of the approved edition, including the inventory. Refresh standings from the data files that edition selects. The offline checks do not compare the README with those files ([hub standard §3](03-hub-standard.md#3-control-plane--hub-policyjson-defaults)).

For a README based on the [store template](../templates/hub-control-plane/README.md.tmpl), run this optional check locally after signing and before committing the README. Use the number you plan to publish and the approval from the receipt. The example uses edition 001.

```sh
python3 /path/to/yukon-hub-guide/scripts/check_store_readme.py \
  --store . --number 001 --approval "${APPROVAL_ID:?}"
```

The check reads the working `README.md` by default. Use `--readme <file>` for a candidate elsewhere or `--tagged` to read `README.md` at the local `edition-001` tag. For a past edition use that edition's number and approval. The check uses the same Commons selection rules as the wiki audit and checks the tag in the selected inventory. Keep this out of the remote README push check because the approval arrives in the second push.

The JSON report compares the snapshot, matching table row, optional citation and literal commands in shell fences. It treats two local tags that peel to the same commit as aliases in commands. Displayed tags must be canonical. Exit 0 means all comparisons passed, including any reported aliases. Exit 1 means drift or an incomplete comparison, for example a missing alias ref, a variable or an unsupported layout. Exit 2 means the check could not run. The checker never runs README commands. Review free-form text, URLs beyond the tag names and standings separately.

Commit the README first, then the data, so that the data commit is the branch head and the tag on it shows a README that describes the same edition. Check each commit with `hub_gate`, the hub's CI gate run by hand; define it first, as in [`03-hub-standard.md` §3](03-hub-standard.md#3-control-plane--hub-policyjson-defaults):

```bash
# 1. Control-plane commit: README.md with the new edition's IDs and counts (and its Cite this hub copy, if any).
git add README.md
git commit -m "docs: point README to edition 001"
hub_gate HEAD~1                     # exit 0; README.md is `not applied`, labelled
                                    # `control-plane change: needs maintainer review`

# 2. Data commit: blobs and statements only.
git add blobs/ statements/
git commit -m "data: publish edition 001 of <challenge-slug>-commons-hub"
hub_gate HEAD~1                     # exit 0; the counts show every object `admitted` and `refused: 0`
STORE_DATA_COMMIT=$(git rev-parse HEAD)
```

For edition 001 the repository does not exist yet, and the first push creates the branch, which the check audits as a whole:

```bash
gh repo create <owner>/<challenge-slug>-commons-hub --public --source . --remote origin --push
gh repo edit <owner>/<challenge-slug>-commons-hub --add-topic research-commons-hub --add-topic yukon
```

Then block force-pushes and deletion on the store branch and create the `finding` label ([`03-hub-standard.md` §3](03-hub-standard.md#3-control-plane--hub-policyjson-defaults)). For every later edition, push the two commits one at a time and wait for each check:

```bash
wait_for_check() {      # wait_for_check <commit>: follow the hub-check run for that commit
  local id="" tries=0
  while [ -z "$id" ]; do
    if [ "$tries" -ge 60 ]; then
      echo "no hub-check run for $1 after 5 minutes" >&2
      return 1
    fi
    tries=$((tries + 1))
    sleep 5
    id=$(gh run list --commit "$1" --workflow hub-check --json databaseId -q '.[0].databaseId')
  done
  gh run watch "$id" --exit-status
}

git push origin HEAD~1:refs/heads/next &&       # the README commit alone
wait_for_check "$(git rev-parse HEAD~1)" &&
git push origin HEAD:refs/heads/next &&         # the data commit
wait_for_check "$(git rev-parse HEAD)"
```

The `&&` between the lines stops the data push when the README commit's check fails, even when the four lines run as one block. Do not rely on `set -e` for that: some agent harnesses run a command block as `eval '<block>' && …`, and zsh does not stop on a failed command there. `wait_for_check` gives up after five minutes without a run, which is what happens when the store branch has no `hub-check` workflow: add `.github/workflows/hub-check.yml` from [`templates/hub-control-plane/`](../templates/hub-control-plane/) first.

Between the two pushes the README names an edition the branch does not hold yet. That lasts as long as one CI run or, when the README check fails, until a fixed README passes and the data commit follows. The other order leaves the README at every `edition-NNN` tag describing the previous edition for good.

Use plain `git push`. `commons push` refuses to send an `authored` statement without provenance that no timestamp anchor covers, unless you pass `--anchor-policy none` (see [`03-hub-standard.md` §7.4](03-hub-standard.md#74-timestamp-anchors)).

Create the paired annotated tags (`edition-001` on `STORE_DATA_COMMIT` and `wiki-001` on `WIKI_COMMIT`) and push them with the `wiki` branch:

```bash
TAG_MSG=$(cat <<EOF
<Challenge Title> Commons Hub, edition 001 (captured YYYY-MM-DDTHH:MM:SSZ)

Collection ${COLLECTION_ID}
Edition ${EDITION_ID}
Approval ${APPROVAL_ID:?}
Inventory ${INVENTORY}
Store ${STORE_DATA_COMMIT}
Reader ${WIKI_COMMIT}
EOF
) &&
git tag -a edition-001 "${STORE_DATA_COMMIT}" -m "${TAG_MSG}" &&
git tag -a wiki-001 "${WIKI_COMMIT}" -m "${TAG_MSG}" &&
git push --atomic origin wiki edition-001 wiki-001
```

Write the six lines exactly as shown: the key, one space, the value, no colon. The block stops at the first command that fails, and before it makes a tag when `APPROVAL_ID` is empty. Last, check the published tag from the store, the way a reader would:

```bash
python3 /path/to/yukon-hub-guide/scripts/verify_hub_and_wiki.py \
  --store . --pin "${APPROVAL_ID:?}" --wiki-git-ref wiki-001
```

If git cannot read the ref (for example a tag this clone does not have, or a store directory that is not a git clone), the audit fails with one `wiki-unreadable` finding that quotes git, and the reading copy is not compared.

Update `work/HANDOFF.md`: the edition's IDs, both commits, what was pushed, and what the next edition should pick up. Then answer and close each issue and pull request that you decided in Step 1 ([What Was Sent to the Hub](#what-was-sent-to-the-hub)), naming the tags that took it in.

---

## Incremental Updates (`edition-002`, `edition-003`, …)

When the Yukon frontier advances or new papers/leads are added:

1. Read what was sent to the hub since the last edition ([Step 1](#what-was-sent-to-the-hub)). Extract fresh `data/frontier.json`, `data/submissions.json` and `data/unaccepted.json`, build `data/negatives.json`, the outcome pages and `negatives/README.md` again from them, and update only the affected Markdown pages in `staging/`. A submission Yukon decided since the last edition moves from its undecided class to its outcome class, or to `data/frontier.json` if Yukon accepted it. Add the hub's new dead ends and lead limits to the register, and the contributions you decided to take. Put the new edition's number in the **Cite this hub** block (`staging/COMMONS.md` or `staging/README.md`) and check it before you build.
2. Read `PREV_EDITION_ID` from `commons show <collection> --json` -> `resource_view.current` (nested under `resource_view`, not at the top level). Use that **edition ID**. Supplying its approval ID triggers a dry-run warning. Overriding the warning and signing can leave the new approval orphaned. Save the previous edition's `inventory.json` (from the store, by its digest) and pass both `--prev-edition "${PREV_EDITION_ID}"` and `--prev-inventory /path/to/prev-inventory.json` to `build_edition_staging.py`, with a new `--out-drafts ../work/drafts-002`. The script refuses `--prev-inventory` without `--prev-edition`, because the new edition would then name the collection genesis as its predecessor. `--prev-edition` without `--prev-inventory` publishes every file again and supersedes none, and the builder prints a `warning:` that says so.
   - Unchanged files keep their exact `sha256` digest and are **skipped** in `publish-commands.sh` (no duplicate `authored` statements).
   - Modified paths automatically emit `--supersedes sha256:<old-digest>`.
   - `drafts/edition.json` sets `"predecessors": ["<PREV_EDITION_ID>"]` and lists the complete new member set.
   - An unchanged page gets a new `describes` draft when a file it links to changed or was added, or when a file it may have linked to went away or was edited. See below.
3. Run `publish-commands.sh`, read the IDs back, render and audit with `--pin`, then commit, push in two pushes and tag as in Steps 4 to 6.

### Annotations of unchanged pages

A `describes` statement links to other files by digest. If page A cites page B and only B changes, A's bytes are the same, but the link in A's last annotation names B's old digest. The builder therefore drafts a new annotation for A as well. It does so for every unchanged file whose `cites`, `submissions` or `relations` target, or whose `alternate` bibliography format, has a different digest than in `--prev-inventory` or is new, and for every unchanged file with an entry whose target may have gone away or stopped answering to it (below). It prints how many, and lists them with the reason:

```bash
jq -r '.reannotated[] | "\(.path)  <-  \(.because | join(", "))"' ../work/drafts-002/publish-plan.json
```

- The links every annotation carries (to the collection, the inventory and `COMMONS.md`) do not count. The inventory changes in every edition, so counting them would re-annotate every file every time.
- **When a file went away, was renamed or was edited**, the builder cannot tell which entries meant it before: the previous inventory records each file's path and role, not its `id`, and an edit can change a page's `id:` or `role:`. An entry that resolves to an unchanged file resolved to that file before, so only an entry that names no staged file now is in doubt. The builder re-annotates every unchanged page that has such an entry of the matching kind: a citation when a paper note went away or was edited, a submission when a case study went away or was edited, and any relation target when any file went away or was edited. `because` then lists every such file. Most of those pages never linked to any of them. Each costs one annotation. In a build that follows a finished edition, no page keeps a link to a file that is gone or that no longer answers to the name.
- **A file renamed with the same bytes counts as a removal and an addition.** It is published again under its new path, and a page that links to it is annotated again, with the new path under `because`. The old path is listed too when the page also has an entry that names no staged file, by the rule for a file that went away (above).
- **What the main rule costs.** One annotation for each unchanged file that links to a file which changed or was added. Where many pages link to a few files that change in every edition, that is most of the hub each time. With both rules, building each of the tags `wiki-014` to `wiki-028` of copies of ConsensusFast's wiki sources on the tag before it re-annotates 350 to 464 unchanged files, and each of those editions has 451 to 545 `describes` drafts, against 503 to 606 for a fresh build of the same tree. Proximity Prize (`wiki-010` to `wiki-018`) re-annotates 18 to 75 files per edition, Hermite SVP 14 and 5 (`wiki-005` and `wiki-006`), and binary-field discrete log 13 and 2 (`wiki-002` and `wiki-003`). The count is in `publish-plan.json` before anything is signed: `jq '.reannotated | length'`.
- **What the conservative rule costs.** A page whose entries all name a staged file is never re-annotated by that rule. A page with an entry that names none is re-annotated in every edition that edits or removes a file of that kind, which on a busy hub is most of them: of the 15 editions of consensus-fast from 014 to 028, 13 edited a paper note and all 15 edited a case study. The builder's `note:` lines (Step 4) count those entries. Writing the missing paper note or case study, or taking the entry out, ends it.
- A relation target that is written as a path, and whose file went away, is re-annotated even if another page answers to the same string as its `id` now. So is a page that links to a file which has taken on the page's own bytes: that link is gone (`03-hub-standard.md` §4.1).
- A re-annotated page is not republished: it gets no new `authored` statement and stays in `skipped_unchanged`.
- **Earlier annotations stay in the log.** After this, page A has two `describes` statements by the hub's key, and `commons show <A's digest> --json` lists both under `statements_about`. Which annotation a reader should take for a given edition is not settled upstream ([`research-commons#332`](https://github.com/research-common/research-commons/issues/332)), and this guide's builder does not list annotations as members of the edition. A reader who needs the links of one edition reads that edition's `data/semantic-graph.jsonld`: it is a member of the edition, and it holds every page's links at that edition's digests.
- **A hub with editions compiled before this rule** has pages whose newest annotation names old digests. Each is corrected the next time one of its links moves. `--refresh-annotations` corrects all of them in one edition: it drafts an annotation for every file except the inventory, changed or not. The build records it as `"refresh_annotations": true` in `publish-plan.json` and prints how many unchanged files the flag alone added. It costs one `describes` statement per file: about 600 on the largest hub, which at the two seconds per statement measured in Step 4 for a store that size is about twenty minutes of signing. It is also the repair for a link that an earlier version of the builder resolved to the wrong page ([guide issues #8](https://github.com/brandon-eigenlabs/yukon-hub-guide/issues/8) and [#11](https://github.com/brandon-eigenlabs/yukon-hub-guide/issues/11)): a wrong link in an old annotation cannot be removed, only followed by a correct one. Whether to spend the statements is the hub owner's decision. Ask before you use it.

---

## Updating an Existing Hub to a Newer Guide

A newer version of this guide can read the same staging tree differently. Since commit `42d8c39` the builder resolves `cites`, `submissions` and `relations` by the rules of [`03-hub-standard.md` §4.1](03-hub-standard.md#41-how-cites-submissions-and-relations-are-resolved), and it now refuses frontmatter it cannot take as written ([§4](03-hub-standard.md#what-the-frontmatter-reader-accepts)). A hub built with an earlier version can stop on its next build, or sign many more annotations. Find out which before you sign anything. A workspace that keeps a copy of this guide updates the copy as a whole, scripts, schemas and templates together. The publish script works with `commons` `v1.0.0-rc.1` and later.

1. **Finish an edition that is in progress first, with the guide version that drafted it.** Run its `publish-commands.sh` again, and do not build that edition again with the newer guide (Step 4).
2. **Try the new builder on a copy before the next edition.** Copy `staging/` and build the copy into a scratch `--out-drafts` with the hub's usual arguments, `--prev-edition` and `--prev-inventory` included. A build signs nothing. Read what it prints.
3. **If it stops,** each cause is on a `validation error:` line, or on an `error:` line with exit status `2`, and nothing is written. An edition too large to sign stops later, with exit status `1`, after the graph and the inventory are written (Step 4):
   - *A relation name the builder cannot map,* such as `depends_on` or `depends-on`. Earlier versions passed any word through into the signed link. Rewrite each as the typed relation that says what is meant, as `related`, or as the full `http(s)` URI of a relation of your own; the builder takes any such URI and does not look it up. The published wiki sources of `shrincspl-us-commons-hub` (`wiki-001` to `wiki-005`) stop here: six concept pages use `rel: depends-on`. Its first hub signed a relation of that name as `https://w3id.org/shrincspl-us/rel/depends-on`. Which to use is the owner's choice. Write it in `HANDOFF.md`.
   - *Frontmatter the reader cannot take as written,* such as a comment after a value or a `cites` value that is not a list. Rewrite it in one of the forms in §4.
   - *A page whose `role:` is the role of a data file,* such as `inventory`. Give the page the role of a Markdown file, or delete the `role:` line so that the directory decides.
   - *An entry that fits two files.* Earlier versions took one of them. Name the file by its path, or give each page its own `id`.
   - *A submission matched only by a beginning that two listed submissions share,* including a case study that lists its own submission. Declare the whole UUID as `id:` in the case study, or name its file by a longer beginning of the UUID.
   - *A `--prev-inventory` without `"schema": "yukon-commons-inventory/1"`,* such as the inventories of Proximity Prize's tags `wiki-001` to `wiki-008`. Leave `--prev-inventory` out for that one build: every file is then published again.
   - *A data file or an inventory that does not match its schema* ([`03-hub-standard.md` §4](03-hub-standard.md#data-files-and-their-schemas)). Earlier versions did not check `data/frontier.json`, `data/submissions.json`, `data/leads.json`, `data/bibliography.json` or the inventory. Each line names the file and the JSON path: a field the schema does not have, a missing one, a bibliography key with a space, a `--tag` that is not `edition-NNN`, or a staged file name with a space, `..`, or a character outside ASCII letters, digits, `.`, `_`, `-` and `/`. Correct the file, or rename the staged file and the links to it. The inventory's lines, about the `--tag` and the file names, come only after every other line is corrected, so build again until the builder prints none. A file at one of these paths in a format of the hub's own stops the build too: write it in this guide's format, or stage it at another path. The auditor reports the same problems in an edition signed before; the next edition corrects the file.
4. **If it builds, look at what changed without a stop.** A page is a paper note or a case study by its role; earlier versions took `papers/<key>.md` and `submissions/<id8>.md` by path. A page there that kept the template's `role: concept` is no longer what a citation resolves to: the entry is reported, and its link is not written. Set the role, or delete the `role:` line so that the directory decides. A citation key or a submission ID that resolved to a page of another kind with that `id` ([guide issue #8](https://github.com/brandon-eigenlabs/yukon-hub-guide/issues/8)), or to another submission with the same first eight characters ([#11](https://github.com/brandon-eigenlabs/yukon-hub-guide/issues/11)), now resolves to the paper note or the case study only, or to nothing.
5. **Count the annotations.** Read how many unchanged files the trial build annotates again (`reannotated` in its `publish-plan.json`, see [Annotations of unchanged pages](#annotations-of-unchanged-pages)), and tell the hub's owner the number before the first edition built this way.
6. **Negative results.** Since [`03-hub-standard.md` §4.3](03-hub-standard.md#43-negative-results), every edition carries its negative results. An edition without any of `data/unaccepted.json`, `data/negatives.json` and `data/submission-credits.json` is told so and fails nothing, so a hub adopts them in its next edition: capture every status and read the run logs (Step 1), stage the outcome data, generate and compare [public credits](#public-submission-credits), finish the pages (Step 2), then count the new members. Move any row of `data/frontier.json` whose status is not `accepted` or `baseline` into `data/unaccepted.json` in the same edition: the builder stops on a submission listed in both. Once the data files are staged, every page under `negatives/` needs a register entry, and an existing `negatives/README.md` becomes the index, which links every class page. All three paths are reserved. Any file there is checked regardless of which builder produced it. Keep to the corresponding schema. A hub with its own generator runs `scripts/hub_negatives.py --staging-dir` before it signs (Step 4).
7. **Old annotations stay.** Nothing an earlier version signed is removed or edited. A `describes` link whose `rel` is a bare word, or one that an earlier version resolved to the wrong page, stays in the log, and a later annotation of the same file follows it: when the file changes, when one of its links moves, or in an edition built with `--refresh-annotations`.
8. **Verified parents.** `verified_parents` holds only parents from the accepted `edges` that `yukon attribution show` prints (Step 1). A hub that filled it from `--dependencies-file` declarations moves any that are not accepted edges out of `verified_parents` in its next edition, keeps them apart and calls them declared.
9. **Carry template changes over by hand.** The hub's `COMMONS.md`, its store `README.md` and the other files it copied from `templates/` are its own copies: a newer guide does not change them. List what changed with `git diff <old guide commit> <new guide commit> -- templates/` in a clone of the guide, and make each change in the hub's copy: in the next edition's pages for wiki files, and in a control-plane commit for files on the store branch (Step 6). A hub that signs with its own scripts makes the same changes in its generators, and runs the trial build of item 2 all the same: it signs nothing and shows what this guide's rules make of the tree.
10. **Contribute back.** Since [`03-hub-standard.md` §4.4](03-hub-standard.md#44-the-contribute-back-section), every hub says how to contribute back. On the store branch, one control-plane commit adds three things, and it needs no edition:
    - the **Contribute back** section of `README.md`;
    - the issue form (`.github/ISSUE_TEMPLATE/`);
    - the new sections of `docs/ISSUE-AND-PR-PROCESS.md`.

    Create the form's `finding` label too ([`03-hub-standard.md` §3](03-hub-standard.md#3-control-plane--hub-policyjson-defaults)). In the next edition, add the short section to `COMMONS.md` and link it from the front door, the negatives index and the outcome pages. On the index and outcome pages link the public submission credits. Update any legacy descriptions of anonymous results in `COMMONS.md`, the README and downstream readers. Recheck the scope of any existing restrictions. A previous rule to display rows anonymously does not exclude those public results. Check [§4.3](03-hub-standard.md#privacy) before publishing. Even if the hub already has a **Contribute back** section, update it before publishing public credits on unaccepted outcomes. Direct credit corrections and removals to a README-only pull request on the affected Hub’s store branch. Check these PRs at capture and again before signing. Apply approved changes to the next unsigned edition. Keep signed history intact. Align the issue form, wiki and contributor instructions before publishing the first credited edition.
11. **The renderer's `--out`.** Since this version `render_wiki_tree.py` refuses with exit status `2`, with or without `--clean`, an `--out` that is the store, is inside it or holds it, an `--out` in any other store, and one it cannot resolve, such as a path through a link loop. Without `--clean`, it refuses with exit status `1` a link in `--out` at a file of the tree or at a folder on the way to one (Step 5). A runbook that renders into a folder inside the hub clone, or into one that holds the clone, now stops: move `--out` outside the hub clone, beside it, as Step 5 does with `../work/wiki-out`.
12. **The check's actor gate and its actions.** Since this version the workflow fails on a `denied` or `unknown` actor even when `STRICT_FAIL_LABELS` is empty, the gate by hand is `hub_gate`, and `actions/checkout` is pinned at `v5.1.0`, which runs on Node 24 ([`03-hub-standard.md` §3](03-hub-standard.md#3-control-plane--hub-policyjson-defaults)). The hub's copies do not change by themselves, and the auditor checks only that `hub-check.yml` exists, so nothing reports an old copy. On the store branch, one control-plane commit, which needs no edition:
    - copies `.github/workflows/hub-check.yml` from `templates/hub-control-plane/` over the hub's copy and puts back any value the hub changed, such as `TOOL_REF`, `STRICT_FAIL_LABELS` or the branches. Read `git diff` before you commit: from the previous template, only the gate, its comments and the two `actions/checkout` lines change;
    - makes the same change in `.github/PULL_REQUEST_TEMPLATE.md`, `docs/ISSUE-AND-PR-PROCESS.md` and the **Contribute back** section of `README.md`: each check by hand there now names `hub_gate`, and the first two fetch the store branch before they run it. A hub whose `STRICT_FAIL_LABELS` differs from the template's passes its own list as `hub_gate`'s second argument in the pull request template and the process doc too.

    From then on, check every pull request by hand with `hub_gate`, after fetching the store branch, before you merge it. Until the commit lands, a hub whose `STRICT_FAIL_LABELS` is empty lets a `denied` or `unknown` actor through, and every run warns that `actions/checkout` is a Node 20 action, which GitHub is retiring on its runners. The new pin needs a runner at `v2.327.1` or later; GitHub's own runners are.
13. **The publish script and the audit of Step 5.** Since this version `publish-commands.sh` signs only the files the build listed (Step 4). A runbook that reads its output or its receipts by name, or that runs Steps 4 to 6 as an earlier version of this document did, changes with it:
    - A step's name depends on its draft. The `done` and `skip` lines and the receipts name a `describes` step `describes-NNN-<12 hex>`, where it was `describes-NNN-<path>`, and the edition step `edition-<12 hex>`, where it was `edition`: the first 12 hex characters of the draft's SHA-256. The edition's receipt is `edition-<12 hex>.json`, and once the edition is signed the script copies it to `edition.json` in the same folder, where Step 4 reads the approval ID.
    - Each edition keeps its own receipts folder: leave `RECEIPTS` unset. A runbook that keeps one `RECEIPTS` folder for every edition now stops at the receipt of the edition before.
    - The script exits with status `1` on a staged file or a draft that is missing or has other bytes, before its step; on the receipt of another edition statement, or with neither `sha256sum` nor `shasum` installed, before it signs anything; and once the edition is signed, when the store holds no blob for a file the edition lists ([When Something Goes Wrong](#when-something-goes-wrong)).
    - Step 4 reads `APPROVAL_ID` from `edition.json` in the receipts folder the script used, and `BUILD_INVENTORY` from the build's `publish-plan.json` with `jq -e`. Step 5 audits with `--pin "${APPROVAL_ID:?}" --inventory-digest "${BUILD_INVENTORY:?}"`, and every command that uses `APPROVAL_ID` stops when it is empty. Change Steps 4 to 6 of the hub's runbook the same way.

    A script built before this version has none of these checks. Build each new edition with this version, and finish an edition in progress with its own script (item 1).

---

## When Something Goes Wrong

- **The publish script stopped.** Run it again once the cause it names is fixed. See Step 4, and the next three entries.
- **The publish script says a file is not the one the build listed.** Something changed `staging/` or the drafts after the build: an edit, a file that went away, or another build, which writes `staging/inventory.json` and the graph again. If it says that nothing was signed, or that no step of this edition is signed, build again and run the script of that build, or put back what the build wrote and run the script again. If it says that steps of this edition are signed, by earlier runs or before the file changed while it was running, put back the bytes the build listed and run the script again to finish this edition, then make the change in the next one. If you cannot put a file back, build again into a new `--out-drafts` and run that script. The edition of the earlier runs is then never finished: see the entry on that below.
- **The publish script says its receipts folder holds the receipt of another build of this edition, or of another edition.** Nothing was signed. Each edition keeps its receipts in a folder of its own: `receipts/` in its `--out-drafts`, unless `RECEIPTS` names another. The script reads the edition statement that the receipt names from the store and compares its predecessor with that of this edition's draft:
  - *Another build of this edition* (the same predecessor) is signed, and it is this edition: do not sign the new build, and do not run its script with another receipts folder, which would fork the collection (Step 4). Publish the correction as the next edition.
  - *Another edition* (another predecessor), such as the one before when `RECEIPTS` names one folder for two editions: run the script again with `RECEIPTS` unset, or set to a new folder.
  - If the script cannot read that statement from the store, it cannot tell which, and says so. Pull the store branch into this checkout and run the script again. If the store branch does not hold the statement, the receipt is from another store: run the script again with `RECEIPTS` unset, or set to a new folder.
- **The predecessor or inventory changed.** Stop and preserve the store, staging files, drafts and receipts. Compare the expected and actual IDs with `commons verify <collection> --json` in the up-to-date store. If no step was signed, use the authorized current edition and its selected inventory to prepare the next update. If content was already signed, reconcile that history with the owner before replacing any drafts.
- **The planned inventory is already selected.** Check the current approval directly with `commons verify <approval-id> --json` and the Step 5 audit. Check its signer, actor and exact draft against this run. A matching inventory alone cannot identify the approval. Recover the original receipt if available or ask the maintainer to reconcile it. Never sign again to replace lost output.
- **The publish script says the store holds no blob for a file the edition lists.** The edition is signed. A reader cannot read that file, and the auditor fails on it. `commons` stores the blob of each file the hub signs, so a missing one is usually a contributed file, or a file taken unchanged from an earlier edition, whose blob this checkout does not hold. Do not commit. Pull the store branch into this checkout (it holds a contributed file once its pull request is merged) and run the script again: it signs nothing more, and checks again.
- **A publish run signed `describes` statements and its edition was never finished.** Ask the owner, then build the next edition with `--refresh-annotations`. An incremental build compares the tree with `--prev-inventory` only, so it does not see what that run signed: a file whose newest annotation came from that run keeps it, with its links to files of a tree that no approved edition selects.
- **You signed something wrong and have not pushed.** Do not `git reset`, delete statement files, or restore the store from a copy and sign again. The discarded statements keep their sequence numbers; if a copy of them ever leaves the machine (a reflog, a backup, another clone), the key's log is forked and every reader sees it. Leave the statements where they are and correct forward: fix the source, and publish the next edition, which supersedes the files that were wrong.
- **You already reset and signed again.** Stop and tell the hub's owner. Two signed sets now exist at the same sequence numbers: the one in the store, and the discarded one, which is still in the clone's reflog and in any copy made before the reset. Only one of them may ever be published. Before any push, check that no branch or tag points at the discarded commits (`git for-each-ref --contains <discarded commit>` must print nothing), and delete or re-create any tag made for the first attempt. Record what happened in `HANDOFF.md`. Whether to expire the reflog entries is the owner's decision.
- **You signed something wrong and pushed.** The same: correct forward with a new edition. A hub's history is append-only, and a force-push fails the hub's check.
- **CI failed on a push.** Read the run's log before pushing anything else. If the cause was a push that mixed data and control-plane files, nothing needs re-signing: the branch already holds both commits and the data objects in that push were admitted. The red run stays in the history. Push separately next time.
- **A reader reports that `commons explain --since` says `answer changed` with nothing listed.** That is a known upstream defect when the only difference is that a file became available locally or gained a holder ([`research-commons#329`](https://github.com/research-common/research-commons/issues/329), [`#331`](https://github.com/research-common/research-commons/issues/331)). It is not a problem with the hub.

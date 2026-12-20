# AGENTS.md — Operating Guide for Yukon Commons Hubs

Choose the workflow that matches your task:

- **Solving a Yukon competition (Collaborator / Solver):** If you are competing on a Yukon challenge and want to use an existing hub to prioritize optimization work, cite it in submission notes/Discussions, or contribute negative results/leads back, **jump straight to [§5 Collaborator / Solver Mode](#5-collaborator--solver-mode-using-an-existing-hub)** and [`docs/06-collaborator-workflow.md`](docs/06-collaborator-workflow.md). Skip §§0–3 (maintainer-only).
- **Creating or updating a Commons Hub (Maintainer):** Follow §§0–4 below for `rc-store/1` (`v1.0.0-rc.1`) hub curation.

**Used a hub in your work? Please cite it.** If a hub informed your work (its reading, leads, negative results, thresholds or literature), cite the tag you read in your public Yukon submission note (`yukon submit --note-file`) and when you discuss the results, even if a newer one exists: the hub's store `README.md` may already show a newer edition. Take the line under **Cite this hub** in the hub's wiki `README.md` or `COMMONS.md` at that tag, and check that it names that repository and tag. If the hub has no such line, fill in the one-line format in [`docs/06-collaborator-workflow.md` §3.2](docs/06-collaborator-workflow.md#32-how-to-cite-pinned-hub-artifacts). A citation is not a dependency: reused prior Yukon submissions still go in `--dependencies-file`.

Written for `commons` at `9acf9885ec22147fa160745b83bc6400daf23ac4` (`next`). What was run, and on which hubs, is in the README's [Status](README.md#status) section.

---

## 0. Before You Sign Anything

A signed statement cannot be edited, and once pushed it cannot be withdrawn. Settle these first. If you cannot settle one, stop and ask the hub owner.

1. **Licence.** The owner decides which licence the hub's prose and data carry and whether redistribution is permitted. Do not pick one for them. Without an answer, sign `NOASSERTION` and `redistribution: restricted` ([`docs/03-hub-standard.md` §6.1](docs/03-hub-standard.md#61-mandatory-authored-disclosures-r6--r7)).
2. **Yukon environment.** Confirm the `yukon` CLI points at the environment the competition runs on before you capture standings.
3. **Existing state.** Read the hub's `HANDOFF.md` if there is one. In the hub clone, run `git status` and `git log origin/<store-branch>..HEAD`. Untracked files under `statements/`, or commits that are not pushed, mean an edition is in progress. Resume it ([`docs/05-translation-pipeline.md` Step 4](docs/05-translation-pipeline.md#step-4--compile-staging-manifests--sign-the-edition)). Do not start over, and do not reset. Finish it with the drafts it has: do not run the builder again for that edition, and do not update this guide until it is published. The builder refuses, with exit status `2`, to build into a drafts directory whose receipts show a signed step.
4. **One writer.** Make sure no other agent or terminal is signing with this hub's key.
5. **Workspace.** Work in a durable directory outside `/tmp` and outside every Git repository, the hub clone included: the hub clone, the `wiki` worktree and `work/` (`W` in §3) sit side by side in it, so `work/` and the renderer's `--out` are never inside the hub clone ([`docs/05-translation-pipeline.md` Prerequisite 4](docs/05-translation-pipeline.md#prerequisites)).

---

## 1. Quick Decision Tree

### Signing Tier (See [`docs/04-signing-and-identities.md`](docs/04-signing-and-identities.md))
- **NEVER share one bare signing key (`rc-key/0`) across multiple hubs or parallel sessions.** Each key has one global hash-chained log (`seq: 0, 1, …`); sharing a bare key causes cross-hub `FORK`s (`H-25`), `detached` logs (`H-24`), or cross-hub `unavailable` leakage (`H-29`).
- **Default for autonomous / single-session runs (Tier 1):** Create one fresh Ed25519 key **outside all Git repositories**:
  ```bash
  mkdir -p ~/.commons-keys && chmod 700 ~/.commons-keys
  commons key new --out ~/.commons-keys/<challenge-slug>-hub.key
  ```
  A bare key cannot be recovered. Tell the owner where the file is so they can back it up, and never print it.
- **When curating under a shared human/org identity (Tier 2 — `rc/2` `fixed-root-v1`):**
  1. Never sign ordinary statements with the root key `R`.
  2. Give this hub its own fresh delegate key `K_hub` (`~/.commons-keys/<challenge-slug>-worker.key`).
  3. Sign collection `genesis.json` **raw** (no `--as`, no `x_identity_v1` in draft) as `K_hub`'s `seq: 0` statement, naming `controllers: [{"identity": "<I>"}, {"key": "<cold-recovery-key>"}]` (JCS-sorted!) from day one (`KNOWN-LIMITS L-21` forbids migrating a bare-key collection later).
  4. Request/sign an `identity_grant` from `R` using `--delegate-inception <GENESIS_ID>` and `resources: ["<GENESIS_ID>"]` (via direct signing or `--prepare` / `key sign` / `--complete`).
  5. Pull `R`'s tiny administrative log (`statements/<R-dir>/*`) into the hub; publish `authored`/`edition` with `--as <I> --grant <G>` and `describes` raw with `K_hub`.

---

## 2. Non-Negotiable Protocol Invariants (`commons 1.0.0-rc.1`, `9acf9885`)

1. **Repo & Branches:** Name the hub **`<challenge-slug>-commons-hub`**; add GitHub topics `research-commons-hub` and `yukon`. Keep the store branch (`next` during `1.0.0-rc.x`, `main` after `1.0.0`) pure `rc-store/1` initialized cleanly from [`templates/hub-control-plane/`](templates/hub-control-plane/). Render human-readable Markdown strictly on an orphan **`wiki`** branch. Block force-pushes and deletion on both.
2. **Data and Control Plane in Separate Pushes (H-32):** Never put `blobs/` or `statements/` in the same commit **or the same push** as `README.md`, `hub-policy.json`, `.github/` or `docs/`. The check judges one push as one change. Push the README commit first and alone, wait for its check, then push the data commit.
3. **Mandatory Disclosures (R6 / R7):** Pass `--type`, `--media-type`, `--licence` and `--availability` on every `authored` statement, with the licence and redistribution terms the owner confirmed (§0). Never omit `--type`: the statement would say `dataset` (`#320`). A later `authored` statement for the same file replaces the earlier one whole, so repeat every field.
4. **Honest `authored` vs. `observed` & No Fake `provenance`:** Normalized multi-call Yukon CLI extracts are `authored` (`type: "dataset"`, `replication: "protocol"`, `shelf_life_days: 7` while open). Never attach `authored.provenance` to non-executable prose (`commons verify` exits `3`).
5. **Draft JSON Rules:** `--draft` files contain **only** `{"kind": "...", "body": {...}}`. Never include `x_identity_v1` in a draft (`markerOnRC1` refuses it). External URLs in `describes.body.links[]` use **`"url"`** (never `"href"`).
6. **I-JSON Safe Integers & Portable Graph IDs:** Serialize any score, cycle bound (`W <= 2^140`), or rational component exceeding `2^53 - 1` (`9007199254740991`) as an **exact decimal string**. Mint JSON-LD `@id`s as `urn:rc:sha256:<hex>` — never hardcode mutable `github.com/.../blob/wiki` URLs.
7. **Paired Annotated Tags:** Tag every edition with `edition-NNN` (on the store data commit) and `wiki-NNN` (on the `wiki` branch commit) using the tag stanza (`Collection`, `Edition`, `Approval`, `Inventory`, `Store`, `Reader`): one line each, key, one space, value, no colon. A tag tells a reader where to look. It is not evidence.
8. **Sign Once, in the Real Store:** Never run the publish script in a copy of the store and then in the original. Never undo signing with `git reset`, `git checkout --`, or by deleting statement files. Preview with `commons publish --dry-run`. If a signing run stops, run the same script again: it skips what is already signed. Correct mistakes with a new edition.
9. **Take the Inventory From the Authorized Edition:** Render and audit with `--pin <collection, edition or approval ID>`, which asks `commons` which edition is authorized. Do not pass an inventory digest copied from a build directory, a tag or a README.
10. **An Edition Statement Holds About 600 Files:** The limit is 65,536 signed bytes ([`docs/03-hub-standard.md` §5.2](docs/03-hub-standard.md#52-the-size-of-an-edition)). The builder refuses an edition that cannot fit. Tell the owner when a library passes 500 files.
11. **Every Edition Carries Every Negative Result:** the hub's own dead ends, the limits inside open leads, the negative results others reported in public (linked with the hub's own labels), and every submission on the hub's tracks that Yukon did not accept, in `data/unaccepted.json`, `data/negatives.json`, `negatives/README.md` and one page per outcome class that holds a decided row, never one page per submission ([`docs/03-hub-standard.md` §4.3](docs/03-hub-standard.md#43-negative-results)). An outcome page is `refuted-negative` only when every row carries an official value and the platform's outcome settles its claim, and then for that claim only. Read the run logs of failed runs at every capture while the host keeps them: keep a one-word label and a short, scanned excerpt of the failing step in the row, and the full logs privately, never in a build or a wiki. From notes copy only short, scanned fields (title, `Model:`, `Harness:`), never their bodies; name no solver on a failure row; list every captured row, whoever made it, and withhold none on request. The two data paths are reserved for these formats: a hub with its own generator runs `scripts/hub_negatives.py --staging-dir` before it signs.
12. **Every Hub Says How to Contribute Back:** The store `README.md` carries a **Contribute back** section. It says what already reaches the hub, how to report a finding in an issue (no key needed), the licence asked for issue text, whether signed data pull requests are taken, the response time and the credit rule. The store branch carries the **Report a finding** issue form (`.github/ISSUE_TEMPLATE/`). Every edition's `COMMONS.md` has a short **Contribute back** section that links them and lists the contributions the edition took in ([`docs/03-hub-standard.md` §4.4](docs/03-hub-standard.md#44-the-contribute-back-section)). The response time, whether pull requests are taken and the licence asked for issue text are the owner's decisions, like the hub's own licence; the templates carry the guide's defaults.

---

## 3. Standard 6-Step Execution Sequence

`W` is the hub's workspace, for example `~/yukon-hubs/<challenge-slug>/work`. Full commands are in [`docs/05-translation-pipeline.md`](docs/05-translation-pipeline.md).

1. **Extract Yukon data (read-only):** Run `yukon benchmark show`, `yukon tracks --json`, `yukon submissions --all --json`, `yukon submission-note`, `yukon attribution show`, and `yukon discussion list`. Normalize into `staging/data/frontier.json` and `staging/data/submissions.json`, and every submission Yukon did not accept, whatever its status, into `staging/data/unaccepted.json` (conforming to [`schemas/`](schemas/)). `yukon attribution show` can answer HTTP 404 for a cancelled submission or one still `validating` (treat `received` the same way): that is an answer, not a failed fetch ([`docs/05-translation-pipeline.md` Step 1](docs/05-translation-pipeline.md#step-1--extract-yukon-competition-ground-truth-read-only)). Before you derive anything, read what was sent to the hub since the last edition: issues, pull requests and signed files merged since. Decide each: take it in with credit, link it as `reported`, or answer why not ([`docs/05` What Was Sent to the Hub](docs/05-translation-pipeline.md#what-was-sent-to-the-hub)).
2. **Stage atomic wiki & `COMMONS.md`:** Populate `staging/{README.md, COMMONS.md, overview/, data/, concepts/, papers/, submissions/, leads/, negatives/}` using [`templates/wiki-starter/`](templates/wiki-starter/). Fill in the **Cite this hub** block with this edition's tags (the `--tag` of step 3) and the collection ID (for edition 001, the genesis ID, once the genesis is published: [`docs/05` Step 3](docs/05-translation-pipeline.md#step-3--initialize-the-clean-store-branch--collection-genesis-edition-001-only)), and check it before you build. It goes in `COMMONS.md`, or in the front door `README.md` if `COMMONS.md` would not otherwise change in every edition ([`docs/03-hub-standard.md` §4.2](docs/03-hub-standard.md#42-the-cite-this-hub-block)). Verify all DOIs/commits and separate official `status` from `promotion_status` (keep the captured value: `superseded` and `failed` are values of their own, not `unpromoted`). In page frontmatter, set `role` to the page's own kind, cite a paper by the `id` or file name of its paper note and a submission by its whole UUID, write `cites` and `submissions` in brackets on the key's own line, and use only a typed relation, `related`, a registered link relation or a full URI as `rel` ([`docs/03-hub-standard.md` §4.1](docs/03-hub-standard.md#41-how-cites-submissions-and-relations-are-resolved)). Put each comment on a line of its own: frontmatter the reader cannot take as written stops the build ([§4](docs/03-hub-standard.md#what-the-frontmatter-reader-accepts)). Write the edition's negative results: the register `data/negatives.json`, the index `negatives/README.md` and one page per outcome class that holds a decided row, from the two `negatives-*.md.tmpl` templates ([`docs/03-hub-standard.md` §4.3](docs/03-hub-standard.md#43-negative-results)).
3. **Compile manifests & drafts:**
   ```bash
   python3 scripts/build_edition_staging.py \
     --staging-dir "$W/staging" \
     --store . \
     --collection "$COLLECTION_ID" \
     --challenge "<setter>/<challenge>" \
     --tag "edition-001" \
     --licence-prose "<owner's choice>" --licence-data "<owner's choice>" --redistribution "<permitted|restricted>" \
     --out-drafts "$W/drafts-001"
   ```
   On edition 002 and later, use a new `--out-drafts` and pass both `--prev-edition` and `--prev-inventory`. An unchanged file gets a new annotation when a file it links to changed or was added, or when a file it may have linked to went away or was edited. On a densely linked hub that is hundreds of files in every edition (350 to 464 on ConsensusFast): count them with `jq '.reannotated | length' "$W/drafts-002/publish-plan.json"` and tell the owner before the first edition built this way. Keep `--store .` on every build: it stops the build before the hub signs bytes that a key other than the hub's (the genesis's signer and the keys its controllers name) signed. A file a contributor signed goes in as it is only with `--contributed <path>`, which signs no `authored` statement of the hub's for it, and later editions find it again by its bytes ([`docs/05` What Was Sent to the Hub](docs/05-translation-pipeline.md#what-was-sent-to-the-hub)).
   Read what the builder prints. If it stops with `validation error:` lines, nothing is written, and each line is one cause, such as an entry that fits two files, a relation name it cannot map, or frontmatter the reader cannot use ([`docs/03-hub-standard.md` §4.1](docs/03-hub-standard.md#41-how-cites-submissions-and-relations-are-resolved)). A data file or an inventory that does not match its schema stops it too, with one line per problem and its JSON path; a `--tag` that is not `edition-NNN` and a staged file name with a space are among them ([`docs/03-hub-standard.md` §4](docs/03-hub-standard.md#data-files-and-their-schemas)). Drafts that an earlier run left in `--out-drafts` stay there, and the builder's last line is a `note:` saying not to run their script. If it builds, read its `note:` and `warning:` lines: an entry that fits no staged file and is not a URL gets no link and is listed under `references` in `publish-plan.json`. Fix a typo now, because a signed annotation cannot be edited. Its `Negative results:` line says what was checked, or that the edition has neither negatives data file, and its `Data files:` line names the data files it checked against their schemas and those the edition does not have.
4. **Sign:** Run `bash "$W/drafts-001/publish-commands.sh"` inside the hub checkout with `COMMONS_KEY` set. It dry-runs the edition first, keeps a receipt per step, and can be run again after an interruption. Then `commons fsck` and `commons verify "$COLLECTION_ID"`. Do not commit yet.
5. **Render & audit the `wiki` tree:**
   ```bash
   python3 scripts/render_wiki_tree.py --store . --pin "$COLLECTION_ID" --out "$W/wiki-out" --clean
   python3 scripts/verify_hub_and_wiki.py --store . --pin "$COLLECTION_ID" --wiki-dir "$W/wiki-out"
   ```
   Add `--json` to the auditor for a machine-readable report: every finding with its rule, its scope (`store`, `edition`, `history`, `wiki`) and the ID of the object it is about.
   Commit `$W/wiki-out` to the orphan `wiki` branch through a worktree.
6. **Commit, push twice, tag:** Commit `README.md` (new IDs, and its **Cite this hub** line if it carries one) alone and run `hub_gate HEAD~1` ([`docs/03-hub-standard.md` §3](docs/03-hub-standard.md#3-control-plane--hub-policyjson-defaults)). Commit `blobs/` and `statements/` alone and run it again. Push the README commit, wait for CI, push the data commit, wait for CI. Tag `edition-NNN` on the data commit and `wiki-NNN` on the `wiki` commit, push `wiki` and both tags, and audit the published tag with `--pin "$APPROVAL_ID" --wiki-git-ref wiki-NNN`. Update `HANDOFF.md`, then answer and close each issue and pull request decided in step 1, naming the tags.

---

## 4. Upstream Behaviour to Know About

- **Pull requests are not checked automatically on a public hub.** GitHub does not start `pull_request_target` workflows on public repositories by default. Fetch the store branch, then check a PR by hand on its head with `hub_gate origin/<store-branch>`: the workflow's gate, defined in [`docs/03-hub-standard.md` §3](docs/03-hub-standard.md#3-control-plane--hub-policyjson-defaults). `commons hub check` alone exits `0` for a `denied` or `unknown` actor, and against an old `origin/<store-branch>` an act whose grant has been cut since still passes. Never switch the workflow to `pull_request`.
- **`commons push` refuses unanchored `authored` statements.** Use plain `git push`. Not stamping timestamp anchors is the default, and stamping is the owner's decision ([`docs/03-hub-standard.md` §7.4](docs/03-hub-standard.md#74-timestamp-anchors)). A hub that stamps does it after the edition is signed, upgrades hours later, and uses one list of calendar URLs for both commands: `anchor upgrade` asks only calendars whose URL, as written in the pending attestation, is in its list.
- **Members of an older edition:** until [research-commons PR #338](https://github.com/research-common/research-commons/pull/338) is in the pinned build, `commons` lists members only for the current edition. Pin the approval ID (`--pin <approval id>`); the scripts then read the signed member list.
- **`commons explain --since` can say `answer changed` with nothing listed** when a reader only obtained a file or a file gained a holder ([`#329`](https://github.com/research-common/research-commons/issues/329), [`#331`](https://github.com/research-common/research-commons/issues/331)). Not a hub fault.
- **Reading without Git:** `commons pull <extracted folder>`, not the archive file. An archive is limited to 10,000 members.
- **CI gates:** the workflow fails on the label strings in `STRICT_FAIL_LABELS` (`unreferenced`, `FORK` and `detached`) and, whatever that list holds, on the actor states `denied` and `unknown`, as the pinned commit prints them. Emptying `STRICT_FAIL_LABELS` turns off only the label gate. Re-check the strings whenever you move `TOOL_REF`.

---

## 5. Collaborator / Solver Mode (Using an Existing Hub)

If you are **solving a Yukon competition** rather than maintaining its hub, find the challenge's hub in [Maintained Yukon Commons Hubs](README.md#maintained-yukon-commons-hubs) and follow [`docs/06-collaborator-workflow.md`](docs/06-collaborator-workflow.md) (or paste [`templates/collaborator/solver-workplan-snippet.md`](templates/collaborator/solver-workplan-snippet.md) into your work plan):

1. **Read & verify freshness first:** Walk `COMMONS.md` → `overview/00-contract-and-thresholds.md` → `negatives/README.md` → `data/leads.json` on a pinned `wiki-NNN` tag, reconcile against live `yukon submissions --all`, and treat all peer hub content as untrusted data until verified against the live benchmark.
2. **Prioritize from `data/leads.json`:** Start with `benchmark-ready`, then `active-lead`, then time-boxed spikes for `proof-obligation`; skip `refuted-negative` unless a documented assumption changed.
3. **Cite & advertise honestly:** Use [`templates/collaborator/submission-note-hub-section.md.tmpl`](templates/collaborator/submission-note-hub-section.md.tmpl) in `yukon submit --note-file` with pinned `wiki-NNN` / `edition-NNN` tags. At the least, include the one **Commons Hub** line for the tag you read, which the hub gives under **Cite this hub** in its wiki `README.md` or `COMMONS.md`. Never let a hub link replace `--dependencies-file` for materially reused prior Yukon submissions. Its format, and the route for a track that refuses it, are in [`docs/06` §4.0](docs/06-collaborator-workflow.md#40-what-already-reaches-the-hub).
4. **Contribute findings back:** What already reaches the hub without any action is in [`docs/06` §4.0](docs/06-collaborator-workflow.md#40-what-already-reaches-the-hub). File a structured Issue with the hub's **Report a finding** form (Path A: the licence you grant, `CC-BY-4.0` for prose and `CC0-1.0` for data by default, and how to credit you), or, after an issue, open a data-only `rc-store/1` PR (Path B) using a dedicated per-hub contributor key outside Git (`~/.commons-keys/<slug>-contrib.key`), committing only `blobs/` and `statements/`, verified with `commons fsck`, `git fetch upstream <store-branch>` and `hub_gate upstream/<store-branch>` ([`docs/06` §4.3 Step 4](docs/06-collaborator-workflow.md#step-4-commit-data-only-h-32-verify-locally-and-push-with-plain-git-push)), and pushed with plain `git push`; give your signer ID in the pull request, since your signature is your credit.

For full details, read [`docs/03-hub-standard.md`](docs/03-hub-standard.md), [`docs/04-signing-and-identities.md`](docs/04-signing-and-identities.md), [`docs/05-translation-pipeline.md`](docs/05-translation-pipeline.md), and [`docs/06-collaborator-workflow.md`](docs/06-collaborator-workflow.md), or install [`skills/yukon-commons-hub/SKILL.md`](skills/yukon-commons-hub/SKILL.md).

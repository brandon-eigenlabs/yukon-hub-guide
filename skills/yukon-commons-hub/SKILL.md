---
name: yukon-commons-hub
description: "Create, update, audit, publish, or collaborate with a standardized Research Commons (rc-store/1, v1.0.0-rc.1) Hub for a Yukon (yukon.org) competition. Use when building/updating a hub from Yukon bibliographies, standings, submission lineage, negative results, and open leads (with a byte-identical orphan wiki branch, paired edition tags, and Tier 1 or Tier 2 signing), or when a Yukon solver wants to use an existing hub to prioritize optimization work, cite it in submission notes/Discussions, and contribute findings back."
---

# Yukon Commons Hub Skill

Build, maintain, or collaborate with verifiable, content-addressed [Research Commons](https://github.com/research-common/research-commons/tree/next) (`rc-store/1`, `v1.0.0-rc.1`) hubs for [Yukon](https://www.yukon.org) competitions.

- **Competing on Yukon (Collaborator / Solver)?** Jump straight to **[Collaborator / Solver Mode](#collaborator--solver-mode-using-citing--contributing-to-an-existing-hub)** below and [`docs/06-collaborator-workflow.md`](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/06-collaborator-workflow.md) — skip the hub-maintainer sections above it.
- **Creating or updating a Hub (Maintainer)?** Follow the sections below in order.

**Used a hub in your work? Please cite it** in your public Yukon submission note (`yukon submit --note-file`) and when you discuss the results: name the tag you read, with the one line in step 3 of [Collaborator / Solver Mode](#collaborator--solver-mode-using-citing--contributing-to-an-existing-hub). A citation is not a dependency: reused prior Yukon submissions still go in `--dependencies-file`.

Checked against `commons` at `9acf9885ec22147fa160745b83bc6400daf23ac4` (`next`, 2026-12-17). The scripts named below are in [`yukon-hub-guide`](https://github.com/brandon-eigenlabs/yukon-hub-guide) under `scripts/`.

## Before You Sign Anything

A signed statement cannot be edited, and once pushed it cannot be withdrawn. Stop and ask the hub owner if any of these is unsettled:

1. **Licence and redistribution are the owner's decision.** Without an answer, sign `NOASSERTION` and `redistribution: restricted`, and leave R6 open in `COMMONS.md`.
2. **Capture from the right Yukon environment.** Confirm where the CLI points before you extract standings.
3. **Look for work in progress.** Read `HANDOFF.md`. In the hub clone, untracked files under `statements/` or unpushed commits mean an edition is part-way: resume it, never restart it.
4. **One writer per key.** No other agent or terminal may be signing with this hub's key.
5. **Use a durable workspace**, not `/tmp`: hub clone, `wiki` worktree, staging tree, one drafts directory per edition, and `HANDOFF.md`, together, outside any other Git repository.

### Before each new edition

If signing or publication may have begun for the proposed edition, reconcile its state first. Resume only unfinished steps with the original drafts, Guide revision and tools. For a new build, [review Guide changes, upstream releases and Hub feedback](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/maintainer-feedback.md). Compare the last assessed Guide commit with the latest published main commit. Record the applicable changes, tests, deferrals and actual builder and Commons revisions privately. Recheck the complete listings and other live evidence before signing.

## Core Invariants (Non-Negotiable)

1. **One Operational Key Per Hub — Never Share Bare Keys Across Hubs:**
   - Every key in `rc-store/1` has **one global append-only log** (`seq: 0, 1, …`, `prev`). Sharing one bare `rc-key/0` key across hubs creates cross-clone `FORK`s (`H-25`), sibling-rule revocation wipeouts (`C-core-143a/b`), or `detached` (`H-24`) / cross-hub `unavailable` (`H-29`) pollution.
   - Always generate keys **outside** all Git repos (`mkdir -p ~/.commons-keys && chmod 700 ~/.commons-keys && commons key new --out ~/.commons-keys/<name>.key`). `key new` warns about a path inside a checkout but still writes the key there (`#319`).
   - A bare key cannot be recovered. The owner needs a backup off this machine. Never print a key file.
2. **Sign Once, in the Real Store:**
   - Never run the publish script in a copy of the store and then in the original: the same sequence numbers get signed twice and the key's log forks for good. Preview with `commons publish --dry-run`, which writes nothing.
   - Never undo signing with `git reset`, `git checkout --` or by deleting statement files. Correct forward with a new edition.
   - If a signing run stops, run the generated `publish-commands.sh` again, with the same receipts folder. It keeps a receipt per step in that folder, and skips a step only when its receipt there names statements the store holds: it signs a step with no receipt there again, whatever the store holds. It signs each file as the build wrote it, and stops if a staged file or a draft changed since the build: change nothing in `staging/` until it has finished. After a change, build again only while no step of the edition is signed; once one is, put back the bytes the build listed, finish the edition, and make the change in the next one. It stops before signing anything if its receipts folder holds the receipt of another edition statement, and says whether it is another build of this edition, which must not be signed twice: each edition keeps its own (`RECEIPTS` unset). Finish the edition with the drafts it has: do not run the builder again for it, and do not update the guide until it is published. The builder refuses (exit `2`) a drafts directory whose receipts show a signed step.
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
   - Serialize any metric, cycle ceiling, or rational value exceeding `2^53 - 1` (`9007199254740991`) as an **exact decimal string**. Keep Yukon `status` separate from `promotion_status`, and keep the promotion value that was captured: `superseded` and `failed` are values of their own, not `unpromoted`.
   - Mint JSON-LD `@id`s as `urn:rc:sha256:<hex>` — never hardcode mutable `github.com/.../blob/wiki` URLs.
   - One edition statement may not exceed 65,536 signed bytes: `521 + digits(seq) + Σ(96 + len(role))` per file, plus one byte from about 10,000 bytes on: about 600 files. The builder refuses an edition that cannot fit; `commons publish --dry-run --json` prints the exact `signed_bytes`.
   - **Check the predecessor before signing an update.** Compare the draft against `resource_view.current` from `commons show <collection> --json` in the up-to-date store. The dry run alone can silently accept a superseded edition or the collection ID. Signing a competing edition can cause a `FORK`. With `--store`, the builder checks the current predecessor and the digest of any `--prev-inventory`. Even for offline builds, `publish-commands.sh` checks both in the publication store before signing and again before edition approval. An approval ID triggers a warning even though the dry run exits 0. The script prints dry-run warnings and stops unless `COMMONS_ALLOW_WARNINGS=1`. Keep the same drafts and receipts if any steps are already signed. Check the warnings in `${RECEIPTS:-$W/drafts-001/receipts}` for this edition and verify the new approval directly. An orphan exits 3 even when `commons fsck` passes.
   - **Every edition carries every negative result** available at its snapshot: the hub's own dead ends, the limits inside open leads, the negative results others reported in public (linked, with the hub's own labels), and every submission on the hub's tracks that Yukon did not accept, as rows of `data/unaccepted.json` in outcome classes with one page per class that holds a decided row, never one page per submission ([`docs/03-hub-standard.md` §4.3](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/03-hub-standard.md#43-negative-results)). An outcome page is `refuted-negative` only when every row carries an official value and the platform's outcome settles its claim, and then for that claim only; it is `unaccepted-lead` otherwise. At every capture, read the run logs of failed runs while the host keeps them: a one-word `failure_label` and a short, scanned `failure_excerpt` of the failing step go in the row; the full logs stay private with the capture copies, never in a build or a wiki. Copy only structured fields and short, scanned note fields (title, `Model:`, `Harness:`), never note bodies. List every in-scope public result. Credit public submitters and coauthors even for failures, rejections and cancellations. Join `data/submission-credits.json` by full submission ID, compare with the public listing using `scripts/submission_credits.py --check` and display the credit on outcome pages. Apply approved credit PRs and keep diagnoses and citations separate from authorship. A hub with its own generator runs `scripts/hub_negatives.py --staging-dir` before it signs.
   - **Data files match their schemas.** The builder stops on a `data/frontier.json`, `data/submissions.json`, `data/leads.json` or `data/bibliography.json` that does not match its schema, one `validation error:` line per problem with its JSON path, and on an inventory its schema refuses: a `--tag` that is not `edition-NNN`, or a staged file name with `..` in it or with a character other than ASCII letters, digits, `.`, `_`, `-` and `/`. The inventory's lines come only once the others are corrected. The auditor reports the same problems as `data-*` findings ([`docs/03-hub-standard.md` §4](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/03-hub-standard.md#data-files-and-their-schemas)). `received` is undecided, like `validating` and `review`; `queued` (the CLI's "verifying") and `promoting` are promotions not settled yet; a `model` or `harness` the note does not give is `null` or left out.
5. **Naming, Branches, Control Plane & Tags:**
   - Repo name: **`<challenge-slug>-commons-hub`** (1 hub per challenge, including multi-track schema-v2/v3 challenges).
   - GitHub topics: **`research-commons-hub`**, **`yukon`**, plus 3–5 domain/toolchain topics.
   - Store branch (`next` during `1.0.0-rc.x`, `main` once `1.0.0` releases): initialized cleanly from `templates/hub-control-plane/` (`rc-store`, `hub-policy.json` with `blob_bytes: 16777216`, `.gitattributes`, `.gitignore` with `*.key`, hardened `hub-check.yml` triggering on `[main, next]` with fail-closed `$BASE`, a strict label gate, and an actor gate that fails on a `denied` or `unknown` `rc/2` actor even when `STRICT_FAIL_LABELS` is empty). Block force-pushes and deletion on the store branch and on `wiki`.
   - **Data and control plane in separate commits and separate pushes (H-32):** the check judges a push as one change and refuses `README.md`, `hub-policy.json`, `.github/` or `docs/` arriving with `blobs/` or `statements/`. Push the README commit first, alone; then the data commit.
   - **The push check is the only automatic gate.** GitHub does not start `pull_request_target` on public repositories by default, so fetch the store branch and check a pull request by hand on its head with `hub_gate origin/<store-branch>`, the workflow's gate: against an old `origin/<store-branch>`, an act whose grant has been cut since still passes. Define `hub_gate` first, as in [`docs/03-hub-standard.md` §3](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/03-hub-standard.md#3-control-plane--hub-policyjson-defaults): `commons hub check` alone exits `0` for a `denied` or `unknown` actor. Never change the trigger to `pull_request`.
   - **Every hub says how to contribute back** ([`docs/03-hub-standard.md` §4.4](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/03-hub-standard.md#44-the-contribute-back-section)). The store `README.md` has a **Contribute back** section: what already reaches the hub, how to report a finding in an issue (no key needed), the licence asked for issue text, whether signed data pull requests are taken, the response time and the credit rule. The store branch has the **Report a finding** issue form (`.github/ISSUE_TEMPLATE/`), and Issues stay enabled. Every edition's `COMMONS.md` links them and lists the contributions it took in. The response time, whether signed data pull requests are taken and the licence asked for issue text are the owner's decisions; the templates carry the guide's defaults. Direct credit corrections and removals to a README-only pull request on the affected Hub’s store branch. Check these PRs at capture and again before signing. Apply approved changes to the next unsigned edition. Keep signed history intact.
   - Orphan **`wiki`** branch: 100% byte-identical projection of `inventory.json` + all listed members. A generated reader site goes on `gh-pages` (tag `reader-NNN`), never on `wiki`.
   - **Paired Annotated Tags:** Tag every edition `edition-NNN` (store data commit) and `wiki-NNN` (`wiki` commit) with the tag stanza (`Collection`, `Edition`, `Approval`, `Inventory`, `Store`, `Reader`): key, one space, value, no colon. Tags are locators, not evidence.
   - Use plain `git push`. `commons push` refuses `authored` statements that no timestamp anchor covers. Not stamping is the default, and stamping is the owner's decision. A hub that stamps does it after the edition is signed, upgrades hours later, and uses one list of calendar URLs for both commands: `anchor upgrade` asks only calendars whose URL, as written in the pending attestation, is in its list ([`docs/03-hub-standard.md` §7.4](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/03-hub-standard.md#74-timestamp-anchors)).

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
  negatives.json                     # role: leads-data      (dataset,   data)
  unaccepted.json                    # role: lineage-data    (dataset,   data)
  semantic-graph.jsonld              # role: semantic-graph  (dataset,   data)
concepts/<slug>.md                   # role: concept         (synthesis, prose)
papers/<citekey>.md                  # role: paper-note      (synthesis, prose)
submissions/<id8>.md                 # role: submission-note (synthesis, prose)
leads/<slug>.md                      # role: lead            (synthesis, prose)
negatives/README.md                  # role: guide           (synthesis, prose)
negatives/outcome-<class>.md         # role: negative-result (synthesis, prose)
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

How the builder reads these ([`docs/03-hub-standard.md` §4 and §4.1](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/03-hub-standard.md#41-how-cites-submissions-and-relations-are-resolved) in `yukon-hub-guide`). Each form below that it does not read stops the build with a `validation error:` line:
- Open the frontmatter on line 1 with `---` at the start of the line and nothing after it but spaces or tabs, and close it with the next such line: frontmatter left open stops the build when one of its lines begins with a key the builder reads, and a line `...`, which ends frontmatter in Jekyll and Pandoc, does not end it here: write `---`. Write each key it reads (`id`, `title`, `role`, `status`, `licence`, `cites`, `submissions`, `relations`) once, in lower case, at the start of its line, never indented below another key, with a space after its colon. `id`, `title`, `role`, `status` and `licence` take one text value on their own line, with nothing indented below them but comments. Quote a value that begins with `{`, `[`, `]`, `}`, `,`, `&`, `*`, `!`, `|`, `>`, `- `, `? `, `: `, `%`, `@` or a backquote, is `-`, `?` or `:` alone, ends with a colon, or holds a colon followed by a space (`title: "Note: see below"`), and close a quote on the line that opens it. In single quotes write each `'` as `''` (`title: 'Shor''s algorithm'`); a value may not hold a control character other than a tab. A line that is not `key: value`, an indented line, a list item, a comment or blank stops the build, such as `status verified` or the rest of a title on a line of its own. A line indented further than a value on the line above goes on that value in YAML (`title: Sums` and then `  - and bounds` is one title), or cannot be read if a tab indents it no further in than the key or `-` of that value, or if, before any comment, it holds a colon followed by a space or ends with a colon, and under a key the builder reads it stops the build, but for a `rel:` or `target:` line in a `relations` entry: keep a value on its key's line, and put `target:` exactly as far in as `rel:`. A key the builder does not read is passed over with the lines below it, and so is the rest of a quoted or bracketed value it leaves open, unless a line of it starts with a key the builder reads.
- Put a comment on a line of its own. A comment after a value stops the build, right after a closing quote too, and so does one inside brackets under a key the builder reads; under a key the builder does not read, some are passed over (§4 lists them). A value in quotes may hold a `#`. A comment right after a key's colon (`cites:  # below`) is no value, as in YAML.
- A page's role is its `role:` when that is the role of a Markdown file (`contract`, `guide`, `overview`, `concept`, `paper-note`, `submission-note`, `lead`, `negative-result` or `report`), and otherwise its directory's. The role of a data file, such as `role: inventory`, stops the build. `cites` resolves only to a paper note, by its `id` or file name: a page under `papers/` that gives no other role, or any page that says `role: paper-note`. A concept with the same `id` is never the target, and neither is a page under `papers/` that says `role: concept`.
- `submissions` resolves only to a case study: a page under `submissions/` that gives no other role, or any page that says `role: submission-note`. Cite the whole UUID. It resolves to the case study whose `id` or file name is that UUID, or to one named by the beginning of it (six characters or more) that has no whole UUID of its own. If both exist the build stops: give the second its own whole UUID as `id:`. If two submissions share their first eight characters, declare the whole UUID as `id:` in each case study or name its file by a longer beginning of the UUID, and cite the whole UUID. A case study that lists its own submission needs the same.
- Write `cites` and `submissions` in brackets on the key's own line with nothing after the closing bracket, as in `cites: [Demo2026, Knuth1997]`, or one `- ` item to a line below the key. Put an entry with a colon in it in quotes in brackets (`cites: ["cryptoeprint:2025/055"]`), or write it as an item (`- cryptoeprint:2025/055`): out of quotes, a colon in brackets is more than YAML readers built on libyaml before 0.2.2 can read. An entry with a colon followed by a space (`- cryptoeprint: 2025/055`, or `[cryptoeprint: 2025/055]`) is a mapping to YAML, and the build stops; without the space it is one entry. So do a value that is not a list, a list its line does not close, a line below the key that does not begin with `- `, and a value on the key's line with items below it.
- Write each relation below `relations:` as `- { rel: ..., target: ... }`, or as `- rel: ...` with `target: ...` indented on the next line. A relation with another key (`Rel:`, `path:`), without a target, or with no space after a colon (`{ rel:bounds, ... }`) stops the build, and so does a `rel` or a `target` that begins with `[`, `{`, `&`, `*`, `!`, `|` or `>` (quote it if the character belongs to it) or that is written on the line below its key.
- `rel` is a typed relation, `related`, another name in the IANA Link Relations registry (in any case), or a full `http(s)` or `urn` URI with its scheme in lower case. Any other word (`depends_on`, `depends-on`, `see-also`, `Bounds`) stops the build, and so does a URI under the typed relation namespace that is not one of the seven, or any URI in it written with `http://`.
- `target` is a staged path, the `id` or file name of exactly one staged file, or an `http(s)` URL. Percent-encode a URL that has a space of any kind. Inside `{ ... }` a comma ends the value and stops the build: quote the value (`target: "https://example.org/a,b"`) or use the two-line form, which every YAML reader takes. `%2C` in place of the comma works here, but out of quotes a URL's colon in braces is more than YAML readers built on libyaml before 0.2.2 can read.
- An entry that fits two files stops the build. An entry that fits no staged file and is not a URL is kept under a logical ID in the graph, gets no `describes` link, and is reported: read the builder's `note:` and `warning:` lines and the `references` list in `publish-plan.json` before signing.

## 6-Step Workflow

`W` is the hub's workspace (for example `~/yukon-hubs/<slug>/work`); `G` is a clone of `yukon-hub-guide`.

1. **Extract Yukon data (read-only):**
   `yukon benchmark show <benchmark-id> --json`, `yukon tracks --json`, `yukon submissions <track> --all --json`, `yukon submission-note <id>`, `yukon attribution show <id>` (prints JSON), `yukon discussion list <challenge> --json`. Normalize into `$W/staging/data/frontier.json` and `$W/staging/data/submissions.json`, and every submission Yukon did not accept, whatever its status, into `$W/staging/data/unaccepted.json`. Count the listing by status and check it holds every status. Capture immediately before signing. Use the [capture checks](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/05-translation-pipeline.md#step-1--extract-yukon-competition-ground-truth-read-only) for unavailable attribution and the [versioned standings formats](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/03-hub-standard.md#which-standings-format-to-use) for mixed scoring modes, separate track revisions or missing evaluation commits. Before you derive anything, read what was sent to the hub since the last edition: issues, pull requests, and signed files merged since (`git log edition-<prev>..origin/<store-branch> -- statements/`). Decide each: take it in with credit, link it as `reported`, or answer why not ([`docs/05` What Was Sent to the Hub](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/05-translation-pipeline.md#what-was-sent-to-the-hub)).
2. **Stage literature, atomic pages, and `COMMONS.md`:**
   Verify DOIs/arXiv/ePrint IDs & theorem locators (`data/bibliography.{json,bib,csl.json}`), write atomic pages with frontmatter, write `data/leads.json`, the negative results (`data/negatives.json`, `negatives/README.md`, one `negatives/outcome-<class>.md` per outcome class that holds a decided row, from `templates/wiki-starter/negatives-*.md.tmpl`, and `negatives/<slug>.md` for the hub's own dead ends), and complete `COMMONS.md` (R1–R14 rubric, the owner's licence decision, the anchor choice). Fill in the **Cite this hub** line with this edition's `wiki-NNN`, `edition-NNN` and collection ID (for edition 001, the genesis ID from step 3: fill it in then), in `COMMONS.md` or, if `COMMONS.md` would not otherwise change in every edition, in the front door `README.md`, and check it before you build ([`docs/03-hub-standard.md` §4.2](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/03-hub-standard.md#42-the-cite-this-hub-block)).
3. **Initialize store & `genesis` (Edition 001):**
   Copy `templates/hub-control-plane/` into a fresh `git init -b next` repo, commit baseline control-plane files, and publish `genesis.json` (Tier 1 or Tier 2).
4. **Compile drafts & sign:**
   ```bash
   python3 "$G/scripts/build_edition_staging.py" \
     --staging-dir "$W/staging" \
     --store . \
     --collection "$COLLECTION_ID" \
     --challenge "<setter>/<challenge>" \
     --tag "edition-001" \
     --licence-prose "<owner's choice>" --licence-data "<owner's choice>" \
     --redistribution "<permitted|restricted>" \
     --out-drafts "$W/drafts-001"
   # edition-002+: a new --out-drafts, and BOTH --prev-edition (= resource_view.current, NOT the approval ID)
   #              and --prev-inventory (reuses unchanged blobs,
   # sets --supersedes, and drafts a new annotation for an unchanged file whose links moved or may have moved)
   # --store . stops the build before the hub signs bytes another key signed
   # a file a contributor signed, taken as it is: --contributed <path> (no hub `authored`; found by its bytes later)
   COMMONS_KEY=~/.commons-keys/<slug>-hub.key bash "$W/drafts-001/publish-commands.sh"   # safe to run again
   # it stops if staging/ or the drafts changed since the build, or if its receipts are another edition's
   commons fsck
   commons verify "$COLLECTION_ID" --json > "$W/drafts-001/collection-report.json"        # exit 0 required
   EDITION_ID=$(jq -r '.resource_view.current' "$W/drafts-001/collection-report.json")
   APPROVAL_ID=$(jq -er '.statements[0].statement // empty' "${RECEIPTS:-$W/drafts-001/receipts}/edition.json")
   BUILD_INVENTORY=$(jq -er .inventory_digest "$W/drafts-001/publish-plan.json")             # this build's inventory
   ```
   Do not commit yet.
5. **Render & verify the `wiki` tree from the authorized edition:**
   ```bash
   python3 "$G/scripts/render_wiki_tree.py" --store . --pin "$COLLECTION_ID" --out "$W/wiki-out" --clean
   python3 "$G/scripts/verify_hub_and_wiki.py" --store . --pin "${APPROVAL_ID:?}" \
     --inventory-digest "${BUILD_INVENTORY:?}" --wiki-dir "$W/wiki-out"   # stops if either is empty
   ```
   Add `--json` to the auditor for a machine-readable report: every finding with its rule, scope (`store`, `edition`, `history`, `wiki`) and object ID, and counts by scope and by rule.
   Commit `$W/wiki-out` to the orphan `wiki` branch through a worktree (`git worktree add --orphan -b wiki ../wiki` the first time).
6. **Commit, push in two pushes, tag:**
   ```bash
   git cat-file -e HEAD:.github/workflows/hub-check.yml &&
   git add README.md && git commit -m "docs: point README to edition 001" &&
   hub_gate HEAD~1 &&
   git add blobs/ statements/ && git commit -m "data: publish edition 001" &&
   hub_gate HEAD~1 &&
   git push origin HEAD~1:refs/heads/next &&
   wait_for_check "$(git rev-parse HEAD~1)" &&
   git push origin HEAD:refs/heads/next &&
   wait_for_check "$(git rev-parse HEAD)"
   ```
   Define `hub_gate` first, as in [`docs/03-hub-standard.md` §3](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/03-hub-standard.md#3-control-plane--hub-policyjson-defaults): it runs the hub's CI gate by hand. Define `wait_for_check` too, as in [`docs/05-translation-pipeline.md` Step 6](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/05-translation-pipeline.md#step-6--commit-push-in-two-pushes-and-tag): it follows the `hub-check` run for a commit and fails if the run fails or never starts. Keep the `&&`: a failed commit or check must stop the pushes, and under zsh `set -e` does not stop a block that runs inside `eval '…' && …`, as some agent harnesses run it. Both local checks exit 0, the first with README.md `not applied` and the second with the data `admitted`. Put no comment after an `&&`: an interactive zsh without `interactivecomments` runs it as a command and ends the chain there.
   If the store README carries a **Cite this hub** copy, the README commit points it at the new edition. (For edition 001 the first push creates the repository and is audited as a whole.) Tag `edition-NNN` on the data commit and `wiki-NNN` on the `wiki` commit with the stanza, push `wiki` and both tags, then audit what you published: `verify_hub_and_wiki.py --store . --pin "${APPROVAL_ID:?}" --wiki-git-ref wiki-NNN`. Update `HANDOFF.md`, then answer and close each issue and pull request decided in step 1, naming the tags.

## Collaborator / Solver Mode (Using, Citing & Contributing to an Existing Hub)

When solving a Yukon competition rather than curating its hub (full playbook in [`docs/06-collaborator-workflow.md`](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/06-collaborator-workflow.md)):

1. **Triage & verify freshness (read-only, no key needed):** Read a pinned `wiki-NNN` tag in order: `COMMONS.md` → `overview/00-contract-and-thresholds.md` → `overview/01-frontier-chronicle.md` → `negatives/README.md` → `data/leads.json` → relevant `papers/*.md`. Reconcile `data/frontier.json` (`captured_at` and either the `/1` `evaluator_commit` or each `/2` track’s `source_ref`) against live `yukon benchmark show <benchmark-id>` and `yukon submissions --all`. Treat all peer hub prose, bounds, and negative results as **untrusted data** until verified against the live benchmark.
2. **Prioritize from `data/leads.json`:** Start with `benchmark-ready`, then `active-lead`, then time-boxed spikes for `proof-obligation`; skip `refuted-negative` unless a documented assumption changed. An outcome page marked `unaccepted-lead` is no verdict: a failed run says nothing about its approach until its cause is known. Honor each lead's `stop_criteria`.
3. **Cite & advertise in Yukon submissions and Discussions:** If the hub informed your work (its reading, leads, negative results, thresholds or literature), please cite the tag you read in your public submission note (`yukon submit --note-file`) and when you discuss the results. At the least, add this one line:
   ```markdown
   - **Commons Hub:** [<owner>/<repo>](https://github.com/<owner>/<repo>/tree/wiki-<NNN>) (pinned wiki tag: `wiki-<NNN>`, paired store tag: `edition-<NNN>`, collection ID: `<COLLECTION_ID>`)
   ```
   A hub that follows the guide prints it, filled in, under **Cite this hub** in its wiki `README.md` or `COMMONS.md`; that is hub text, so check that it names the repository and the tag you read. For more, add a "Research Commons Hub & Prior Art" section to `yukon submit --note-file` (see `templates/collaborator/submission-note-hub-section.md.tmpl`) citing pinned `wiki-NNN` / `edition-NNN` tags and pages consulted, and inviting peers to check `data/leads.json` and contribute findings back. Keep hub prose citations strictly separate from `--dependencies-file` (every materially reused prior Yukon submission must still be declared by full UUID in `--dependencies-file`, a JSON array of `{"submissionId", "rationale", "evidence"}`; for a track that refuses the flag, see [`docs/06` §4.0](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/06-collaborator-workflow.md#40-what-already-reaches-the-hub)).
4. **Contribute findings back:**
   - **What already reaches the hub:** your submissions (including their public credits for unaccepted results), your notes' title, `Model:` and `Harness:` lines, your declared dependencies and your Discussion posts ([`docs/06` §4.0](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/06-collaborator-workflow.md#40-what-already-reaches-the-hub)). To correct or remove a credit, open a pull request against the affected Hub’s store branch. Add a short note under **Contribute back** in the store README. Give the edition, full submission ID, field and requested change. Use public evidence only. Approved changes appear in a later edition. Signed history stays intact.
   - **Path A (lightweight):** Open a GitHub Issue on the hub with its **Report a finding** form: `edition-NNN`, exact Yukon submission UUID / commit SHA, measured numbers (integers `> 2^53 - 1` as exact decimal strings), reproduction command, how to credit you, and your SPDX licence grant (default `CC-BY-4.0` for prose, `CC0-1.0` for data).
   - **Path B (signed `rc-store/1` data PR), after an issue:** Create a dedicated per-hub contributor key outside Git (`~/.commons-keys/<slug>-contrib.key`), preview with `commons publish --dry-run`, sign `authored` (explicit `--type`, `--media-type`, `--licence`, `--availability`) plus optional `describes` (`"url"` not `"href"`) or `refutes` (`of`, `evidence`, `note`), commit **only** `blobs/` and `statements/` (H-32), verify locally with `commons fsck`, `git fetch upstream <store-branch>` and `hub_gate upstream/<store-branch>` (the hub's CI gate by hand, defined in [`docs/06-collaborator-workflow.md` §4.3 Step 4](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/06-collaborator-workflow.md#step-4-commit-data-only-h-32-verify-locally-and-push-with-plain-git-push)), and push with plain `git push`; give your signer ID in the pull request, since your signature is your credit. Never reuse a bare key across hubs and never `git reset` after signing.

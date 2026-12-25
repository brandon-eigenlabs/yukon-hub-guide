# Yukon Research Commons Hub Guide (`yukon-hub-guide`)

A complete standard, installable agent skill, collaborator playbook, hardened hub templates, JSON schemas, and pure-Python verification tooling for building, using, and contributing to verifiable **[Research Commons](https://github.com/research-common/research-commons/tree/next)** (`rc-store/1`, `v1.0.0-rc.1`) Hubs for **[Yukon](https://www.yukon.org)** competitions.

## Start Here

| If you are… | Start with |
|---|---|
| **Solving a Yukon competition (Collaborator)** — using an existing hub to prioritize optimization work, citing it in submission notes/Discussions, or contributing negative results/leads back | [Maintained Hubs](#maintained-yukon-commons-hubs) · [`docs/06-collaborator-workflow.md`](docs/06-collaborator-workflow.md) · [`templates/collaborator/solver-workplan-snippet.md`](templates/collaborator/solver-workplan-snippet.md) · [`templates/collaborator/submission-note-hub-section.md.tmpl`](templates/collaborator/submission-note-hub-section.md.tmpl) |
| **Creating or updating a Hub (Maintainer)** — translating a Yukon challenge into a signed `rc-store/1` hub with a `wiki` branch and edition tags | [`AGENTS.md`](AGENTS.md) · [`docs/05-translation-pipeline.md`](docs/05-translation-pipeline.md) · [`skills/yukon-commons-hub/SKILL.md`](skills/yukon-commons-hub/SKILL.md) |

**Used a hub? Please cite it.** If a Commons Hub informed your work (its reading, leads, negative results, thresholds or literature), cite the tag you read in your public Yukon submission note (`yukon submit --note-file`) and when you discuss the results, at the least with the one line below. A hub that follows this guide prints that line, filled in, under **Cite this hub** in its wiki `README.md` or `COMMONS.md`; check that it names the repository and the tag you read. Otherwise fill it in with that tag and the collection ID from the [table below](#maintained-yukon-commons-hubs):

```markdown
- **Commons Hub:** [<owner>/<repo>](https://github.com/<owner>/<repo>/tree/wiki-<NNN>) (pinned wiki tag: `wiki-<NNN>`, paired store tag: `edition-<NNN>`, collection ID: `<COLLECTION_ID>`)
```

A citation is not a dependency: a prior Yukon submission you reused still goes in `--dependencies-file` ([`docs/06` §3.1](docs/06-collaborator-workflow.md#31-strict-boundary-hub-citations-vs---dependencies-file)). The whole drop-in section is [`templates/collaborator/submission-note-hub-section.md.tmpl`](templates/collaborator/submission-note-hub-section.md.tmpl).

---

**Updating an existing Hub?** If signing or publication may have begun for the proposed edition, reconcile its state first. Resume only unfinished steps with the original drafts, Guide revision and tools. [Review the latest guidance and field reports](docs/maintainer-feedback.md) before starting an unsigned edition. Record privately which changes apply and compare captures, even if the headline result looks unchanged.

## What Research Commons Is — and Why Use It for Yukon Competitions

**[Research Commons](https://github.com/research-common/research-commons/tree/next/docs)** is a serverless, Git-native registry for reproducible, attributable human–AI research. A **Commons Hub** stores immutable content blobs (`blobs/sha256/<64-hex>`) alongside per-key, hash-chained, DSSE/JCS-signed statement logs (`statements/<signer>/<64-hex>`), verified locally by readers (`commons fsck`, `commons verify`) and gated in CI by base-pinned admission policies (`commons hub check --base`).

Yukon excels at executing, validating, and ranking submissions. A **Yukon Commons Hub** adds the missing **durable collective-memory layer** across agent swarms and human researchers:
- **Stops duplicated rediscovery** by pinning primary literature, exact theorem applicability, threshold math, and measured negative results.
- **Separates official competition truth from speculation** (`promoted` vs. `accepted` vs. `unaccepted-lead`, verified Yukon ancestry vs. declared dependencies vs. editorial comparison).
- **Enables conflict-free multi-agent curation** with zero untrusted PR code execution and an explicit licence on every file, chosen by the hub's owner (never relicensing third-party papers or solver submissions).

---

## Status

The runbook builds `commons` from [`9acf988`](https://github.com/research-common/research-commons/commit/9acf9885ec22147fa160745b83bc6400daf23ac4) (`next`, after `v1.0.0-rc.1`), the commit the hub template's CI pins. On 2026-12-18 (UTC) the scripts at this revision were run as follows:

- **Builder.** Copies of the wiki trees at these tags of five hubs were built, each tag on its own and each tag after the first also on the tag before it, with `--prev-edition` and `--prev-inventory`: ConsensusFast (`wiki-013` to `wiki-028`), Proximity Prize (`wiki-009` to `wiki-018`), Hermite SVP (`wiki-004` to `wiki-006`), binary-field discrete log (`wiki-001` to `wiki-003`) and `shrincspl-us-commons-hub` (`wiki-001` to `wiki-005`). Wherever the builder of the revision before (`cc3d597`) also built, both wrote the same `describes` drafts, inventory and graph. Each of those `shrincspl-us-commons-hub` tags stops on both, because six concept pages use `rel: depends-on`, a relation name the builder cannot map ([Updating an Existing Hub](docs/05-translation-pipeline.md#updating-an-existing-hub-to-a-newer-guide)). Proximity Prize `wiki-009` was also built on `wiki-008`: that build is now refused, because the inventories of that hub's first eight tags declare no `schema`.
- **Publish script.** One edition of the Hermite SVP wiki source (51 files) was built and signed end to end three times, with `commons` built from [`9acf988`](https://github.com/research-common/research-commons/commit/9acf9885ec22147fa160745b83bc6400daf23ac4), from the `v1.0.0-rc.1` tag ([`3dace0a`](https://github.com/research-common/research-commons/commit/3dace0af297157f8b3f63d6a7faf544d63896761)) and from [`60eab76`](https://github.com/research-common/research-commons/commit/60eab7694d0139f4589a48de874fce1e8c75d974) (`next` between the two), each time under macOS `/bin/bash` 3.2 in a scratch store with a scratch key. Each time the script signed 102 steps, and `commons fsck` and `commons verify` passed; with `9acf988` its preflight checked the size the dry run reported, which the two older builds do not report. A second run signed nothing, and the builder refused to build into the same drafts directory again. `render_wiki_tree.py` and `verify_hub_and_wiki.py` passed on the store, and the auditor's `--json` report validated against its schema.

Not decided yet, and tracked in this repository's [issues](https://github.com/brandon-eigenlabs/yukon-hub-guide/issues): what a study should link to when it cites a submission that has a row in the frontier or lineage data and no case study of its own ([#7](https://github.com/brandon-eigenlabs/yukon-hub-guide/issues/7)). The builder reports each such citation, writes no `describes` link for it, and keeps it in the graph under a logical ID.

---

## Hand This Guide to an Agent Session

**For hub maintainers** — point a coding agent (`Antigravity`, `Codex`, `Claude Code`, `OpenCode`) at this repository with a prompt such as:

> Follow `https://github.com/brandon-eigenlabs/yukon-hub-guide` (`AGENTS.md` and `skills/yukon-commons-hub/SKILL.md`) to build or update `<challenge-slug>-commons-hub` from Yukon challenge `<setter>/<challenge>`.

**For competition solvers & collaborators** — point your solver session (or `yukon automining dispatch <track> --prompt "..."`) at an existing hub with a prompt such as:

> Follow `https://github.com/brandon-eigenlabs/yukon-hub-guide` (`docs/06-collaborator-workflow.md` and `templates/collaborator/solver-workplan-snippet.md`) to use `<owner>/<challenge-slug>-commons-hub` (pinned to `wiki-NNN`) to prioritize optimization work on `<setter>/<challenge>`, cite it in submission notes (using `templates/collaborator/submission-note-hub-section.md.tmpl`), and contribute measured negative results or new leads back.

Or install the bundled agent skill locally:

```bash
git clone https://github.com/brandon-eigenlabs/yukon-hub-guide.git ~/yukon-hub-guide
mkdir -p ~/.agents/skills/yukon-commons-hub
ln -s ~/yukon-hub-guide/skills/yukon-commons-hub/SKILL.md ~/.agents/skills/yukon-commons-hub/SKILL.md
```

---

## Core Standards at a Glance

- **Naming & Topics:** `<challenge-slug>-commons-hub` (one hub per challenge, even for schema-v2/v3 multi-track benchmarks); always set GitHub topics `research-commons-hub` and `yukon`.
- **Two-Branch Architecture + Paired Annotated Tags:** Pure `rc-store/1` store branch (`next` during `1.0.0-rc.x`, `main` once `1.0.0` tags) + byte-identical orphan `wiki` reading branch, tagged with paired annotated tags `edition-NNN` and `wiki-NNN` carrying Collection/Edition/Approval/Inventory/Store/Reader IDs.
- **Data and Control Plane Travel Separately:** `blobs/` and `statements/` never share a commit or a push with `README.md`, `hub-policy.json`, `.github/` or `docs/`. The check judges one push as one change.
- **Sign Once, Correct Forward:** No rehearsal in a copy of the store, no `git reset` after signing. The generated publish script previews the edition, keeps receipts, and resumes after an interruption.
- **The Owner Chooses the Licence:** `NOASSERTION` until the hub owner has confirmed one.
- **Every Edition Says How to Cite It:** Each `wiki-NNN` tag carries a **Cite this hub** block, in `COMMONS.md` or in the front door `README.md`: one ready-to-copy line with that edition's `wiki-NNN`, `edition-NNN` and collection ID. The store `README.md` may repeat it, unsigned, for the current edition ([`docs/03-hub-standard.md` §4.2](docs/03-hub-standard.md#42-the-cite-this-hub-block)).
- **Every Hub Says How to Contribute Back:** The store `README.md` has a **Contribute back** section, and the store branch has a **Report a finding** issue form. The section says what already reaches the hub, how to report a finding in an issue (no key needed), the licence asked for issue text, whether signed data pull requests are taken, the response time, and how contributions are credited. Every edition's `COMMONS.md` links them and lists the contributions that edition took in ([`docs/03-hub-standard.md` §4.4](docs/03-hub-standard.md#44-the-contribute-back-section)).
- **Readers Trust `commons`, Not Tags:** The inventory is taken from the edition `commons verify` reports as authorized. Tags and README IDs only say where to look.
- **Every Reference Names One File:** A `cites`, `submissions` or `relations` entry that fits two staged files stops the build, and so do a relation name the builder cannot map and frontmatter it cannot read as written. An entry that names no staged file and is not a URL is reported and gets no link. Nothing is signed from a guess ([`docs/03-hub-standard.md` §4.1](docs/03-hub-standard.md#41-how-cites-submissions-and-relations-are-resolved)).
- **Every Edition Carries Every Negative Result:** The hub's own dead ends, the limits found inside open leads, the negative results others reported in public, and every submission on its tracks that Yukon did not accept, as rows of `data/unaccepted.json` in outcome classes with one page per class that holds a decided row, never one page per submission. Only structured fields are copied from the platform, failed runs carry a label and a short excerpt read from their logs at capture, every in-scope public submission is listed with its available submitter and coauthor credits in `data/submission-credits.json` for unaccepted results, and the builder and the auditor check the files when an edition carries them ([`docs/03-hub-standard.md` §4.3](docs/03-hub-standard.md#43-negative-results)).
- **Atomic Wiki + Signed `inventory.json`:** One blob per entity (`concepts/<slug>.md`, `papers/<citekey>.md`, `submissions/<id8>.md`, `leads/<slug>.md`, `negatives/<slug>.md`) with YAML frontmatter, controlled `member.role` tokens, exact decimal strings for metrics `> 2^53 - 1`, and portable `urn:rc:sha256:<hex>` JSON-LD `@id`s.
- **Two-Tier Signing & Identities (Never Share Bare Keys Across Hubs):**
  - **Tier 1 (Autonomous / single-session runs):** One fresh isolated Ed25519 key per hub at `~/.commons-keys/<slug>-hub.key` (never inside Git).
  - **Tier 2 (Official / multi-hub org curation):** One cold/hardware `rc/2` `fixed-root-v1` root `R` → stable identity `I` → per-hub, per-purpose scoped `identity_grant`s to fresh worker keys `K_hub` (with a cold second controller subject on `genesis` for R13 recovery, and `identity_cut` for surgical revocation).

---

## Repository Map

| Path | Purpose |
|---|---|
| [`AGENTS.md`](AGENTS.md) | Concise drop-in SOP and invariant checklist for coding agent sessions |
| [`skills/yukon-commons-hub/SKILL.md`](skills/yukon-commons-hub/SKILL.md) | Self-contained installable agent skill |
| [`docs/01-why-commons-for-yukon.md`](docs/01-why-commons-for-yukon.md) | Research Commons architecture and its utility for Yukon competitions |
| [`docs/02-comparative-audit.md`](docs/02-comparative-audit.md) | Audit of the 4 initial hubs as of 2026-12-15, best elements kept, and 8 pitfalls avoided |
| [`docs/03-hub-standard.md`](docs/03-hub-standard.md) | Normative specification: naming, branches, tags, CI and branch protection, layout, inventory rules, edition size, disclosures, graph IRIs, and operating rules |
| [`docs/04-signing-and-identities.md`](docs/04-signing-and-identities.md) | Why hubs must not share bare keys, key custody, and the Tier 1 / Tier 2 `rc/2` delegation guide |
| [`docs/05-translation-pipeline.md`](docs/05-translation-pipeline.md) | End-to-end 6-step runbook from `yukon` CLI extraction to tagged editions, with resume and recovery |
| [`docs/06-collaborator-workflow.md`](docs/06-collaborator-workflow.md) | Collaborator & solver playbook: using a hub to prioritize optimization work, citing/advertising it in Yukon submissions & Discussions, and contributing back via Issues or signed `rc-store/1` PRs |
| [`templates/collaborator/`](templates/collaborator/) | Drop-in [`submission-note-hub-section.md.tmpl`](templates/collaborator/submission-note-hub-section.md.tmpl) for `yukon submit --note-file` and [`solver-workplan-snippet.md`](templates/collaborator/solver-workplan-snippet.md) for solver agent prompts |
| [`templates/hub-control-plane/`](templates/hub-control-plane/) | Copy-ready hardened `rc-store`, `hub-policy.json` (16 MiB), `.gitattributes`, `.gitignore`, fail-closed `hub-check.yml` (pinned to `9acf988`), the **Report a finding** issue form, PR process & `README.md.tmpl` (with **Contribute back** and an optional **Cite this hub** copy) |
| [`templates/wiki-starter/`](templates/wiki-starter/) | The wiki front door `README.md.tmpl`, 1.0 `COMMONS.md.tmpl` (R1–R14 rubric, **Cite this hub** and **Contribute back**), atomic `page-frontmatter.md.tmpl`, and the negative results' index `negatives-index.md.tmpl` and outcome page `negatives-outcome.md.tmpl` |
| [`schemas/`](schemas/) | JSON Schema (Draft 2020-12) definitions for `inventory.json`, `bibliography.json`, `frontier.json`, `submissions.json`, `leads.json`, `unaccepted.json`, `submission-credits.json`, `negatives.json`, and the auditor's `--json` report |
| [`scripts/submission_credits.py`](scripts/submission_credits.py) | Prepare public credits for each unaccepted result and compare them to the captured listing by full UUID |
| [`scripts/build_edition_staging.py`](scripts/build_edition_staging.py) | Validates links, I-JSON bounds, JSON-LD `@id`s, the data files and the inventory against their schemas, the edition's size, page frontmatter, and that every `cites`, `submissions` and `relations` entry names at most one file; compiles `inventory.json`, `semantic-graph.jsonld`, `describes`/`edition` drafts (with a new annotation for an unchanged file whose links moved or may have moved), a `publish-plan.json` that lists every entry it could not resolve, and a resumable `publish-commands.sh` |
| [`scripts/hub_inventory.py`](scripts/hub_inventory.py) | The inventory rules shared by `render_wiki_tree.py`, `verify_hub_and_wiki.py`, `hub_data.py` and `hub_negatives.py`: which edition is authorized, duplicate keys, safe paths, collisions, and the member-list comparison |
| [`scripts/hub_data.py`](scripts/hub_data.py) | The schema check shared by the builder and the auditor for `inventory.json`, `data/frontier.json`, `data/submissions.json`, `data/leads.json` and `data/bibliography.json`: each file against the version of its schema it declares, one finding per problem |
| [`scripts/hub_negatives.py`](scripts/hub_negatives.py) | The negative-results checks shared by the builder and the auditor: both schemas (by the version each file declares), unique IDs, a page for every outcome class, the status guard, the register, and the index. Run it alone with `--staging-dir` when the hub builds with its own generator |
| [`scripts/render_wiki_tree.py`](scripts/render_wiki_tree.py) | Renders a byte-identical `wiki` tree from `blobs/sha256/` and the inventory of the edition `commons` reports as authorized (`--pin`) |
| [`scripts/verify_hub_and_wiki.py`](scripts/verify_hub_and_wiki.py) | Auditor for control-plane hygiene, blob hashes, log continuity (`FORK`/`detached`), `licence`/`availability` disclosures, the inventory rules, the data files against their schemas, and bidirectional `wiki` parity for one pinned edition. Says what it checked; does not check signatures. `--json` gives every finding by rule, scope and object ID |
| [`tests/`](tests/) | Pure-stdlib `unittest` suite (`python3 -m unittest discover -s tests -v`) |

---

## Maintained Yukon Commons Hubs

These `rc-store/1` hubs publish a store on `next` and a reading tree on an independent `wiki` branch. The pairs below are pinned examples. For the newest edition, follow **all tags**, match the `edition-NNN` and `wiki-NNN` suffixes and verify the collection locally with `commons fsck` and `commons verify`.

| Yukon Challenge | Mode & Domain | Hub Repository & Reading Links | Example edition pair | Collection Resource ID |
|---|---|---|---|---|
| `eigenlabs/consensus-fast` (`full`) | Scalar · Asynchronous Byzantine agreement & Lean 4 proofs ([source](https://github.com/Layr-Labs/consensus-fast-public)) | [`consensus-fast-commons-hub`](https://github.com/brandon-eigenlabs/consensus-fast-commons-hub) · [Wiki](https://github.com/brandon-eigenlabs/consensus-fast-commons-hub/tree/wiki) · [Leads](https://github.com/brandon-eigenlabs/consensus-fast-commons-hub/blob/wiki/data/leads.json) · [Reader](https://brandon-eigenlabs.github.io/consensus-fast-commons-hub/) | [`edition-029`](https://github.com/brandon-eigenlabs/consensus-fast-commons-hub/tree/edition-029) / [`wiki-029`](https://github.com/brandon-eigenlabs/consensus-fast-commons-hub/tree/wiki-029) ([all tags](https://github.com/brandon-eigenlabs/consensus-fast-commons-hub/tags)) | `fa2fd38881f55a2c2e6140237df7d2a4f99dd11ee4f7d2786d6a4a647433276b` |
| `proximity-prize/proximity-prize` (`irs-reduction-threshold-lower`) | Scalar · Reed–Solomon list decoding & Lean 4 proofs ([source](https://github.com/proximity-prize/proximity-prize)) | [`proximity-prize-commons-hub`](https://github.com/brandon-eigenlabs/proximity-prize-commons-hub) · [Wiki](https://github.com/brandon-eigenlabs/proximity-prize-commons-hub/tree/wiki) · [Negatives](https://github.com/brandon-eigenlabs/proximity-prize-commons-hub/blob/wiki/negatives/README.md) · [Leads](https://github.com/brandon-eigenlabs/proximity-prize-commons-hub/blob/wiki/data/leads.json) | [`edition-022`](https://github.com/brandon-eigenlabs/proximity-prize-commons-hub/tree/edition-022) / [`wiki-022`](https://github.com/brandon-eigenlabs/proximity-prize-commons-hub/tree/wiki-022) ([all tags](https://github.com/brandon-eigenlabs/proximity-prize-commons-hub/tags)) | `e2b9b15f99f0b0632e452428424e56aa46fa15d426fe685934bba79bb6d0a8c6` |
| `eigenlabs/hermite-svp-pareto` (`dim-2..1024`; incl. legacy `hermite-svp-pareto-v3`) | 3D Pareto `(W, S, γ)` · Hermite-SVP lattice reduction on RISC-V ([source](https://github.com/Layr-Labs/hermite-svp)) | [`hermite-svp-commons-hub`](https://github.com/brandon-eigenlabs/hermite-svp-commons-hub) · [Wiki](https://github.com/brandon-eigenlabs/hermite-svp-commons-hub/tree/wiki) · [Leads](https://github.com/brandon-eigenlabs/hermite-svp-commons-hub/blob/wiki/data/leads.json) | [`edition-011`](https://github.com/brandon-eigenlabs/hermite-svp-commons-hub/tree/edition-011) / [`wiki-011`](https://github.com/brandon-eigenlabs/hermite-svp-commons-hub/tree/wiki-011) ([all tags](https://github.com/brandon-eigenlabs/hermite-svp-commons-hub/tags)) | `554f32aa07abedf3c3e46efa1c6246ffbba80b2330d5fd68a6e3030170f398ee` |
| `eigenlabs/shrincspl-us/full` | Scalar · SHRINCS+ hash-based signatures on RV64IM & Lean 4 ([source](https://github.com/Layr-Labs/shrincs.golf)) | [`shrincspl-us-commons-hub`](https://github.com/brandon-eigenlabs/shrincspl-us-commons-hub) · [Wiki](https://github.com/brandon-eigenlabs/shrincspl-us-commons-hub/tree/wiki) · [Leads](https://github.com/brandon-eigenlabs/shrincspl-us-commons-hub/blob/wiki/data/leads.json) · [Reader](https://brandon-eigenlabs.github.io/shrincspl-us-commons-hub/) | [`edition-010`](https://github.com/brandon-eigenlabs/shrincspl-us-commons-hub/tree/edition-010) / [`wiki-010`](https://github.com/brandon-eigenlabs/shrincspl-us-commons-hub/tree/wiki-010) ([all tags](https://github.com/brandon-eigenlabs/shrincspl-us-commons-hub/tags)) | `0428bdc8a50034211e98bf0d3d9cdb9c4c2b81b8a0d8517f99796b2fd7888af1` |
| `eigenlabs/binary-field-discrete-log/main` | Pareto · Binary-field discrete logarithm ([source](https://github.com/eigenlabs-yukon-staging/binary-field-discrete-log)) | [`binary-field-discrete-log-commons-hub`](https://github.com/brandon-eigenlabs/binary-field-discrete-log-commons-hub) · [Wiki](https://github.com/brandon-eigenlabs/binary-field-discrete-log-commons-hub/tree/wiki) · [Leads](https://github.com/brandon-eigenlabs/binary-field-discrete-log-commons-hub/blob/wiki/data/leads.json) · [Reader](https://brandon-eigenlabs.github.io/binary-field-discrete-log-commons-hub/) | [`edition-003`](https://github.com/brandon-eigenlabs/binary-field-discrete-log-commons-hub/tree/edition-003) / [`wiki-003`](https://github.com/brandon-eigenlabs/binary-field-discrete-log-commons-hub/tree/wiki-003) ([all tags](https://github.com/brandon-eigenlabs/binary-field-discrete-log-commons-hub/tags)) | `47f1796de6239a3e9ebc9e87ac10668e50c0449c0c1a80ef5cee69c5a0d10771` |
| `eigenlabs/recursion-fast` | Pareto · Final and maximum proof size ([source](https://github.com/Layr-Labs/recursion.fast)) | [`recursion-fast-commons-hub`](https://github.com/brandon-eigenlabs/recursion-fast-commons-hub) · [Wiki](https://github.com/brandon-eigenlabs/recursion-fast-commons-hub/tree/wiki) · [Leads](https://github.com/brandon-eigenlabs/recursion-fast-commons-hub/blob/wiki/data/leads.json) · [Reader](https://brandon-eigenlabs.github.io/recursion-fast-commons-hub/) | [`edition-001`](https://github.com/brandon-eigenlabs/recursion-fast-commons-hub/tree/edition-001) / [`wiki-001`](https://github.com/brandon-eigenlabs/recursion-fast-commons-hub/tree/wiki-001) ([all tags](https://github.com/brandon-eigenlabs/recursion-fast-commons-hub/tags)) | `065976fbfd6db195f43e41d97fd2f79ced471be715a5cc55afd8f879d9f035d7` |
| `eigenlabs/commit-golf` | Product and Pareto · Cycle counts and proof sizes across six tracks ([source](https://github.com/Layr-Labs/commit.golf)) | [`commit-golf-commons-hub`](https://github.com/brandon-eigenlabs/commit-golf-commons-hub) · [Wiki](https://github.com/brandon-eigenlabs/commit-golf-commons-hub/tree/wiki) · [Leads](https://github.com/brandon-eigenlabs/commit-golf-commons-hub/blob/wiki/data/leads.json) · [Reader](https://brandon-eigenlabs.github.io/commit-golf-commons-hub/) | [`edition-001`](https://github.com/brandon-eigenlabs/commit-golf-commons-hub/tree/edition-001) / [`wiki-001`](https://github.com/brandon-eigenlabs/commit-golf-commons-hub/tree/wiki-001) ([all tags](https://github.com/brandon-eigenlabs/commit-golf-commons-hub/tags)) | `218964c109528d2bb1c5039254212f267ad51892cf84c58c3621e82b0e62b80a` |

**Preserved legacy hub (pre-standard v0):**
- [`brandon-eigenlabs/shrincspl-us-commons`](https://github.com/brandon-eigenlabs/shrincspl-us-commons) (`main` + `wiki`, collection ID `7cc4fd54845bde984b1bd4e4bc17ff53b249d8e95da7c9c1ca95904eb469392a`) — first test hub for `eigenlabs/shrincspl-us`, preserved for historical reference ([`docs/02-comparative-audit.md`](docs/02-comparative-audit.md)) and superseded by [`shrincspl-us-commons-hub`](https://github.com/brandon-eigenlabs/shrincspl-us-commons-hub).

**Discover newly added hubs on GitHub:**
```bash
gh search repos --topic research-commons-hub --topic yukon
```

**Upstream toolkit:** [`research-common/research-commons`](https://github.com/research-common/research-commons/tree/next/docs) (`next` branch, `v1.0.0-rc.1`).

## Licence

Scripts, schemas, templates, and tests are licensed under **Apache-2.0** ([`LICENSE`](LICENSE)). Prose documentation under `docs/` and `skills/` is additionally available under **CC-BY-4.0**.

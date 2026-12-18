# Yukon Research Commons Hub Guide (`yukon-hub-guide`)

A complete standard, installable agent skill, collaborator playbook, hardened hub templates, JSON schemas, and pure-Python verification tooling for building, using, and contributing to verifiable **[Research Commons](https://github.com/research-common/research-commons/tree/next)** (`rc-store/1`, `v1.0.0-rc.1`) Hubs for **[Yukon](https://www.yukon.org)** competitions.

## Start Here

| If you are… | Start with |
|---|---|
| **Solving a Yukon competition (Collaborator)** — using an existing hub to prioritize optimization work, citing it in submission notes/Discussions, or contributing negative results/leads back | [`docs/06-collaborator-workflow.md`](docs/06-collaborator-workflow.md) · [`templates/collaborator/solver-workplan-snippet.md`](templates/collaborator/solver-workplan-snippet.md) · [`templates/collaborator/submission-note-hub-section.md.tmpl`](templates/collaborator/submission-note-hub-section.md.tmpl) |
| **Creating or updating a Hub (Maintainer)** — translating a Yukon challenge into a signed `rc-store/1` hub with a `wiki` branch and edition tags | [`AGENTS.md`](AGENTS.md) · [`docs/05-translation-pipeline.md`](docs/05-translation-pipeline.md) · [`skills/yukon-commons-hub/SKILL.md`](skills/yukon-commons-hub/SKILL.md) |

---

## What Research Commons Is — and Why Use It for Yukon Competitions

**[Research Commons](https://github.com/research-common/research-commons/tree/next/docs)** is a serverless, Git-native registry for reproducible, attributable human–AI research. A **Commons Hub** stores immutable content blobs (`blobs/sha256/<64-hex>`) alongside per-key, hash-chained, DSSE/JCS-signed statement logs (`statements/<signer>/<64-hex>`), verified locally by readers (`commons fsck`, `commons verify`) and gated in CI by base-pinned admission policies (`commons hub check --base`).

Yukon excels at executing, validating, and ranking submissions. A **Yukon Commons Hub** adds the missing **durable collective-memory layer** across agent swarms and human researchers:
- **Stops duplicated rediscovery** by pinning primary literature, exact theorem applicability, threshold math, and measured negative results.
- **Separates official competition truth from speculation** (`promoted` vs. `accepted` vs. `unaccepted-lead`, verified Yukon `--dependencies-file` ancestry vs. editorial comparison).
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
- **Readers Trust `commons`, Not Tags:** The inventory is taken from the edition `commons verify` reports as authorized. Tags and README IDs only say where to look.
- **Every Reference Names One File:** A `cites`, `submissions` or `relations` entry that fits two staged files stops the build, and so do a relation name the builder cannot map and frontmatter it cannot read as written. An entry that names no staged file and is not a URL is reported and gets no link. Nothing is signed from a guess ([`docs/03-hub-standard.md` §4.1](docs/03-hub-standard.md#41-how-cites-submissions-and-relations-are-resolved)).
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
| [`templates/hub-control-plane/`](templates/hub-control-plane/) | Copy-ready hardened `rc-store`, `hub-policy.json` (16 MiB), `.gitattributes`, `.gitignore`, fail-closed `hub-check.yml` (pinned to `9acf988`), PR process & `README.md.tmpl` |
| [`templates/wiki-starter/`](templates/wiki-starter/) | 1.0 `COMMONS.md.tmpl` (R1–R14 rubric) and atomic `page-frontmatter.md.tmpl` |
| [`schemas/`](schemas/) | JSON Schema (Draft 2020-12) definitions for `inventory.json`, `bibliography.json`, `frontier.json`, `submissions.json`, `leads.json`, and the auditor's `--json` report |
| [`scripts/build_edition_staging.py`](scripts/build_edition_staging.py) | Validates links, I-JSON bounds, JSON-LD `@id`s, the edition's size, page frontmatter, and that every `cites`, `submissions` and `relations` entry names at most one file; compiles `inventory.json`, `semantic-graph.jsonld`, `describes`/`edition` drafts (with a new annotation for an unchanged file whose links moved or may have moved), a `publish-plan.json` that lists every entry it could not resolve, and a resumable `publish-commands.sh` |
| [`scripts/hub_inventory.py`](scripts/hub_inventory.py) | The inventory rules shared by the two scripts below: which edition is authorized, duplicate keys, safe paths, collisions, and the member-list comparison |
| [`scripts/render_wiki_tree.py`](scripts/render_wiki_tree.py) | Renders a byte-identical `wiki` tree from `blobs/sha256/` and the inventory of the edition `commons` reports as authorized (`--pin`) |
| [`scripts/verify_hub_and_wiki.py`](scripts/verify_hub_and_wiki.py) | Auditor for control-plane hygiene, blob hashes, log continuity (`FORK`/`detached`), `licence`/`availability` disclosures, the inventory rules, and bidirectional `wiki` parity for one pinned edition. Says what it checked; does not check signatures. `--json` gives every finding by rule, scope and object ID |
| [`tests/`](tests/) | Pure-stdlib `unittest` suite (`python3 -m unittest discover -s tests -v`) |

---

## Reference Material & Yukon Hubs

- Upstream toolkit (`next` branch, `v1.0.0-rc.1`): [`research-common/research-commons`](https://github.com/research-common/research-commons/tree/next/docs)
- Yukon hubs this standard was derived from and is checked against:
  - [`brandon-eigenlabs/consensus-fast-commons-hub`](https://github.com/brandon-eigenlabs/consensus-fast-commons-hub)
  - [`brandon-eigenlabs/proximity-prize-commons-hub`](https://github.com/brandon-eigenlabs/proximity-prize-commons-hub)
  - [`brandon-eigenlabs/hermite-svp-commons-hub`](https://github.com/brandon-eigenlabs/hermite-svp-commons-hub)
  - [`brandon-eigenlabs/shrincspl-us-commons-hub`](https://github.com/brandon-eigenlabs/shrincspl-us-commons-hub)
  - [`brandon-eigenlabs/binary-field-discrete-log-commons-hub`](https://github.com/brandon-eigenlabs/binary-field-discrete-log-commons-hub)
  - [`brandon-eigenlabs/shrincspl-us-commons`](https://github.com/brandon-eigenlabs/shrincspl-us-commons) (the first hub; predates this standard)

## Licence

Scripts, schemas, templates, and tests are licensed under **Apache-2.0** ([`LICENSE`](LICENSE)). Prose documentation under `docs/` and `skills/` is additionally available under **CC-BY-4.0**.

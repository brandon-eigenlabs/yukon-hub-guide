# Yukon Research Commons Hub Guide (`yukon-hub-guide`)

A complete standard, installable agent skill, hardened hub templates, JSON schemas, and pure-Python verification tooling for translating **[Yukon](https://www.yukon.org)** competitions into verifiable **[Research Commons](https://github.com/research-common/research-commons/tree/next)** (`rc-store/1`, `v1.0.0-rc.1`) Hubs.

---

## What Research Commons Is — and Why Use It for Yukon Competitions

**[Research Commons](https://github.com/research-common/research-commons/tree/next/docs)** is a serverless, Git-native registry for reproducible, attributable human–AI research. A **Commons Hub** stores immutable content blobs (`blobs/sha256/<64-hex>`) alongside per-key, hash-chained, DSSE/JCS-signed statement logs (`statements/<signer>/<64-hex>`), verified locally by readers (`commons fsck`, `commons verify`) and gated in CI by base-pinned admission policies (`commons hub check --base`).

Yukon excels at executing, validating, and ranking submissions. A **Yukon Commons Hub** adds the missing **durable collective-memory layer** across agent swarms and human researchers:
- **Stops duplicated rediscovery** by pinning primary literature, exact theorem applicability, threshold math, and measured negative results.
- **Separates official competition truth from speculation** (`promoted` vs. `accepted` vs. `unaccepted-lead`, verified Yukon `--dependencies-file` ancestry vs. editorial comparison).
- **Enables conflict-free multi-agent curation** with zero untrusted PR code execution and explicit SPDX licensing (`CC0-1.0` metadata, `CC-BY-4.0` original prose, never relicensing third-party papers or solver submissions).

---

## Hand This Guide to an Agent Session

Point any coding agent (`Antigravity`, `Codex`, `Claude Code`, `OpenCode`) at this repository with a prompt such as:

> Follow `https://github.com/brandon-eigenlabs/yukon-hub-guide` (`AGENTS.md` and `skills/yukon-commons-hub/SKILL.md`) to build or update `<challenge-slug>-commons-hub` from Yukon challenge `<setter>/<challenge>`.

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
| [`docs/02-comparative-audit.md`](docs/02-comparative-audit.md) | Audit of the 4 initial hubs, best elements kept, and 8 pitfalls avoided |
| [`docs/03-hub-standard.md`](docs/03-hub-standard.md) | Normative specification: naming, branches, tags, layout, disclosures, and graph IRIs |
| [`docs/04-signing-and-identities.md`](docs/04-signing-and-identities.md) | Why hubs must not share bare keys + complete Tier 1 / Tier 2 `rc/2` delegation guide |
| [`docs/05-translation-pipeline.md`](docs/05-translation-pipeline.md) | End-to-end 6-step runbook from `yukon` CLI extraction to tagged editions |
| [`templates/hub-control-plane/`](templates/hub-control-plane/) | Copy-ready hardened `rc-store`, `hub-policy.json` (16 MiB), `.gitattributes`, `.gitignore`, fail-closed `hub-check.yml`, PR process & `README.md.tmpl` |
| [`templates/wiki-starter/`](templates/wiki-starter/) | 1.0 `COMMONS.md.tmpl` (R1–R14 rubric) and atomic `page-frontmatter.md.tmpl` |
| [`schemas/`](schemas/) | JSON Schema (Draft 2020-12) definitions for `inventory.json`, `bibliography.json`, `frontier.json`, `submissions.json`, and `leads.json` |
| [`scripts/build_edition_staging.py`](scripts/build_edition_staging.py) | Validates links, I-JSON bounds, and JSON-LD `@id`s; compiles `inventory.json`, `semantic-graph.jsonld`, `describes`/`edition` drafts, and `publish-commands.sh` |
| [`scripts/render_wiki_tree.py`](scripts/render_wiki_tree.py) | Deterministically renders a byte-identical `wiki` tree from `blobs/sha256/` + `inventory.json` with path-traversal protection |
| [`scripts/verify_hub_and_wiki.py`](scripts/verify_hub_and_wiki.py) | Offline auditor for control-plane hygiene, blob hashes, log continuity (`FORK`/`detached`), `licence`/`availability` disclosures, and bidirectional `wiki` parity |
| [`tests/test_scripts.py`](tests/test_scripts.py) | Pure-stdlib `unittest` suite (`python3 -m unittest discover -s tests -v`) |

---

## Reference Material & Initial Test Hubs

- Upstream toolkit (`next` branch, `v1.0.0-rc.1`): [`research-common/research-commons`](https://github.com/research-common/research-commons/tree/next/docs)
- Initial Yukon test hubs audited to derive this standard:
  - [`brandon-eigenlabs/consensus-fast-commons-hub`](https://github.com/brandon-eigenlabs/consensus-fast-commons-hub)
  - [`brandon-eigenlabs/hermite-svp-commons-hub`](https://github.com/brandon-eigenlabs/hermite-svp-commons-hub)
  - [`brandon-eigenlabs/shrincspl-us-commons`](https://github.com/brandon-eigenlabs/shrincspl-us-commons)
  - [`brandon-eigenlabs/proximity-prize-commons-hub`](https://github.com/brandon-eigenlabs/proximity-prize-commons-hub)

## Licence

Scripts, schemas, templates, and tests are licensed under **Apache-2.0** ([`LICENSE`](LICENSE)). Prose documentation under `docs/` and `skills/` is additionally available under **CC-BY-4.0**.

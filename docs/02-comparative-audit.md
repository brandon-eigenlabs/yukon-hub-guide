# 02 — Comparative Audit of the Four Reference Yukon Hubs

> **This is a record of the four hubs as they were on 2026-12-15, against `commons` at `60eab769`.** It is kept as the reasoning behind the standard and is not updated as the hubs change. Two things it says are no longer the guide's practice: the standard no longer prescribes `CC0-1.0` and `CC-BY-4.0` (the licence is the hub owner's decision, [`03-hub-standard.md` §6.1](03-hub-standard.md#61-mandatory-authored-disclosures-r6--r7)), and the CI pin has moved to `9acf988`. Two more hubs have been built since.

Before standardizing a template, we audited the first four live Research Commons (`rc-store/1`, `v1.0.0-rc.1`) hubs built from Yukon competitions:

- [`brandon-eigenlabs/consensus-fast-commons-hub`](https://github.com/brandon-eigenlabs/consensus-fast-commons-hub) — *ConsensusFast* (`eigenlabs/consensus-fast`, `Layr-Labs/consensus-fast-public`, scalar latency)
- [`brandon-eigenlabs/hermite-svp-commons-hub`](https://github.com/brandon-eigenlabs/hermite-svp-commons-hub) — *Hermite-SVP on RISC-V* (`eigenlabs/hermite-svp-pareto-v3`, `Layr-Labs/hermite-svp`, 1,023 indexed 3D Pareto tracks)
- [`brandon-eigenlabs/shrincspl-us-commons`](https://github.com/brandon-eigenlabs/shrincspl-us-commons) — *SHRINCS+ on RV64IM* (`eigenlabs/shrincspl-us/full`, `Layr-Labs/shrincs.golf`, scalar lexicographic score)
- [`brandon-eigenlabs/proximity-prize-commons-hub`](https://github.com/brandon-eigenlabs/proximity-prize-commons-hub) — *Proximity Prize* (`proximity-prize/proximity-prize`, `irs-reduction-threshold-lower` track)

This audit also incorporates upstream dogfooding issues [`research-commons#317`–`#325`](https://github.com/research-common/research-commons/issues) filed while building those four hubs.

---

## Side-by-Side Comparison

| Dimension | `consensus-fast-commons-hub` | `hermite-svp-commons-hub` | `shrincspl-us-commons` | `proximity-prize-commons-hub` |
|---|---|---|---|---|
| **Repo naming** | `<slug>-commons-hub` | `<slug>-commons-hub` | `<slug>-commons` *(drops `-hub`)* | `<slug>-commons-hub` *(single track)* |
| **GitHub topics** | `research-commons-hub` + domain tags | `research-commons-hub` only | `research-commons-hub` + domain tags | `research-commons-hub`, `research-commons` + domain tags |
| **Store default branch** | `next` (clean 4-commit history) | `next` (carries 16 upstream template commits) | `main` *(diverges from `next`; stale `DRAFT` CI banner)* | `next` (clean 2-commit history) |
| **CI gate & `.gitattributes`** | Hardened `hub-check.yml` (`60eab769`, `[next]`) + `.gitattributes` | Hardened `hub-check.yml` (`60eab769`, `[main, next]`) + `.gitattributes` + PR/issue security templates | `hub-check.yml` (`3dace0af`, `[main]`) + `.gitattributes` | **Missing both `hub-check.yml` and `.gitattributes`** |
| **`hub-policy.json`** | `blob_bytes: 4 MiB`, `selection.refuse_incomplete: true`, `refuse_premature_freeze: false` | `limits: {}` *(inherits 1 GiB default)* | `limits: {}` *(inherits 1 GiB default)* | `blob_bytes: 16 MiB`, `refuse_premature_freeze: true` |
| **Reading mirror & tags** | Orphan `wiki` branch + **paired annotated tags** (`edition-001`/`wiki-001`, `edition-002`/`wiki-002`) with Collection/Edition/Approval/Store/Reader IDs | Orphan `wiki` branch; **no tags** | Orphan `wiki` branch; **no tags** | Orphan `wiki` branch + paired tags (`v0.1.0`/`wiki-v0.1.0`) + **signed `inventory.json`** |
| **SPDX `licence` & `availability`** | **`licence` omitted (`undeclared`) on all 36 blobs**; `redistribution: "restricted"` | `CC-BY-4.0` (prose), `CC0-1.0` (frontier JSON); `redistribution: "permitted"` | `CC-BY-4.0` (prose), `CC0-1.0` (JSON & BibTeX); `redistribution: "permitted"` | **Both `licence` and `availability` omitted (`undeclared`) on all 109 blobs** |
| **`COMMONS.md` contract** | Narrative evidence guide (`COMMONS.md`), lacks R1–R14 rubric | **Full 1.0 `COMMONS-TEMPLATE.md` contract** (R1–R14 table + R13 recovery) | Disclosures in `README.md` + frontmatter; no standalone `COMMONS.md` | Narrative `methods.md`; no `COMMONS.md` |
| **Wiki granularity** | Flat monolithic files (`papers.md`, `submissions.md`, `concepts.md`, 40–47 KB each) | 7 flat numbered chapters (`00-`..`06-*.md`) with rich LaTeX math + Mermaid maps | Subfolders (`bib/`, `wiki/01-`..`12-*.md`) with **YAML frontmatter** & negative-results page | **Atomic 1-blob-per-entity tree** (`papers/`, `concepts/`, `submissions/`, `leads/`, `data/`) + `worked.md` & `targets.md` |
| **Edition `member.role`** | Exact relative filepath (`papers.md`, `scores.json`) | Coarse category (`wiki`, `bibliography`, `contract`, `frontier-snapshot`) | Medium category (`wiki-concept`, `wiki-lead`, `wiki-negative-result`, …) | Semantic category (`concept`, `source-note`, `submission-note`, `dataset`, …) paired with signed `inventory.json` |
| **`describes` & semantic graph** | IANA `related` + `collection`; `semantic-graph.jsonld` (hardcoded GitHub tag URLs) | IANA `related`, `describedby`, `prev`/`next`, `alternate`; `about.resource` | IANA `describedby`/`related` + **typed `w3id.org` relation URIs** (`bounds`, `depends-on`, `extends`, `implements`, `refutes`) + digest-addressed `semantic_graph.json` | IANA `related`, `contents`, `start`; `data/graph.jsonld` *(baked a stale `commons-hub` GitHub URL into signed `@id`s)* |

---

## Best Functional Patterns Retained

1. **From `proximity-prize-commons-hub`:**
   - **Atomic one-blob-per-entity wiki layout** (`papers/<key>.md`, `concepts/<slug>.md`, `submissions/<id8>.md`, `leads/<slug>.md`, `data/*`): adding one paper or submission leaves all untouched pages at identical SHA-256 digests across editions.
   - **Signed `inventory.json` manifest** pairing every relative path with its `sha256` digest, semantic `role`, `media_type`, and `title`, enabling 10-line offline verification and deterministic `wiki` rendering without overloading `member.role` with filepaths.
   - **Location-pinned reading notes** (`literature.json`) and concrete mathematical threshold sheets (`worked.md`, `targets.md`).
2. **From `shrincspl-us-commons`:**
   - **Clean SPDX split:** `CC0-1.0` for structured datasets, lineage graphs, inventories, and BibTeX; `CC-BY-4.0` for original prose; explicit non-relicensing notice for third-party papers and submissions.
   - **Machine-parseable YAML frontmatter** on every wiki page (`slug`, `title`, `kind`, `status`, `licence`, `cites`, `relations`) driving graph/edge generation.
   - **Explicit submission lineage DAG** (`submissions_lineage.json`), **first-class quantified negative results**, and **typed relation URIs** (`bounds`, `depends-on`, `extends`, `implements`, `refutes`) over content digests. (Those URIs are in that hub's own namespace. `depends-on` is not one of this guide's seven typed relations.)
3. **From `hermite-svp-commons-hub`:**
   - **Complete 1.0 `COMMONS.md` integration contract** (`COMMONS-TEMPLATE.md` R1–R14 self-review + explicit R13 key-recovery disclosure).
   - **Multi-track Pareto & exact big-integer serialization:** storing bounds above `2^53 - 1` (`W_exact`, `S_exact`, `gammaNumerator`/`gammaDenominator`) as exact decimal strings, deduplicating cross-track binaries via `programFamilies`, and separating `scores_float64`.
   - **Security-hardened control plane** (`docs/ISSUE-AND-PR-PROCESS.md`, PR templates, `branches: [main, next]` in CI).
4. **From `consensus-fast-commons-hub`:**
   - **Paired annotated Git tags** (`edition-NNN` and `wiki-NNN`) carrying `Collection`, `Edition`, `Approval`, `Store`, and `Reader` hashes in the tag body — making historical edition verification scriptable even though `commons show <old-edition>` displays current membership ([`#325`](https://github.com/research-common/research-commons/issues/325)).
   - **Clean store commit history** (initialized cleanly instead of carrying upstream template dev commits).
   - **Explicit evidence-boundary tables** (*How produced* vs. *What is missing*) and isolated synthetic micro-models (`hint-experiment.md` + `hint-model.json`) testing individual mechanisms confounded in combined submissions.

---

## Eight Anti-Patterns & Footguns Eliminated by This Standard

1. **Undeclared `licence` or `availability` on `authored` statements:** `consensus-fast` omitted `licence` on all 36 blobs and `proximity-prize` omitted both `licence` and `availability` on all 109 blobs. Under `COMMONS-TEMPLATE.md` R6, an undeclared licence is a publication blocker.
2. **Missing `.gitattributes` or `.github/workflows/hub-check.yml`:** `proximity-prize` omitted both. Without `.gitattributes` (`blobs/** binary`, `statements/** -text -merge`), Git line-ending normalization can silently corrupt content-addressed hashes; without `hub-check.yml`, pull requests have no automated gate.
3. **Fail-silent `branches: [main]` CI & force-push fallback to `Audit` mode ([`#318`](https://github.com/research-common/research-commons/issues/318)):** The upstream hub template triggered `push` only on `[main]` (silently skipping `next`-branch hubs) and fell back to bare `commons hub check` (no `--base`) if `$BASE` was unreachable, disabling H-12, H-30, and H-32.
4. **`limits: {}` inheriting 1 GiB `blob_bytes` & green CI on orphan/fork labels ([`#321`](https://github.com/research-common/research-commons/issues/321)):** Both `hermite-svp` and `shrincspl-us` inherited the 1 GiB default (10× GitHub's file ceiling), and standard `hub check` exits `0` even when a commit introduces `unreferenced` blobs, `FORK`s, or `detached` statements.
5. **Silent `--type dataset` CLI default ([`#320`](https://github.com/research-common/research-commons/issues/320)):** Omitting `--type` on `commons publish --kind authored` silently signs `"type": "dataset"` on Markdown prose. Always pass `--type` explicitly.
6. **Monolithic 40–50 KB Markdown blobs:** Putting all papers or submissions in one huge file (`consensus-fast`) forces a new blob digest on every small edit and reduces deduplication across editions.
7. **Hardcoded mutable GitHub URLs inside signed JSON-LD `@id`s:** `proximity-prize`'s `data/graph.jsonld` baked `https://github.com/brandon-eigenlabs/commons-hub/blob/wiki-v0.1.0/...` into signed blobs before the repo was named `proximity-prize-commons-hub`, leaving broken IRIs permanently inside content-addressed bytes. Always mint `@id`s from `urn:rc:sha256:<hex>` or relative paths.
8. **Signing keys generated inside the hub working directory ([`#319`](https://github.com/research-common/research-commons/issues/319)):** Running `commons key new --out me.key` inside a hub clone risks pushing a plaintext `rc-key/0` secret to a public fork. Always store keys under `~/.commons-keys/` and include `*.key` in `.gitignore`.

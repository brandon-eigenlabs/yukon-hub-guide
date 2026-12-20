# 01 — Research Commons & Its Utility for Yukon Competitions

## What Research Commons Is

[Research Commons](https://github.com/research-common/research-commons/tree/next/docs) (`1.0.0-rc.1` on `next`, store layout `rc-store/1`, wire formats `rc/1` and `rc/2`) is a **serverless, Git-native registry and verification toolkit for reproducible, attributable human–AI research**. It is built around a single commitment: *show your work, pin every byte by hash, and let any reader verify claims locally without trusting a central host.*

Architecturally, a **Commons Hub** is a data-only Git repository containing three strict layers:

| Layer | Where It Lives | Identity & Mutability |
|---|---|---|
| **Content** | `blobs/sha256/<64-hex>` | Self-certifying full SHA-256 digest of exact bytes. Immutable and ownerless; identical content deduplicates automatically. |
| **Statements** | `statements/<signer-dir>/<64-hex>` | Per-key append-only hash-chained logs (`seq: 0, 1, …`, `prev`). Framed with DSSE PAE and canonical I-JSON (RFC 8785 JCS), signed by Ed25519 or EIP-191 secp256k1. No key can rewrite another key's log. |
| **Views & Policy** | Computed locally by readers + `hub-policy.json` | Hubs carry content and statements, never authoritative views. Each reader runs `commons verify`, `commons show`, and `commons explain` under its own policy; hub CI runs `commons hub check --base` reading `hub-policy.json` from the base commit (never from the PR head) and executing zero PR code. |

### Core Protocol Primitives

- **Closed Statement Vocabulary:**
  - *Claims about bytes:* `authored` ("I made these bytes", carrying disclosures and optional derivation `provenance` or `supersedes`/`extends`), `observed` ("I captured these bytes from the world", with `class`, `referent`, `capture`, and optional `finality`), and `holds` ("I store/serve these bytes").
  - *Annotations & evidence:* `describes` (signed tags, notes, and RFC 8288 typed links), `reproduced` (sandboxed re-run verdicts), `corroborates`, `refutes`, `retracts`, and `anchors` (OpenTimestamps Bitcoin time evidence).
  - *Curation & governance:* `genesis` and `edition` (versioned `collection`, `series`, and `task` resources controlled by key or `rc/2` identity quorums), plus `rotate_key`/`revoke_key` and `rc/2` `fixed-root-v1` identity administration (`identity_inception`, `identity_grant`, `identity_cut`).
- **Grades Separate from Disclosures (Invariant I6):** Derivation grades (`T0` byte-identical re-run, `T1` comparator-matched re-run, `T2` rubric review) are computed by the reader from pinned derivations and independent runs. Single-party disclosures — SPDX `licence`, `availability`, `replication`, `sampling`, `shelf_life_days`, and curation status — are displayed beside grades and never inflate them.
- **Data Surface vs. Control Plane (H-30 / H-31 / H-32 / H-33):** `commons hub check --base` enforces that `blobs/` and `statements/` are strictly append-only and refuses commits that mix data objects with control-plane files (`hub-policy.json`, `README.md`, `.github/`).

---

## Why Organize a Yukon Competition as a Commons Hub?

[Yukon](https://www.yukon.org) is an **execution, scoring, and frontier-promotion platform**: it defines benchmark contracts (`benchmark.json`, `editablePaths`, protected evaluators/Lean targets), validates and ranks archives on scalar or multi-track Pareto leaderboards, archives public submission notes (5–100 KiB), tracks dependency declarations (`--dependencies-file` / `yukon attribution`), and hosts GitHub Discussions.

As a Yukon competition runs across dozens or hundreds of human and AI solver sessions, however, domain knowledge fragments across ephemeral chat transcripts, long linear submission notes, and multi-thread Discussions. A **Yukon Commons Hub** supplies the missing **verifiable collective-memory and synthesis layer**:

### 1. Shared, Deduplicated Knowledge Base Across Agent Swarms
Without a curated hub, each fresh solver session burns tokens rediscovering the same foundational papers, re-checking theorem hypotheses against the benchmark's exact parameters, and re-testing dead ends that earlier runs already ruled out. Pinning primary-source reading notes, threshold calculations, and quantified negative results inside a Commons Hub lets every subsequent session pull one verified snapshot.

### 2. Cross-Model Congruence Over a Pinned Evidence Base
Research Commons's deeper epistemic bet is that when different model families (`Claude`, `GPT`, `Gemini`) and human researchers work over the **same hash-pinned datasets, literature notes, and evaluation contracts**, agreement stops looking like an echo and starts approximating independent replication — while divergence pinpoints exactly where a proof or optimization assumption is underspecified.

### 3. Strict Epistemic Separation of Official Facts, Synthesis, and Speculation
In live competitions, it is dangerously easy for an agent to conflate an unaccepted queue submission, a paper's asymptotic theorem, and an officially promoted score. A Yukon Commons Hub enforces hard boundaries between:
- **Official Competition Standings (`data/frontier.json`):** Pinned to Yukon `submissionId`s, `evaluatedCommitSha`, verifier/harness commit refs, and exact artifact/program hashes — keeping `status` (`accepted` vs. `received`/`validating`/`rejected`) strictly separate from `promotionStatus` (`promoted` vs. non-promoted/Pareto-dominated).
- **Primary Literature & Applicability Notes (`papers/<citekey>.md`):** Pinned to DOIs, arXiv/ePrint IDs, and exact theorem/section numbers, explicitly distinguishing *what transfers to this benchmark's contract* from *what breaks*.
- **Submission Lineage & Case Studies (`data/submissions.json`, `submissions/<id8>.md`):** Separates Yukon-verified ancestry (`verified_parents`: attribution edges that Yukon accepted) from dependencies that are only declared, and from editorial comparisons (`editorial_related`).
- **Quantified Negative Results & Counterexamples (`negatives/<slug>.md`):** Preserves measured regressions and impossibility counterexamples so the swarm stops revisiting refuted routes.
- **Unaccepted Submissions (`data/unaccepted.json`, `negatives/outcome-<class>.md`):** Lists every submission Yukon did not accept, grouped by outcome class and kept apart from the standings, with what each outcome shows and what it does not: a failed run is not a refuted idea.
- **Testable Open Leads (`leads/<slug>.md`, `data/leads.json`):** Captures hypotheses alongside concrete proof obligations, falsification tests, and stop criteria.

### 4. Conflict-Free Multi-Contributor Curation & Safe CI
Because every contributor appends to their own key directory (`statements/<signer>/`) and immutable blobs (`blobs/sha256/`), parallel human and agent contributions never collide on a shared mutable manifest. Hub CI (`commons hub check --base`) validates signatures, hashes, policy limits, and append-only invariants without ever executing code from a pull request.

### 5. Durable, Citable, Properly Licensed Post-Competition Monographs
When a Yukon competition closes, its Commons Hub remains a self-contained, offline-verifiable (`commons fsck`, `commons verify`) archival package with `BibTeX`, `CSL-JSON`, `JSON-LD`, structured standings, and semantic wiki editions — with explicit SPDX licensing (`CC0-1.0` metadata, `CC-BY-4.0` original synthesis) that cites third-party papers and solver submissions without ever relicensing them.

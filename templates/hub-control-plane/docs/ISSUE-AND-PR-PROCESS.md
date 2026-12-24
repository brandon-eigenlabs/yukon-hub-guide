# Issue and Pull Request Process (`rc-store/1`)

This hub enforces Research Commons's append-only content-addressed contract (`rc-store/1`) alongside strict separation between **data commits** and **control-plane commits**.

Most contributions need no key: open an issue (§0). Signed data pull requests (§2) are the advanced route. The **Contribute back** section of this repository's `README.md` says what already reaches the hub at each capture, how contributions are credited, and how soon the curator replies.

## 0. Issues (No Key Needed)

Open an issue on this repository and choose **Report a finding**. Use it for a dead end you measured, a lead you tested (whichever way it went), why a run failed, or a correction unrelated to credit. If a page exposes a credential or other sensitive material, report only the page or row and field. Never repeat the value. For a non-credit exposure, choose **Sensitive material** and give the location in the issue. Enter `N/A` for the command and any other required field that does not apply.

For research findings, include the following.

1. the hub tag you read (`wiki-NNN`) and the page it concerns, or a proposed new path such as `negatives/<slug>.md`;
2. the Yukon challenge and track, full submission UUIDs, the evaluated commit, and any paper DOI or arXiv/ePrint ID;
3. the exact command, the baseline and the measured result, with integers above `2^53 - 1` as decimal strings;
4. how to credit you if an edition uses it: your GitHub handle, another name, or none;
5. the licence you grant for your text. The form fills in `CC-BY-4.0` for prose and `CC0-1.0` for data; change it if you want other terms. Without a grant, the curator may state the facts in the hub's words and link your issue, but copies none of your prose.

Never paste tokens, credentials, private paths, private logs or third-party full text.

### Credit changes

To correct or remove a credit, open a pull request against the affected Hub’s store branch. Add a short note under **Contribute back** in the store README. Give the edition, full submission ID, field and requested change. Use public evidence only. Approved changes appear in a later edition. Signed history stays intact. Keep personal details and logs out of the PR.

This README-only proposal needs no signing key. Follow §3 and leave signed data and generated files alone. The curator verifies the request against the public record, checks open and decided PRs at capture and before signing, and records the decision. An approved request changes the next unsigned edition. The curator can close the request without merging the note. Check the edition linked from the PR.

## 1. Data Surface vs. Control Plane (H-31 / H-32 / H-33)

Every push and every pull request to the store branch (`next` or `main`) MUST touch **exclusively one** surface. The check judges a push as one change, so a data commit and a `README.md` commit pushed together are refused even though each commit is clean: push them separately.

| Surface | Allowed Paths | Gate Behavior (`commons hub check --base`) |
|---|---|---|
| **Data surface** | `blobs/sha256/<64-hex>`, `statements/<signer>/<64-hex>` | Validated object-by-object under `hub-policy.json` from the **base** commit (H-12). Existing files may never be edited or deleted (H-30, except `not_served` takedowns). CI also fails on `unreferenced`, `FORK`, `detached`, or `denied`/`unknown` `rc/2` actors. |
| **Control plane** | `hub-policy.json`, `rc-store`, `README.md`, `LICENSE`, `CONTRIBUTING.md`, `docs/`, `.github/`, `.gitignore`, `.gitattributes` | Pure control-plane PRs pass `hub-check` with an H-33 maintainer-review notice (`control-plane change: needs maintainer review`). |
| **Mixed / Other** | Any push or PR mixing data + control-plane paths, or adding unapproved paths | **Refused** with exit `1` under H-31 / H-32 (`outside the data surface`). |

Human-readable Markdown projections live exclusively on the separate orphan **`wiki`** branch, never on the store branch.

## 2. Contributing New Signed Data

Open an issue first (§0): it tells you whether a page would be taken before you sign anything.

1. Use a dedicated operational signing key stored **outside** all Git repositories (`chmod 700 ~/.commons-keys && commons key new --out ~/.commons-keys/<name>.key`). Never commit private keys.
2. Include explicit `--type`, `--media-type`, SPDX `--licence` and `--availability` on every `authored` statement. Declare a licence, never `NOASSERTION`, and the availability `{"obtainable":true,"redistribution":"permitted"}`: the hub publishes a file as you signed it only under declared terms. Use this hub's licence if its owner has confirmed one (see `README.md`); if you hold the rights to what you contribute and choose other terms, say so in the pull request.
3. Strip secrets, private paths, and raw private traces before publishing. Cite third-party papers and Yukon submissions by identifier/commit without relicensing them.
4. Commit **only** `blobs/` and `statements/`.
5. Verify locally before opening a PR, against this repository's store branch as it is now (`upstream` here; in a clone of your fork, `origin` is the fork), with this hub's CI gate run by hand. `hub_gate` is defined in the guide's [collaborator workflow](https://github.com/brandon-eigenlabs/yukon-hub-guide/blob/main/docs/06-collaborator-workflow.md#step-4-commit-data-only-h-32-verify-locally-and-push-with-plain-git-push):
   ```bash
   commons fsck
   git fetch upstream next && hub_gate upstream/next
   ```
   It returns `0` only when `commons hub check` exits `0` and no object carries an `unreferenced`, `FORK` or `detached` label or a `denied` or `unknown` `rc/2` actor.
6. On a public repository GitHub does not start the pull-request check unless the repository's Actions policy allows `pull_request_target`; the run then shows a startup failure and nothing has been checked. A maintainer fetches the store branch and runs the same gate, `hub_gate origin/<store-branch>`, on the PR head before merging, and the push check runs after the merge.

## 3. Submitting Control-Plane Changes

1. Put policy, workflow, template, and `README.md` edits in their own commit/PR with zero changes under `blobs/` or `statements/`.
2. Pin `TOOL_REF` (`research-common/research-commons`) and every GitHub Action by full 40-character commit SHA.
3. Keep `hub-policy.json` `limits.blob_bytes` explicitly bounded well below GitHub's 100 MiB file limit.
4. Never replace `pull_request_target` with `pull_request` (a pull request that edits `.github/` would choose its own check) or allow force-push fallback to Audit mode (no `--base`). Keep force-pushes blocked on the store branch.

## 4. After an Issue or a Merge

1. The curator replies within the time that `README.md` gives. Each issue and pull request ends one of three ways: taken into an edition, linked as a reported result, or not taken, with the reason.
2. Merging a data pull request adds your signed blobs and statements to the store, where any reader can inspect them. It does not change an edition or the `wiki` branch. Only a later edition can use them: as they are, under your signature alone, or in a page in the hub's words. The hub never signs its own `authored` statement for your bytes.
3. An edition that uses your contribution names you where it uses it, as you asked, and links your issue or pull request. Its `COMMONS.md` lists it under **Contribute back**, with your signer ID if you signed it: your signed statement is the credit that stays with your bytes. We credit a diagnosis you report as requested, separately from the public submitter and coauthors of the run.
4. A merged statement cannot be removed from the store, and a signed edition cannot be edited. To correct your own contribution, sign a superseding `authored` statement or a `retracts` statement, and open a new pull request.

# Issue and Pull Request Process (`rc-store/1`)

This hub enforces Research Commons's append-only content-addressed contract (`rc-store/1`) alongside strict separation between **data commits** and **control-plane commits**.

## 1. Data Surface vs. Control Plane (H-31 / H-32 / H-33)

Every push and every pull request to the store branch (`next` or `main`) MUST touch **exclusively one** surface. The check judges a push as one change, so a data commit and a `README.md` commit pushed together are refused even though each commit is clean: push them separately.

| Surface | Allowed Paths | Gate Behavior (`commons hub check --base`) |
|---|---|---|
| **Data surface** | `blobs/sha256/<64-hex>`, `statements/<signer>/<64-hex>` | Validated object-by-object under `hub-policy.json` from the **base** commit (H-12). Existing files may never be edited or deleted (H-30, except `not_served` takedowns). CI also fails on `unreferenced`, `FORK`, `detached`, or `denied`/`unknown` `rc/2` actors. |
| **Control plane** | `hub-policy.json`, `rc-store`, `README.md`, `LICENSE`, `CONTRIBUTING.md`, `docs/`, `.github/`, `.gitignore`, `.gitattributes` | Pure control-plane PRs pass `hub-check` with an H-33 maintainer-review notice (`control-plane change: needs maintainer review`). |
| **Mixed / Other** | Any push or PR mixing data + control-plane paths, or adding unapproved paths | **Refused** with exit `1` under H-31 / H-32 (`outside the data surface`). |

Human-readable Markdown projections live exclusively on the separate orphan **`wiki`** branch, never on the store branch.

## 2. Contributing New Signed Data

1. Use a dedicated operational signing key stored **outside** all Git repositories (`chmod 700 ~/.commons-keys && commons key new --out ~/.commons-keys/<name>.key`). Never commit private keys.
2. Include explicit `--type`, `--media-type`, SPDX `--licence` and `--availability` on every `authored` statement. Use the licence and redistribution terms this hub's owner has confirmed (see `README.md`); if you hold the rights to what you contribute and choose other terms, say so in the pull request.
3. Strip secrets, private paths, and raw private traces before publishing. Cite third-party papers and Yukon submissions by identifier/commit without relicensing them.
4. Commit **only** `blobs/` and `statements/`.
5. Verify locally before opening a PR:
   ```bash
   commons fsck
   commons hub check --base origin/next
   ```
6. On a public repository GitHub does not start the pull-request check unless the repository's Actions policy allows `pull_request_target`; the run then shows a startup failure and nothing has been checked. A maintainer runs the same `commons hub check --base origin/<store-branch>` on the PR head before merging, and the push check runs after the merge.

## 3. Submitting Control-Plane Changes

1. Put policy, workflow, template, and `README.md` edits in their own commit/PR with zero changes under `blobs/` or `statements/`.
2. Pin `TOOL_REF` (`research-common/research-commons`) and every GitHub Action by full 40-character commit SHA.
3. Keep `hub-policy.json` `limits.blob_bytes` explicitly bounded well below GitHub's 100 MiB file limit.
4. Never replace `pull_request_target` with `pull_request` (a pull request that edits `.github/` would choose its own check) or allow force-push fallback to Audit mode (no `--base`). Keep force-pushes blocked on the store branch.

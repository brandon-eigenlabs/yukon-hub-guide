## Change Surface (Check Exactly One — H-32)

- [ ] **Data surface only** (`blobs/sha256/*` and `statements/*/*` only)
- [ ] **Control plane only** (`README.md`, `hub-policy.json`, `.github/`, `docs/`, etc. — zero data paths)

## Summary

- Affected edition / collection ID:
- Source Yukon challenge / track / snapshot timestamp (UTC):
- For a data PR: suggested wiki path (e.g. `negatives/<slug>.md`):
- New blob digest(s) (`sha256:…`):
- Related Yukon submission UUIDs:
- Licence you grant, if not the one this hub's `README.md` names:
- How to credit you if an edition uses it (GitHub handle, another name, or none):
- Your signer ID, from `commons key show <your key file>` (public; an edition lists it with your credit):

## Verification Checklist

### For Data Surface PRs
- [ ] Private signing key lives outside all Git repositories (`~/.commons-keys/`).
- [ ] Every new `authored` statement explicitly declares `--type`, `--media-type`, an SPDX `--licence` other than `NOASSERTION` (this hub's own, if its `README.md` names one), and `--availability '{"obtainable":true,"redistribution":"permitted"}'`: the hub publishes a file as you signed it only under declared terms.
- [ ] No secrets, private local paths, or unattributed third-party full texts are included.
- [ ] `commons fsck` passes cleanly.
- [ ] `commons hub check --base upstream/<store-branch>` (this repository's branch; in a clone of your fork, `origin` is the fork) exits `0` with zero `unreferenced`, `FORK`, or `detached` labels.
- [ ] Exact integer/rational metrics above `2^53 - 1` are serialized as decimal strings.

### For Control Plane PRs
- [ ] Zero changes under `blobs/` or `statements/`.
- [ ] All GitHub Actions and `TOOL_REF` remain pinned by 40-character commit SHA.
- [ ] `hub-policy.json` retains explicit `limits.blob_bytes` (<= 100 MiB) and fail-closed checks.
- [ ] `commons hub check --base origin/<store-branch>` exits `0` with only expected H-33 control-plane paths.

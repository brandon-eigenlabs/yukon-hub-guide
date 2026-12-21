# 04 — Signing Keys & `rc/2` Identity Architecture

This guide answers two foundational operational questions for running multiple Yukon Commons Hubs:

1. **Should multiple hubs share one bare signing key?** — **No.**
2. **Can one identity assign specific operational keys to specific hubs and purposes?** — **Yes**, using the frozen `rc/2` Fixed-Root Identity Profile (`fixed-root-v1`, active in `commons 1.0.0-rc.1`).

Checked against `commons` at `9acf9885ec22147fa160745b83bc6400daf23ac4` (`next`, 2026-12-17): the commands and flags below exist there, and the Tier 1 path was run end to end. The Tier 2 ceremony was not re-run on that commit.

**Where identities stand upstream.** `fixed-root-v1` is the only profile the tool can write today, and it has no recovery: if the root key is lost or stolen, the identity is lost with it. A second profile, `recoverable-root-v1`, can already be read by the tool but not yet written (the writer is an open upstream pull request, [`#312`](https://github.com/research-common/research-commons/pull/312)). Upstream's design note places it in `1.0.0-rc.2`. All six Yukon hubs are Tier 1 today: each collection has one bare-key controller under `any_one`. Before moving an official hub to Tier 2, check whether the recoverable profile has shipped, because a collection's controllers are fixed at `genesis` (`L-21`).

---

## 1. Why Multiple Hubs Must NEVER Share One Bare Signing Key

In `rc-store/1`, **each signing key has a single, global, hash-chained append-only statement log (`seq: 0, 1, 2, …`, each signing `prev`)**, *not* a per-hub log. Sharing one bare `rc-key/0` signing key across multiple hubs or concurrent agent sessions creates three severe failure modes:

1. **Immediate Log `FORK`s Across Clones & Sessions (`H-25`, `C-core-127`):**
   Every hub clone is its own working store. If Session A signs `seq: 0..49` in Hub A and Session B signs `seq: 0..45` in Hub B with the same bare key, both start at `seq: 0` (or diverge from the same tip). Each hub looks quiet in isolation, but the moment any reader `commons pull`s both hubs into one local store, the key shows an open **`FORK`**. Worse, under the **sibling rule (`C-core-143a/b`)**, any future `revoke_key` or `rotate_key` signed on one branch cuts every unmerged statement on the other branch.
2. **`detached` Logs (`H-24`) vs. Cross-Hub History Leakage (`H-29`):**
   Even if you serialize all signing through one central store (`seq: 0..49` for Hub A, `seq: 50..95` for Hub B):
   - Pushing only statements `50..95` into Hub B leaves `seq: 50`'s `prev` (`seq: 49`) missing, so Hub B labels your statements **`detached: waiting for …` (`H-24`)** — where key events and `rc/2` delegate-inception chains cannot resolve.
   - Pushing `0..95` into Hub B so the log chains cleanly dumps all of Hub A's statement metadata into Hub B as **`unavailable (not held locally)` (`H-29`)**. This is why `COMMONS-TEMPLATE.md` requires *one key per audience/scope*.
3. **Blast Radius & Post-Revocation `contested` Lockout (`KNOWN-LIMITS L-23`):**
   If a shared bare key leaks in one agent session, revoking it disrupts every hub it controls. Moreover, for a bare controller key, a thief holding the revoked key can still sign an edition over any historical edition where that key was a controller, turning the collection **`contested`** (`verify` exit `3`) for every reader (`DESIGN-notes-claims-model.md` §4.1, `L-23`).

**Rule:** Every hub — and every independent agent writer session — gets its **own fresh operational key** stored outside all Git repositories (`~/.commons-keys/<name>.key`, mode `0600` in a `0700` directory).

The same reasoning forbids two smaller habits. Do not sign with one key in two copies of the same hub (a rehearsal copy, a second clone, a restored backup): both copies start from the same sequence number and the key's log forks. And do not undo a signing run by deleting statement files and signing again, which reuses the same numbers. See [`03-hub-standard.md` §7.2](03-hub-standard.md#72-sign-once-in-the-real-store).

---

## 2. Two-Tier Signing Standard

To keep autonomous agent runs frictionless while giving long-lived or organization-curated hubs full cryptographic delegation, Yukon hubs follow a **two-tier standard**:

| Tier | When to Use | Signing Setup | Compromise / Rotation Behavior |
|---|---|---|---|
| **Tier 1: Isolated Per-Hub Bare Key (`rc/1`)** | Unattended single-session agent runs, experimental hubs, solo scratch collections where no cold root is available | Fresh Ed25519 key at `~/.commons-keys/<hub-slug>.key`; collection `genesis` lists that single bare key under `rule: {"any_one": true}` | Key loss or leak ends that single hub's collection cleanly; recovery is a successor collection (`forked_from`, documented in `COMMONS.md` R13). Zero impact on sibling hubs. |
| **Tier 2: Shared `rc/2` Fixed-Root Identity (`fixed-root-v1`)** | Official EigenLabs / Yukon hubs, multi-hub operators, multi-agent teams, or any hub requiring role separation & surgical revocation | One cold/hardware root key `R` → stable public identity **`I`**; `R` issues per-hub, per-purpose **`identity_grant`** statements to fresh operational delegate keys `K_hub` | Compromised or retired worker key `K_hub` is cut surgically via `commons identity cut --last-good <id>`. Approved history stays valid; post-cut editions are `unauthorized` (never `contested`, solving `L-23`); sibling hubs under `I` are untouched. |

> **Important `KNOWN-LIMITS L-21` Warning:** A collection created with bare-key `rc/1` controllers **cannot** be migrated to `rc/2` identity control later via the CLI. If a hub is intended to be curated long-term under an identity `I`, create its `genesis` as an `rc/2` typed-controller collection **from day one**.

---

## 3. Tier 1 Quickstart (Isolated Per-Hub Bare Key)

```bash
mkdir -p ~/.commons-keys && chmod 700 ~/.commons-keys
commons key new --out ~/.commons-keys/<challenge-slug>-hub.key
commons key show ~/.commons-keys/<challenge-slug>-hub.key
```

Pass `--key ~/.commons-keys/<challenge-slug>-hub.key` or export `COMMONS_KEY` when publishing.

Custody rules for a hub key:

- **Never generate or keep a key inside a Git checkout or a hub directory** ([`#319`](https://github.com/research-common/research-commons/issues/319)). On the pinned commit `key new` warns when the path is inside a checkout or a store, and writes the key anyway. The hub template's `.gitignore` ignores `*.key`, which protects a hub clone but not any other repository.
- **One place for keys.** Use `~/.commons-keys/` on every machine. Keys for Yukon hubs have ended up in three different directories on one machine, which makes "which key signs this hub" a search. Write the signer ID (`ed25519:<64-hex>`, public) and the key file's path, never its contents, in the hub's `HANDOFF.md`.
- **Back the key up once, somewhere other than this machine**, readable only by the hub owner. A bare key cannot be recovered. If the file is lost, nothing can sign as that key again and the hub's collection can take no further editions; the way forward is then a new collection that names the old one (`forked_from`, recorded in `COMMONS.md` under R13).
- **Scratch keys are for scratch stores.** A key made to test a command belongs in a temporary directory with the temporary store, and is deleted with it. Never point a test at a hub's real key.
- **Never print a key file.** `commons key show` prints the signer ID, which is all anyone needs.

---

## 4. Tier 2 Architecture: One Identity (`I`), Scoped Per-Purpose Delegate Keys (`K_i`)

Under `rc/2` `fixed-root-v1` ([`DESIGN-notes-fixed-root-identity.md`](https://github.com/research-common/research-commons/blob/next/docs/DESIGN-notes-fixed-root-identity.md)), one administrative root key **`R`** establishes one public identity **`I`** and delegates explicitly scoped authority to operational worker keys.

### 4.1 Purpose & Target Scoping Matrix (`identity_grant`)

Every `identity_grant` binds `{key: K, inception: D}` (`D` = `K`'s `seq: 0` statement ID) to a sorted list of 1–64 permissions scoped along **both operation (`kind`) and target IDs**:

| Operational Role | Allowed `kind`s | Allowed `targets` | Extra Required Fields / Notes |
|---|---|---|---|
| **Per-hub edition curator** | `edition`, `withdraw_approval` | `{"resources": ["<genesis-id>", ...]}` | **No `any_resource` wildcard exists.** A key granted `edition` for Hub A is cryptographically `denied` on Hub B. |
| **Content / capture agent** | `authored`, `observed` | `{"any_content": true}` or `{"contents": ["sha256:...", ...]}` | Mandatory `amend`: `false` (append-only), `"own"` (may only amend `K`'s own prior claims for `I`), or `true` (identity-wide editor across keys/grants within `targets`). |
| **Mirror / storage worker** | `holds` | `{"any_content": true}` or `{"contents": ["sha256:...", ...]}` | Grants hosting declarations as `I` without authoring or edition rights. |
| **Verification / audit bot** | `reproduced`, `corroborates`, `refutes`, `retracts` | `{"any_statement": true}` or `{"statements": ["<stmt-id>", ...]}` | E.g., a Lean-4 replay bot granted *only* `reproduced` + `refutes` cannot author claims or approve editions. |
| **Task participant / judge** | `intent`, `progress`, `withdraw`, `submit`, `decide` | `{"tasks": ["<task-id>", ...]}` | **No `any_task` wildcard.** `decide` only counts when `I` is the task edition's `beneficiary`. |
| **Timestamping worker** | `anchors` | *(no `targets` field)* | Timestamps only `K`'s own key log via OpenTimestamps. |

### 4.2 Root Custody & Two Non-Negotiable `rc/2` Invariants

1. **`R` is strictly administrative — NEVER sign an ordinary statement with `R`.**
   One `authored`, `holds`, or `genesis` statement signed by `R` on `I`'s lineage puts unsupported root state in `R`'s log and makes **every act of `I` (including historical ones) read `unknown`**. `commons` writers refuse ordinary statements by `R` in any store holding `I`'s inception; enforce this operationally by keeping `R` on an offline machine or a **Ledger** (`commons key sign --ledger`) and using `R` *only* for `identity new`, `identity grant`, and `identity cut`.
2. **Always include a second independent controller subject on collection `genesis` (R13):**
   Because a compromise of `R` itself is total and retroactive for `I`, a collection controlled solely by `{"identity": "<I>"}` cannot survive root compromise. Always list a second independent subject (a second identity or a cold backup key on a separate device/seed):
   - `rule: {"any_one": true}` gives **recovery** (if `R` is compromised and revoked, the cold second subject can publish an edition migrating controllers to a new identity `I_2`).
   - `rule: {"k_of_n": {"k": 2}}` (best: 2-of-3 with one cold subject) gives **theft prevention** as well as recovery.

### 4.3 End-to-End Tier 2 Setup Ceremony (With the `genesis`-as-`seq: 0` Pattern)

#### Step A — Create the Organization Identity `I` Once (Offline / Root Store)
In a dedicated root admin store (`~/.commons-root-store`), generate a fresh root key `R` (or use a Ledger Ethereum app account via `--prepare` / `key sign --ledger`):

```bash
mkdir -p ~/.commons-keys && chmod 700 ~/.commons-keys
commons key new --out ~/.commons-keys/org-root.key
commons init ~/.commons-root-store
commons identity new --store ~/.commons-root-store --key ~/.commons-keys/org-root.key --json
# Record: IDENTITY_ID=<64-hex> and ROOT_SIGNER=ed25519:<64-hex>
```

#### Step B — Per Hub: Create Fresh Worker Key `K_hub` & Publish `rc/2` Collection `genesis` as `seq: 0`
Remember two wire rules verified against `cmd_publish.go`:
- `genesis` and `describes` are **raw-key** statements (never pass `--as`).
- Never put `"x_identity_v1"` inside a `--draft` JSON file (`markerOnRC1` refuses it) — `commons publish` automatically writes `rc/2` with `crit: ["x_identity_v1"]` and `body.x_identity_v1: {}` whenever `genesis.body.controllers` uses typed subjects!
- Sort `controllers` canonically by JCS text (`{"identity":"..."}` sorts before `{"key":"..."}`).

Inside the new hub checkout (`WORK` is the hub's durable workspace, see [`05-translation-pipeline.md` Prerequisite 4](05-translation-pipeline.md#prerequisites)):
```bash
WORK=~/yukon-hubs/<challenge-slug>/work
commons key new --out ~/.commons-keys/<hub-slug>-worker.key
WORKER_SIGNER=$(commons key show ~/.commons-keys/<hub-slug>-worker.key | awk '/^signer:/{print $2}')

cat > "$WORK/genesis.json" <<EOF
{
  "kind": "genesis",
  "body": {
    "type": "collection",
    "name": "<Challenge Title> Commons Hub",
    "controllers": [
      {"identity": "${IDENTITY_ID}"},
      {"key": "${COLD_RECOVERY_KEY_SIGNER}"}
    ],
    "rule": {"any_one": true}
  }
}
EOF

# Sign raw (no --as). This is K_hub's seq: 0 statement!
commons publish --draft "$WORK/genesis.json" --key ~/.commons-keys/<hub-slug>-worker.key --json | tee "$WORK/genesis.receipt.json"
# Record: GENESIS_ID=<64-hex>  (this is BOTH the collection resource ID AND K_hub's delegate inception!)
```

#### Step C — Issue Scoped `identity_grant` for `K_hub` (Direct or Air-Gapped `--prepare` / `--complete`)
Because `GENESIS_ID` is `K_hub`'s `seq: 0` line, `R` can issue **one** scoped grant authorizing `K_hub` to publish blobs (`amend: "own"`), declare `holds`, and approve `edition`s **only for `<GENESIS_ID>`**:

*Option 1 — Direct root signing (warm offline admin store):*
```bash
# Pull K_hub's genesis line into ~/.commons-root-store (or pass --delegate-inception directly)
commons identity grant \
  --store ~/.commons-root-store \
  --key ~/.commons-keys/org-root.key \
  --identity "${IDENTITY_ID}" \
  --delegate "${WORKER_SIGNER}" \
  --delegate-inception "${GENESIS_ID}" \
  --permissions "[
    {\"kind\":\"authored\",\"targets\":{\"any_content\":true},\"amend\":\"own\"},
    {\"kind\":\"holds\",\"targets\":{\"any_content\":true}},
    {\"kind\":\"edition\",\"targets\":{\"resources\":[\"${GENESIS_ID}\"]}},
    {\"kind\":\"withdraw_approval\",\"targets\":{\"resources\":[\"${GENESIS_ID}\"]}}
  ]" --json
# Record: GRANT_ID=<64-hex>
```

*Option 2 — External / Hardware Ledger signing (`--prepare` → `key sign` → `--complete`):*
```bash
# 1. On the hub/staging machine (no root key present):
commons identity grant \
  --store ~/.commons-root-store \
  --prepare "$WORK/grant.pkg.json" \
  --signer "${ROOT_SIGNER}" \
  --identity "${IDENTITY_ID}" \
  --delegate "${WORKER_SIGNER}" \
  --delegate-inception "${GENESIS_ID}" \
  --permissions "[...]" --json
# Note the printed pae_sha256!

# 2. On the air-gapped signing machine or Ledger host:
commons package show "$WORK/grant.pkg.json" --expect-pae-sha256 "<pae_sha256>"
commons key sign --package "$WORK/grant.pkg.json" --key ~/.commons-keys/org-root.key --out "$WORK/grant.sig"
# Or with Ledger Ethereum app:
# commons key sign --package "$WORK/grant.pkg.json" --ledger --ledger-path "m/44'/60'/0'/0/0" --out "$WORK/grant.sig"

# 3. Back on the admin store:
commons identity grant --store ~/.commons-root-store --complete "$WORK/grant.pkg.json" --signature "$WORK/grant.sig" --json
```

#### Step D — Replicate `R`'s Administrative Log Into the Hub & Publish as `I`
Because `R` signs *only* tiny administrative lines (`identity_inception`, `identity_grant`, `identity_cut`, ~300–700 B each, referencing zero blobs), pulling `~/.commons-root-store` into each hub you curate (`commons pull ~/.commons-root-store` inside the hub checkout) copies `statements/<R-dir>/*` cleanly with **zero `unavailable` blob warnings** and lets `commons hub check` (`H-36a`) and offline readers immediately verify `actor: eligible`.

From then on, `K_hub` publishes autonomously inside that hub:
```bash
export COMMONS_KEY=~/.commons-keys/<hub-slug>-worker.key

# The rc/2 authored statement acts for IDENTITY_ID under GRANT_ID.
# The automatic rc/1 holds statement is K_hub's own statement of possession.
commons publish --kind authored \
  --as "${IDENTITY_ID}" --grant "${GRANT_ID}" \
  --content staging/COMMONS.md --type report --media-type text/markdown \
  --licence "<licence the hub owner confirmed>" \
  --availability '{"obtainable":true,"redistribution":"<permitted|restricted>"}' \
  --description "COMMONS.md · Integration contract"

# Describes edges are raw-key statements by K_hub (omit --as and --grant):
commons publish --draft drafts/describes/001-commons.json

# Collection editions act for IDENTITY_ID under GRANT_ID:
commons publish --draft drafts/edition.json --as "${IDENTITY_ID}" --grant "${GRANT_ID}"
```

*(Note: If you ever prepare an external signing package for `authored` via `--prepare`, pass `--no-holds` because a signing package holds one statement, then sign `holds` separately.)*

#### Step E — Surgical Revocation / Agent Key Rotation (`identity_cut`)
When an agent session finishes or if `K_hub` is leaked, cut its grant at the last verified statement ID `LAST_GOOD_ID` (or `none` to invalidate everything under that grant):

```bash
commons identity cut \
  --store ~/.commons-root-store \
  --key ~/.commons-keys/org-root.key \
  --identity "${IDENTITY_ID}" \
  --grant "${GRANT_ID}" \
  --last-good "${LAST_GOOD_ID}" \
  --reason cessation_of_operation --json
```

Pull the updated `statements/<R-dir>/*` into the hub and push. Every edition up to `LAST_GOOD_ID` remains `authorized`, any line signed after `LAST_GOOD_ID` is cleanly `unauthorized` (never `contested`), and all other hubs' delegate keys under `I` continue unaffected.

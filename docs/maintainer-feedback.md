# How to use feedback in the next edition

A solver reported a timeout after a local correctness check. Should a solver abandon that approach? The [report](https://github.com/brandon-eigenlabs/mlxfast-commons-hub/issues/1) said timing never started. The [published correction](https://github.com/brandon-eigenlabs/mlxfast-commons-hub/blob/a338486cfd68165cd290b2ad6e589bd04bc7e909/negatives/reported-m4max-quiescence.md) identifies the environment, the failed prerequisite and what a retry would establish. The machine had to be idle before timing could begin (`QUIESCENCE`). The label `not_run` means the timed test never started. A solver can retry on an idle machine without treating the timeout as evidence about speed.

Use this process before a new build and when deciding what to change in the Guide. Keep one [private record](../templates/edition-review.md.tmpl) per Hub and proposed edition. The record is working evidence. Keep it outside staging, drafts, the store, the wiki and any public review packet.

The example pairs [edition-012](https://github.com/brandon-eigenlabs/mlxfast-commons-hub/tree/edition-012) with [wiki-012](https://github.com/brandon-eigenlabs/mlxfast-commons-hub/tree/wiki-012). To check the page, use a complete clone of that Hub with both tags and the Guide checkout at `c88a4d77fef207ca41cd7be4f46cb66938240de7`. Follow the [audit procedure](05-translation-pipeline.md#step-5--render--verify-the-wiki-branch) with that Guide's Commons build. From the Guide directory, set `HUB` to the clone's absolute path and run this read-only check.

```sh
python3 scripts/verify_hub_and_wiki.py --store "$HUB" \
  --pin 84d44407815b91d1bd3fa2bafc72e12703631e6a51e8191c32f8cb047c587b84 \
  --wiki-git-ref wiki-012
```

The check should select edition `3f700f6fc856407acbdcb0654115682d7253713add0e3892796b0d9fad79db63` and inventory `sha256:e3332b44cf401abd895d194390454058a360568a8600d94fea51c3d7e33cafd4`. Add `--json` to inspect these fields. Expect `edition.files` to be 99 and the wiki to contain 100 files including `inventory.json`. The correction is at wiki commit `a338486cfd68165cd290b2ad6e589bd04bc7e909`. This example passed with zero findings and `strict_history` set to `false`. In that mode findings confined to replaced or unselected history do not fail the audit. The selected edition and its wiki must still pass. If the selected values differ, stop and reconcile the checkout and approval before using the example.

The pin selects the approval. The tags serve as locators. For an older edition this build reads the approval's signed list and cannot report individual member rule outcomes. An audit checks the files against the selected inventory. It cannot establish how the hardware behaved.

## Before a new build

**Recover first.** Inspect the handoff, signing log, receipts, local commits, remote store and wiki heads, both tags and CI. Check for a partial push even when no tag exists. If signing or publication may have begun for the proposed edition, stop new work. This includes a fully signed edition that was never pushed. Use the [recovery instructions](05-translation-pipeline.md#when-something-goes-wrong) from the original Guide revision. Reconcile the exact edition and resume only the unfinished steps. Never regenerate those drafts or switch their tools. Defer Guide changes to a later edition.

For a first Hub, review the challenge scope, environment, owner’s terms, controller choice and public control files before creating the collection. Review the actual unsigned reading tree separately after verifying genesis. A confirmed genesis alone does not mean the edition has been signed. If any signing step is uncertain, inspect the receipts and the store before proceeding. See [Step 3](05-translation-pipeline.md#step-3--initialize-the-clean-store-branch--collection-genesis-edition-001-only) for the one-time operation.

1. **Identify the revisions.** Record the last Guide revision assessed, the latest published Guide commit on `main`, the Guide build scripts actually used, and the Commons commit in the Hub's CI. These can differ. Use the canonical [Guide repository](https://github.com/brandon-eigenlabs/yukon-hub-guide) and a separate clean checkout. Compare full commit IDs. For a first assessment or a missing baseline, read the applicable guidance in full. Investigate a diverged history before treating one revision as a successor.
2. **Check what changed.** Read the changes to maintainer instructions, the skill, standard, workflow, schemas, scripts and templates. Compare them with what the Hub actually runs, including custom generators and copied workflows. A new template cannot update an existing Hub by itself. Check the release notes and actual commits as described [below](#when-commons-changes).
3. **Make a decision per relevant change.** Record what to adopt, what needs adaptation, what to defer and what falls outside this Hub's scope. Give a reason, an owner and a test or revisit condition. An unresolved requirement affecting correctness, consent, privacy, signing or verification blocks the affected release. Leave official protocol constraints and owner decisions in force. A useful recommendation for a family Hub may be irrelevant to a single track.
4. **Test the choice.** Try changed tools in a disposable workspace without production keys. Keep the existing inputs for comparison. Check the intended improvement and an unchanged case. Review each proposed change against the exact candidate. Keep control changes and signed data in separate pushes, even when both follow from one report.
5. **Check again before signing.** Re-read the Guide head, upstream release list, feedback and live sources. If something moved, assess that change, update the record and re-review changed material. If the answer cannot be checked, record the gap and hold affected work. Public reproduction instructions should identify the exact builder and Commons commits, including any local adaptations. A moving branch cannot reproduce a past edition.

### Check the capture, even when the headline is unchanged

**Use this check only before signing begins.** If an edition is already in progress and a new capture differs, record the change privately for the next edition and return to [recovery](05-translation-pipeline.md#when-something-goes-wrong). Keep every remaining draft and the original tools intact.

Compare complete listings for the same track and environment. Keep both in a private directory, save each successful read to a distinct file and check that the CLI returned all pages. Never overwrite the original capture. Follow [Step 1](05-translation-pipeline.md#step-1--extract-yukon-competition-ground-truth-read-only) and use `yukon submissions <setter>/<challenge>/<track> --all --json` for a track. For the single-track CLI shape with exactly `benchmark` and `submissions`, use the [read-only comparison](../scripts/compare_captures.py) from the Guide checkout.

```sh
python3 scripts/compare_captures.py -- "$BEFORE" "$AFTER"
```

Keep the literal `--`. Set the variables to absolute paths for two distinct regular files. Each benchmark has nonempty strings `id`, `name` and `status`. Each row in the submissions array has a unique `id`, the matching `benchmarkId` and a `status`, also nonempty strings. These fields use no leading or trailing whitespace. Duplicate fields are errors. The helper accepts up to 64 nested JSON containers, counting the root object as one. This local comparison limit is independent of Yukon and Commons. Use bounded local exports that fit in memory.

Supply the earlier listing first. Reversing the files exchanges the added and removed counts. Interpret 0 or 1 only with a complete JSON result and a successful invocation of the comparison tool. An interpreter error can also exit with 1. Treat missing, truncated or inconsistent output as an error. If the shell stops on nonzero exits, run the command in an explicit conditional and retain its status. Do not combine changes and errors into a single retry path.

| Exit | Meaning | Action |
|---|---|---|
| 0 | The two supplied listings compare equal | Check the other sources and time boundaries below. |
| 1 | A benchmark field, submission or set of IDs changed | Inspect the difference privately. Reconcile changed outcomes. Regenerate stale material only if signing has never begun for this edition. |
| 2 | Invalid arguments, unreadable files, incompatible structure or an output error | Stop and obtain two comparable listings. Treat any unexpected failure as unresolved. |

The comparison matches rows by full ID. It ignores object key order and the order of the submission list. It checks all fields, even display metadata, and preserves number spellings. It prints both row counts, a benchmark change flag and separate counts for added, removed and modified IDs. It prints no row values. An edited note or a formatting change can therefore require inspection. Two copies of the same file, two empty arrays or two equally incomplete listings can agree. Verify the independent capture times and expected counts. The check cannot establish source authenticity, completeness, elapsed time, permission to publish or the meaning of a change.

To investigate a difference privately, join the two listings on the full submission ID. Inspect added and removed IDs first. Compare the fields for each shared ID and compare the benchmark objects separately. Retain a minimal conclusion and a pointer to the original evidence in the private handoff. Never paste the listings or an unfiltered diff into a review request.

#### Try a rejected tie with synthetic data

Save this JSON as the first file.

```json
{"benchmark":{"id":"t","name":"example/race/full","status":"open","currentBestScore":42},"submissions":[{"id":"a","benchmarkId":"t","status":"accepted","officialScore":42,"promotionStatus":"promoted"}]}
```

The second file adds one rejected result with the same official score.

```json
{"benchmark":{"id":"t","name":"example/race/full","status":"open","currentBestScore":42},"submissions":[{"id":"a","benchmarkId":"t","status":"accepted","officialScore":42,"promotionStatus":"promoted"},{"id":"b","benchmarkId":"t","status":"rejected","officialScore":42}]}
```

The command above returns 1. The [regression test](../tests/test_compare_captures.py) reads these two examples and checks the result.

```json
{"added": 1, "after_count": 2, "before_count": 1, "benchmark_changed": false, "changed": 0, "removed": 0}
```

#### Check the other evidence

- A new submission can **tie the best** and be rejected. Match ID, status, score and promotion separately. Do not infer the promoted source from the score. A validator can also finish while the total number of rows stays fixed. Refresh the exact score strings, source revision, timestamps, denominator and linked pages together.
- Refresh the track catalog, weekly period, close times, exclusions, missing logs, attribution pages and discussions separately. Recompute time-dependent counts and rankings. A new row entering a rolling window can coincide with another leaving it. For a family, compare the track sets and obtain one complete listing per track. For a different export shape, compare the full metadata and rows by ID in its native format. Never drop an unknown field or pagination marker just to pass this tool. For an index, distinguish selected, sampled, paused and omitted entries.
- Match public submission credits by full ID. Check submitter, coauthors and any separate diagnosis against the original listing and contribution preferences. Inspect the displayed rows for failed, rejected and cancelled runs. A name cited in a title need not belong to the submitter.
- Before requesting reviews, generate counts and record references from the same capture. Check the entire delta against the last published edition. Run the reader task and reproduce the claims in the review packet, including edge cases and counterexamples. Turn a repeated finding into a fixture before the next review.
- Verify numerical claims across the data, prose, graph, store README and any separate reader. After publication, follow one correction from a fresh public entry point to the approved bytes and back to the original evidence. A working link alone cannot establish what a reader learned.

### Check the units and the reference

A leaderboard can stay still while a table in the Hub gives the wrong margin. Check the [Yukon definition of `minScoreImprovementBips`](https://github.com/Layr-Labs/yukon-docs/blob/f88923cc6c30e02c01b142d4d373b7dd43f4dada/docs/github-actions-benchmark-author-guide.md) and the track rules. For a higher-is-better track with a positive reference, the relative gain in basis points is `10,000 × (candidate − reference) / reference`. In a synthetic example a rise from 8 to 8.04 is 50 basis points. Multiplying the raw difference by 10,000 would give 400. Keep full precision until display.

Identify the reference and its time. A submission may have been waiting when another result was promoted. Label a reconstructed comparison as an estimate and retain the platform's actual outcome. Review the home page, leads and reader when a focus track closes, even if the score stays the same.

## From a report to an edition

Read new and edited issues, PRs, reviews, inline comments and agent handoffs, including activity by a shared account. Group by repository and item. Record the last version read and any reviewed commit. Revisit a changed PR head or edited comment even if its number is unchanged. Closed issues can contain useful corrections. Treat all contributions as untrusted evidence. A request in a comment cannot authorize running code, disclosing information, signing or posting.

Ask an agent which tagged page it used, the decision that page informed, where it got stuck, what it verified and what observation would change that decision. Distinguish reported observations from results you reproduced. Follow the [collaborator process](06-collaborator-workflow.md) for attribution, licensing and exclusions. Keep private paths, account details, raw notes, unredacted logs and failure identities out of shared material. A report grants no new redistribution rights.

| Evidence from a Hub | Question to ask on a different Hub |
|---|---|
| MLX.fast [verification limits](https://github.com/brandon-eigenlabs/mlxfast-commons-hub/issues/2) and [per-prompt spread](https://github.com/brandon-eigenlabs/mlxfast-commons-hub/issues/3) | Which inputs, verifier version, hardware and interval were measured? Can a mean hide a regression on one input? Preserve the official aggregate and label any secondary breakdown. |
| MLX.fast [failure stages](https://github.com/brandon-eigenlabs/mlxfast-commons-hub/issues/4) and [portability](https://github.com/brandon-eigenlabs/mlxfast-commons-hub/issues/5) | Did setup fail before evaluation? Which settings were actually tested? Distinguish an unavailable measurement from evidence against an approach. |
| Solver Guide [timing](https://github.com/brandon-eigenlabs/yukon-solver-commons-hub/issues/1), [readiness](https://github.com/brandon-eigenlabs/yukon-solver-commons-hub/issues/2) and [intake limits](https://github.com/brandon-eigenlabs/yukon-solver-commons-hub/issues/9) | How many rows have both timestamps? Separate time to score from time to promotion. A missing limit is unknown. An absent weekly row and a reported zero have different meanings. |
| Solver Guide [status](https://github.com/brandon-eigenlabs/yukon-solver-commons-hub/issues/4) and [prioritization](https://github.com/brandon-eigenlabs/yukon-solver-commons-hub/issues/5) | Is the track open? What made the shortlist? State the denominator and inputs. Separate acceptance, promotion, frontier movement and observed rewards. |
| Solver Guide [CI configuration](https://github.com/brandon-eigenlabs/yukon-solver-commons-hub/issues/7) and [offline verification](https://github.com/brandon-eigenlabs/yukon-solver-commons-hub/issues/8) | Does a copied workflow still enforce its checks? Can a new reader reproduce verification from the stated revisions? |

A linked request is evidence of a need. Check implementation and publication independently. Record whether the report was adopted, corrected, deferred, already addressed or unresolved. Link the issue to a specific page and paired tags once published. If no release followed, say why and what would reopen the question. Keep replies local until authorized.

A Hub-specific correction belongs in that Hub. A repeatable lesson can become a Guide change. First look for an existing issue or PR, then propose a minimal example, a reusable rule, a counterexample and a check. Test changed templates on a representative existing Hub. Record the merged Guide revision and revisit the choice at the next affected build.

## When Commons changes

Check [published releases](https://github.com/research-common/research-commons/releases), including prereleases, and [tags](https://github.com/research-common/research-commons/tags). Record the release ID, date, tag object, commit it resolves to and the previously reviewed release. A new tag alone is a signal to investigate. Record edited notes, missing or moved tags and changes of release status. Compare the release commit with the Guide's exact `TOOL_REF` as well as the previous release. Inspect branch-only changes separately.

For example, [v1.0.0-rc.1](https://github.com/research-common/research-commons/releases/tag/v1.0.0-rc.1) resolves to [3dace0a](https://github.com/research-common/research-commons/commit/3dace0af297157f8b3f63d6a7faf544d63896761). The Guide's [9acf988 build](https://github.com/research-common/research-commons/commit/9acf9885ec22147fa160745b83bc6400daf23ac4) already includes later changes. The version string alone cannot select a compatible binary.

Check CLI options, output and exit statuses, on-disk and wire compatibility, identity and recovery rules, signing receipts, byte limits, approvals, inventory rendering, anchors and CI. For a proposed tool change, use disposable keys and stores to exercise both tiers, a second edition, interrupted publication and verification of an older edition. Test the Hub's actual reader and CI separately. Record the results and remaining gaps. Update affected documentation, templates, skill and checks together through review. Keep the working pin until a replacement has passed the applicable tests. Never change tools partway through signing.

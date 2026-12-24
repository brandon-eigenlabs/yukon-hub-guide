# How to use feedback in the next edition

A solver reported a timeout after a local correctness check. Should a solver abandon that approach? The [report](https://github.com/brandon-eigenlabs/mlxfast-commons-hub/issues/1) said timing never started. The [published correction](https://github.com/brandon-eigenlabs/mlxfast-commons-hub/blob/wiki-012/negatives/reported-m4max-quiescence.md) identifies the environment, the failed prerequisite and what a retry would establish. It gives the next solver a way to decide whether to spend another run.

Use this process before a new build and when deciding what to change in the Guide. Keep one [private record](../templates/edition-review.md.tmpl) per Hub and proposed edition. The record is working evidence. Keep it outside staging, drafts, the store, the wiki and any public review packet.

## Before a new build

**Recover first.** Inspect the handoff, signing log, receipts, local commits and remote tags. If signing may have begun, stop new work. Reconcile the exact edition under [Step 4](05-translation-pipeline.md#step-4--compile-staging-manifests--sign-the-edition) and the original recovery instructions. Never regenerate those drafts or switch their tools. Defer Guide changes to a later edition.

1. **Identify the revisions.** Record the last Guide revision assessed, the latest published Guide commit on `main`, the Guide build scripts actually used, and the Commons commit in the Hub's CI. These can differ. Use the canonical [Guide repository](https://github.com/brandon-eigenlabs/yukon-hub-guide) and a separate clean checkout. Compare full commit IDs. For a first assessment or a missing baseline, read the applicable guidance in full. Investigate a diverged history before treating one revision as a successor.
2. **Check what changed.** Read the changes to maintainer instructions, the skill, standard, workflow, schemas, scripts and templates. Compare them with what the Hub actually runs, including custom generators and copied workflows. A new template cannot update an existing Hub by itself. Check the release notes and actual commits as described [below](#when-commons-changes).
3. **Make a decision per relevant change.** Record what to adopt, what needs adaptation, what to defer and what falls outside this Hub's scope. Give a reason, an owner and a test or revisit condition. An unresolved requirement affecting correctness, consent, privacy, signing or verification blocks the affected release. Leave official protocol constraints and owner decisions in force. A useful recommendation for a family Hub may be irrelevant to a single track.
4. **Test the choice.** Try changed tools in a disposable workspace without production keys. Keep the existing inputs for comparison. Check the intended improvement and an unchanged case. Review each proposed change against the exact candidate. Keep control changes and signed data in separate pushes, even when both follow from one report.
5. **Check again before signing.** Re-read the Guide head, upstream release list, feedback and live sources. If something moved, assess that change, update the record and re-review changed material. If the answer cannot be checked, record the gap and hold affected work. Public reproduction instructions should identify the exact builder and Commons commits, including any local adaptations. A moving branch cannot reproduce a past edition.

### Check the capture, even when the headline is unchanged

Compare complete listings for the same track and environment. Keep both in a private directory, save each successful read to a distinct file and check that the CLI returned all pages. Never overwrite the original capture. For the single-track CLI shape with exactly `benchmark` and `submissions`, use the [read-only comparison](../scripts/compare_captures.py) from the Guide checkout.

```sh
python3 scripts/compare_captures.py -- "$BEFORE" "$AFTER"
```

Set the variables to absolute paths for two distinct regular files. Inspect the exit status before any further step.

| Exit | Meaning | Action |
|---|---|---|
| 0 | The two supplied listings compare equal | Check the other sources and time boundaries below. |
| 1 | A benchmark field, submission or set of IDs changed | Inspect the difference privately. Reconcile changed outcomes and regenerate any stale unsigned material. |
| 2 | Invalid arguments, unreadable files or incompatible structure | Stop and obtain two comparable listings. Treat any unexpected failure as unresolved. |

The comparison matches rows by full ID. It ignores object key order and the order of the submission list. It checks all fields, even display metadata, and preserves number spellings. It counts added, removed and modified IDs separately and prints no row values. An edited note or a formatting change can therefore require inspection. Two equally incomplete listings can agree. The check cannot establish source authenticity, completeness, elapsed time, permission to publish or the meaning of a change.

- A new submission can **tie the best** and be rejected. Match ID, status, score and promotion separately. Do not infer the promoted source from the score. A validator can also finish while the total number of rows stays fixed. Refresh the exact score strings, source revision, timestamps, denominator and linked pages together.
- Refresh the track catalog, weekly period, close times, exclusions, missing logs, attribution pages and discussions separately. Recompute time-dependent counts and rankings. A new row entering a rolling window can coincide with another leaving it. For a family, check the set of tracks as well as each listing. For an index, distinguish selected, sampled, paused and omitted entries.
- Verify numerical claims across the data, prose, graph, store README and any separate reader. After publication, follow one correction from a fresh public entry point to the approved bytes and back to the original evidence. A working link alone cannot establish what a reader learned.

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

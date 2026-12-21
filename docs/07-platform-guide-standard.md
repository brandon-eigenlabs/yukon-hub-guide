# Platform guides and benchmark families

Use a single challenge hub for the research record, including multiple tracks. Keep the same stable slug in the inventory, builder argument and dataset headers. Use one of the following options when the capture has a different scope.

## A platform guide points readers to challenge hubs

Pass `--guide --challenge yukon/solver-guide` with a stable editorial slug. Record the ranking method, capture time and coverage in `COMMONS.md`. The inventory declares `scope: platform`. Logical references use `urn:rc:yukon:platform:<slug>:…`. Content digests work as in any other hub.

Use [data/priorities.json](../schemas/priorities.schema.json) for the index. Its `ranked` and `not_accepting` arrays list the covered challenges. Each ``rank`` must be an integer from 1 through 9,007,199,254,740,991, including when written in exponent notation. The schema checks the common fields and leaves room for the hub’s scoring details. Put short reports in `briefs/` and link each to the relevant challenge hub and edition. Keep full submission records, proofs and negative results with the challenge. An example index follows.

```json
{
  "schema": "yukon-commons-priorities/1",
  "scope": "platform",
  "captured_at": "2026-12-19T00:00:00Z",
  "ranked": [{"rank": 1, "challenge": "example/open"}],
  "not_accepting": [{"challenge": "example/closed"}]
}
```

## A family groups benchmarks without a challenge entity

When the CLI cannot resolve a track, read the public benchmark list at `/api/benchmarks` and each member’s `/api/benchmarks/<uuid>/submissions`. Record a reproducible membership rule, such as an engine source URL prefix, and all resolved IDs in `COMMONS.md`. Use a stable editorial slug such as `yukon/mlxfast` throughout. For the frontier’s required `challenge_id`, use an explicitly editorial value such as `family:yukon/mlxfast` and explain it in the contract. Preserve the platform’s missing ID in the private capture.

Pass `--family-benchmark <id>` once for each member. The builder saves the list in the inventory and checks benchmark IDs in tracks, accepted rows, lineage nodes and unaccepted rows. Keep each row’s own track. A family is a single editorial scope even when it spans many tracks.

Read `/api/submissions/<uuid>/attribution`. Record HTTP 404 as no record at capture time, retain the response status and leave verified parents empty. This gives no evidence about ancestry. Limit concurrency to three workers, honor Retry-After on 429 and back off exponentially. Stop if retries fail. Strip ANSI escape sequences before scanning run-log excerpts. If the platform omits the commit, record the exact engine repository and observed head of `submissions/<uuid>` with its capture time. Label a recovered commit with `commit_source: branch-derived` and disclose that the head might have moved since evaluation.

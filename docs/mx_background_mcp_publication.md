# MX Background through MCP

Updated 2026-12-04 UTC: immutable revision
`v4-mx-v3-c4-tagsv6-20230101-20261204-r2`. MX1! defaults to reader version v4 for
both MarketTwits and MarketFeed. There are 131 selected messages (130 + 1),
38 uncertain and 1,611 excluded across 1,780 classified candidates. Uncertain
and excluded sources remain outside the returned Background.

Call `get_asset_background` with:

```json
{
  "instrument": "MX1!",
  "channel": "all",
  "start": "2023-01-01",
  "end": "2026-12-04T23:59:59Z",
  "as_of": "2026-12-05"
}
```

Omitting version selects v4. Explicit markettwits or marketfeed returns one
source. Combined reads use one registry snapshot, preserve source identities,
and report coverage and duplicate-count policy separately by source. Start/end
are inclusive; as_of is exclusive source-publication time. Selection/publication
availability is separate and retrospective. Reads do not download or infer.

The saved selection used prompt mx-background-explained-response-v3, MX asset
profile v3, full GLM-5.3 Low and candidate filter v4. Existing 1,240 judgments
were preserved when adding the 461-candidate keyword expansion. The public reader
version is distinct from prompt/filter identities. Inference defaults were not
changed by publication. Existing source-review flags remain preserved.

The subsequent accepted review/today policy admitted 79 additional candidates:
8 include, 4 uncertain and 67 exclude. All 1,701 earlier judgments remain unchanged.
The prior 123-message r1 publication remains immutable for audit. The current
message-filter metadata identifies the new policy for the 79-message delta and
preserves prior filter-stage metadata rather than relabeling historical runs.

MarketTwits's frozen eligible inventory ends December 2 at 11:50:10 UTC;
MarketFeed reaches December 4 at 12:06:21 UTC. The requested scope ends December 4
at 12:06:23 UTC. Coverage gaps are explicit; cached coverage does not prove complete
upstream collection. MarketTwits deduplication is disabled, so duplicate counts
are zero with applied=false. MarketFeed uses its published filter build; counts
are null with a reason if that build is unavailable.

`list_worldview_toolkit(asset="mx", tool="background")` returns metadata only,
including both sources and combined channel=all. It shares the message reader's
default registry and reports prompt, profile, filter, model, timestamps and counts.

`python -m twits_mcp.background_promotion_mx_v2 --help` describes the versioned
publisher for the sealed parent-plus-keyword-and-tag-deltas layout. It validates frozen inputs,
originals, completed child outputs, parent preservation and equal prompt hashes.
It publishes both source pointers atomically under one compare-and-swap index
lock, keeps immutable descriptors and appends the publication journal. Gold/BTC
pointers are unchanged. Identical re-publication is idempotent.

One manual MCP restart is needed to load the new MX reader/tool code. Later
publication-pointer changes hot-load without restarting. No service was started
or restarted during publication. Verification used finite FastMCP call_tool
dispatch, not a newly launched server; see
`research/mcp_checks/mx_background_131_published_20261204_v1/verification.json`.
The live HTTP check at port 8020 still returned `unknown channel: all`, confirming
that process has not loaded the earlier MX reader change. The updated code's
finite MCP dispatcher returns all 131 exact messages. A manual restart is still
needed for that old HTTP process; the registry update itself needs no code reload.

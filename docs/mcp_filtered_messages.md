# Filtered headlines through MCP

`get_messages` and `search_messages` accept optional `filtered` (boolean,
default `false`). `asset_twits` is temporarily unregistered: it is absent from
`tools/list`, and calls fail with an unknown-tool error. Internal implementations
and all saved datasets are preserved. No new asset or published-snapshot tool was
added as a replacement.

## Examples

```json
{
  "channel": "marketfeed",
  "start": "2026-11-04T00:00:00Z",
  "end": "2026-11-04T23:59:59.999999Z",
  "filtered": true,
  "limit": 1000
}
```

Use that with `get_messages`. For `search_messages`, add `"query": "gold"`
and use a limit up to50. Search is a literal Unicode case-insensitive substring,
so `%` and `_` are ordinary characters. Both tools use inclusive start/end,
UTC for date-only/naive values, and convert explicit offsets to UTC. Date-only
end means midnight, not the whole day.

For the next page, pass the returned `next_cursor`, the same `channel`,
`filtered=true`, the same `limit`, and the same `query` for searches. Dates may be
omitted to reuse the cursor's frozen range. Do not truncate full texts or sample
pages when the consumer needs every headline.

## Behavior

Each filtered message includes `duplicate_count`, the number of later messages
linked to it by the current channel and filter build. The count excludes the
original and digests. It includes archived matches outside the requested date
range or search terms. Counts use messages already downloaded and processed.

Pass `as_of` with `filtered=true` to count only linked reprints published at or
before that timestamp. The cutoff applies only to the count and is returned in
`message_filter.duplicate_count_as_of`. Cursor pages inherit it. Historical counts
use today's duplicate links and the reprints' publication times.

The normal source synchronization finishes missing downloads and updates their
SQL flags first. The paginated adapter reuses the shared loader's readiness and
accepted policy validation. One read-only transaction validates original hashes,
counts matching eligible rows across the requested range, and returns the page.
It performs no similarity scoring, inference or flag recalculation.

- `filtered=false`: existing raw retrieval, including digests and duplicates.
- `filtered=true`: only `message_filters_current.skip_processing=0` rows. The
  MarketFeed policy is structural digest filtering, then RapidFuzz80%/120minutes
  against earlier retained originals across the full source. Other sources use
  their own accepted policy, including duplicate-only channels.
- Full original text remains in `raw_text`; the existing display `text`, tags,
  URLs and UTC source metadata are retained. Long single-topic analysis is allowed.
- `count` is returned page size. `total_matches` is the full matching count in
  the chosen raw/filtered mode, before pagination. Filtering occurs before page
  limits, so exclusions do not cause empty intermediate pages.
- Filtered responses include `message_filter`: policy/build, loader version,
  digest/scorer settings, matching-result hash and counts of raw matches,
  eligible matches, digest exclusions and duplicate exclusions. Exclusion counts
  concern the complete date/query selection, not only the page.
- Missing, stale, edited/unprocessed flags or unfinished downloads fail clearly.
  Missing filter rows are never interpreted as keep. Raw mode remains available
  for inspection without requiring an installed filter master.

Filtered cursors bind source/query/window/mode, page limit, policy/build and the
ordered eligible message ID/text-hash inventory. Mode/query/source mismatches
fail before synchronization. Policy, limit or matching-result changes require a
fresh first-page query. Appends outside the frozen window do not change that
inventory. Existing raw cursors without a mode field remain compatible.

Saved Background r5, judged/worldview publications and existing frozen workflow
inputs remain unchanged. This option concerns current raw-archive eligibility.
See [shared loader](shared_message_loader.md) for internal processing and
[filter rules](marketfeed_message_filters.md) for the SQL authority.

## Activation

Gold Background v4 also returns `duplicate_count` per selected headline. It uses
the publication's filter build and counts processed reprints strictly before
the Background `as_of` cutoff. If that build is unavailable, counts are null
and `duplicate_count_status` explains why.

The user must restart the existing MCP process to load the new tool signatures
and removal of `asset_twits`. No service was started, stopped or restarted by this
change. Clients may need to refresh their tool list after that restart.


## MarketTwits content-only policy (December 4, 2026)

MarketTwits filtered reads use accepted content-only v4 flags, with deduplication disabled. Metadata exposes content_policy/content_excluded, null fuzzy settings and duplicate_count_status=disabled; duplicate_count is null, not a measured zero. The same get_messages/search_messages options and cursor rules apply. See [the versioned loader and incremental workflow](shared_message_loader_v2.md). MarketFeed retains its existing digest and RapidFuzz policy. Restart existing MCP after the code update; archived/saved snapshots remain unchanged.

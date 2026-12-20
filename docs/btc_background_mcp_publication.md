# BTC Background through MCP

Published 2026-12-03 UTC: `BTCUSD/marketfeed` defaults to `v4`, immutable revision
`v4-btc-v12-20230101-20261203-r1`. It contains 1,061 selected messages from 6,586
classified candidates (797 uncertain, 4,728 excluded, no technical pending).
The selection prompt is BTC v1.2, asset profile v3, full GLM-5.3 Low. The public
reader version `v4` is separate from the selection prompt version.

Read selected messages with:

```json
{
  "instrument": "BTCUSD",
  "channel": "marketfeed",
  "start": "2023-01-01",
  "end": "2026-12-03T23:59:59.999999Z",
  "as_of": "2026-12-04"
}
```

Pass this to `get_asset_background`. Omit `version` to use BTC's default;
explicit `"version":"v4"` returns the same dataset. Start/end are inclusive,
`as_of` is an exclusive source-publication cutoff. Reads are retrospective;
judgment and publication availability are reported separately. Uncertain and
excluded messages are counted in metadata but are not returned as Background.
Reads do not acquire data or make model calls.

The requested preparation window ends December 4 exclusive, but the frozen
eligible inventory was observed only through December 3 at 14:28:46 UTC.
The reader reports the remainder of that day as a coverage gap, rather than
claiming a full day. Cached coverage is not proof of complete upstream history.

`list_worldview_toolkit(asset="btc", tool="background")` returns metadata only:
default reader version, immutable revision, creation/publication times, prompt,
asset profile, pipeline, backend/model/reasoning, counts and coverage. It reads
the same index as the message tool. Duplicate counts use the existing shared
filter build and publication cutoff; they are null with an explicit reason
when the matching filter state cannot be read.

BTC's pointer lives under `asset_publications["BTCUSD/marketfeed"]` in
`worldview_create/background_versions/index.json`. Gold's existing keys remain
unchanged. Descriptors pin normalized publication summaries and the original
completed decision file by SHA256. The BTC publisher verifies the frozen parent
and rate-rejection continuation, original texts and complete exact ID coverage.
It uses the shared publication lock, compare-and-swap index identity, atomic
writes and append-only publication journal. Repeated publication of identical
content is idempotent. Historical runs, recovery artifacts and publication
descriptors remain unchanged.

Use `python -m twits_mcp.background_promotion_btc_v1 --help` for the versioned
publisher. This first adapter supports the completed full BTC run and its sealed
rate-rejection continuation layout; it does not infer a newest run or automatically
publish future jobs. Later layouts require explicit validation support.

An existing MCP process needs one manual restart for the new reader/tool code.
After loading that code, publication-pointer updates hot-load on the next call.
No inference settings were promoted, and no service was started or restarted.

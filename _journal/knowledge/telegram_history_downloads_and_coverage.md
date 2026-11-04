# Telegram history downloads and coverage

Updated 2026-10-27 06:21 UTC.

- When MCP owns the Telegram session, download through its existing endpoint;
  do not run a separate Telethon client or CLI against that session concurrently.
- `search_messages(channel="marketfeed", query="", start=..., end=..., limit=1)`
  downloads all available text in the missing interval before returning one
  preview. The response limit does not limit collection. No LLM is used.
- Dates are inclusive UTC. Freeze the requested end once, use sequential weekly
  chunks, and inspect `sync.requested_range_covered` plus local coverage records.
  The channel's configured history_start clamps requests; list_channels exposes it.
- SQLite commits batches of 500 with channel/message ID upserts. Coverage is
  committed after successful interval traversal; failed partial ranges remain
  uncovered. Recheck coverage before resuming. A client timeout alone does not
  prove that the server has stopped the in-flight request.
- Validate merged coverage gaps, weekly counts, database quick_check and cached
  MCP samples reporting fetched=0. Completed coverage does not reconstruct
  deleted/inaccessible or media-only posts. Raw downloads do not extend saved
  LLM classification/worldview datasets automatically.

Verified run: 1 March 2025–27 October 2026 05:49:24 UTC; 31 missing chunks,
177,956 added, 452,621 total, no gaps. Three cached samples fetched zero.
[Report and evidence](../../research/mcp_checks/marketfeed_backfill_20261027/REPORT.md).

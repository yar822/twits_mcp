# Telegram history downloads and coverage

2026-12-02 UTC — Historical filter readiness restored after2023/early2024backfill: all724848MarketFeed rows reconciled under unchanged policy,135875newhistorical→121693eligible,queue/fences0;sharedreader/liveMCP agree. Supersedes earlier pending-reconciliation notes for this prefix. [Audit](../../research/filters/marketfeed_from20230101_reconciliation_20261202_v1/verification.json).


2026-12-02 UTC — Completion supersedes earlier restart blocker: user restarted MCP, live floor2023verified.112056raw2023messages downloaded in53weeklychunks;allcounts match DB,365days nonempty. Continuous cache from2023-01-01 through2026-12-02T15:11:57Z,quick_checkOK,gaps/fences0. Historical inserts leave filterreconciliation_required; raw completion is separate from eligible-input readiness. No models/publication/services managed. [Audit](../../research/downloads/marketfeed_from_20230101_20261202_v1/completion_audit.json).


2026-12-02 UTC — User requested MarketFeed from2023-01-01. Live MCP floor was2024-01-01; config.yaml now selects2023 for MarketFeed only, awaiting user restart (source settings load once).23819rawJan–Apr2024messages saved, continuous2024coverage;2023stillmissing. Resume finite saved run after restart; do not start a parallel Telegram client. Historical ingestion queues filter reconciliation; reader eligibility is not ready merely because raw download completed. [Checkpoint](../../research/downloads/marketfeed_from_20230101_20261202_v1/README.md).


2026-12-02 UTC — Historical Apr2024–Feb2025 audit:112062raw rows exactly returned in113MCPcursor pages,0missing/duplicates;45weekly actual datetime counts match fetched totals. No pagecap loss.497absent sequential IDs,maxgap2 remain unverified (deleted/non-text/service/inaccessible possible); cached coverage is not independent Telegram re-enumeration. Mixed fractional-end vs second-precision Z SQL comparison can omit final-second rows from preview/count:522727 is stored but omitted at2024-09-08T23:59:59.999999Z; midnight broad scope unaffected. Use second-precision bounds pending a tested reader fix; do not erase coverage or open another Telegram session to force a rescan. [Audit](../../research/mcp_checks/marketfeed_20240422_20250228_completeness_20261202_v1/REPORT.md).


2026-11-14T10:42:12Z — Filtered MCP reads include duplicate_count from already processed reprints across the full channel. Optional as_of is an inclusive publication cutoff for counts and follows cursor pages. [Guide](../../docs/mcp_filtered_messages.md).

2026-11-04T21:58:51.280108+00:00 — MCP get_messages/search_messages now have optionalfiltered=true (rawfalse default): shared SQL eligibility before pagination/counts, readiness/hash verification, policy/build/result-bound cursors. Download hooks stillrefreshflagsfirst. asset_twits temporarilyunregistered; snapshots/internalreaderspreserved.117tests, actual183->142sample,0modelcalls; usermustrestartMCPtoloadnewserver, notperformed. [Guide](../../docs/mcp_filtered_messages.md).


2026-11-04T21:08:21.740121+00:00 — Restarted MCP live download verified:183 new MarketFeed rows automatically flagged (142keep/41duplicate/0digest); same-batch offline replay exact, all574430old flags unchanged by full-row hashes, fullaudit0missing/stale/orphan,queue/fences0,errornull. Digest positively checked offline on629145/718917; ING821550keep; incremental digest test passed. No live positive digest in this batch.84.11s download+processing, not filter-only timing. No services/model calls. [Evidence](../../research/filters/incremental_live_check_20261105_v1/REPORT.md).


2026-11-04T17:13:39.074110Z — Completed-download storage dispatch now selects message_filter_pipeline_v1 when combined master exists; MarketFeed digestfirst/Fuzzy80/2h, otherchannelsduplicate-only. Existing queue/fences/incremental scope preserved. Restartexisting MCP/collector toloadnewdispatch; oldduplicateviewsread-only/oldprocessorholdspreventsilentmixedflags. No collector/session/service launched here. [Guide](../../docs/marketfeed_message_filters.md).


2026-11-04T15:50:20.863395Z — User restart verified live: existing MCP get_messages fetched2,159MarketFeed messages and automatically drained5batches (1,785keep/374skip). Active fence correctly held1,000queued rows during download; final queue/fences0and no error. Historical456,756MarketFeed flags unchanged; both-channel missing/changed/orphan audit0. No extra collector or recurring schedule. [Evidence](../../research/dedup/sql_incremental_live_check_20261104_v1/REPORT.md).


2026-11-04T15:38:52.038353Z — Duplicate filtering hooks now run after completed range coverage, not each500-row commit: Telegram streams newest-first. Active/interrupted fences block incremental drain until full range coverage is confirmed, preserving committed partial queues on cancellation. Raw triggers queue arrivals immediately; existing MCP/collector must be user-restarted to load new Python hooks. No collector/session/service launched here. Sync metadata includes `duplicate_filter` processed/idle/held/error status once enabled. [Guide](../../docs/current_duplicate_filter_sql.md).


Updated 2026-10-27 06:21 UTC.

2026-11-04 09:28 UTC update (offline verified): `get_messages(channel, start,
end, limit=1000, cursor=None)` now provides period-only retrieval with up to
1,000 messages per page, full-period `total_matches` and existing sync metadata.
First page requires both inclusive boundaries; cursor pages may omit them.
Date-only values mean UTC midnight. Downloads remain uncapped by page size;
extend the period in a fresh query to fetch new uncovered history.
`search_messages` now has default/max 50 and also returns full-period totals.
These additions require a manual MCP restart; they do not rescan covered ranges.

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


2026-12-04T07:52:46.884994+00:00 — MarketTwits history_start now2023(config.yaml; user-restartedMCPverified). Completed existing-MCP missing-range traversal Jan1,2023–Dec1,2026inclusive:167,518rawtexts/52,003netadded/149weeklychunks; full-scope cached MCPcount matchesSQL,fetched0,gaps/fences0,quick_checkOK. No alternatecollector/service started. Old MarketTwits operationalflagsstale after historical inserts; separate content-onlyv4export is complete but not installed asshared-masterpolicy. Coveredoldrangeswerenotforciblyre-enumerated. [Downloadaudit](../../research/downloads/markettwits_20230101_20261201_20261204_v1/completion_audit.json), [filteredexport](../../research/filters/markettwits_20230101_20261201_20261204_v1/REPORT.md).


2026-12-04T08:29:48.278029+00:00 — MarketTwitsflagreadinessrestored under content-only policy afterhistoricalbackfill.167,518masterrowsmatchreviewedexport;150,136eligible/17,382excluded,nodedup,currentstate/queue0/fences0. UserrestartedMCP;livefilteredget/search/pagination/ad337512checks pass. This supersedes priorMTstale/export-only boundary. DownloadsnowdispatchqueuedMTrows to the content-only producer (`markettwits_filter_pipeline_v1`); MFprocessingunchanged. [Evidence](../../research/filters/markettwits_install_20261204_v1/REPORT.md).

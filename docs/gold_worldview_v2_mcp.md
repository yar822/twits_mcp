# Gold story-v2 through MCP

`asset_twits` exposes the reviewed Gold snapshot as `view="worldview_v2"`. Initial coverage is October 12–18, 2026 UTC on Market Feed, instrument `GC1!` (also `COMEX:GC1!`). This is a separate file snapshot from existing `worldview` and `major` publications.

```json
{
  "instrument": "GC1!",
  "channel": "marketfeed",
  "view": "worldview_v2",
  "start": "2026-10-12T00:00:00Z",
  "end": "2026-10-18T23:59:59.999999Z",
  "classification": "high",
  "format": "structured"
}
```

Query boundaries are inclusive; timezone-free inputs mean UTC. Offset inputs are converted to UTC. Without `end`, the published coverage cutoff is used; without `start`, the existing `days` default of five applies. Supply explicit dates for the whole seven-day pilot. No query fetches Telegram, calls a model, reads raw-message databases, applies old keyword relevance or fills missing classification coverage.

## Filtering, pending and events

- `classification="high"` (default): 4 completed headlines in 2 event groups for the full pilot.
- `classification="medium"`: high plus medium, 141 completed headlines.
- `classification="low"`: high plus medium plus low, 337 completed headlines.
- `review_pending`: 8 judged rows, always separate and `classification=null`: 6 semantic uncertainties plus 2 unresolved-freshness reports. The latter retain `materiality_strength="high"`; they are not low or completed high. See `judgment_pending_summary`.
- `upstream_review_pending` / `upstream_pending_summary`: 2 additional unresolved selection cases that did not reach judgment. Do not confuse them with the 8 judged pending rows.
- Three source-proven repeats are suppressed. The publication retains hashed review/proof files; raw/model results remain unchanged.

`event_groups` describes the whole requested window, independent of message pagination. Each local reviewed event separates `fundamental_ids` and `market_reaction_ids`, includes qualifying `important_update_ids`, and records its earliest cached report time. Member IDs respect the query period and classification threshold. At high, medium update text is not included; request medium to retrieve it. Group titles/interpretations are retrospective reviewed context, not historical as-of states. Canonical global event IDs remain unset. An earliest cached report time is not a claimed incident/release/execution time.

All public timestamps are UTC. Each headline preserves source IDs, publication time, materiality, effective classification, novelty, direction, hypothesis relation, pattern/mechanic channels, model, prompt version/hash and context cutoff. `source_headline_id` retains the `marketfeed:<message_id>` identity; MCP `id` uses the established `<channel_id>:<message_id>` format. Reviewed classification availability is the actual source-review time; `original_classification_available_at_utc` preserves the model classification time. `worldview_summary` exposes framework availability, review time and publication time separately. Channel confidence is a conservative low policy default, not a model-estimated return probability.

Coverage fields describe the processed source window, not exhaustive recall. Wider queries return `coverage_gaps`; no automatic backfill occurs. `coverage_complete` can be true while `complete` is false because pending remains. Retrospective framework availability and batch context are explicit; this is not a historical real-time simulation.

## Pagination and publication

Use `worldview_limit` (1–500, default 100) and pass `next_cursor` as `worldview_cursor`. Keep view, dates, classification, format and limit unchanged. A changed publication invalidates previous cursors. `format="text"` renders message strings while keeping pending and group metadata structured.

The finite publisher validates completed-run hashes, source-review identities/counts, immutable headline/model provenance, framework hash, effective classifications, pending freshness and event membership. It writes a manifest last; readers reject corrupt/mixed snapshots.

```powershell
.venv\Scripts\python.exe -m twits_mcp.worldview_v2_archive --source research/headline_judging/gold/gold_story_v2_1_oct12_18_fp8_20261022 --output worldview_output/gold_worldview_v2
```

Default dataset: `worldview_output/gold_worldview_v2`. Optional override: `GOLD_WORLDVIEW_V2_DATASET` (absolute or project-relative directory). Gold Market Feed is the only initial supported instrument/source; omitted channel or `all` selects Market Feed. Unsupported instruments or explicit MarketTwits fail rather than falling back.

The existing running MCP must be restarted **by its owner** to load the new schema/code. This publisher and offline tests never start/restart a service. Use the existing launch command after stopping/restarting your process as appropriate:

```powershell
uv run twits-mcp streamable-http --host 127.0.0.1 --port 8020
```

## August 3 retrospective backfill

The finite `twits_mcp.gold_story_backfill` wrapper reuses the reviewed October 12–18 pilot and applies its unchanged worldview/criteria/wire prompts to other cached weeks. Earlier-than-framework dates require explicit retrospective mode internally; normal incoming preparation still rejects them. Read-only SQLite coverage bounds the request: the current cache ends October 20, not the current calendar date. No Telegram reload or framework reconciliation occurs.

```powershell
.venv\Scripts\python.exe -m twits_mcp.gold_story_backfill --output research/headline_judging/gold/gold_story_v2_aug03_latest_fp8_20261022
.venv\Scripts\python.exe -m twits_mcp.worldview_harness --backend openrouter --input research/headline_judging/gold/gold_story_v2_aug03_latest_fp8_20261022/new_weeks/inputs.json --output research/headline_judging/gold/gold_story_v2_aug03_latest_fp8_20261022/new_weeks/run --policy research/headline_judging/gold/gold_story_v2_aug03_latest_fp8_20261022/policy.json --execute --key-file D:\PY\202607_algo_mcp\twits_mcp\_secrets\openrouter_api.txt
.venv\Scripts\python.exe -m twits_mcp.gold_story_backfill --output research/headline_judging/gold/gold_story_v2_aug03_latest_fp8_20261022 --finalize
```

Use a new preparation directory for a future run; do not overwrite an existing analysis. The key is used only by explicit execution, never read or displayed by preparation/publication. Execution retains the pilot FP8-only policy, batches of 20, 20-process shared pool, up to 8 concurrent requests, bounded transport attempts, one main pass and one failed-only review. Preparation skips the complete pilot interval for inference and uses cached history for context.

Finalization verifies protected pilot/worldview/other-export checksums and completed-run identities, enriches failed rows from cached tasks, and publishes the combined snapshot without inference. Pilot rows retain their original review availability rather than being backdated or assigned the later backfill review time. The reader accepts per-row review availability up to the snapshot's latest review time; a running MCP needs an owner-managed restart to load that compatibility change.

For new high-materiality reactions, a mechanical freshness guard requires explicit after/following-release wording plus an earlier same-day cached actual release. Otherwise the materiality remains high and effective classification is pending/freshness unresolved. Recaps/digests also remain freshness-pending. A successful source link is not causal proof. New eligible high headlines use provisional singleton groups unless reviewed otherwise; group count must not be called a count of distinct economic events. The pilot's two reviewed event groups remain intact.

`combined/weekly_counts.json`, `combined/summary.json`, `combined/high.jsonl`, `combined/pending.jsonl` and `publication.json` record the authoritative combined results. Existing worldview and major exports are untouched. API coverage describes the processed cached interval and not perfect recall; later dates still report missing coverage.

## Separate saved GLM full-v2 view

`view="v2_glm53_low"` serves the saved GLM-5.3 Low full-v2 run through a separate immutable snapshot at `worldview_output/gold_v2_glm53_low`. It leaves `worldview`, `worldview_v2`, `worldview_v2.2` and `major` snapshots unchanged. Optional path override: `GOLD_GLM53_LOW_DATASET`. Classification is never rerun by publication or queries.

```json
{
  "instrument": "GC1!",
  "channel": "marketfeed",
  "view": "v2_glm53_low",
  "start": "2026-08-03T00:00:00Z",
  "end": "2026-10-20T11:44:14.977930Z",
  "classification": "high",
  "format": "structured",
  "worldview_limit": 500
}
```

Full cached coverage has 107 High, 1,169 Medium, 1,953 Low and 150 Pending judgment units. Thresholds are cumulative: high returns 107; medium returns 1,276; low returns 3,229. Default page size is 100, so inspect `total_count` and paginate with `next_cursor` / `worldview_cursor`. Counts apply to the full cached period, not every requested window. End defaults to the cached cutoff; later requests report coverage gaps rather than fetching data.

`review_pending` retains all in-period pending judgments at every threshold, with `classification=null`, `pending_category`, and `pending_reasons`. Categories are 107 semantic/novelty uncertainties, 21 response/schema failures, 20 rate-limited review units and 2 freshness uncertainties. The 76 upstream selection/dedup uncertainties are separate in `upstream_review_pending`. Failed judgments retain null `classification_available_at_utc`; `processing_failure_available_at_utc` records their cached validation/failure time. Publication does not invent a classification timestamp.

Exact source IDs, text, UTC publication times, model/prompt provenance, evidence roles, state scopes, materiality and direction are preserved. Packet units enter a requested period at their latest member's publication time; earlier members remain labelled source context. The October 12 frozen worldview was applied retrospectively to August headlines; context cutoffs remain explicit.

The October 23 cached-source review subsequently reconciles all 107 High units.
`model_novelty` preserves the original GLM decision, while `novelty_status`,
`novelty_detail`, exact `novelty_evidence`, `novelty_limits` and
`refreshes_driver_state` record the separate source review. Same-event repeats
share canonical IDs; reaffirmations retain their dated statements without
refreshing pressure. Compound reports can link more than one event. A new
attributed report need not be independently confirmed or have a clear Gold sign.
Unresolved novelty is explicit in `novelty_review_pending`, separate from the
150 classifier-pending and 76 upstream-pending units. No original materiality,
direction, role, scope, classification availability or packet clock is rewritten.
All non-High units remain unchanged.

The immutable metadata uses additive `novelty_reconciliation` for this High-only
review, allowing older running GLM readers to load it without activating their
all-row V2.2 validation contract. Updated readers also expose that provenance as
`worldview_summary.reconciliation`. Message fields and quality metadata are the
authority if an older running process still has the original static description.
The data update requires no service restart; new descriptions/code load only on
the owner's next manual restart. Earlier cached source reviews are reused only
for identical headline/packet text, time and source membership, with explicit
provenance; GLM direction and materiality are never copied from another model.

The finite exporter is `python -m twits_mcp.glm_gold_archive`. It verifies saved completion, inputs, artifact hashes, sources and counts before publishing only this separate snapshot. The MCP owner needs to restart the existing service once to load the new schema and routing code; the exporter and tests do not start or restart MCP.

## Sonnet snapshot: `v3_son55_low`

`asset_twits(view="v3_son55_low", instrument="GC1!")` serves the saved Sonnet
5.5 Low results from August 3 through October 20, 2026. The immutable snapshot is
`worldview_output/gold_v3_son55_low`; optional override: `GOLD_SON55_LOW_DATASET`.
Existing views and published snapshots are unchanged.

```json
{
  "instrument": "GC1!",
  "channel": "marketfeed",
  "view": "v3_son55_low",
  "start": "2026-08-03T00:00:00Z",
  "end": "2026-10-20T11:44:14.977930Z",
  "classification": "high",
  "format": "structured",
  "worldview_limit": 500
}
```

Full coverage: 21 High, 1,067 Medium, 2,259 Low and 32 Pending. Cumulative
threshold totals are 21 / 1,088 / 3,347. Pending judgments remain separate in
`review_pending`: 23 schema/validation failures, 7 semantic/novelty uncertainties
and 2 freshness uncertainties. Another 76 upstream uncertainties remain separate.
Failed judgments have null classification availability and a separate failure
time. Period filtering, UTC, packet-completion timing and worldview pagination
follow the other Gold views. Queries never fetch Telegram or invoke models.

The public **v3** view name is an alias for these saved results, whose source run
is `v2_son55_low` and whose criteria use the full v2 worldview. It does not claim
a new v3 worldview prompt. The run preserves 1,623 earlier valid judgments;
`prompt_layout` and `inherited_from_parent` distinguish them from the
fixed-system continuation. Model, effort, prompt hash/version, source IDs and
classification/context times remain available. No new novelty reconciliation
or driver-state refresh eligibility is inferred during publication.

Finite exporter: `python -m twits_mcp.sonnet_gold_archive`. Source:
`research/headline_judging/gold/v2_son55_low_fixed_system`. The owner must restart the running MCP
once to load this new schema/routing code; no process was started or restarted.
Cached in-process MCP dispatch and seven-page pagination were verified;
`research/mcp_checks/historical/v3_son55_low_mcp_verification.json` records the checks.

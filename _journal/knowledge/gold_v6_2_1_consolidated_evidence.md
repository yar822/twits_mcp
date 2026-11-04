# Gold v6.2.1 consolidated evidence

Updated 2026-10-28 09:23 UTC.

2026-10-28 09:23 UTC — **Current downstream snapshot changed to**
[`gold_v6_2_1_consolidated_no_digests_20261028_v2`](../../worldview_judge/results/gold/gold_v6_2_1_consolidated_no_digests_20261028_v2/README.md).
619include/2691exclude/169uncertain,3479total,zero pending.194digest/wrap rows
carry manual exclusion reasons and preserved originalLLM judgments;81decision
changes(63include,18uncertain). Original snapshot/run artifacts unchanged.
Background v3 revisionr2 pins this corrected snapshot and defensively filters
digests;the running server needs a new user-managed restart.277tests pass,
Aug24–30now six instead of nine. No LLMcalls. Original inference remainsv6.2.1;
v6.2.2 is a new unexecuted generic prompt draft. Default candidate profilev2.6 /
preparationv3 excludes explicit digests before new processing;older profiles
retain historical behavior. Dataset manual_corrections.jsonl records every edit.
The separate video-promotion744028 issue remains unchanged because it is not a
news digest or explicit roundup heading. Earlier path/count/live verification
entries below refer to the preserved original snapshot and readerr1.

2026-10-28 08:35 UTC: user restarted MCP;live endpoint verification now confirms
Gold/marketfeed defaults tov3. Full682includes and Aug24–30nine;all returned
text/reason/availability/provenance match. Explicitv1/v2 and BTCdefaultv1 work;
date/gap boundaries and unsupportedv3 rejection correct.15datasetfiles unchanged,
zero model calls/downloads. The earlier restart-pending notes and frozen version
descriptor record creation-time state;no further restart is pending for this
change. [Live evidence](../../research/mcp_checks/background_v3_live_20261028_v1/verification.json).

2026-10-28 linkage update: `get_asset_background` now has the pinned read-only
reader `v3-evidence-v621-r1`;omitted/null version choosesv3 for GC1!/marketfeed,
v1 otherwise. Explicitv1/v2 remain. Local85tests passed;running MCP must be
restarted by the user before claiming the live default changed. V3 returns only
include rows with saved reason_type=llm_summary,empty quotation spans and actual
selection availability/provenance. `as_of` remains publication-only;it does not
filter judgment availability.187uncertain sources stay counts,not accepted
background or technical pending. Wider windows report classification gaps even
if raw data exists. Missing/corrupt pins fail without fallback,new LLM or fetch.
[Pin](../../worldview_create/background_versions/v3-evidence-v621-r1/version.json),
[verification](../../research/mcp_checks/background_v3_evidence_20261028_v1/verification.json).

Use this single immutable snapshot for downstream Gold worldview/background
evidence from the completed v6.2.1 runs:
[`worldview_judge/results/gold/gold_v6_2_1_consolidated_20261027_v1/`](../../worldview_judge/results/gold/gold_v6_2_1_consolidated_20261027_v1/README.md).

- `selected.jsonl`: 682 included explained-move sources.
- `decisions.jsonl`: all 3,479 unique classifications;2,610 exclude,187 uncertain.
  Uncertain is a completed decision;processing pending is zero.
- `coverage.json`:1 March2025–20 October2026 11:44:14.977930UTC inclusive.
  Last day partial;later raw collection through27October is not classified here.
- `weekly_summary.jsonl`:87 week summaries of the unique source partition.
- `manifest.json`, `judgment_contract.json`, `input_runs.json`:dataset integrity,
  exact v6.2.1/v2.11/GLM-5.3 Low contract and original run hashes/locations.

All3,480 input rows remain traceable through each canonical row's
`consolidation_provenance.source_run_records`(run,file/line hashes,1-based line,
cache path/hash,original provenance).One identical source-ID overlap is stored
once;the earlier run is primary. Text,reason,source publication and actual
judgment availability are unchanged.232 prior wording copies remain audit-only,
without inherited classifications. No new semantic/event deduplication occurred.

For retrospective windows filter `publication_time`. Historical availability
also requires `selection_available_at_utc`;never substitute publication or
consolidation time. The dataset preserves existing selection limitations;it
does not supply broader context-only worldview evidence or a new quality review.

Use this snapshot rather than concatenating historical run/weekly indices.
Original run artifacts remain unchanged,verified before/after consolidation.
Original consolidation made no LLM calls or automatic reader changes;the dated
linkage update above now adds the user-authorized background reader. New data/revisions
require a new versioned snapshot;never edit this one in place. Offline builder:
`python -m worldview_judge.evidence_dataset --output <new-path>`.

# MarketFeed digest and duplicate master

`message_filters_current` in `data/market_twits.sqlite3` is the single operational
filter table. There is one row for every processed `(channel_id,message_id)`;
research runs are not alternative operational selections.

For MarketFeed (`-1001263412188`), processing order is:

1. Asset-independent digest eligibility, `marketfeed-digest-v1`.
2. RapidFuzz token_set_ratio80%/120minutes, with existing v1.3.1 normalization,
   plural, number, negation, correction and short-text safeguards.
3. Downstream asset selection/judging, separately authorized by its workflow.

MarketTwits now has a separate content-only policy with deduplication disabled;
see [the source integration](shared_message_loader_v2.md). Remaining channels
keep their duplicate-only policy with `digest_decision='not_applied'`.
No Gold/Oil/instrument inference is performed by source filtering.

## Fields and SQL use

The original duplicate fields are now named `duplicate_decision` and
`duplicate_reason`. Earlier ID, similarity (fraction), time gap, original text
hash/timestamp and policy/build identities are preserved.

New fields: `digest_decision`, `digest_reason`, `digest_rule_version`,
`digest_details`, and generated `skip_processing`. A digest skip gets duplicate
status `not_evaluated_digest`, never a misleading duplicate keep. Such rows
cannot anchor duplicate detection. Generic keep details may be empty to avoid
repeating explanatory boilerplate in every SQL row; reason codes remain present.

In one read transaction, call
`message_filter_pipeline_v1.require_ready(connection,channel_id,start,end)` and
then query:

```sql
SELECT m.*, f.digest_reason, f.duplicate_reason, f.policy_hash, f.build_id
FROM messages m
JOIN message_filters_ready f USING(channel_id,message_id)
WHERE m.channel_id=:channel_id AND f.skip_processing=0
  AND m.message_datetime>=:start AND m.message_datetime<=:end
ORDER BY m.message_datetime,m.message_id;
```

The ready view alone is not completeness proof: new raw messages may still be
queued. Missing/stale/incomplete downloads fail readiness; never treat a missing
filter row as a keep. Freeze selected IDs/text hashes/policy in downstream jobs.
Existing published background/judged snapshots and raw MCP tools are unchanged.

Legacy `message_duplicates_current`/`message_duplicates_ready` are **read-only
compatibility views** of digest-eligible duplicate results. They omit excluded
digests and must not be used to audit combined coverage or to write new flags.
The views omit MarketTwits rows whose duplicate processing is disabled; its
content flags remain available in the combined master and ready view.

`message_duplicate_filter_state` retains its established name for compatibility;
it now records the combined policy for MarketFeed. Its keep/skip counts describe
final eligibility, while the master retains the separate reason categories.
Only one accepted policy per channel is active.

## Simplified digest rules (v2)

The active classifier is `marketfeed_digest_v2.py`, with small schema2 settings
in `config/filter_digest.json`: compilation headings, mover headings, session
headings, minimum narrative sections3 and minimum company reports3.

There are no region lists, stock/company names, EPS/earnings/CEO terms, topic
categories or reaction-word lists in the active filter. A session title such as
"market open" identifies formatting; regions are not classification evidence.

- A heading alone never excludes. It must occur in heading position rather than
  inside an ordinary sentence such as "shares rose at the market open."
- Explicit compilation formats need separate substantive narrative sections.
  Greetings/session formats additionally require a structured narrative list.
- Mover compilations require separate ticker-led reports for at least3companies;
  report content need not include financial keywords. Repeated sections for one
  ticker and pure quotation grids do not qualify.
- Keep common-catalyst multi-asset reports, ambiguous shared-context reports,
  price boards, metadata-only tag lists and single-topic analysis of any length.
- Exact reviewed decisions remain hash-bound, separately from editable settings.
  New review additions preserve the confirmed reaction report906096, identify
  digest continuations and correct the old broad reaction-word protection.
- Ambiguous/unlabelled formats remain eligible unless reviewed. These are
  conservative structural heuristics, not a universal semantic classifier.

`marketfeed_digest_v1.py` and its schema1 loader remain historical sources, not
active decision logic. The stable command module `message_filter_pipeline_v1`
now runs processor `message-filter-pipeline-v2-structure`. Existing SQL columns
and the Fuzzy80%/120minute configuration remain unchanged.

The strict schema rejects the old financial/topic vocabulary keys and any
unknown settings, invalid headings or invalid counts. Each processing batch
uses one hash-bound configuration snapshot and validates it against SQL policy.
Candidate edits require historical comparison/review and an audited migration;
ordinary arrivals never silently reclassify history. Frozen sources and old
accepted results are preserved for audit/rollback.

## Historical migration

`python -m twits_mcp.message_filter_pipeline_v1 prepare --database <db> --output <new-dir>`
freezes input, policy/config and complete processing sources before computation.
It stages all stored MarketFeed results with digest-ineligible anchors removed.

Review/verify the candidate before installation. `install` requires the same code,
settings, parent policy and unchanged raw prefix, with no incomplete downloads.
It archives prior flags/state/runtime/queue in `previous_filters.sqlite3` and
atomically installs the combined table. MarketTwits flags are copied unchanged
at activation. Appends arriving during staging are queued for the new policy;
they are not lost, and their previous duplicate-only tail decisions are archived.
Raw rows, old research and frozen datasets are preserved.

This is an authorized one-time policy change. Ordinary arrivals still only
append; edits/deletions/backfills remain in reconciliation without automatic
history rewrites. Full repair/replacement requires an audited continuation.

## Ongoing download integration and recovery

Existing SQL queue/fences are retained. Download completion selects the combined
processor once the master table is installed. Up to32batches of500messages are
processed oldest-first using only preceding2h retained eligible anchors. Flags,
queue removal, counts and watermark/hash-chain update commit together. Failure
rolls back that batch; retries preserve queued work and prior results.

The running MCP/collector must be restarted **by the user** to load the new
dispatch code. No process is started/restarted by migration. Old code cannot
write through the compatibility views; unprocessed arrivals remain queued.

Finite recovery and completeness audit:

```powershell
.venv/Scripts/python.exe -m twits_mcp.message_filter_pipeline_v1 drain --database data/market_twits.sqlite3 --channel-id -1001263412188
.venv/Scripts/python.exe -m twits_mcp.message_filter_pipeline_v1 audit --database data/market_twits.sqlite3
```

The explicit audit scans all stored content hashes and checks complete coverage,
orphans and retained eligible anchors. It is not run every minute. An interrupted
download must first finish through its existing owner so its fence can clear.

## Reconcile a completed historical backfill

For older messages that put the accepted MarketFeed channel into stale state, use the explicit backfill driver with a new evidence folder.

```powershell
.venv/Scripts/python.exe -m twits_mcp.message_filter_backfill_v1 prepare --database data/market_twits.sqlite3 --output <new-evidence-folder>
.venv/Scripts/python.exe -m twits_mcp.message_filter_backfill_v1 install --database data/market_twits.sqlite3 --output <new-evidence-folder>
.venv/Scripts/python.exe -m twits_mcp.message_filter_pipeline_v1 drain --database data/market_twits.sqlite3 --channel-id -1001263412188
.venv/Scripts/python.exe -m twits_mcp.message_filter_pipeline_v1 audit --database data/market_twits.sqlite3
```

Review candidate counts, anchors and historical decision changes before installation. This driver requires the same accepted policy, checks the complete frozen raw prefix, archives previous flags and queue, and restores channel readiness atomically. The existing incremental processor remains selected and needs no reload.

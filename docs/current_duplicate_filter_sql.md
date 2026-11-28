# Current duplicate flags in SQLite — incremental workflow

**Superseded for the operational master:** MarketFeed now uses the combined
`message_filters_current` table. Follow the
[combined filtering guide](marketfeed_message_filters.md) for reads, audits and
recovery. The duplicate-only commands below describe the preserved parent;
legacy duplicate names are now read-only compatibility views.

Accepted policy remains RapidFuzz token_set_ratio80%/2h with v1.3.1 normalization,
refined guards and same-channel retained anchors. No digest filter is applied.

## Editable parameters

`config/filter_duplicate.json` is the source for the two editable parameters:

```json
{
  "threshold_percent": 80,
  "window_minutes": 120
}
```

Scorer, normalization, plurals, safeguards, channel partitioning and retained-only
anchors remain in versioned code. Both initial builds and incremental batches
read this file. Values are validated strictly; missing/invalid files do not fall
back to defaults. Each batch compares these values to the accepted SQL policy.
Editing them to a different policy holds new work for an explicit policy migration
rather than mixing new parameters with historical flags. The current 80/120 file
preserves the accepted policy/hash and all historical decisions.

The settings-loader handoff uses `adopt-settings` only for the known previous
processor with identical policy values. It updates processor version/hash metadata,
not filtering decisions, checkpoints, retries or reconciliation holds. New builds
freeze the resolved file under their `config/` folder. Existing frozen baselines
and original sources remain unchanged. A running MCP/collector needs a user restart
to load this new settings reader; no service restart is performed automatically.

## Operational workflow (supersedes the initial full-rebuild instructions below)

1. Raw inserts and queue entries commit together through SQLite triggers, even
   when a downloader has not yet loaded the new Python code.
2. `HistorySynchronizer` records a durable download fence before fetching. It
   continues to commit raw batches of500. Telegram delivers newest-first, so the
   queue is not processed until all requested missing ranges finish.
3. After a complete download, or a subsequent already-covered query, the sync
   hook releases fences whose complete coverage is confirmed and drains pending
   messages oldest-first in a thread outside the async event loop.
4. Each batch loads only retained anchors from the two hours preceding its
   first message. Kept new messages become anchors; skips do not. A SQLite write
   transaction serializes processors and atomically inserts new flags, removes
   queue entries and advances the chronological watermark/counts/hash chain.
5. Existing historical flag rows are never updated/deleted by this normal path.
   No pending row is silently treated as keep. A failed transaction rolls back
   flags and checkpoint together. A failed processing call records `last_error`
   and leaves work queued for the next download/cache hit or explicit drain.

The automatic hook requires the user to restart the MCP/collector to load changed
Python code. No service is started/restarted by this implementation. Until reload,
SQL triggers still capture raw changes, but the old process cannot drain them or
record download fences. Do not manually drain during a legacy in-flight download.
There is no new daemon, scheduler or timed task. External SQL downloaders get the
queue triggers but must call the documented fence/drain APIs themselves.

## Tables and identity

- `message_duplicates_current`: the single accepted keep/skip master, same schema
  and historical rows as before. No alternative research run selector.
- `message_duplicate_filter_state`: accepted policy/master epoch and live processed
  counts/time coverage. Its `input_digest` remains the initial full-baseline digest;
  it is **not** a claim to hash raw data after incremental appends.
- `duplicate_filter_runtime`: chronological `(timestamp,message_id)` watermark,
  immutable baseline digest, rolling committed-batch hash, counter, last error,
  last processing time and pinned processor version/source hash.
- `duplicate_filter_pending`: durable keyed queue, `append` or `reconcile`, with
  reason and enqueue time. Retries coalesce, rather than duplicate work.
- `duplicate_filter_downloads`: active/interrupted raw download ranges; any fence
  blocks a channel's incremental drain. Successful coverage clears old fences.
- `message_duplicates_ready`: existing flags with matching accepted policy/epoch
  when the channel is not stale. **This view alone does not prove new arrivals
  have been processed.** Use the readiness function first.

All appends retain the accepted policy hash and master epoch `build_id`; their
own `computed_at_utc` records calculation time. Runtime hash/counter provides
incremental processing provenance. Batch results and queue removal are atomic;
full historical digests are not recalculated each minute.

## Edits, backfills and reconciliation

An insertion strictly after the watermark is ordinary append work. Equal-time
IDs use numeric ordering. Older insertions, text/time/key edits or deletions
enter the reconciliation queue and mark the channel stale. Metadata-only view,
hashtag or URL updates do not affect this text/timestamp policy.

A channel with reconciliation work is held, including new appends; historical
rows remain available for diagnosis but are excluded from the ready view. This
implementation intentionally does not silently repair history or approve a new
first message. Recovery of historical changes and policy changes requires an
explicit audited reconciliation/migration. The old full-replacement command now
refuses to overwrite an incremental master without such a migration.

Interrupted raw downloads preserve committed partial rows and an interrupted
fence. Resume the missing download interval; filtering resumes only when its
whole coverage is recorded. A missing-data audit can requeue lost append work;
changed/orphaned records are held for reconciliation. It does not rewrite flags.

## Commands

One-time migration, idempotent and without changing historical decisions:

```powershell
.venv/Scripts/python.exe -m twits_mcp.duplicate_filter_incremental_v1 migrate --database data/market_twits.sqlite3
```

Finite recovery after a completed download (channel IDs from config):

```powershell
.venv/Scripts/python.exe -m twits_mcp.duplicate_filter_incremental_v1 drain --database data/market_twits.sqlite3 --channel-id -1001263412188
```

Each drain is bounded to32batches of500; any remainder stays queued and is picked
up by the next hook/drain. Worker errors and blocked states are returned in
`sync.duplicate_filter`, rather than making a completed raw download disappear.

Cold completeness audit (scans raw content; not part of every-minute processing):

```powershell
.venv/Scripts/python.exe -m twits_mcp.duplicate_filter_incremental_v1 audit --database data/market_twits.sqlite3
# Add --repair-missing to requeue uncovered rows and hold changed/orphaned inputs.
```

## Downstream readiness

In a read transaction, call
`duplicate_filter_incremental_v1.require_ready(connection,channel_id,start,end)`
using `connect()` or a sqlite connection with `sqlite3.Row`. It verifies accepted
policy, no unresolved stale state or incomplete download, and no missing/mismatched
flags in the requested date scope. Then join raw messages to
`message_duplicates_ready` with `decision='keep'` **in that same transaction**.
Freeze selected IDs/text hashes/policy identity in the downstream job. This
readiness API is provided; existing downstream selection has not been changed.

Routine readiness uses indexes/IDs/timestamps and trigger invalidation; explicit
`audit` additionally hashes all raw texts and detects orphan flags. Raw download
coverage is separately required to establish that Telegram history was fetched.
Neither filtering completeness nor a timestamp watermark proves download coverage.


Initial baseline evidence: [full-history installation](../research/dedup/sql_current_rapidfuzz80_2h_20261104_v1/REPORT.md).

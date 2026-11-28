# Shared filtered message loading

We created one reader because raw SQL queries and saved evidence files could
bypass the digest and duplicate exclusions. New processing should receive the
same eligible original messages regardless of the asset or calling workflow.
Internal jobs read SQL directly through this function; they do not call MCP HTTP.

## Rules and downloads

`message_filters_current` in `data/market_twits.sqlite3` is the authority.
`skip_processing=0` means eligible. MarketFeed checks structured digests and
reviewed independent-story compilations first, then RapidFuzz token_set_ratio
80% / 120 minutes against earlier retained originals across the full channel.
Length, paragraphs, regions/stock names or several assets responding to one event
alone do not make a digest. Normalization/guards and reviewed exceptions remain
in the accepted processor. Settings: `config/filter_digest.json` and
`config/filter_duplicate.json`. Other channels use their own accepted policies.
See [the filter contract](marketfeed_message_filters.md).

MCP calls that download missing messages, such as `get_messages` for an extended
range, save raw messages and queue them. The normal hook updates digest/duplicate
flags after the range finishes. Download fences prevent filtering a partial
newest-first Telegram stream. This is incremental, without historical rewrites.
Cached reads, message-by-ID reads and saved Background snapshots do not themselves
download or refresh flags. Raw MCP retrieval still returns raw messages,
including flagged ones. Published Background snapshots do not grow automatically.

## Python API

```python
from twits_mcp.message_loader import load_messages

batch = load_messages(
    'data/market_twits.sqlite3',
    channel_id=-1001263412188,
    source_name='marketfeed',
    start='2026-11-04T00:00:00Z',
    end_exclusive='2026-11-05T00:00:00Z',
)
messages = batch['messages']
# Save these with the run; do not send audit metadata to the model.
provenance = batch['provenance']
excluded = batch['excluded']
```

The UTC interval is `[start,end_exclusive)`. Naive/date-only values mean UTC.
The loader checks policy/readiness, pending queues, original text hashes and
timestamps within one read-only transaction. It never downloads, classifies,
writes SQL, calls a model or manages services. Missing/stale flags and unfinished
downloads fail clearly. Completeness concerns locally stored rows and their
flags, not proof of complete Telegram collection.

For saved Background or preselected judge inputs, pass `selected=records`.
Each record needs a positive numeric or matching source-prefixed `source_id`
and complete original `text`. Original fields/order remain intact. Supplied
text hashes/publication times must match SQL. Missing/edited/out-of-range rows,
another source or duplicate IDs fail. Ineligible rows are returned in `excluded`.
This applies to both `include` and `uncertain` evidence. Caller-supplied keep or
`eligibility_curated` metadata cannot bypass the SQL decision. A skipped duplicate
is never replaced automatically by its earlier anchor, even outside this list.

The response contains eligible `messages`, `excluded` original records with
separate filter details, and `provenance`: loader version/hash, scope/source,
policy/build, inventory of IDs/text hashes/decisions/anchors, counts and hash.

The reader validates the accepted producer policy/code/settings hashes without
loading RapidFuzz. The optional scoring package is needed by the filter producer,
not by a runtime that only reads its saved decisions.

## New runs and old runs

New Gold settings select Background candidate harness v3.3, construction runner
v1.13 (`construction_v14.py`) and headline runner v2.9 (`unattended_v19.py`).
Construction gates saved `include` and `uncertain` records before building context.
It also freezes full-window archive eligibility for retrieval reviews and
refinement examples. Preview scans and examples use eligible records only; the
complete raw archive remains a separate audit input.
Judge preparation gates supplied JSONL and preserves its original input locally.
Backend/model, prompts, Relay scheduling and recovery budgets remain unchanged.

Construction/judge run inputs include `message_filter.json` and
`filter_exclusions.json`. Background candidates include `filter_provenance.json`
and `filter_exclusions.json`. The exact loader source is copied/hash-pinned with
settings/preparation outputs. Mandatory Background workflow snapshots precede
candidate preparation; use a child output directory. Construction/judge launchers
create snapshots automatically. Source mappings are explicit instrument-scoped
`message_source_resource` bindings, with no Gold fallback.

For Background preparation, write a scope JSON containing `start_utc` and
`end_exclusive_utc`, then use:

```powershell
.venv/Scripts/python.exe -m twits_mcp.workflow_settings snapshot --run <new-run> --workflow asset_background --instrument gold --scope <scope.json>
.venv/Scripts/python.exe -m worldview_create.evidence_candidates_v3_3 --settings-run <new-run>
```

The second command consumes the copied profile/loader and frozen scope/settings;
outputs go to the run's `processing` child. Asset profile v2.8 supplies lexical
asset/movement patterns only; its historical digest-policy field is not applied
by v3.3. The accepted SQL policy is the eligibility authority.

Resume reads verified frozen inputs; it never rereads SQL flags or applies older
digest rules. Parent runners, accepted evidence and MCP Background r5 remain
preserved. Changed flags require a new preparation or audited continuation.
If readiness fails, finish the authorized download/reconciliation, then prepare
a new run. Do not suppress errors or run inference with missing flags.

Documentation/settings changes do not require an MCP restart. Changes to running
download-hook/server code do; only the user manages that service. The existing
hook was validated in the [live download check](../research/filters/incremental_live_check_20261105_v1/REPORT.md).

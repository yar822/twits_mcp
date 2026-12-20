# MarketTwits content-only integration

MarketTwits uses the shared `message_filters_current` master with the accepted
content-only rules from the December 4, 2026 historical validation, with the
settings v6 reversal of blanket `#обзор` and `#today` exclusions. Its policy
is `markettwits-content-only-v1`; its producer is
`markettwits_filter_pipeline_v1`; editable vocabulary/settings live in
`config/filter_markettwits.json`. Raw messages remain intact.

The legacy `digest_decision`, `digest_reason`, `digest_rule_version` and
`digest_details` columns store MarketTwits **content** eligibility, including
advertising and price-only exclusions, rather than asserting every excluded
message is a digest. `digest_details` stores all matched reasons/rules. Duplicate
status is explicitly `not_applied`, reason `deduplication_disabled`, with no
anchor/similarity/gap. The compatibility duplicate views omit these rows.

## Reading

For new MarketTwits preparations:

```python
from twits_mcp.message_loader_v2 import load_messages

data = load_messages(database, channel_id=-1001203560567,
    source_name="markettwits", start="2023-01-01",
    end_exclusive="2026-12-02")
```

This versioned dispatcher validates current accepted settings/code, pending work,
download fences, original IDs/text hashes and policy/build identities. It never
downloads or recalculates flags. It delegates other sources to the unchanged
`message_loader.py`. Existing Gold/BTC active workflow resource pins, frozen
runners and saved snapshots keep their exact previous code/inputs. The pinned
[v1 guide](shared_message_loader.md) remains intact.

MCP `get_messages(filtered=true)` and `search_messages(filtered=true)` route
through v2 readiness. Raw mode remains default. MarketTwits metadata reports
`content_policy`, `content_excluded`, `deduplication_enabled=false`, null fuzzy
settings and `duplicate_count_status="disabled"`; individual duplicate counts
are null. They are not zero measured reprints. MarketFeed fields/counts remain
unchanged. A changed accepted policy/result invalidates an old cursor.

## Downloads and incremental work

The existing storage download-completion hook selects this producer only when
MarketTwits has the installed content-only policy. Download fences are respected
until the requested traversal completes. A bounded transaction processes only
queued message IDs: append, text/date edit, late historical insert, or deletion.
There are no comparison anchors or whole-history recalculations. Other flags
remain byte-for-byte unchanged. Pending/failed work blocks filtered reads.
Settings/code changes fail closed and retain the queue; they do not silently
reclassify historical messages.

## Migration and archives

The finite source-scoped migration stages and replays all raw MarketTwits rows,
checks every reviewed export ID/text/time/decision/reason, freezes sources and
settings, and validates the unchanged raw prefix/parent state before install:

```powershell
.venv/Scripts/python.exe -m twits_mcp.markettwits_filter_pipeline_v1 prepare --database data/market_twits.sqlite3 --output <new-directory> --export <reviewed-filtered_messages.sqlite3>
.venv/Scripts/python.exe -m twits_mcp.markettwits_filter_pipeline_v1 install --database data/market_twits.sqlite3 --output <prepared-directory>
.venv/Scripts/python.exe -m twits_mcp.markettwits_filter_pipeline_v1 drain --database data/market_twits.sqlite3
```

Install archives previous MarketTwits flags/state/runtime/queues and the original
schema in `previous_markettwits_filters.sqlite3`. The master schema gains a
MarketTwits-specific disabled-deduplication branch, preserving existing other-
source constraints. All other source flags/state/runtime/queues are hashed before
and after the atomic rebuild and must match exactly. Append tails remain queued.
Installation is idempotent by explicit policy/build; changed prefixes, settings
or staged bytes fail before activation. A failed transactional install restores
the live database, while its archive remains as evidence; prepare a new audited
directory for another attempt.

Legacy **global table-rebuild** migration commands use the old schema and cannot
carry the new MarketTwits rows. They must not be used after activation. A future
MarketFeed policy/backfill migration needs a schema-aware migration version;
the old commands fail on the new rows rather than silently discarding them.
Ordinary MarketFeed downloads, incremental processing, reads and its accepted
digest/RapidFuzz policy continue through their unchanged producer.

Code/tool changes require the user to restart the existing MCP/collector. No
service is launched or restarted by the migration. Saved Background/judge
snapshots are not retroactively refreshed. New downstream jobs must use their
own authorized workflow snapshots and freeze the loader/policy/source inputs.

The deterministic rules have known recall/precision limits. Neither `#обзор` nor
`#today` alone excludes a message. Tagged messages can still match independent rules,
including advertisements, structured digests and price-only content. Price-only
exclusions remain intentional; mixed entertainment/financial information can
still be excluded. Retain the archived
weekly validation and create a new policy/results version when improving rules.

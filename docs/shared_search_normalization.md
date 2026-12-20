# Shared Russian/English search normalization

## Current MCP selection

MCP selects phrase-aware v4; existing pinned workflows retain conservative v3.
See [v4 compatibility, phrase semantics and maintenance](shared_search_normalization_v4.md).
The v3-only cutover account below is preserved history. V1/v2 remain retired;
the deleted bulk archive must not be recreated.

New application consumers use the single
[shared reader and literal retrieval API](shared_message_reader.md). MCP also
supports explicit `search_mode="normalized"`; `normalized=true` controls output.

`message_search_text` in `data/market_twits.sqlite3` materializes ordered search
text for eligible originals across MarketTwits and MarketFeed. Original messages,
eligibility policy, duplicate normalization and frozen workflow inputs are unchanged.

## Processing contract

The shared `search_normalization.normalize_text` entry point supports conservative
v3 only. Russian uses pinned pymorphy3 known dictionary analyses and changes a
word only when all known analyses agree on one lemma. Unknown and ambiguous words
remain as written. English uses the frozen conservative WordNet noun-plural
helper with acronym protection; it does not use Simplemma or attempt full verb/
adjective lemmatization. V2 entity/lexical overrides are not applied. Uncovered
forms belong in explicit search vocabulary, processed by this same version.

V1/v2 live data and processing are retired. Their verified derived-data archive
is outside the active database; frozen historical inputs and code remain intact.
See [v3-only cutover](shared_message_reader.md#v3-only-production-cutover).

Words are replaced in place. Punctuation, whitespace, line boundaries, numbers,
signs, URLs, hashtags, cashtags, mentions, numeric/mixed identifiers, an explicit
acronym allowlist and negation survive. No stopwords are removed; words are neither
sorted nor deduplicated. There is no translation, synonym expansion, contextual
part-of-speech model or general named-entity recognizer. Natural homographs remain unresolved; unknown and ambiguous words can remain
inflected, intentionally reducing recall. Normalized
text is retrieval material, not rewritten evidence or a semantic judgment.

For example:

```text
Санкции повысили ставки, цены выросли. Не снижали НДС.
санкция повысить ставки, цена вырасти. Не снижать НДС.

SANCTIONS RAISED RATES; raising rates
sanction RAISED RATES; raising rates
```

The normalizer identity seals implementation bytes, package versions, installed
library code and Russian/English dictionary hashes. The manifest is stored in
`message_search_normalizers`. Each derived row binds channel/message ID, original
text SHA256 and normalizer ID, with normalized output SHA256 and computation time.
Previous v1/v2 representations are retained only in the separate historical archive;
active readers require the current original and conservative v3 identity.

## Backfill and incremental maintenance

From the project directory, after installing the pinned project dependencies:

```powershell
.venv/Scripts/python.exe -m twits_mcp.message_search_store_v1 backfill --database data/market_twits.sqlite3 --source markettwits --channel-id -1001203560567
.venv/Scripts/python.exe -m twits_mcp.message_search_store_v1 backfill --database data/market_twits.sqlite3 --source marketfeed --channel-id -1001263412188
```

Backfill installs additive tables/triggers and walks the stored date range in
30-day windows through `message_loader_v2` (which delegates MarketFeed to the
original loader). It writes only missing current eligible representations in
bounded transactions. Rerunning resumes missing work without rewriting completed
rows. No Telegram requests, inference or service launches occur. Text/code changes
or eligibility reconciliation must complete before processing continues.
During backfill, a transient incomplete acquisition/filtering state is retried at
two-second intervals for up to 30 seconds per operation, with timestamped messages
in the log. Changed settings/policies fail immediately; no readiness wait launches
or repairs an owner-managed service.

Raw inserts/text edits/deletions and master eligibility inserts/changes enqueue
independent `message_search_pending` entries. Unique queue generations preserve
events arriving during processing. Views-only edits do not queue normalization.
The download-completion path drains this queue **after** existing source filtering;
only affected IDs are materialized. It reads affected months through the shared
loader, preserving current eligibility as the sole authority. Normalization errors
are returned as `sync.normalization.status='deferred'`, retaining pending work and
acquired originals. Cached reads do not populate normalization.

Explicit repair of pending work:

```powershell
.venv/Scripts/python.exe -m twits_mcp.message_search_store_v1 drain --database data/market_twits.sqlite3 --source markettwits --channel-id -1001203560567
```

After an audited eligibility-policy migration or normalizer upgrade, rerun backfill
for each affected source: this reinstalls triggers if a migration rebuilt the
master table and fills newly eligible historical coverage. Unchanged text/version
rows are reused. Do not edit frozen runs to adopt the new representation; new
consumers must explicitly freeze normalizer identity and selected normalized inputs.

## MCP output

The existing tools add optional strict boolean `normalized`, default `false`:

```json
{"channel":"markettwits","start":"2026-01-01","end":"2026-01-02","filtered":true,"normalized":true}
```

Use this with `get_messages`, or add `query` for `search_messages`. Each message
additionally includes `normalized_text`, `normalizer_id`, `source_text_sha256`.
Existing `text`/`raw_text` fields retain their existing behavior. The response also
includes `normalized=true` and the normalizer ID. **Search defaults to the original
literal substring**; the flag selects additional output. Set
`search_mode="normalized"` explicitly for normalized literal matching.

These two tools require `filtered=true` when `normalized=true`, because the shared
store covers eligible messages. Exact lookup supports:

```json
{"source":"marketfeed","message_id":855763,"normalized":true}
```

`get_message_by_id` still performs no downloads or computations. For normalized
output the original must currently be eligible and materialized. Missing IDs keep
their existing `found=false` response. Excluded originals, missing/stale records,
changed manifests, pending filtering and failed integrity checks raise explicit
errors; they never silently drop matches or substitute a different representation.
Original-only reads remain available independently of normalization readiness.

Cursor pages must keep `normalized`, `filtered`, channel, query and limit unchanged.
Normalized cursors additionally bind the normalizer identity. Existing original-only
cursor behavior is preserved. Restart pagination after a normalizer change.

Code/tool changes require the user to restart the existing MCP service and any
existing collector that should use the new download hook. This implementation
does not start, stop or restart them.

## Verification

Current cutover evidence: `research/normalization/retire_v1_v2_20261205_v1/`.
The initial v1 evidence below is historical and does not select an active policy.

Tests cover RU/EN forms, financial/negation protections, source isolation,
eligibility, idempotent backfill, queue updates, deletion, stale/corrupt data,
automatic download processing, cached-read behavior, tool schemas, finite MCP
dispatch and cursor version/mode binding. These checks do not establish linguistic
accuracy on the entire archive.

The initial archive backfill and integrity evidence live in
`research/normalization/shared_ru_en_20261204_v1/`. Concurrent source acquisition
required two audited resumptions; the completed verification and finite MCP calls
are in `research/normalization/shared_ru_en_20261204_v1_resume2/`. Verified coverage:
154,503 MarketTwits plus 605,425 MarketFeed eligible originals (759,928 total),
zero pending normalization at verification, 113 targeted tests passed. The source
archive continued receiving messages during backfill; global input identity
changes are recorded in the evidence. A subsequent read-only final check confirmed
stable raw/filter identities and complete normalization coverage.

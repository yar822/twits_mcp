# Phrase-aware RU/EN search v4

2026-12-09: MCP now selects `ru-en-search-normalization-v4-phrase-aware`.
The service owner must restart MCP to load the new code. No service is launched
or restarted by preparation/backfill. Start new pagination after the upgrade;
v3 normalized cursors fail identity validation under v4.

`normalized=true` adds stored text/version/hash and preserves original text.
For `search_messages`, `filtered=true, search_mode="normalized"` selects the
phrase-aware matcher; `normalized=true` independently selects output fields.
`get_messages` requires `filtered=true` for normalized output;
`get_message_by_id(..., normalized=true)` requires an eligible original.
Original substring search and the default output flags retain their behavior.

## Conservative text and explicit phrase families

V4 stores exactly the conservative v3 word projection. English keeps conservative
WordNet noun singularization and acronym protection (`AI` stays `AI`); it does
not promise verb lemmatization. Russian uses pinned known dictionary analyses
with one unanimous lemma; ambiguous/unknown forms stay unchanged. Original text,
order, negation, punctuation and protected identifiers remain available.

The shared v4 compiler recognizes only these complete query families:

- Банк / Банка / Банке / Банку / Банком России.
- Эльвира Набиуллина, Эльвиры / Эльвире / Эльвирой / Эльвирою Набиуллиной,
  Эльвиру Набиуллину.
- юаневая ликвидность, юаневой ликвидности, юаневую ликвидность,
  юаневой / юаневою ликвидностью, and the canonical query юаневый ликвидность.

Each family compiles to a finite, word-bounded, original-line regex with fixed
IGNORECASE and 1–3 horizontal whitespace characters between words. It applies
in include, exclude and unless groups with their existing Boolean scope.
Regex-looking strings stay literals; explicitly typed original regex remains
unchanged. No synonym, translation, aspect or event expansion is added.
Bare Набиуллиной and Набиуллине remain unguessed; rates and lexical verb families
still need explicit vocabulary. Ordinary банка/банке are never globally forced
to mean a financial institution.

Phrase queries scan the eligible requested window against originals. No lossy
FTS shortlist is inferred for original predicates. Ordinary literals retain the
index-first normalized search path. Narrow date windows bound phrase-query cost.

Corporate amounts still normalize рублей→рубль. Currency-subject and digital
ruble versus FX-event distinctions belong to explicit original-text predicates
and event vocabulary, not a change to morphology. The regression suite checks
these distinctions; v4 does not turn a broad AND rule into a semantic classifier.

## Versioned shared entry points

For new v4 consumers, use `message_reader_v4.load_messages` (`load` alias) and
`message_matching_v3.compile_rules` / `retrieve_messages`. Pin the exact
`normalizer_id` and freeze returned originals, normalized inputs and provenance.
`search_normalization_registry_v2` resolves exact v3/v4 identities; default is v4.
These modules delegate eligibility to the accepted source dispatcher, not a new
filter. Readers never download or compute normalization.

Existing `message_reader`, `message_matching_v1/v2`, `message_search_store_v1`,
`message_search_query_v2` and `search_normalization` retain exact v3 bytes for
hash-pinned workflows. Active workflow/publication settings and frozen runs are
not rebased. Migrate a workflow separately with versioned resources and review.

MCP and the current download CLI use `sync_v2`. Completed downloads drain queued
IDs through `message_search_store_v2`, materializing both v4 and compatibility v3
before acknowledging revisions. Cached reads do not drain or compute. Unchanged
history is not reprocessed during normal ingestion.

## Storage and finite maintenance

Both versions live in `message_search_text`, keyed by source ID, original hash
and exact normalizer ID. V4 backfill reuses integrity-checked v3 projections;
new originals compute their projection once per missing version. Database guards
allow the exact supported v3/v4 IDs and reject retired v1/v2 writers. Keep both
while live workflows remain pinned to v3. This adds derived rows; it does not
reduce storage. The existing FTS projection and counters include both versions.

Finite maintenance, without launching a service:

```powershell
.venv/Scripts/python.exe -m twits_mcp.message_search_store_v2 backfill --database data/market_twits.sqlite3 --source markettwits --channel-id -1001203560567
.venv/Scripts/python.exe -m twits_mcp.message_search_store_v2 backfill --database data/market_twits.sqlite3 --source marketfeed --channel-id -1001263412188
```

Use `drain` instead of `backfill` for an installed current producer's pending
queue. If an old v3 producer consumed new IDs before restart, rerun backfill to
fill missing v4 rows. The additive database migration also mirrors newly inserted
v3 projections into v4, because their text is exactly identical. Thus an already
running legacy collector continues populating v4 while awaiting its own reload;
this performs no morphology and retains the original hash/version guards.
Historical backfill is resumable and skips existing keys.
The deleted v1/v2 archive and its deletion tombstone remain untouched.

Evidence: [deployment and preservation audit](../research/normalization/shared_v4_20261209_v1/verification.json),
[tests](../research/normalization/shared_v4_20261209_v1/tests.txt). The earlier
rewriting `search_normalization_v4_candidate` remains an unregistered experiment;
its component-word search losses are avoided by this production design.

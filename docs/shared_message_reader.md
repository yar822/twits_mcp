# Shared message reader and normalized retrieval

MCP and new v4 consumers use the versioned `message_reader_v4` /
`message_matching_v3` path. Existing pinned workflows retain this guide's v3
implementations. See [v4 design and maintenance](shared_search_normalization_v4.md).

Current construction selection: [MX v6.3 simple](mx_simple_worldview_v1.md).
The following v6.1/v5 preparation accounts are preserved history; the reader and
normalizer semantics remain unchanged.

Current MX preparation now selects `universal-worldview-v6.1-keyword-guards`,
runner2.5, with v3 literals and explicit bounded original-text regex predicates.
See [typed keyword matching](shared_typed_keyword_matching.md). Its first
GLM-5.3 Max build for the 20 October 2025 cutoff is source-reviewed and registered.
The v6.1 revision adds branch-local exclusions, phrase/object guards and a
hash-bound two-sided keyword review; see [the workflow](mx_keyword_guard_workflow_v1.md).
The v5 cutover account below describes its preserved parent preparation.

## V3-only production cutover

The standalone bulk v1/v2 archive was subsequently **permanently deleted** at
user request. Only its counts/hashes and a deletion tombstone remain. The live
retirement metadata prevents the CLI from recreating an empty archive. Historical
frozen runs and published results remain intact. Disk compaction evidence is in
`research/normalization/permanent_delete_20261205_v1/`. The archival steps below
record the earlier cutover, not an available bulk archive or restore source.

Active normalization now supports only conservative v3. Explicit v1/v2 requests
fail with `Normalizer retired from active services`; no fallback or legacy
keyword processing is attempted. Legacy implementation files, frozen runs and
published outputs remain historical artifacts, not selectable service backends.

The v1/v2 derived rows and normalizer manifests are moved out of the live database
to the hash-verified SQLite archive recorded in
`research/normalization/retire_v1_v2_20261205_v1/`. `message_search_active_normalizer`
and SQLite insert/update guards reject legacy writers, including old already
imported code. Originals, eligibility flags and v3 text are unchanged. FTS and
maintained counts are updated by their existing deletion triggers. No VACUUM is
performed; SQLite can reuse the freed pages.

At the historical v5 cutover, MX preparations selected `universal-worldview-v5-conservative`, runner2.4
(`construction_v25`), `universal_inputs_v5`, normalized diagnostics2 and
acceptance5. The prompts request explicit surface variants appropriate to v3.
Only offline preparation/verification has run; v5 has not made model calls or
produced a new accepted worldview. Saved v4 publication and frozen runs remain.

The finite retirement CLI verifies a resumable archive before deleting live rows:

```powershell
.venv/Scripts/python.exe -m twits_mcp.message_search_retirement_v1 --database data/market_twits.sqlite3 --archive research/normalization/retire_v1_v2_20261205_v1/legacy_search.sqlite3
```

Use the original archive path to resume. Never point a historical frozen reader
at the v3-only live store expecting removed v1/v2 cache rows; its frozen inputs provide historical evidence. The standalone bulk archive has
been permanently deleted. Old process code must be
reloaded by its owner. MCP was stopped by the user for this cutover and is not
started automatically.

Version numbers in `message_loader_v2`, `message_search_store_v1`, matcher and
FTS helper filenames are independent component identities. Those helpers remain
in use with normalization v3; they are not legacy normalizer backends.

## Conservative normalization v3 (current source default)

`twits_mcp.search_normalization` now defaults to
`ru-en-search-normalization-v3-conservative`. One producer/reader/compiler entry
point and the existing derived-text store remain in use. V1/v2 source and frozen artifacts remain immutable, but they are no longer
selectable through active services. New MX workflows have been rebuilt for v3.

English uses the frozen pure WordNet noun-plural function from `noun_plurals_v1`,
with acronym and notation protection. It does not use Simplemma or attempt full
verb/adjective lemmatization. Examples: sanctions/bonds/taxes become
sanction/bond/tax, CREWS becomes crew, ETFS/IPOS become etf/ipo. ASKED, GROWING,
FIXED, WORST and conservative noun exceptions sales/rates/funds remain as written.
GS, FARS, JOLTS, ET, AWS and other reviewed acronyms are protected from noun rules.
Duplicate eligibility and its counter representation remain separate.

Russian uses only known dictionary analyses from pinned pymorphy3. A word changes
only when **all known analyses agree on one distinct lemma**. Unknown or ambiguous
words retain their surface form. Санкции/акции/доходности reduce to
санкция/акция/доходность; стали/ставки/марки/среднего and unknown
Набиуллиной/Сбера/допэмиссии remain as written. V2's entity/lexical overrides are
not applied by v3. This deliberately sacrifices some inflection recall to avoid
guessing. It does not resolve natural homographs such as Маска/person versus mask.

Important uncovered forms belong in explicit OR search vocabulary, using the
existing rule grammar, for example `['ставка', 'ставки']` or
`['Набиуллина', 'Набиуллиной']`. That vocabulary is frozen with the workflow/rules;
this change does not invent aliases, rewrite existing topics or promote workflows.
Messages and every keyword alternative still use the same selected normalizer.
No consumer-local morphology or repeated normalization is needed.

The ordered text projection retains identifiers, numbers/signs, URLs, tags,
negation, punctuation and line boundaries, with per-word script dispatch for
mixed-language text. Existing original plus normalized_text/hash/version columns,
FTS projection and MCP flags are unchanged. Missing coverage fails closed.

For new workflows intentionally bound to v3, freeze the selected Python import
closure and **all `manifest.project_resources`** (WordNet JSON and license), plus
the pinned installed Russian packages/dictionaries. The existing noun JSON is
already included in the installed package. Python-only import closure discovery
does not copy data files. Frozen historical code keeps its own resources; the active API rejects v1/v2.
Existing frozen workflows and their resources must not be retrofitted.

The finite backfill commands below now default to v3; they add rows beside old
versions. No service is restarted automatically. The MCP owner must restart it to
load this policy, then restart normalized pagination. A pre-restart process may
continue producing v2, so repeat finite backfill after restart if coverage is stale.
Evidence: `research/normalization/shared_v3_conservative_20261204_v1/`.

## Shared normalization v2 (retained historical policy)

The retained `ru-en-search-normalization-v2` policy was the shared default
before conservative v3. It remains selectable by exact normalizer identity.
It protects acronyms (including AI) and complete slash/ampersand spans such as
M/M, M&A and H&M before morphology, preserves single-letter units/initials,
corrects reviewed English dictionary errors and unifies selected noun families.
Shared explicit Russian entity aliases cover Набиуллина, Пауэлл, Силуанов,
Мосбиржа, Бессент and Зеленский. Unknown Russian predictions remain disabled.
Dependency versions are unchanged; v2 pins the complete v1 manifest plus its own
implementation, tokenizer, protections and alias/correction vocabulary.

This remains a conservative search projection. Ambiguous `rose` and `стали`
are not contextually disambiguated. Meeting/opening/warning families prefer
the noun canonical form; verbal senses are not inferred. Entity aliases are
explicit reviewed families, not general named-entity resolution or translation.
Original text remains the evidence and model input.

V2 is additive in the existing `message_search_text` primary key: old v1 rows
and manifests remain stored and FTS indexes both versions. Exact v1 identities were supported during that earlier migration. The current
v3-only API rejects them; historical processing uses frozen artifacts. `search_normalization_v1.py` and frozen run copies are unchanged.
The legacy worldview diagnostics helper explicitly pins v1; active workflow
settings/publications and frozen snapshots are not promoted to v2 by this change.

Finite migration/recovery (idempotent, eligible messages only):

```powershell
.venv/Scripts/python.exe -m twits_mcp.message_search_store_v1 backfill --database data/market_twits.sqlite3 --source markettwits --channel-id -1001203560567
.venv/Scripts/python.exe -m twits_mcp.message_search_store_v1 backfill --database data/market_twits.sqlite3 --source marketfeed --channel-id -1001263412188
```

An optional `--normalizer-id` selects an exact supported identity. The normal
incremental download path uses the current default after the MCP owner restarts
the service. Reads never compute missing normalization; a missing v2 row fails
explicitly. A still-running old process continues using v1; if it acquires or
edits messages before restart, repeat the finite backfill afterward. Restart
pagination across the normalizer change. No automatic service restart occurs.

Verification and migration evidence:
`research/normalization/shared_v2_20261204_v1/`.

## Index-first search optimization

`shared-message-reader-v2-index-first` routes normalized MCP searches through
`message_search_query_v2`. The normalizer, compiled literal semantics, original
search mode and public tool arguments are unchanged. Existing cursors remain
compatible when their matching result inventory, normalizer and matcher match.

Each query uses one read-only SQLite snapshot. It validates accepted source
readiness and the complete requested window first. SQL aggregates verify original
hashes/flag identities for all in-window originals and normalized coverage/output
hashes for all eligible rows, including nonmatching and off-page rows. Hashing
still reads window text within SQL; it is deliberately retained for integrity.
The engine does not create whole-window original-record objects or normalize
messages again. Scoped FTS preselection returns candidate IDs, literal matching
checks only candidate normalized text, and original records are materialized only
for the requested result page. Punctuation-only, empty and cache-unavailable queries
use the same normalized-store semantics, with complete counts and result hashes.

Counts, ordering, pagination, duplicate-count cutoffs, returned metadata and result
fingerprints are unchanged. The full pipeline shares a snapshot, so a concurrent
edit cannot combine old flags with new original/normalized text. Missing or corrupt
nonmatches still block the response; optimization never hides them behind FTS.

`message_search_fts_metrics` maintains the source row count using transactional
insert/delete triggers. Queries compare it with the independent FTS document
count instead of recounting the much larger normalized-text table. Existing caches
without metrics retain their safe previous count check. Normal index builds now
install the metadata automatically; an existing built index needs only:

```powershell
.venv/Scripts/python.exe -m twits_mcp.message_search_index_v1 --database data/market_twits.sqlite3 --install-metrics
```

This finite metadata migration does not rebuild FTS, normalize messages or change
originals/eligibility. Counter triggers are checked before use. FTS itself retains
the previously installed insert/update/delete maintenance and integrity checks.

The migration has been applied to the master archive. Warm, paired five-round
benchmarks against saved exact pre-optimization reader/index source copies used
the same November25–December2exclusive scope and returned identical records,
normalization, counts, metadata and fingerprints:

| Source/query | Previous indexed search | Index-first search | Speedup |
| --- | ---: | ---: | ---: |
| MT `санкции` | 586.562ms | 93.167ms | 6.30x |
| MF `raising rates` | 464.015ms | 157.180ms | 2.95x |

Each returned three matches and loaded three original records, while validating
879MT/3686MF raw rows (823/3170eligible). Ten further real-scope comparisons also
agreed, including scan-only punctuation, empty query and continuation pages.
These are local warm-cache timings, not new live HTTP measurements or a guarantee
for every query/window. Broad-query integrity checks still scale with the window.

Evidence: `research/normalization/index_first_20261204_v1/`. Finite MCP dispatch
passes both sources; 148 targeted tests pass, including nonmatching corruption,
maintained counters, mixed UTC offsets, count/page equivalence and concurrent
edits. The user must restart MCP to load this new query engine; no service was
started or restarted by the optimization.

New consumers use one entry point:

```python
from twits_mcp import message_reader

data = message_reader.load(
    database,
    channel_id=-1001203560567,
    source_name="markettwits",
    start="2026-11-25",
    end_exclusive="2026-12-02",
    normalized=True,
    # normalizer_id=selected_v3_identity,  # require the exact active version
)
```

The result retains `messages`, `excluded` and `provenance` from the accepted
source-specific eligibility loader. Eligible messages retain complete original
`text` and gain `normalized_text`, `normalizer_id` and `source_text_sha256`.
Provenance additionally seals reader implementation, normalizer ID, normalized
input/output inventory hashes and coverage. `normalized=False` explicitly selects
original-only compatibility. The facade never downloads or normalizes messages.
It checks expected version, originals, flags, manifest, derived hashes and complete
coverage. Bulk attachment uses bounded joins in one read transaction; optimistic
source-state seals detect changes between eligibility loading and attachment.

MCP filtered reads and normalized exact lookup use this facade. The legacy
`message_search_store_v1.read_records` name delegates to the same bulk reader.

## Literal retrieval

```python
from twits_mcp.message_matching_v1 import retrieve_messages

data = retrieve_messages(
    database,
    channel_id=-1001263412188,
    source_name="marketfeed",
    start="2026-11-25",
    end_exclusive="2026-12-02",
    topics=[{"id": "rates", "keyword_rules": [[["raise rates", "повышать ставки"]]]}],
)
```

This returns selected `messages`, `all_eligible_messages`, exclusions/provenance,
and `retrieval.compiled_rules` plus per-source topic decisions. Rules are OR
alternatives of AND groups, with literal OR phrases within each group. Existing
`include`/`exclude`/`unless` structures retain rule-local boolean semantics.

Literals are compiled once with the pinned normalizer; matching uses stored text,
case-insensitive word boundaries and flexible horizontal whitespace. Phrases do
not bridge line breaks. Punctuation-only phrases such as `%` remain searchable;
numeric signs survive. Compiled rules are plain JSON and matching requires their
exact normalizer ID. Frozen matching needs neither SQL nor lemmatization.

Use the mandatory workflow snapshot mechanism for new runs. Record the retrieval
version/binding as an effective choice and freeze selected original/normalized
records, compiled rules, manifests and complete dependencies. Send only the
original numeric ID/text allowlist to model requests. Existing frozen inputs are
never replaced by the new reader.

**Adoption boundary:** MCP adopts the new reader and literal matcher. Existing
pinned Background/judge harnesses, raw-regex profiles, Gold story relevance/ranking
adapters and historical Gold FTS v1 remain compatible. They are not silently
promoted to different candidate selections. New workflow versions can use this
common retrieval API with copied resources and reviewed profiles. Regex syntax
stays on its declared original-text route until deliberately replaced by literals.
Domain synonyms, entity aliases and semantic/ranking gates remain explicit task
logic. Duplicate filtering retains its accepted pre-eligibility policy.

## MCP search and derived index

`search_messages` accepts `search_mode="original"` (default) or `"normalized"`.
Normalized mode requires `filtered=true`, normalizes the query with the same
version, and searches stored eligible normalized text as a whole-word ordered
literal phrase. The independent `normalized=true` option controls response fields:

```json
{"channel":"marketfeed","query":"raise rates","start":"2026-11-25","end":"2026-12-02","filtered":true,"search_mode":"normalized","normalized":true}
```

Counts/pagination follow matching and eligibility. The complete requested eligible
window must have current normalization, including off-page messages. Missing
records never disappear from counts. Exclusion counts in normalized mode concern
eligible normalized text only; excluded originals have no normalized representation.
Cursors bind search mode and matcher version as well as existing query/normalizer
bindings. Existing original-search behavior remains the default.

`message_search_fts` is an external-content FTS5 projection of the master
`message_search_text` rows. It is not another lemma source. Source/message/hash/
version joins isolate results; final literal matching verifies punctuation,
numbers, signs and line boundaries after preselection. SQL triggers keep the cache
aligned with normalized inserts/edits/deletes.

```powershell
.venv/Scripts/python.exe -m twits_mcp.message_search_index_v1 --database data/market_twits.sqlite3
# Reset only the disposable index when repair is needed:
.venv/Scripts/python.exe -m twits_mcp.message_search_index_v1 --database data/market_twits.sqlite3 --rebuild
```

The finite resumable build uses bounded transactions and validates index integrity
before marking it ready. An absent/building cache scans the same normalized store;
it never falls back to original matching. Detected index-coverage mismatch raises
a repair error. Punctuation-only queries use the normalized scan.

## Verification and limitations

Evidence: `research/normalization/shared_reader_adoption_20261204_v1/`.
On the same seven-day scope, old/new Gold literal topic matching was 4/4 of 823 MT
sources and 276/298 of 3,170 MF sources. Twenty-five MF sources gained topics,
including some already matched elsewhere; no topics were lost. These counts do
not establish relevance gains. Raw-regex profile routes were unchanged, and all
ten RU/EN/numeric index-versus-scan comparisons agreed. Index build covered 759,953
stored normalized records in 18.388 seconds; raw messages/filter hashes unchanged.

Some gained matches are broad foreign-rate context. Existing dictionary ambiguity
is also visible, including `AI` interpreted as a word. Normalization is not entity
recognition or semantic understanding. Asset-specific adoption needs source review;
old/default workflow bindings are deliberately preserved by this infrastructure
change. No inference, publication/default promotion or service lifecycle actions
occurred. MCP must be restarted by its owner to load the new implementation/schema.

Live HTTP verification after the owner's restart is recorded in
`research/mcp_checks/shared_reader_live_20261204_v1/verification.json`: all three
message tools and both source languages pass, including the new normalized search
mode and shared FTS. A stale-statistics channel-first query plan initially caused
a timeout. Refreshing optimizer statistics repaired the running endpoint; explicit
FTS-leading CROSS JOIN order now protects source code against the same plan even
without statistics. Index builds also ANALYZE the normalized/filter tables. This
changes optimizer metadata only. The additional source safeguard loads at the next
normal restart; live searches already pass with the repaired statistics.

# Versioned published headline judgments

The MCP registry `config/judge_publication.json` is read on every request.
Registering an immutable dataset or promoting an existing configuration needs no
server restart. Code/tool-schema changes need one manual restart. The older
`get_asset_messages(view="v2_glm53_low")` remains separate.

## Current Gold default

- Configuration: `gold-judge294-world257-glm53-low`.
- Dataset: `gold_judge294_world257_dated_with_legacy_warmup_20261102_v1`.
- Judge `light-worldview-judge-v2.9.4-draft`, worldview construction
  `light-worldview-v2.5.7`, ZCode CLI / GLM-5.3 Low.
- Three immutable segments, with worldview cutoffs of 20 October 2025,
  20 February 2026 and 20 June 2026; coverage ends exclusively
  1 November 2026, 18:46:13 UTC.
- 40,507 public judged rows, 2,992 High; 380 held available only through
  `status="held"` or `"all"`.372 explicit digest/policy exclusions remain outside
  public news rows; they are counted in manifest/exclusion metadata. No live
  keyword or digest filtering is rerun when reading.

The three current runs contain 39,863 accepted outputs before those 372 exclusions. The default also copies 1,016 legacy warmup judgments (61 High) from 10–19 October 2025. Their original judge v2.8/worldview v2.5.4 configuration and availability are retained in each row and the explicit `retrospective_legacy_warmup` segment. Main configuration fields describe the later v2.9.4 results; they do not relabel warmup. All current later-period judgments remain unchanged.
Semantic `kind="uncertain",strength="pending"` is a valid judgment, not a
technical failure. Held inputs have null judgment fields and a separate reason;
they never become Low or unrelated. Original numeric IDs and full original text
are preserved. Topics are the exact names from each row's bound worldview.

Inference settings and MCP publication defaults are separate. The newer saved
v2.9.5 draft is not relabeled onto these v2.9.4 results. Publishing does not start
inference, replace active workflow settings, or manage any service.

## Discover and query

```json
{"asset":"gold","as_of":"2026-03-01"}
```

Call `list_judge_datasets` with those arguments to see published configurations,
exact datasets, default/preferred flags and eligible dated segments. Omit
`as_of` to discover all registered dates. Optional `configuration_version`
restricts listing to one configuration.

```json
{"asset":"gold","as_of":"2026-03-01","strength":"high","limit":100}
```

Call `get_judged_messages` with those arguments. Resolution selects the explicit
instrument default configuration first, then its explicitly preferred dataset.
An exact `configuration_version` overrides the default. An exact `dataset_id`
selects an immutable revision; if both are provided they must agree. No missing
instrument/version/date falls back to Gold, another configuration or a future
worldview. Explicit errors include `no_default_judge_configuration`,
`unknown_judge_configuration`, `ambiguous_judge_dataset`,
`no_eligible_worldview` and `not_available_as_of`.

Configuration identity includes judge, worldview construction family, backend,
model/reasoning and output contract. It is not simply a newest-filename choice.
Several datasets under the same configuration require an explicit dataset
preference; the reader never sorts filenames to choose one.

## Time and availability

`as_of` is strictly YYYY-MM-DD, interpreted at 00:00 UTC. Worldview cutoffs at or
before that boundary are eligible; headlines at or after it are excluded. This
also prevents a future `end` from leaking later headlines into an as-of query.
The selected dataset is retrospective by default:

- `availability_mode="historical_cutoff"`: historical evidence cutoff must be
  eligible. Later construction/judging/publication is explicitly permitted.
- `availability_mode="strict_available"`: requires `as_of`, and additionally
  checks actual worldview availability, completed judgments, dataset export and
  registry availability by that boundary. Completed-run audit time conservatively
  establishes classification availability; it is not an inferred earlier time. Individual classification/record availability is
  checked too. The freshly published dataset was not available during 2025/early
  2026 even though it describes those historical periods.

The response reports the exact resolved dataset/configuration/hash, availability
mode, latest eligible worldview cutoff and eligible segments. A range spanning
several months uses the appropriate dated segment for each headline: the
February worldview is never applied backward to October headlines, and the
October worldview is not carried forward past the February cutoff. Segment
coverage gaps are reported separately; missing selected news is not unrelated.
No later worldview or raw archive is fetched to fill coverage.

`start` and `end` filter publication time. They remain inclusive for compatibility;
a date-only `end` includes that UTC day. A supplied `as_of` adds an exclusive
upper bound at day start. Without `as_of`, omitted date bounds use the complete
saved dataset coverage. Metadata distinguishes requested coverage from actual
selected rows and any uncovered intervals. Explicit dataset selection does not
bypass a supplied `as_of`.

## Filters and pagination

Omit `strength` to include all valid kinds/grades; supplied High/Medium/Low is an
exact grade, not cumulative. Optional `kind`, exact `topic` name and numeric
`source_ids` further narrow results. `status="judged"` is default; `"held"`,
`"technical_pending"` and `"all"` remain separate. The new dataset has no
technical_pending rows; the legacy dataset retains its original 78.

Page limits 1–500, default 100. Keep filters and page size unchanged. Version2
cursors pin the exact dataset/hash and query. A default promotion or registration
does not mix revisions midway through an existing page sequence. The old
pre-upgrade cursor format cannot pin dataset IDs; restart pagination once when
migrating from that reader. Corrupt hashes, changed exact IDs, inconsistent
segments or query/cursor changes fail closed.

Public metadata and rows are allowlisted recursively: no keyword rules, local
paths, source-run files, model echoes or runtime credentials. Segment and row
metadata identify the exact worldview version/hash/cutoff and model. The
publication audit/provenance files remain local. MCP reads never infer or fetch.

## Story context for selected Highs

Wind can call `get_judge_story_context` after selecting Highs through
`get_judged_messages`. Pass the exact dataset ID and the High source IDs.
Omit `cutoff` to see each story as of its own High's publication time. In that
mode, the response shows `cutoff_mode: "anchor_publication"` and each known
source gets its own `cutoff`. To evaluate all sources at a Wind assessment
time, pass an explicit inclusive timestamp with a UTC offset. Example request:

```json
{
  "dataset_id": "gold_judge299_with_judge2913_fallback_20261115_v1",
  "source_ids": [887803, 890431],
  "cutoff": "2026-02-18T01:55:00Z",
  "availability_mode": "historical_cutoff"
}
```

The response includes one context per unique requested ID. A `linked`
context returns a chronological list of eligible Medium and High reports
with the original source facts, publication times and saved grades. The
first-report and latest-material-update clocks are calculated from the
eligible reports. At a later assessment cutoff, the same story can include
additional reports already published by then. A repeat does not advance
the update clock. An eligible High without linked evidence has
`status: "no_linked_story"` and `story: null`. A future anchor has
`status: "after_cutoff"`.

The separate `config/judge_story_publication.json` registry pins reviewed
story and summary files to the exact Judge manifest. A registered snapshot
takes precedence. For any published Gold Judge dataset without one, the
first lookup runs the deterministic story rules over its saved Medium and
High rows and writes a cache in `data/judge_story_cache/`. Later lookups
reuse it, including across server restarts. The cache key includes the
dataset ID, Judge manifest hash, and rules implementation hash. A different
dataset or changed rules gets a separate cache. The response's `snapshot`
shows whether the lookup used a registered snapshot or a rules cache and
whether the cache already existed.

The historical mode allows a retrospective reconstruction and applies the
original publication times and worldview cutoff. `strict_available`
also requires that the story registration or cache build, Judge dataset,
worldview and classifications were actually available by the requested
timestamp. The lookup makes no model calls or Telegram fetches. A running
MCP process needs a manual restart to load tool code changes.

## Prepare story search metadata for published Highs

### Saved relationship pilot in the same tool

`get_judge_story_context` includes `story_relationships` for registered pilot
anchors. Publication in `config/judge_story_relationships.json` pins the Judge
manifest, saved packets, frozen evidence and review notes. The June 20 pilot
covers three GLM and eight Terra High selections, representing ten unique
headlines. Other requests continue using their deterministic timelines.

`status` and `story` retain their deterministic meaning. A context may have
`status: "no_linked_story"` and `relationship_status: "available"`: the pilot
provides context while the deterministic rules have no event timeline.
`story_relationships.reports` preserves original text, publication time,
source link, saved Judge provenance within the selected history, Sonnet reasoning
and supporting quotes. It distinguishes `same_event`,
`development_of_story` and `background`. Unrelated and uncertain pairs are
omitted. Each report is marked `pilot_provisional` and exposes applicable review
notes. `provisional_event_role` is diagnostic. Event clocks remain supplied by
the deterministic `story` field.

The tool applies the cutoff and lookback to saved reports and validates exact
quotes and source identities. Strict availability additionally gates pilot
publication and per-report Judge availability, excluding archive-only evidence
without historical ingestion timing. The tool does not invoke Sonnet, Qwen or
archive downloads. Restart MCP after installing this code.

### Dated history collections for deterministic timelines

`get_judge_story_context` also accepts `history_collection_id` and
`lookback_days` (1–365, default 21). The explicit dataset remains the anchor
grade source. When a dataset has a history default in
`config/judge_story_history.json`, the tool loads its hash-bound collection
from `config/judge_story_history/`. Collections pin dated Judge manifests and
topic aliases. Members must be contiguous and nonoverlapping, with unique source
IDs. Invalid scopes, changed hashes and conflicting IDs fail validation.

The Gold GLM collection joins October 10, 2025–February 20, 2026,
February 21–June 19 and June 20–October 19. A separate Terra collection shares
the first two GLM datasets and uses Terra for the final period. Each dataset has
an explicit history default. Supply an exact collection ID to reproduce that
selection. Future revisions must use new collection files and preserve old pins.

The tool reconstructs existing deterministic event keys over the combined
saved High/Medium rows and caches by collection and implementation hashes.
Each request retains evidence from the High's publication minus the lookback
through the assessment cutoff. First-report and material-update clocks are
recomputed within this visible window. Reports include `dataset_id`;
`history_datasets` pins their Judge manifests and configurations.
`history_coverage_complete` indicates whether the collection covers the
requested window. Collection retrieval supports existing event rules, including
CPI and payrolls. A shared geopolitical topic alone does not establish a link.

Registration of a new Judge dataset does not append it automatically. Create and
validate a new immutable collection revision and explicitly select its dataset
defaults. No inference or archive downloads are involved. Strict availability
also requires the collection and its generated cache to exist by the cutoff.
An MCP restart is required to load this tool code change.

Run `python -m twits_mcp.gold_story_metadata prepare --dataset-id <id>
--start <inclusive UTC start> --end <exclusive UTC end> --output <new directory>`
to freeze the exact dataset, High source IDs, original text, extraction prompt
and execution settings. Preparation makes no model calls.

Run `python -m twits_mcp.gold_story_metadata run --output <directory>` to
extract metadata with GLM-5.3 Low via Relay. To use Haiku 5.5 Low via Relay,
pass `--model claude-haiku-5-5` at preparation. The request contains only the
headlines and IDs. Accepted records go to `metadata.json`. The accompanying
`search_plans.json` holds AND groups of OR aliases and separate date, value
and claim-status fields for later candidate verification. A plan with too
little identifying information is marked `insufficient_identity`.

Run `python -m twits_mcp.gold_story_search --metadata-run <directory>
--output <new search directory>` to apply the metadata offline. The shared
loader supplies eligible archive headlines, including ones without a Judge
grade. Each anchor searches strictly earlier headlines and emits original
texts and timestamps for candidate verification. The archive snapshot
provenance, applied metadata and any local field repairs are saved alongside
the candidates. MCP continues to use its existing rules.

## Collect semantic stories for selected Highs

`collect_judge_story_context` takes the same `dataset_id`, `source_ids`, optional
`cutoff`, `asset`, and `availability_mode` as `get_judge_story_context`. It
uses a completed collection bound to the exact Judge manifest. Without a cutoff
each High uses its own publication timestamp.
Set `lookback_days` (1–365, default 21) to change how far before each High the
fallback keyword search looks outside the Judge dataset. Recognized developments
use their own search windows.

The offline workflow discovers durable story tags and keyword groups from
Highs, reviews/merges the registry, then semantically assigns judged headlines
using their saved topics. The lookup screens same-story Judge reports and
eligible MarketFeed originals for relevance to each High. Recognized anchors use
specific evidence such as a survey measure, release window, nomination, or
tariff deadline and rate. CPI commentary can recover an earlier official
print through a comparable US reading across story tags. Other anchors use a
configurable lookback and require overlap with the anchor lead in addition to the
story keywords for archive retrieval. Results are ranked by relevance.
`same_story_report_count` gives the eligible same-tag Judge pool size,
`judged_report_count` gives the number of relevant Judge reports, and
`relevance_rule` identifies the rule used. Archive candidates remain
unverified. The tool returns up to ten judged reports and eight archive hits
per story.
Older fallback matches beyond 21 days are returned separately in
`archive_background_candidates` (up to four per story).
Strict availability omits archive hits when archival ingestion timing cannot
be verified. The lookup makes no model calls or Telegram fetches.

Build or refresh the local archive full-text index with
`python -m twits_mcp.gold_story_archive_index`. It indexes eligible originals
from the shared message loader. Normal MarketFeed sync refreshes a built index
after accepted filter appends. External archive changes can be picked up by
running the same command. Filter rebuilds replace the indexed documents
transactionally. Lookups use the shared loader scan while the index is missing
or stale. `archive_search_backend`, `archive_index_revision`, and
`archive_cache_hit` report which path was used.

Prepare and run the stages with
`python -m twits_mcp.gold_story_collection prepare --dataset-id <id> --output <new directory>`,
then `discover --output <directory>` and `assign --output <directory>` using
the same module. Review the discovery output between the last two commands.
The assignment stage expects `discovery_reviewed.json` with the reviewed
`stories`, `unresolved`, and `audit.original_sha256` for the original
`discovery.json`. Retain both files for provenance. For the Gold v2.9.16
collection, see
[`discovery_reviewed.json`](../research/reviews/gold/story_collection_2916_sonnet55_20261116_v1/discovery_reviewed.json).
Once the collection finishes, publish it with
`python -m twits_mcp.judge_story_collection_publish --output <run directory>`.
A running MCP service needs a restart to expose the new tool.

## Collect stories with Qwen embeddings

`collect_judge_story_context_embedding` is the separate
`gold-story-qwen3-embedding-v1` tool. It has the same inputs as
`collect_judge_story_context`. The initial index covers October 20–26, 2025
UTC. The response gives the indexed range and flags incomplete coverage for
each High. A `lookback_days` value governs the vector search, within the
installed index coverage.

The tool selects the 32 nearest eligible earlier headlines by vector
similarity and checks development or release details before returning up to
five `related_reports` and three `background_candidates`. Relations are
rule-supported. The response preserves original text, publication time,
source link, and a Judge grade when the indexed original matches the
published Judge record. The 15 original pilot Highs have precomputed query
vectors. Other supported Highs use the configured local LM Studio
Qwen3-Embedding-0.6B Q8_0 endpoint on a cache miss. The tool makes no
generative calls or Telegram downloads.

Refresh or extend the index explicitly with
`python -m twits_mcp.gold_story_embedding_index --start <inclusive UTC timestamp> --end-exclusive <exclusive UTC timestamp>`.
Supply the entire intended window, including the old range when extending it.
The refresh reuses vectors for unchanged eligible texts and embeds new or
changed texts locally. Reconciliation removes newly excluded entries. The
matching pilot can be imported with `--import-pilot <run directory>` without
embedding calls. Restart the running MCP service to expose the new tool.

## Register and promote without restart

```powershell
python -m twits_mcp.judge_promotion identity
python -m twits_mcp.judge_promotion register --asset gold --manifest-path <manifest.json> --reason "Validated results" --expected-sha256 <current-registry-sha>
python -m twits_mcp.judge_promotion promote --asset gold --configuration-version <configuration> --dataset-id <dataset> --reason "Select completed version" --expected-sha256 <current-registry-sha>
```

Registration does not change the default. Promotion updates only the requested
instrument's default and dataset preference. Both require compare-and-swap
registry identity and exclusive OS ownership, preserve prior snapshots and
append `_journal/JUDGE_PUBLICATION_CHANGELOG.jsonl`. Registry replacement is
atomic; readers see either complete revision. Repeated identical operations are
idempotent. Rollback promotes a preserved registered dataset rather than
rewriting it. `build` creates an immutable export from completed audited runs;
held cases remain separate and explicit policy exclusions stay outside public
rows. Original saved judging evidence is never modified.

To append completed judgments for additional originals within an existing
dataset's date and worldview coverage, use `append-supplement` with
`--asset`, `--dataset-id`, `--parent-dataset-id`, and `--runs-file`.
The runs file maps each existing segment ID to its completed run path. The
export preserves the base configuration for lookup and each row's actual
judge version and model. It rejects overlapping IDs, mismatched worldview or
date bindings, and incomplete pools. The manifest pins the parent and run
evidence. Register with `--prefer` to replace the preference within a
non-default configuration. The existing MCP reader can serve the combined
snapshot without a restart.

To replace a bounded range with a completed rerun, use `replace-window`
with `--asset`, `--dataset-id`, `--parent-dataset-id`, `--segment-id`,
`--start-utc`, `--end-exclusive-utc`, and `--run`. The run must match the
window and its existing worldview binding. It must cover every published
source in the window with its original text and timestamp. The export
retains all rows outside that window and each row's actual Judge and model
provenance. Register the new manifest with `--prefer` to select it within a
non-default configuration.

The registry retains the legacy dataset
`gold_light_judge28_with_warmup_20251010_20260220_low_20261028_v1` under its exact
configuration identity. It has 10,643 judged/78 technical pending, including the
historical October 10–19 warmup. Query it by `dataset_id`; its 10–19 October warmup is explicitly copied into the new default with original provenance; the rest of the legacy results remain separate. Its accepted retrospective warmup does not qualify before
the October 20 worldview cutoff in an `as_of` query.

The compatibility `current` pointer also follows the explicit default so an
already running old reader can hot-load new default rows. Discovering the new
listing tool and version/as-of parameters still needs the one manual interface
restart; later dataset exposure and default promotion do not.

## Copied legacy warmup

Query the default with `start="2025-10-10"` to include warmup. Without as_of, historical ranges can retrieve pre-cutoff warmup. With as_of, the October 20 worldview cutoff remains mandatory: before October 20 there is no eligible worldview; at October 20 the copied warmup can be returned retrospectively. strict_available additionally enforces all actual availability dates. No other future-cutoff exception is allowed. The main segments continue using their dated worldviews.

The finite `judge_promotion add-warmup` command requires asset, a new dataset-id, parent-dataset-id and warmup-dataset-id. It copies validated registered data, preserves source identities and never launches inference. Register then promote using the normal CAS utility. This first reader extension needs one manual MCP restart; later compatible publications do not. Exact pre-warmup dataset `gold_judge294_world257_dated_20261102_v1` remains registered for reproducibility.


## MX two-source Judge publication (5 December 2026)

Published dataset `mx_judge_v13_worldv63max_glm53low_20250720_20260112_mcp_v1`
is preferred within configuration `mx-judge-v13-worldv63max-glm53-low`.
MX has no instrument-wide Judge default; select either exact identifier.

```json
{"asset":"mx","dataset_id":"mx_judge_v13_worldv63max_glm53low_20250720_20260112_mcp_v1","strength":"high","limit":100}
```

Coverage is [20 July 2025,12 January 2026) UTC. Results contain9,400valid
judgments,including314High,with22held cases available via `status="held"`.
Fifteen policy exclusions remain outside public rows. MarketTwits and MarketFeed
messages retain original numeric IDs and `channel` names; this publication
fails closed if original numeric IDs collide across channels. Source-specific
normalization/dedup policies were frozen upstream and are not rerun by MCP.
The354retained source judgments preserve actualv1.2prompt provenance (353public
rows,one exclusion); newer judgments identifyv1.3. Publication validates the
source checkpoint/pool and exact inherited parent rather than relabeling it.

The exact source-reviewed Max worldview has cutoff20October2025. The earlier
warmup explicitly accepts look-ahead; historical-cutoff queries require an
`as_of` at or after20October2025,even for exact dataset selection. Strict
availability additionally checks actualDecember2026construction/judgment/
publication dates. The registered postcutoffanchor seals that binding.
Registry reads hot-load this publication; no MCPreader/tool-schema change or
service restart is required. No Wind replay or additional inference occurs.


## NQ all-cutoff Judge publication, 8 December 2026

Nasdaq-100 uses asset ndx and explicit dataset nq_judge_v11_all_cutoffs_glm53low_20261208_mcp_v1, or configuration nq-judge-v11-worldv1-glm53-low. get_judged_messages returns 21,558 judgments including 1,488 High. Use status held for 127 unresolved sources. The public reader excludes 148 digest entries. The snapshot preserves all eleven dated nq-worldview-v1-marketfeed bindings and 2,438 unchanged test judgments with their actual classification availability. Live MCP queries verified hot-loaded registration.

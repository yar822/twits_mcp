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

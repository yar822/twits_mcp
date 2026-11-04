# Saved worldviews and construction

## Direct evidence candidate preparation (no inference)

`evidence_candidates.prepare_candidates(database, start, end_exclusive, output,
profile_path=..., batch_size=20)` is shared preparation for background and worldview
research. It is not exposed through MCP. The current Gold/Market Feed profile is
`config/worldview_construction/gold_evidence_candidates_v2_5.json`. Earlier profiles
and prepared evidence are preserved separately. V2.2–V2.5 expand movement families,
grammatical forms and price-state wording after an archive recall audit; the
asset references, non-price exclusions and 48-hour copy policy stay unchanged.

```powershell
.venv/Scripts/python.exe -m worldview_create.evidence_candidates --start 24.08.2026 --end-exclusive 31.08.2026 --output worldview_judge/results/gold/my_new_run/prepared
```

Dates are UTC, with an inclusive start and exclusive end. ISO offsets normalize to
UTC; ISO date-only and DD.MM.YYYY inputs also mean UTC. SQLite is read-only. Output
directories must be new. Full original candidate text, an audit of all asset mentions,
ID-only batches, a review report, frozen asset profile and hash manifest are saved.
The manifest records the implementation and source inventory hashes. Local archive
inventory is not proof of complete Telegram coverage. Original historical text edits
cannot be reconstructed from the current archive.

This is deliberately broad source-level retrieval: Gold, precious-metal group or
Gold-ETF reference plus a movement or price-state cue anywhere in the source. Group
and ETF references are candidates only; they do not prove a Gold benchmark response.
It preserves full digests and does not require
causal language. Forecasts, price-only reports and unrelated co-moves can survive.
Narrow named-company/non-price headline exclusions apply only to single-line sources.
No semantic deduplication, concrete-catalyst selection, model requests, credential
reads or automatic continuation occurs. LLM selection remains a separate next step,
requiring an explicitly chosen backend/model. Existing background versions, accepted
worldviews and headline publications are unchanged; no service restart is needed.

The long-window source review found v1 misses for reverse attribution (`push Gold`),
consolidation, stabilization, flatness, dumping and related movement words. V2.1
also excludes single-line trade-balance-ex-precious-metals statistics. The Oct-25-2025
through Oct-10-2026 discovery/review evidence is in
`worldview_judge/results/gold/gold_evidence_candidates_20251025_20261010_review_20261026_v1/`;
`final_v2_1/` contains the final preparation, and `prepared/` preserves the v1 baseline.

## Direct source-only LLM selection

Selector v2.11 supports explicit bounded transport overrides for direct runs:
`prepare_selection(..., transport_recovery={"max_connect_attempts": 6,
"retry_only": "proven_pre_send", "max_transport_failures": 12})`.
Default limits remain three attempts and the shared default failure threshold.
The manifest freezes task overrides. Only proven pre-delivery failures can be
retried; authentication, quota, partial and unknown-delivery failures still stop.
The core selector never clears fatal stops. The full Gold archive research wrapper
has a separate, explicitly user-authorized and audited restoration policy for
this task; it is not a general permission for other runs.

Current pipeline: `source-evidence-selection-v2.1`; prompt:
`config/worldview_construction/gold_evidence_select_v2.txt`. Earlier prompts and
saved implementations remain unchanged. Default batches remain 20 and default
concurrency remains eight. Explicit finite pilots can request up to 20 local workers
(`--concurrency 20`); the shared credential-wide request spacing, cooldowns and stops
remain active. Worker slots are not a vendor concurrency guarantee. No shared
RequestDispatcher policy or eight-worker presets are changed by this direct-workflow
option. A future batch-size comparison must use separate experiment/cache roots
to avoid reusing decisions instead of measuring the changed batching.

`evidence_selection.prepare_selection(prepared, root, execution_config, ...)` freezes
the source inventory, minimal Gold prompt, implementation and explicit model/backend
settings. `run_selection(root, backend=..., key_file=...)` executes batches of at most
20 sources, with eight local workers by default and up to 20 when explicitly
configured, through `llm_backend`.
The CLI currently supports the explicitly selected ZCode CLI/GLM-5.3 Low route:

```powershell
.venv/Scripts/python.exe -m worldview_create.evidence_selection prepare --prepared <candidate-directory> --root <new-selection-directory> --backend zcode_cli --model GLM-5.3
.venv/Scripts/python.exe -m worldview_create.evidence_selection execute --root <selection-directory> --backend zcode_cli --model GLM-5.3 --key-file <private-key-file>
```

The LLM returns only `source_id`, `decision` (`include`, `exclude`, `uncertain`) and
`evidence_quote`. Includes need an observed Gold response explicitly linked to a
concrete reported catalyst, with a unique verbatim own-source passage. Broad
sentiment, price-only/co-movement lists and future scenarios do not qualify.
Retrospective explanations and concrete announcements can qualify without execution
or later price confirmation. Inclusion is reported attribution, not verified cause.
An existing worldview or other sources cannot supply missing evidence.

The validator checks identities, complete source coverage, schema, exact quotations
and a Gold reference within each selected quotation. Semantic selection still needs
evaluation; these structural checks do not prove economic causality or quality.
Validation now retains/caches valid rows independently when another source's quote
or fields fail. Missing/duplicate decisions are pending only for their own source;
unknown output rows are explicit batch anomalies and cannot enter accepted results.
Whole-response schema failures remain pending for all affected sources.
Full requests/responses, source decisions and separate selected/excluded/uncertain
files are saved. `pending.jsonl` separately records backend failures, invalid evidence,
source/response schema failures, missing/duplicate decisions and later unprocessed
sources. Semantic `uncertain` is a valid model decision, not a processing failure.
Backend/schema failure stops subsequent waves without fallback or
automatic retry/review; already submitted independent requests finish and preserve
their checkpoints. Failed/interrupted runs are not silently resent.

Completed source decisions can be reused with an explicitly shared `cache_root`,
keyed by exact source text/identity, asset profile, prompt, implementation, model
settings and backend dependencies. Actual availability and original request IDs are
preserved. Serialize runs sharing that source cache. A completed identical run is
read-only reused after artifact checks. A changed prompt/implementation needs a new
run; cache entries do not silently migrate. Queries/exports do not make model calls.
This module is not connected to MCP, published backgrounds or the wind gate.

The Aug-24–30 `gold_evidence_selection_aug24_30_glm53_low_20261026_v1` pilot is a
preserved partial run: three GLM Low attempts, one ECONNRESET and one invalid evidence
quotation. `offline_audit/` contains 25 independently validated source decisions
(1 include / 22 exclude / 2 uncertain), with 21 processing-pending sources. The
original strict whole-batch summary in `selection/` remains unchanged. Version v1.1
introduced process-safe failure reporting; current v2 also retains valid source rows
automatically. Saved-response-only replay in
`worldview_judge/results/gold/gold_evidence_selector_v2_offline_validation_20261026/`
retains 25 rows (five more than the old whole-batch harness), with all old decisions
unchanged. 80 offline tests passed. The replay does not test the new prompt's model
behavior or batch size 10. No complete-week quality conclusion follows from the
partial result.

`background.py` dispatches `get_asset_background`: omitted version uses v3 for
GC1!/marketfeed and v1 patterns for other instrument/channel pairs. Explicit v1
preserves the pattern implementation.
It reads SQLite without writes, downloads or inference and returns full sources
with verbatim explanation spans. Digests and retrospective explanations are
eligible; cause-free price reports are excluded. Publication `start`/`end` are
inclusive and `as_of` is exclusive. It uses no saved worldview or later judgments.
See [the tool contract](../README.md#asset-background-for-worldview-creation).

`version="v2"` selects `background_judge.py`, a read-only reader for the saved partial
updated-judge Gold extraction. It uses no pattern fallback or new inference. Its
retrospective provenance, source metadata availability, missing intervals and
unresolved source records remain explicit. `background_versions/index.json` maps
the approaches to their saved revisions: v1-patterns-r4, v2-judge-r1 and
v3-evidence-v621-r2. `background_evidence.py` reads the pinned corrected
Gold v6.2.1 dataset without digests, returning619include decisions with original text, saved LLM
reason summaries, actual availability and provenance. Uncertain is not technical
pending. Exact quotation spans are empty; no new extraction/inference occurs.
Classification coverage ends20October2026 at11:44UTC,even if raw data is newer.

Candidate preparation v3 defaults to Gold profile v2.6 with the shared
`news-digest-exclusion-v1` heading/marker gate;explicit older profiles preserve
their prior digest policy. `asset_evidence_select_v6_2_2_draft.txt` and its bundle
add the generic prompt exclusion. V6.2.2 is prepared only,no inference run;
the saved correction preserves v6.2.1 as its original inference version.
The original pattern baseline remains byte-preserved at v1-patterns-r1. Public
background v2 is distinct from the judge protocol's own v2.5 version name.

The version snapshots are additive; their manifests reference the original judge
evidence in its existing result directory rather than moving/rewriting it. New
LLM work on the v2 pipeline is deferred until separately authorized.

`versions/<version>/` holds a prompt/configuration and its matching harness snapshot.
`version.json` hashes that bundle and its shared Python dependencies. Changes need a
new version; edited dependencies fail verification before a versioned run executes.
These bundles were frozen during the storage refactor. They do not retroactively
prove the exact unrecorded source revision used by an older experiment.

`results/<asset>/<result>/` holds an immutable accepted worldview, its evidence,
original companion files and a manifest. Historical artifacts were copied byte for
byte; originals and all existing MCP headline publications remain in place.
In-progress construction can use the same layout, but is not listed as a worldview
until it contains an accepted `worldview.json` and a sealed manifest.

The current imports include Gold opening-v2, enriched stories-v2 and compact-v3,
plus the saved NQ, Oil, MX, SI and BTC worldviews. IDs contain asset, version,
evidence-cutoff date and a content hash. Different models applying the same worldview
do not create different worldview versions.

## Read saved artifacts

From the project directory:

```powershell
.venv/Scripts/python.exe -m twits_mcp.worldview_workspace list --asset gold
.venv/Scripts/python.exe -m twits_mcp.worldview_workspace get gold/stories-v2_cutoff_2026-10-12_6da92ac9b72c
```

MCP adds `list_worldviews(asset="gold")` and
`get_worldview(worldview_id="...", detail="compact" | "evidence" | "full")`.
They only read files. Restart MCP manually to load these new tool definitions.
Existing headline views are not redirected or reclassified by this change.
The evidence response also recognises compact-v3 `driver_cards`: each returned
story preserves its `examples` list, where `role` distinguishes `example` from
`counterexample_or_limit`. Original examples, times and reported moves are retained.

## Prepare a new construction, without inference

```powershell
.venv/Scripts/python.exe -m twits_mcp.worldview_workspace run --kind create --version compact-v2-research-v1 -- prepare --profile worldview_create/versions/compact-v2-research-v1/gold.json --database data/market_twits.sqlite3 --cutoff 2026-10-19T00:00:00Z --months 6 --output worldview_create/results/gold/opening_20261019
```

This uses the existing bounded construction workflow and cached SQLite headlines.
Its `recipe.json` contains resolved asset settings and prompts; selected sources and
the candidate audit preserve the evidence actually supplied. Subsequent request and
accept actions use the same version and output. Request requires an explicitly
selected backend (`--backend openrouter` for this particular legacy construction
harness) and credentials; saved model defaults never authorize inference. There is
no fallback. This refactor itself ran no inference.

The `stories-v2` bundle is a source-only transformation of an accepted opening.
The `compact-v3` bundle preserves Python transformation functions, not a standalone
construction CLI. Do not mistake its lack of a recorded availability timestamp for
historical availability.

The `compact-v2-research-v1`, `stories-v2-research-v1` and `compact-v3-research-v1`
bundles refresh file references and dependency pins after the research relocation.
The earlier bundles and accepted worldview artifacts remain unchanged. Historical
construction drafts and evidence are under `research/worldview_construction/<asset>`;
`research/index.json` maps every old analysis path to its current location.

## Evidence cutoffs and refresh

All intervals are UTC and half-open: `[start, end)`. Construction evidence must end
at or before the judgment segment starts. Source timestamps equal to the evidence
cutoff are excluded. Imported parent evidence must also satisfy the child's cutoff.
Historical price-reaction examples are evidence and follow the same rule.

`retrospective` permits a later construction date but still rejects overlapping
evidence. `as_available` additionally requires the actual worldview availability
time to precede the judgment start. Missing availability is unknown, never inferred
from file modification time. Imported artifacts retain whatever was actually recorded.

Refresh is a finite plan, not a background job:

```powershell
.venv/Scripts/python.exe -m twits_mcp.worldview_workspace plan-refresh --asset gold --creation-version stories-v2 --start 2026-10-12T00:00:00Z --end-exclusive 2026-11-01T00:00:00Z --refresh weekly --history-months 6
```

Weekly boundaries are Monday 00:00 UTC; monthly boundaries are the first day.
Each segment binds an exact saved worldview ID and hash. If no fresh artifact
exists, a prior qualifying artifact is explicitly `stale_previous`; if none
qualifies the segment is `missing`. No worldview is generated and no work is
scheduled. Build/review a new artifact explicitly before activating a refresh.
Selecting a fixed creation version keeps methodology constant across cutoffs.

Existing historical files are not rewritten. The migration/verification evidence is
under `research/migrations/worldview_storage_refactor_20261023/`.

## Separation from judge and execution experiments

Accepted worldview IDs and files are immutable. Another backend applying the same
worldview does not create a new worldview artifact. Changing evidence cutoff,
stories or construction methodology requires a separately named construction result
with its own evidence and provenance. Historical imports and construction bundles
are retained unchanged by the judge/backend storage refinement.

The new judge workflow binds one accepted ID/hash explicitly, rather than guessing
from the MCP view name. Its results live in `worldview_judge/results`; shared model
transports, concurrency and execution profiles live in `llm_backend`. This does not
extend the legacy construction CLI beyond its documented backend support.
`major` and MCP headline publications remain separate and unchanged.

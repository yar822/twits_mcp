# Worldview headline judging

## Active Gold judge pipeline

New Gold jobs use `python -m worldview_judge.job prepare` or `run`.
The selected runner checks the supplied headline JSONL against the shared
digest and duplicate decisions, then applies the frozen worldview's topic
keyword rules. Only matching headlines enter the LLM queue. The pipeline
performs both steps automatically. See the [current workflow](../docs/judge_worldview_keyword_retrieval.md).

Judge v2.9.6 then binds every batch to its UTC week's frozen prompt and all
eligible Background v4 observations published since the worldview cutoff and
before that week. See [weekly context and drift](../docs/judge_weekly_background_v1.md).

## Prepared light judge v2.9: digest exclusions

[Workflow](../docs/light_worldview_judge_workflow_v2_9.md) and
[bundle](../config/worldview_judging/light_digest_workflow_v1.json) prepare a new
offline selection/validation workflow for future authorized runs. They reuse
the background digest detector before all retrieval lanes,accepted reuse,
batching and post-plan corrections. The v2.9 prompt/validator adds `excluded`
while retaining the seven fields and existing grading definitions.

The paired prefix keeps the reviewed Gold v2.5.4 reference and historical cutoff
unchanged. No existing v2.8 runner or saved result is switched or relabeled.
This is prepared,not LLM-tested or activated. Cached non-digest judgments retain
their original judge-version provenance;policy exclusions are a separate audit,
not technical pending. No source needs a Gold mention or observed Gold move if
the worldview's event mechanism applies.

## Consolidated Gold v6.2.1 evidence

The single downstream handoff for the completed March 2025–October 2026 Gold
selection is the corrected [gold_v6_2_1_consolidated_no_digests_20261028_v2](results/gold/gold_v6_2_1_consolidated_no_digests_20261028_v2/README.md).
Use its `selected.jsonl` for the 619 included explained-move sources shared by
background retrieval and worldview evidence selection. `decisions.jsonl` holds
all 3,479 unique classifications; uncertain/excluded views remain separate.

One identical source-ID overlap was removed while both original row/cache
references and provenance were preserved. Source text, reason, publication and
actual judgment-availability timestamps are unchanged. The original runs remain
immutable; do not concatenate their weekly records when using this dataset.
The consolidated folder has its own manifest, coverage and verification files,
plus an 87-week summary and audit of 232 previously skipped wording copies.
User-authorized manual corrections exclude194explicit digests/market wraps,
including63formerincludes and18uncertain decisions. OriginalLLM judgments and
correction times/reasons are preserved. The [original consolidated snapshot](results/gold/gold_v6_2_1_consolidated_20261027_v1/README.md)
remains immutable. This is v6.2.1 inference plus manual correction;the new
genericv6.2.2 prompt is prepared only,not executed.

Processed news ends **20 October 2026 at 11:44:14.977930 UTC**, a partial day;
later raw Telegram collection is not classification coverage. This is an offline
handoff; background v3 revisionr2 is pinned to it with a matching retrieval gate.
No new LLM calls were made. Manual MCP restart is needed to load this revision. Future
revisions must use a new versioned snapshot name.

## Opt-in price-explanation metadata pilot

`wire_protocol="story-v2-background"` adds `asset_background` to each decoded judge
result, using [background_protocol.py](background_protocol.py). The ordinary
selection/dedup prompts and materiality criteria stay unchanged. Each current
original source (each packet member separately) receives `explained_move`,
`price_only`, `no_observed_move` or `uncertain`. Explained observations preserve
actual move direction, attributed/retrospective/counterexample kind, and exact
move/cause/link quotations with locally validated character offsets. An explicit
reported period is copied verbatim; missing event dates remain unknown.

This metadata is independent of impact kind, importance and novelty: Low/context
digests and later explanations remain eligible. Forecasts, reserve quantities,
ETF flows, company earnings and concurrent price lists do not alone establish an
explained benchmark-price move. Earlier context, peer targets and packet baselines
cannot supply a cause absent from an individual current source. The full source is
available to extraction even when ordinary judge quote spans cover only its opening.
Quotation validation proves source grounding, not causal correctness; semantic
eligibility still needs review.

The separate frozen bundle is `gold-story-v25-background-v1`. The initial pilot is
August 24 inclusive through August 31 exclusive, 2026 UTC, with GLM-5.3 Low via
explicit `zcode_cli`. It reuses 274 cached judge units and adds 34 separately marked
archive controls to cover every one of 63 Gold-pattern source messages. Archive
controls have uncertain novelty, not implicitly validated new events. The fixed
October-12 worldview makes this an explicitly retrospective comparison, not an
historical-availability test.

Prepare or inspect without inference:

```powershell
.venv/Scripts/python.exe -m worldview_judge.background_pilot --output worldview_judge/results/gold/<new-pilot-name>
.venv/Scripts/python.exe -m worldview_judge.background_pilot --output worldview_judge/results/gold/<prepared-pilot-name> --plan
```

Execution additionally requires task-specific user backend authorization and
`--execute --backend zcode_cli --key-file <private-key-file>`. The pilot uses the
shared dispatcher, pacing, worker pool and checkpoints, with one main pass and at
most one failed-only semantic review. Backend failures stop without fallback.
`background_sources.jsonl` preserves all validated metadata statuses;
`background.jsonl` contains explained sources only. `judgment_drift.json` compares
ordinary materiality/direction/impact-kind fields with the cached baseline.
Metadata availability and later worldview context cutoff remain explicit.

This is an opt-in research run: existing published judgments and the pattern-only
`get_asset_background` tool are not redirected to it. Frozen bundles are never
edited; changed code or prompts require a new bundle/run name.

The initial [Aug-24 pilot report](results/gold/background_metadata_aug24_30_glm53_low_v1/REPORT.txt)
records a stopped/partial execution after invalid review JSON. Its `offline_audit/`
contains validated metadata recovered from saved responses without any further
requests; the original failure marker stays unchanged. It found useful extraction
but substantial ordinary-judgment drift, so it was not activated or published.

`harness.py` is the active domain workflow: frozen inputs/cutoffs, stage payloads,
selection → deduplication → judgment, failed-only review, validation and exports.
Shared concurrent scheduling, worker/provider limits, budgets and checkpoints live
in `llm_backend/pool.py`. The domain `Dispatcher` supplies request bodies and validates
responses through that pool. The old `twits_mcp.worldview_harness` import and CLI
alias this implementation, preserving existing callers and saved record formats.

`versions/<version>/` keeps the processing harness with its prompts, asset criteria
and protocol. `gold-story-v24-research-v1` is the current frozen file-workflow bundle.
The previous `gold-story-v24-storage-v1` and `gold-story-v24-storage-v2` bundles are
retained unchanged; their dependency pins predate the latest file relocation.
`gold-v3-low-calibration2` preserves the compact transformation, prompt and decoder
for the historical v3 experiment. It is not a new standalone end-to-end CLI.

`results/<asset>/<run>/` is the destination for new preparation and classification
runs. Preserve selection exclusions, duplicate links, complete judgments and pending
rows. A High materiality label does not establish validated novelty or permission
to refresh trading state.

The two existing Gold GLM runs have manifest-only entries here. Their large original
JSONL files remain in `research/headline_judging/gold/v2_glm53_low` and `research/headline_judging/gold/v3_glm53_low`,
with absolute references and SHA-256 hashes. Historical runs were moved intact;
reference manifests now point to those locations. Original reference manifests are
preserved in `research/migrations/research_reorganization_20261024`.
MCP headline views continue reading the unchanged `worldview_output` publications.

Both August-backfill references explicitly record `cutoff_check: failed` and
`test_override: true`: they applied an October-12 evidence worldview to earlier
headlines. The old results are retained as experiments, not clean cutoff tests.

## Prepare and validate only

Given an existing cached headline JSONL file with `id`, `publication_time`, `text`:

```powershell
.venv/Scripts/python.exe -m twits_mcp.worldview_workspace run --kind judge --version gold-story-v24-research-v1 -- prepare --headlines path/to/cached_headlines.jsonl --worldview-id gold/stories-v2_cutoff_2026-10-12_6da92ac9b72c --change-note "Baseline after storage refactor; criteria unchanged" --start 2026-10-12T00:00:00Z --end-exclusive 2026-10-19T00:00:00Z --output worldview_judge/results/gold/oct12_18

.venv/Scripts/python.exe -m twits_mcp.worldview_workspace run --kind judge --version gold-story-v24-research-v1 -- --input worldview_judge/results/gold/oct12_18/inputs.json --output worldview_judge/results/gold/oct12_18 --policy llm_backend/config/claude_son55_low.json --plan
```

The bundled Gold profile freezes asset criteria. Each preparation explicitly
selects an accepted worldview by `--worldview-id`; there is no latest/default selection. Preparation records its ID, file hash, evidence cutoff and availability
separately. A different worldview artifact is a new experiment, not necessarily a new judge version.
Changing criteria or the judge implementation requires a new bundle. No API or Telegram calls occur during preparation or `--plan`.

The existing bounded selection → deduplication → judgment workflow remains intact.
Actual inference additionally requires `--execute` and an explicit `--backend`;
credentials and provider/model policies follow the selected backend. Model selection
for an earlier experiment never authorizes a later run. No automatic fallback.

Default `--timing-mode retrospective` enforces the evidence boundary even if the
worldview was constructed later. `--timing-mode as_available` also enforces actual
availability. `--cutoff-test-override` is only for explicitly labelled contaminated
experiments: their cutoff check remains failed. The generic harness recomputes the
check rather than trusting a prepared input's `passed` field. Legacy
`retrospective_fixed` inputs are preserved as explicit override experiments.

The manifests distinguish worldview identity, judge version and inference backend.
Accepted creation artifacts are immutable; a new cutoff or revision needs a new
result. Classification runs can resume under their existing frozen recipe and
bounded failed-only review rules. No trading adapter or existing classifications
were changed by the storage refactor.

## Experiment records and historical references

`experiment.json` freezes the worldview ID/hash, evidence/availability timing,
judge version and bundle hash, cached source-file hashes, prepared input/context,
optional `--parent-run asset/run`, and required `--change-note`.
`prepared_inputs.json` retains the pre-normalization input. On planning,
`execution_binding.json` binds normalized input/context hashes, stage prompt hashes,
the complete resolved backend policy, review rules and parent comparison.
`recipe.json` and per-request records retain exact output caps and request settings.
A different backend uses another result directory; it does not rename a worldview.

New requests still require explicit `--execute --backend <backend>` and the matching
`--policy`. Preparation and plan do not authorize inference. For a completed plan,
reuse its normalized `inputs.json`, unchanged version, policy and output directory.
There is one main pass and one failed-only review. There is no automatic publication.

Historical Gold GLM source records remain byte-for-byte unchanged. Their reference
indexes were rebound to `research`, preserving the original content hashes. Additional entries:

- `results/gold/v2_son55_low_legacy_partial/`: original interrupted Sonnet run.
- `results/gold/v3_son55_low/`: completed fixed-system continuation, referencing
  `research/headline_judging/gold/v2_son55_low_fixed_system`; MCP name `v3_son55_low` still uses full-v2 criteria.
- `results/gold/son55_vs_glm53_comparison/`: paired outputs and critical review.
- `results/gold/glm53_high_novelty_review/`: cached-source reconciliation specifications.

These are reference manifests, not duplicate datasets. They hash the original files
and retained checkpoints. Old runs are not assigned a newly frozen code revision;
unknown historical provenance stays unknown. August backfills retain failed cutoff
checks and explicit test overrides. Reviews are not classification reruns.

Finite maintenance: `python -m worldview_judge.maintenance --freeze --register`.
This preserves old bundles and creates the new version only if its exact files and
dependencies match. An implementation change needs a new version name.

`major` remains a separate preserved workflow and publication. It is not rerun,
renamed or automatically migrated by worldview experiments. MCP snapshots stay in
`worldview_output`; publishing an experiment is a separate explicit action.

The separate major archive was explicitly relocated to `research/major`, including
its live Oil/NQ MCP datasets. Its classification contents and view names are unchanged.

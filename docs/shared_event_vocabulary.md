# Shared event vocabulary and refinement

`shared-event-vocabulary-v1` contains six private event packs: inflation,
employment, central-bank policy, sovereign yields/rate repricing, trade policy
and equity/technology risk. It reuses conservative v3 literals and the MX typed
matcher (`message_matching_v2`); bounded regex operates on original lines.
It introduces no new normalizer, eligibility policy or public MCP fields.

## Processing

1. Construct economic mechanisms from the selected original Background.
2. Before refinement, scan the same frozen include/uncertain Background and
   draft names/mechanisms independently against the catalogue's complete rules.
   A missing draft topic cannot suppress a Background-triggered recommendation.
3. Give refinement the compact full class index and full selected packs, with
   numeric Background evidence IDs and separate draft-topic hints. Synthetic
   positive/negative examples are labelled controls, never price evidence.
4. Refinement applies, adapts or rejects recommendations using the existing
   asset-specific evidence gate. Matching does not create a topic, prove asset
   relevance or assign reaction strength. Unsupported directions remain gaps.
5. Continue actual final-rule/source review and matcher diagnostics. The reviewer
   records pack decisions in the existing private review; no new model output
   fields or public economic fields are required.

The compact index permits discovery of a missing recommendation. It does not
automatically fetch packs, add another model call or retry. A reviewer may attach
a missing pack in an audited corrective round; this version does not implement
an automatic expansion loop. It also does not implement an independent macro
news feed: relevant events absent from selected Background remain a separate
coverage problem.

## Versioned harness integration

Candidate construction family: `universal-worldview-v7-event-vocabulary`.
Runner 2.6 is `worldview_create/construction_v27.py`, using
`universal_inputs_v7.py` and `construction_bootstrap_v27.py`. These are new files;
existing v6/MX in-flight jobs and Gold/BTC frozen pipelines are preserved.
The private typed schema and economic admission criteria remain unchanged.

Preparation requires the existing universal construction roles plus explicit
`event_vocabulary` and `shared_reader` roles. The former selects a **copy**
resource pointing to `config/worldview_construction/shared_event_vocabulary_v1.json`;
the latter selects `src/twits_mcp/message_reader.py`. The selected runner,
construction/refinement prompts and bundle must all be the v7 candidates.
Other bindings (asset economic profile, source Background profile, diagnostics,
output contract and settings template) remain explicitly asset-specific. The
initial bundle retains the MX parent's diagnostic pin; another asset needs its
own matching diagnostic binding/bundle, not a fallback to MX or Gold.

`workflow_settings.snapshot_run` still creates every new run and freezes selected
resources. Preparation checks catalogue identity and all catalogue controls;
copies catalogue and controls into inputs; copies the complete dependency
closure; seals the input file hash in protocol and preparation manifest. Normal
processing records settings use only at actual inference start. Recommendation
selection does not read active settings or a mutable catalogue.

At refinement, `outputs/refinement_vocabulary_recommendations.json` records
catalogue/evidence/draft canonical hashes, normalizer identity and selected packs.
The model context excludes those hashes/versions and local paths. Request hashes
and frozen stage intent continue to prevent resuming with changed context.
Automatic topic admission and rule injection are both disabled.

This candidate is implemented and offline tested, **not selected in active
settings, model-executed or published**. An instrument-scoped settings promotion
and fresh run are required before using it. Existing snapshots are never rebased.

## Validation and limitations

The initial 35 controls cover EN/RU aliases, numerical releases, grammatical
forms, local-bank rates, manufacturing yield, utility/mobile tariffs and unrelated
technology/company news. Known BTC omission replays are outcome-aware development
cases, not held-out recall/precision or evidence of better judgments.

Catalogue rules recognize event directions; their lexical triggers can be noisy.
Actor groups remain message-wide under the reused matcher. No sentence-level
causal binding or asset-specific sign is inferred. Class vocabulary may be shared
across assets; ETF tickers, physical-market terms, market-rule venues and economic
transmission require separate asset scope and evidence.

Run offline checks:

```powershell
.venv/Scripts/python.exe -m pytest tests/test_event_vocabulary_v1.py tests/test_typed_keyword_matching_v2.py -q
```

See also [typed matcher](shared_typed_keyword_matching.md) and
[development report](../research/worldview_construction/shared/shared_event_vocabulary_v1_20261205/REPORT.txt).

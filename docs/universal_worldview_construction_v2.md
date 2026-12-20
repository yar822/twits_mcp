# Universal worldview construction v2

This implements the Gold v2.5.15 evidence/grouping approach as one shared
construction and refinement core, composed with explicit asset profiles. The
first executed instrument is BTCUSD. Existing Gold prompts and dated outputs
remain under their original identities.

| Shared component | Instrument-specific component |
| --- | --- |
| Mechanism discovery, competing paths and reversals | Target, quote currency, admissible benchmarks |
| Equal standalone response test; no prescribed cards/count | Market structure and measurement boundaries |
| Compact `Reaction strength:` in every mechanism | Examples of possible transmission, never required topics |
| Schema, source citations and private grouping audit | Sources/channels and sealed Background publication |
| Construction → source review → refinement → final review | Languages, aliases and lexical diagnostic controls |
| Frozen settings/runtime, Relay transport and recovery | Explicit per-instrument workflow selection |

The shared settings template is an authoring template. Each instrument has a
complete materialized `instruments[asset].workflows.worldview_creation` entry.
Runtime processing never inherits Gold settings or rereads active choices.

## Prompts and profiles

- `config/worldview_construction/universal_worldview_construction_v2.txt`
- `config/worldview_construction/universal_worldview_refinement_v2.txt`
- `config/worldview_construction/universal_worldview_contract_v2.json`
- `config/worldview_construction/universal_worldview_settings_v1.json`
- BTC: `btc_worldview_asset_v1.json`, `btc_worldview_binding_v1.json`,
  `btc_worldview_diagnostics_v1.json` in the same folder.

Rendered prompts combine the unchanged shared core, `ASSET_PROFILE`, and
`OUTPUT_CONTRACT`. The profile supplies definitions and interpretation rules,
not evidence or a required driver roster. For BTC, distinguish ETF net flows
from AUM/turnover, transfers from sales, announcements from execution, Bitcoin
from Bitcoin Cash/company shares, and local quoted-pair moves from BTCUSD.
Assume neither permanent equity beta nor a permanent safe-haven role.

## Processing

1. Select the instrument's explicit settings, backend and Background binding.
   Validate actual observed coverage, not just declared dataset end dates.
2. Freeze six calendar months before the exclusive UTC cutoff. Load both
   Background `include` and `uncertain` originals through shared
   `message_loader.load_messages`; freeze exclusions and policy/build identity.
3. Give every eligible original a unique numeric evidence ID. Preserve the
   original channel/message/text-hash mapping locally. Send only numeric IDs
   and complete original texts as evidence. Different channels may share a
   message number; different windows may assign different local IDs.
4. Construct independently with the selected model. Preserve every response.
   Local JSON recovery must not invent evidence or topic decisions. Unknown
   citations are quarantined and reviewed, never matched by a guessed number.
5. Review the sources, response benchmarks, conditional mechanism text,
   candidate dispositions and actual keyword matcher output. Admit a combined
   source-review note only if **all exact supporting originals** are in this
   window. `source_review_scope_v1.py` enforces channel, ID and text hash.
6. Refine using the same frozen originals and scoped findings. Previous
   strictly earlier same-asset outputs may be nonbinding references; they
   cannot supply outside-window evidence or dictate topics. Audit adjacent
   accepted windows by original identity, never local integer equality.
7. Review final numerical and qualitative claims against originals. Seal a
   new reviewed copy with `review_acceptance_v1.py`; preserve native responses,
   topic IDs and model-selected dispositions. Material economic changes go
   back to the selected model within an audited bounded correction.
8. Register the accepted immutable artifact with
   `python -m twits_mcp.worldview_promotion --asset btc --source <worldview.json>`.
   Select its explicit construction family and dated cutoff preference.

Use the stable launcher for preparation and model stages:

```powershell
python -m worldview_create.job prepare --instrument btc --run <new-run> --cutoff-exclusive-utc 2025-07-01T00:00:00Z
python -m worldview_create.job verify --run <run>
python -m worldview_create.job construct --run <run>
# Prepare hash-bound source/keyword/consistency reviews before refinement.
python -m worldview_create.job refine --run <run>
python -m worldview_create.review_acceptance_v1 --run <run> --spec <review-spec.json>
```

`construction_v21.py` freezes the selected runtime and Python Relay transport.
Existing runs retain their copied code. The reviewed-copy finalizer uses the
canonical `protocol.asset` for registration; the inherited native finalizer's
descriptive `asset_name` is not a publication identity.

## Output and retrieval

Each public driver carries its topic, subtopics and self-contained mechanism,
including activation, intermediate links, offset/reversal conditions and a
concise reaction-power impression with representative **reported** moves.
`observed_strength` retains the detailed source-checkable observations locally;
the normal text report omits that ledger and all keywords.

Topic retrieval vocabulary is generated after economic decisions and checked
with the actual matcher. Direct-asset candidate admission is a separate local
policy; it cannot establish a mechanism, strength or importance grade. BTC
headline judging remains explicitly unconfigured: construction does not launch
or publish a headline judging job.

Every MCP detail mode strips private keyword/retrieval fields recursively.
For accepted registered snapshots:

```json
{"asset":"btc","as_of":"2025-07-01","construction_version":"universal-worldview-v2"}
```

An exact `worldview_id` selects a saved revision. Omitting construction version
uses BTC's selected construction family, then its latest eligible cutoff.
These are retrospective builds: historical cutoff does not imply the artifact
was actually available on that date. Keep actual December 2026 availability.

## First BTC series

Batch: `research/worldview_construction/btc/btc_universal_v2_glm_max_series_20261203_v1`.
Eleven requested cutoffs, full GLM-5.3 Max via ZCode/Python API/shared Relay,
six-month windows, Background `v4-btc-v12-20230101-20261203-r1`, no model fallback.
The Background selection used GLM Low; worldview construction uses GLM Max.
See the batch manifest for actual review/publication status. Drafts are not
accepted snapshots. No collector, MCP server or Relay service is managed here.


## Executed BTC series (3 December 2026)

All eleven requested cutoffs are accepted, registered and live verified under
`universal-worldview-v2`. Source-reviewed topic counts in cutoff order are
6, 5, 2, 2, 8, 11, 7, 9, 11, 9, 9. Exact IDs, hashes, scopes and actual availability:
[series manifest](../research/worldview_construction/btc/btc_universal_v2_glm_max_series_20261203_v1/series_manifest.json).
[Keyword-free text](../research/worldview_construction/btc/btc_universal_v2_glm_max_series_20261203_v1/WORLDVIEWS.txt)
and [report](../research/worldview_construction/btc/btc_universal_v2_glm_max_series_20261203_v1/REPORT.md).

A run-local review specification binds the private BTC direct-asset companion
`btc_worldview_retrieval_v1.json` by SHA256. It is ORed with topic matches only
for eligible headline admission; it creates no economic card or importance grade.
The selected BTC workflow now copies this explicit resource for future runs.
Acceptance preserves the original processing snapshot and separately seals this
local companion. BTC headline judging remains unconfigured.

Source corrections requiring new economic decisions use a bounded, audited
same-model refinement. Local corrections may preserve source status, comparators,
benchmark limits and literal Boolean grammar, with before/after records; they
must preserve model-selected topic IDs and candidate dispositions. Existing
immutable normalizers v1/v2 remain; v3 additionally accepts lists of explicit AND
alternatives while rejecting ambiguous mixtures or negation.

59 focused tests and100 read-only live MCP calls passed. Topic-only synthetic
panels retain29 failed cases, including unsupported-window mechanisms and some
macro wording gaps; direct-asset companion controls9/9 pass. These diagnostics
are not independent measured headline recall. Registry updates hot-load in the
already-running service; no restart was performed or required.

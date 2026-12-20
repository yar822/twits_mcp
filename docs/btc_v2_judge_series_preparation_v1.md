# BTC v2 dated Judge preparation

`worldview_judge/btc_v2_series_preparation_v1.py` prepares and verifies runs only.
It has no execution, resume, transport or publication command. The Judge prompt
remains `light-worldview-judge-btc-v1.0`, with the seven-field contract,
GLM-5.3 Low, batch20 and the instrument's existing Relay/recovery settings.

The eleven exact `universal-worldview-v2` snapshot preferences define contiguous
UTC headline windows, each `[cutoff, next_cutoff)`. The last window ends at the
frozen continuous MarketFeed archive coverage boundary, which can be a partial
day. Source publication time selects the binding. No pre-first-cutoff warmup or
reuse of earlier v7.1 judgments is implied. Actual construction and Background
availability remains in 2026; this is retrospective source-bounded processing.

Shared-reader eligibility precedes typed keyword matching: conservative-v3
literals, original-text explicit regex and the snapshot's direct BTC fallback.
Complete eligible originals, stored normalized text, compiled rules, selection
decisions, policy/build provenance and exclusions are sealed locally. Model
items remain numeric source ID plus complete original text.

Each binding has a compact semantic reference retaining conditional effects,
historical observed responses and evidence limits. Retrieval rules and evidence
IDs stay outside this reference. The unchanged prompt precedes the reference.
The existing BTC context builder freezes each Istanbul week separately:
historical include/uncertain Background `[W-3 calendar months, W-7 days)` and
the headline week `[W-7 days, W)`. The headline cohort supplies recent news;
peer batches or future headlines are not appended to the stable prefix.

Preparation uses audited instrument-scoped temporary selections because the
snapshot API allows inference-setting overrides, not worldview resource
overrides. `workflow_settings.promote` selects each prepared pair, the standard
`worldview_judge.job prepare` freezes it, and restoration reinstates the exact
standing BTC workflow plus original resource entries (promotion prunes unused
entries). Other instruments and publication settings are not changed. The
frozen child snapshots retain the v2 bindings after standing v7.1 is restored.

Run offline preparation with:

```powershell
.venv/Scripts/python.exe -m worldview_judge.btc_v2_series_preparation_v1 worldview_judge/results/btc/btc_judge_v1_worldv2_dated_series_20261206_v1
```

Add `--verify` to validate the completed preparation. It checks all frozen
hashes, exact cutoff routing, unique source IDs, full weekly Background contents,
unchanged prompt, batch20 plans and untouched checkpoints. A concurrent source
download can interrupt a read. Only that exact preparation failure, before any
checkpoint or model request, permits a bounded retry using the saved selected
originals. The failed settings snapshot is moved to `failed_preparations/` with
a recovery receipt; it is not overwritten. Other incomplete frozen preparations
fail closed. The series manifest and verification report list
each child run; subsequent inference requires a separate authorized invocation
of the standard launcher against those frozen runs.

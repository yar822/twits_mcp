# BTC headline Judge v1.0

BTC active settings select `light-worldview-judge-btc-v1.0`, derived from Gold
Judge v2.9.16, and `btc-unattended-runner-v1.2-retrospective`. The selected model is
GLM-5.3 Low through ZCode and Relay, batch cap 20, with the explicit BTC
adaptive settings. Technical recovery retains local repair and up to three
corrective rounds. The run uses GLM only. The output retains the seven fields
`source_id`, `text`, `topics`, `reason`, `direction`, `kind`, and `strength`.

The exact worldview is
`btc/universal-worldview-v7.1-event-vocabulary-source-reviewed-v1_cutoff_2024-07-01_b144eb5484c1`.
It uses January 1–June 30, 2024 evidence and has an exclusive July 1 UTC cutoff.
Its two main ETF topics and their qualified upstream mechanisms are preserved.
The prompt assesses substantial BTC consequences independently of directional
certainty and distinguishes ETF stages, net/gross flows, transfers,
distributions, sales, liquidation, other tokens and ETF share prices.

The shared reader freezes complete originals and stored conservative v3 search
text. The typed matcher normalizes literals once against the same pinned
`normalizer_id`; typed regex reads original lines. No consumer-local morphology
or FTS prefilter is applied. Missing normalization and identity mismatches fail
preparation. Normalized text is local retrieval evidence. Model batches contain
numeric IDs and complete original headline text.

For decision Monday W at 00:00 Istanbul, the recent news interval is
`[W-7 days,W)`. Historical include/uncertain BTC Background v4 uses
`[W-3 calendar months,W-7 days)`. The pipeline supports archive dates from 2023
and explicitly uses Istanbul's UTC+03 offset for that period. All stored
intervals are converted to UTC and remain exclusive at their upper boundary.
Ordinary runs start at or after the worldview cutoff. An explicitly approved
retrospective warmup uses an exact scope and worldview authorization. The v1.2
runner supports a combined interval crossing that cutoff and records the
application separately for every headline. Earlier warmup grades carry
look-ahead because the worldview was constructed using later evidence.

For August 19, 2024, historical Background runs from May 18 at 21:00 UTC to
August 11 at 21:00 UTC. Recent headlines run from August 11 at 21:00 UTC to
August 18 at 21:00 UTC. A compact day label and the worldview cutoff in the
context distinguish historic construction evidence from later drift.

The weekly prefix contains stable instructions and the frozen mechanism
reference, followed by context boundaries and chronological compact Background.
Headline batches and corrections never mix decision weeks. Background IDs,
links and precise original timestamps remain local. Historical coverage gaps
fail preparation. The Medium 2+ reprint queue is generated after processing;
its counts do not directly change grades.

Use the stable launcher to prepare a new run from an original-text source JSONL:

```powershell
python -m worldview_judge.job prepare --instrument btc --run <new-run> --sources <original-sources.jsonl> --start-utc 2024-08-11T21:00:00Z --end-exclusive-utc 2024-08-18T21:00:00Z
```

Preparation creates a settings snapshot, copies runtime and normalization
resources, stores both source representations and compiled rules, freezes
weekly prefixes and initializes a checkpoint. It makes no model calls.
Actual processing uses `python -m worldview_judge.job resume --run <prepared-run>`
and the frozen runtime. Resume does not reread current matching flags.

The real-archive offline pilot is in
`research/reviews/btc/judge_v1_0_offline_20261205_v1/pilot_context_v1_1/`.
It selected 65 of 1,398 eligible originals, nine fallback-only, with 43 historical
Background observations. Its final input and context are verified offline.
The earlier `pilot/` and v1.0 context modules preserve the preparation before
compact Background dates were added. Neither pilot has model judgments.

The authorized full run spans April 8 through October 31, 2024 in Istanbul:
`[2024-04-07T21:00:00Z,2024-10-31T21:00:00Z)`. It selects 2,227 originals,
including 661 before the July 1 UTC worldview cutoff and 1,566 on/after it.
There are 30 decision-week prefixes. The November 4 context contains only the
October 28–November 1 partial news window. Preparation-only authorization was
removed from active settings after freezing the run.

After the runner completes, the finite job invokes its frozen
`btc_dataset_v1` exporter. It atomically writes seven-field judgments,
policy exclusions, pending inputs, temporal/model provenance and a hash-bound
manifest into a new local `worldview_output` directory. This local format
is independent of MCP registration. Accepted grades and frozen runs are
preserved. The exporter makes no model calls.

Published BTC judgments are available through `get_judged_messages` with
`asset="btc"` and exact dataset ID
`btc_judge_v1_worldv71_20240408_20241101_glm53low_20261205_mcp_v1`.
The preferred configuration is `btc-judge-v1-worldv71-glm53-low`. BTC has no
instrument-wide default. The separate post-cutoff publication is a hash-bound
anchor for the combined retrospective warmup using the existing MCP wire marker.
The local source export remains preserved. Registration hot-loads in the
existing MCP reader and makes no model calls.

Default reads return 2,208 valid judgments, including ten Highs and eight
semantic-pending judgments. Use `status="held"` to retrieve unresolved source
525524 with its original text and validation-exhaustion reason. Eighteen
policy exclusions stay outside public rows. Without `as_of`, exact dataset reads
include all requested warmup dates. When supplied, `as_of` must be July1,2024
or later for this worldview. Strict availability also preserves the real
December2026 publication time. Original strings, grades and per-row worldview
bindings are verified against the frozen checkpoint on publication.

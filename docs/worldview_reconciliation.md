# Cached instrument worldview reconciliation

`twits_mcp.worldview_reconcile` constructs a separate, evidence-grounded worldview
from cached Market Feed headlines that explicitly mention an instrument. NQ is
the first configured instrument. It does not change previously published major
classifications or the existing deduplication pipeline.

```powershell
.\.venv\Scripts\python.exe -m twits_mcp.worldview_reconcile `
  --output research/worldview_construction/nq/nq_worldview_reconciliation_pro_v1 `
  --key-file D:/PY/202607_algo_mcp/twits_mcp/_secrets/openrouter_api.txt
```

The default opening is October 12, 2026, with a six-calendar-month lookback.
`--months 3` selects three months. The latest snapshot uses subsequent cached
headlines, with its own explicit cutoff. All times are UTC. Frozen inputs and
successful requests are reused when the same command resumes.

Other instruments require an explicit `--asset` and repeated `--alias` values.
Aliases are literal, case-insensitive whole-token matches. The selector does not
require an existing major label or one of the previously known topics. Exchange
listing news can match but the prompt excludes it as evidence of an index driver.

Processing:

1. Read SQLite in read-only mode, freeze matching original headlines and IDs.
2. Group same-day exact copies for evidence presentation; preserve occurrence
   IDs and retain later-day recurrences. Existing downstream dedup stays unchanged.
3. Send monthly evidence windows to `deepseek/deepseek-v4-pro-0813`, with four
   independent processes. The run pins the catalog-verified Baidu FP8 endpoint;
   fallback is disabled and actual usage/provider are recorded.
4. Reconcile the opening worldview using only pre-opening windows. Reconcile
   the latest worldview separately, using the opening and later evidence.
5. Validate source IDs, quotations, timestamps and pattern citations. Failed
   validation remains pending after bounded repairs; it is not silently accepted.
   A long quotation is accepted only if the full text is verbatim: its full span
   is preserved and its display is shortened to 180 characters. Changed words
   still fail. Manual citation corrections, when needed, have a separate audit.

Each driver has instrument sensitivity, current prominence, mechanism, dated
evidence, generic positive/negative patterns, market-reaction patterns and
retrieval keywords. Prominence can change as reporting changes. No fixed AI/CPI
weights are imposed.

An index-leading coordinated selloff can establish high market-reaction
significance without establishing a new fundamental announcement. An event and
the reaction to it must not become two independent shocks. Repetition measures
attention, not independent confirmation. Reported attribution and inferred
transmission remain distinct from proven causality.

Direct mentions are required only to construct this initial evidence set.
Subsequent headline selection should use the learned mechanisms and terms, so
oil, rates and company news remain eligible without mentioning Nasdaq.

The output directory contains frozen inputs, request/usage records, grounded
monthly maps, opening/latest JSON snapshots, a summary and a readable report.
These files do not publish an MCP view. This is a finite cache-only operation:
it makes no Telegram request, recalculates no Oil labels, and starts or restarts
no service.

# Reconciled NQ headline pilot

This finite command uses the reviewed **opening** Pro worldview to rerun topic
selection, existing deduplication and worldview judgments for October 12–18,
2026 UTC. It does not use the later Pro snapshot.

```powershell
.\.venv\Scripts\python.exe -m twits_mcp.nq_reconciled_pipeline `
  --output research/headline_judging/nq/nq_reconciled_fp8_oct12_18_v2 `
  --key-file D:/PY/202607_algo_mcp/twits_mcp/_secrets/openrouter_api.txt
```

`--preflight` runs a 20-headline check separately. Successful request files and
batch checkpoints are reused when resuming an identical run. Changed prompts or
inputs need a new output directory.

The frozen source contains 4,122 cached posts and 3,997 unique selection inputs.
Original text, IDs and UTC publication times remain in `source_inputs.json`.
Direct instrument mentions were used to construct the worldview; they are not a
gate on incoming headlines. Cross-asset and company headlines can match its
economic mechanisms. Explicit economic hypotheses clarify supports/challenges;
the original reconciled mechanisms are preserved alongside them.

All three stages use `deepseek/deepseek-v4.1-flash-1017`, pinned to
`inference-net/fp8` without provider fallback, with batches of 20 and four
independent child processes. Pro is not called again for this replay.

The judge distinguishes `fundamental`, `market_reaction`, `context` and
`uncertain`. Significant coordinated sector/index leadership can be high reaction
evidence, while pure price ticks remain low. A price reaction does not establish
a credit cause. Fundamental importance does not require subsequent price
confirmation. Materiality, direction, credibility and novelty remain separate.

A bounded final review checks high AI financing claims against the earlier
baseline and repairs remaining judgment-processing failures. These use the same
original temporal contexts, with independent request logs and costs. Saved
manual cached-source reviews can correct demonstrated novelty errors; they are
bound to the original verdict and verified strictly earlier quoted evidence.
Original outputs remain in the review folders. The final support/challenge
ledger is rebuilt, while downstream rolling contexts are not replayed.

The existing exact/semantic dedup rules are unchanged, including the known risk
that identical wording can describe different incidents across days. Failed
novelty checks retain the target for judging and are explicitly flagged.

Outputs:

- `selection/classified_raw.jsonl`: every raw post's route and relevance inheritance.
- `worldview/dedup_decisions.jsonl`: novelty, suppression and earlier lineage.
- `worldview/decisions.jsonl`: every retained judgment and its availability/cutoff.
- `worldview/high_fundamental.jsonl` and `high_market_reaction.jsonl`: separate views;
  they must not be added as independent economic shocks.
- `worldview/pending.jsonl` and `upstream_pending.jsonl`: unresolved items.
- `worldview/hours.json`: high IDs, pending review, or no high detected for each hour.
- `worldview/worldview_changes.json`: chronological support/challenge evidence.
- `important_checks.json`, `summary.json`, `report.md`: audit and comparison.
- `financing_review/`, `processing_review/`, `manual_judgment_review.json`:
  original decisions, review prompts, changes and cached-source evidence.

The worldview was reconstructed after the period and batch peers are visible,
although each judgment is instructed to use only its own earlier context. This
is not a lookahead-free live simulation. Headline counts are not independent
event counts, and reported market attribution is not proven causality.

Only existing local files are read. No Telegram reload, database writes, Oil
recalculation, MCP restart or previous pilot overwrite occurs. These files do not
publish a new MCP view.

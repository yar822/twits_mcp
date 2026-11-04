# Asset-news candidate copy filtering

2026-10-28T14:31:48.546998Z — Supersedes the pending-prompt note below: backgroundv6.2.3 and judgev2.9.1 now explicitly preserve short labelled headlines, single-event bullet reports and ambiguous cases. No label-only downgrade. Existing semantic criteria/calibration/fields unchanged; model quality untested. Filterv2 unchanged. [Report](../../research/reviews/gold/digest_prompt_clarification_20261028_v1/REPORT.md).

2026-10-28T14:19:33.455376Z — Correction to v1 guidance: current digest gate v2 always keeps short messages (<120words OR<800characters), then requires compilation structure and three distinct topic-specific blocks. Manual benchmark:109/109 retained survive;44/178 digest bodies caught. Conservative, not full semantic filtering. Old v1 profiles retain their frozen behavior. Prompts remain unchanged and should clarify short-title eligibility separately. Curated MCP candidate exclusions remain authoritative. [Report](../../research/reviews/gold/digest_filter_short_news_20261028_v2/REPORT.md).

2026-10-28T14:01:58.042062Z — User clarified digest exclusion is content-based: short digest/wrap keyword matches alone are not digests. Manual latest Gold cleanup removed178 actual multi-story bodies/continuations, retained14short wrap titles and same-event releases. Current filterv1 flags12retained titles and misses178removed compilations; do not treat its match/no-match as final content classification. Live filter unchanged. See [authoritative MCP-preparation candidate](gold_light_judge_output_for_mcp.md).

2026-10-28 09:58 UTC: worldviewjudging nowhas a separatepreparedv2.9workflow
`worldview_judge/light_digest_pipeline_v1.py`,using the same digestdetector
before rules/Goldfallback/1%control and at reuse/batching/correction boundaries.
Do not copy causal-background observed-price criteria into worldview judging;
macroevents without Gold wording orprice reactions remain eligible. Excluded
rows are separatepolicyaudit;newkindexcluded iscompleted/ungraded,notpending.
Offlinecurrentwindow replay removes12selectedroundups andno nondigestselected
IDs. Existingv2.8runs/results are unchanged;newprompt/workflow notLLM-tested or
activated. Non-digest reuse retains originaljudgeversionprovenance.
[Prepared workflow](../../docs/light_worldview_judge_workflow_v2_9.md).

2026-10-28 09:23 UTC: new defaultGold profilev2.6 / preparationv3 excludes
explicit multi-story digests andbroadmarketwraps before LLM candidate batching,
usingworldview_create/digest_filter.py(news-digest-exclusion-v1). This is a
separate eligibilitygate,not semanticdeduplication. Older explicitprofiles keep
their originaldigestbehavior. Ordinary "markets digest Fed decision" and
asset-focusedmulti-driver reports remain eligible. Preparedmanifest freezes
helperhash/policy. NoLLMcalls;genericv6.2.2prompt preparedonly. Savedv6.2.1
corrected snapshot manuallyexcludes194digest/wrap rows;originaldata preserved.
[Evidence](../../worldview_judge/results/gold/gold_v6_2_1_consolidated_no_digests_20261028_v2/README.md).

Updated2026-10-26 20:08UTC.

`src/twits_mcp/text_dedup.py::deduplicate_sources(sources,window_hours=48)` is the
shared rule-based helper. Candidate preparationv2 calls it after the broad asset
filter and before batching. Keep the first chronological message per channel and
full-wording key; skip copies within an inclusive48h window anchored to that first.
Skipped messages never extend the window. Equal timestamps use numeric ID order.
This is input-scoped, not persistent deduplication across independent requests.

Ignore case/whitespace/decorative punctuation; preserve words,numbers,decimal
values,numeric signs,percentages,currencies. No fuzzy/semantic model or LLM call.
Existing `events.normalized` strips extra words/publisher names, so it remains
unchanged and is not used for this narrower first-message-only copy rule.

Only kept messages enter candidates/batches. Skipped copies stay in local
`duplicates.jsonl` with original text and `duplicate_of`,not inherited judgments.
Reuse only a retained source's own compatible cached classification. Promptv6.2.1
and selectorv2.10 remain unchanged; candidate preparation is nowv2 and manifests
freeze the dedup policy/helper hash. No raw archive or frozen old run is rewritten.

Archive Sep21,2025–Oct20,2026:2254→2147 kept,107 skipped;179 reusable v6.2.1,
1968 new/99batches20.100 tests pass; all skipped keys/times/source hashes verified.
[Evidence](../../worldview_judge/results/gold/gold_v6_2_1_dedup_48h_assessment_20261026_v1/REPORT.md).

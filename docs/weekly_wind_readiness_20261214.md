# Weekly Wind Gate readiness for December 14, 2026

The recent-news window is **December 7 at 00:00 through December 14 at 00:00
Europe/Istanbul, end excluded**. In UTC the interval is
`[2026-12-06T21:00:00Z, 2026-12-13T21:00:00Z)`. Preparation may finish after
the cutoff. The worldview must already be available strictly before it.

## Source inventory checked December 11

This was a read-only pre-cutoff check. No December 14 packet had been
established. MarketFeed coverage reached December 11 at 13:00 Istanbul.
MarketTwits coverage ended December 2 just before 15:00 Istanbul. For the
two-source assets, MarketTwits still needs the entire recent week, plus any
earlier history or Judge context required by the recipe.

| Asset and weekly recipe | December 14 readiness |
| --- | --- |
| Gold · `gold-v23` | Ready to prepare after cutoff with collection and upstream inference authorization. The saved October 20 worldview (`426671f78f17`, available December 3) is eligible. Extend MarketFeed and classify the v4 Background gap beginning December 2 at 03:00 Istanbul with the selected v6.2.9 GLM-5.3 Low Background runner. Recent evidence uses the raw MarketFeed keyword/Background union. |
| BTC · `btc-v8` | Needs a version decision. The archived recent-High input is the dated universal-worldview-v2 direct-fallback cohort `btc_judge_v1_worldv2_direct6642_glm53low_20261206_v1`. Its saved coverage ends before the new week and the registry has no compatible publication spanning it. The eligible archived-family worldview is October 20 `6772a1cf452a`, available December 3. Background v4 still needs December 3 at 17:28:46.000001 through December 7 at 00:00 Istanbul. |
| MOEX · `mx-bgh-v2` | Needs a version decision. The archived v1.3 dated Judge series `mx_judge_dated_series_20261206_v1` ends December 2 just before 15:00 Istanbul. Its exact October 20, 2026 anchor is `59422fa1f631`, available December 6. The family has more than one eligible October snapshot without a unique general family preference, so use the exact dated series anchor. There is no compatible registered publication spanning the new week. Both Background v4 sources have gaps up to December 7 at 00:00 Istanbul. |
| Brent · `brent-sol-v1` | Ready to prepare after MarketFeed collection and upstream inference authorization. The eligible October 20 worldview is `6f765059a558`, available December 7. The existing v1 Judge publication covers the week from its start through December 7 at 22:42:28.121183 Istanbul. It supplies one saved High. The selected Oil Judge v1.0 and Oil overlay cover the missing interval with the existing cumulative context and the recipe's v1 packet Background. |
| Nasdaq-100 · `nasdaq-sol-v1` | Ready to prepare after MarketFeed collection and upstream inference authorization. The eligible October 20 worldview is `534e18a72ba5`, available December 8. The compatible v1.1 publication covers the week through December 8 at 14:40:45.491966 Istanbul and supplies two saved Highs. The selected NQ v1.1 Judge covers the missing interval. Its separate Judge-context Background reaches the start of the week. The packet uses v1 Background. |
| USD/RUB · `usdrub-sol-hm-v1` | Waiting for compatible MarketTwits Judge-context Background and original coverage. The recipe's historical v4 packet Background is complete and the eligible October 20 Judge-bound worldview is `abe3c8bd5b9a`, available December 9. The v1.1 publication covers MarketFeed through December 9 at 11:29:48.577413 Istanbul and MarketTwits only through December 2 at 14:59:59 Istanbul. The separate cumulative MarketTwits Judge Background ends December 2 at 14:53:26.000001 Istanbul and must reach December 7 at 00:00. The saved reviewed Background selection uses a fixed historical cohort. An explicitly compatible reviewed extension is needed before the forward runner can use it. |

The archive publication ends in the table are exclusive. Saved judge results
retain their original grading worldview, including work that completed after
the date of the original headline. Only the missing intervals are eligible for
a new weekly Judge run.

## BTC and MOEX choices

The operator selected the current MCP native Judges. The forward weekly
bindings are `btc-worldv71-v1` and `mx-judge14-v1`. Both native runners
prepared an earlier MarketFeed sample with a verified frozen scope and no
inference. For December 14 both Judge-context Background bindings still need
compatible extensions through December 7 at 00:00 Istanbul. BTC MarketFeed
currently reaches December 3 at 17:28:46. MOEX MarketTwits reaches December 2
at 14:50:10 and MarketFeed reaches December 4 at 15:06:21. The packet
Background also needs coverage through December 7. A new approved compatible
descriptor must be bound to the native Judge configuration before using it.

Before the callable refresh was added, weekly preparation accepted a registered source extension
that preserves the approved classifier, filter policy and prior decisions.
The operator can publish the compatible cumulative Background and use the
normal instrument-scoped approval to bind it to the active native Judge.
Weekly preparation retains the existing scheduled recipe and freezes the exact
extended bindings in the new job.

The original pre-cutoff choices and archival constraints follow.

- **BTC.** Active MCP Judge `light-worldview-judge-btc-v1.0` binds
  `universal-worldview-v7.1-event-vocabulary`, July 1, 2024,
  SHA-256 `b144eb5484c165d122934d96eb369a9e0271487c6a756e6a2996c073d63e7b35`.
  Keeping `btc-v8` prospective requires an explicit dated v2 workflow with the
  archived direct-fallback and Background semantics, or a compatible accepted
  publication. Using the active v7.1 binding requires a new weekly source
  policy and recipe selection, with a compatible forward Judge plan.
- **MOEX.** Active MCP Judge `light-worldview-judge-mx-v1.4` uses cumulative
  weekly context and pins the October 20, 2025 v6.3-simple worldview,
  SHA-256 `5fc783b8770024c4a55e1b8856d47754c4d7c9d6306f392d37a081a8d38bc172`.
  Keeping `mx-bgh-v2` prospective requires a compatible extension of the dated
  v1.3 series. Adopting v1.4 requires explicit selection of its Judge context,
  dated worldview binding and a new weekly source policy/recipe. The shared
  v6.3-simple construction family alone does not establish compatibility.

The archived recipe IDs and bindings remain available as recorded. The three
forward Judge adapters use the selected asset resources and batch size 20.
Gold's Background adapter uses the active Gold Background configuration.
No active workflow promotion, registry publication, Telegram fetch, production
inference, or service lifecycle action was performed for this check.

## December 11 source backfill and Background preparation

The running MCP confirmed MarketTwits raw coverage from just after December 2
at 14:59:59 through December 11 at 13:00 Istanbul. This closes the missing
historical raw interval and covers the elapsed part of the recent-news week
through December 11 at 13:00. Filtered retrieval was verified for each of the
scoped Background preparations below.

| Asset | Prepared through December 7 at 00:00 Istanbul |
| --- | --- |
| BTC | The published v4 lineage's existing GLM-5.3 Low recipe froze 68 MarketFeed candidates from December 3 at 17:28:46.000001. The batch is prepared for authorized classification. [Receipt](../research/background_selection/btc/weekly_v12_background_delta_20261214_v1/offline_preparation_verification.json). |
| MOEX | The existing v3 classifier prompt and C4 candidate profile froze three MarketTwits candidates and zero MarketFeed candidates. The empty MarketFeed delta is sealed locally and passed the owner's Background reader with zero model calls. The cumulative live binding still needs to adopt it. [MarketTwits receipt](../research/background_selection/mx/weekly_v3_c4_background_delta_20261214_v1/markettwits/offline_preparation_verification.json) · [MarketFeed verification](../research/background_selection/mx/weekly_v3_c4_background_delta_20261214_v1/marketfeed/empty_interval_verification.json). |
| USD/RUB | The original v4 MarketTwits retrieval rules returned two originals. A proposed two-candidate run passed offline preparation with the exact published-lineage classifier prompt and model settings. The proposed casepack still needs owner acceptance before classification and adoption into the cumulative binding. [Shortlist](../research/background_reviews/usdrub_weekly_markettwits_delta_20261214_v1/shortlist_review.json) · [Preparation verification](../research/background_selection/si/weekly_v4_markettwits_delta_20261214_v1/offline_preparation_verification.json). |

These are pre-cutoff preparations. The published Background, active Judge
bindings, and live service configuration were not changed. The rest of the
recent range must be collected and checked after December 14 at 00:00
Istanbul before the six weekly decisions can run.

## Callable cumulative Background refresh

The existing weekly `prepare` call can now adopt the December 14 stages
locally. It verifies the staged BTC 68, MOEX MarketTwits 3, MOEX MarketFeed 0,
and USD/RUB MarketTwits 2 candidates against their source and classifier
bindings. It reuses the completed MOEX MarketFeed interval. The nonempty stages
still require inference authorization at execution. USD/RUB accepted inclusions
must also pass evidence-label review. Future weeks reuse each accepted local
frontier and classify only the uncovered interval through the start of the
headline week. The weekly Judge receives the verified result directly under its
frozen settings. This update was verified offline while the cutoff was still
in the future.

[Caller contract](agent_windgate_jobs.md#weekly-evidence-preparation) ·
[Owner binding roster](../config/windgate_weekly_preparation_v1.json) ·
[Active workflows](../config/active_workflows.json) ·
[Judge version tracker](../_journal/JUDGE_VERSION_TRACKER.md)

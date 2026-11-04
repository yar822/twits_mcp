# Market Feed topic classification review — October 20, 2026

## Scope and method

Reviewed rule behavior over the 274,353 cached Market Feed text messages from
September 21, 2025 through October 19, 2026, 21:53:56 UTC. Original Telegram
hashtags and message bodies are preserved; the changes apply to generated topics
and their instrument relevance tiers.

The review used a full-archive before/after scan, deterministic samples of existing
topics and changed asset matches, targeted searches for missing entities/events,
and 44 manually specified regression cases drawn from actual source messages.
The samples were used to tune rules. They are not an independent evaluation set,
and the resulting counts are not estimates of precision, recall, or market impact.

The promoted configuration is rule version 3: 51 topics and six instrument
mappings. `topic_rules.json` contains detection rules; `instrument_topics.csv`
contains asset links and relevance tiers. No LLM or external classification API
is used. The Python classification engine and MCP process lifecycle are unchanged.

## Default retrieval counts

These counts include direct and macro matches, exclude weak-only candidates,
and count each message once per asset. The same message may match several assets.
Duplicates from different source posts and digests are retained.

| Instrument | Version 2 | Version 3 | Direct in version 3 | Macro only in version 3 |
|---|---:|---:|---:|---:|
| Oil (`BRN1!`) | 41,579 | 46,527 | 40,142 | 6,385 |
| Russian equities (`MX1!`) | 8,747 | 5,789 | 3,393 | 2,396 |
| Ruble (`USDRUB`) | 8,575 | 5,907 | 1,027 | 4,880 |
| Nasdaq (`NQ1!`) | 37,419 | 43,644 | 18,976 | 24,668 |
| Bitcoin (`BTCUSD`) | 26,556 | 27,416 | 6,467 | 20,949 |
| Gold (`GC1!`) | 47,540 | 55,533 | 3,131 | 52,402 |

Lower Russian-asset totals mainly reflect downgrading generic global oil supply
news to weak, while adding more specific Russian diplomacy and policy coverage.
Count increases elsewhere indicate broader candidate coverage, not a measured
increase in classification accuracy.

## Changes

- **Oil:** distinguish Iranian conflict-related deal/talk headlines from generic
  references; include Iran sanctions, OPEC policy/membership, EIA/API petroleum
  inventory reports, drilling counts, gasoline/diesel references, and oil symbols.
  Food oils are excluded from petroleum tags. Gas-only inventory releases do not
  qualify as petroleum inventory reports. Generic pipelines require petroleum or
  named Saudi/Aramco context for the energy-disruption topic.
- **Russian equities and ruble:** add diplomatic meetings with Western
  counterparts, budget/economic policy, forex purchases/sales, petroleum trade,
  critical infrastructure disruption, and NATO incident topics. Cover sanctions
  removal language, Russian company aliases, central-bank name variants, currency
  pairs, and cross-border settlement rules. A ruble-denominated legal fine is a
  weak currency reference rather than direct FX-policy news.
- **Russian-asset filtering:** generic global petroleum supply reports and routine
  Ukraine military headlines are weak candidates. More specific peace, sanctions,
  fiscal/FX, Russian energy-trade, infrastructure, and NATO topics retain direct
  or macro links. This deliberately reduces default spillover noise.
- **Nasdaq:** add semiconductor suppliers, China technology controls, US trade and
  tariff policy, critical-mineral supply, labor/ISM reports, Fed leadership and
  speaker commentary, and US rate-market expectations. Distinguish corporate
  debt/credit risk from tax incentives and API usage credits. Commercial tax-credit
  and API-pricing news can still qualify through commercial-development topics.
- **Bitcoin and gold:** add explicit crypto ETF symbols/digital-asset terminology,
  XAU symbols, dollar-index coverage, and the new US macro/rates topics. Gold
  cards, medals, and toilets are excluded from commodity-gold matching.
- **Ambiguities:** exclude the idiom "fed up" from Federal Reserve tags and require
  Fed-related context for leadership appointments. Do not interpret the verb
  "arm" as ARM Holdings or military guidance as corporate earnings guidance.

## Source examples protected by regression tests

| Source message | Expected behavior |
|---|---|
| [1059102](https://t.me/marketfeed/1059102): CoreWeave CDS/default concerns | `#ai_credit`, Nasdaq direct |
| [999832](https://t.me/marketfeed/999832): TSMC Arizona investment | Semiconductor supply chain, Nasdaq direct |
| [801089](https://t.me/marketfeed/801089): Trump threatens tariffs on Chinese goods | US trade policy, Nasdaq macro |
| [851817](https://t.me/marketfeed/851817): US rate futures reprice easing after CPI | US rate expectations, Nasdaq macro |
| [904710](https://t.me/marketfeed/904710): possible unsanctioning of Russian oil | Russian sanctions, MX direct |
| [990095](https://t.me/marketfeed/990095): Russian finance-ministry forex purchases | Russian FX flows, ruble direct |
| [842139](https://t.me/marketfeed/842139): Putin/Witkoff/Kushner meeting | Russian diplomacy, MX macro |
| [909304](https://t.me/marketfeed/909304): crude palm oil reference price | Excluded from default crude-oil retrieval |
| [811208](https://t.me/marketfeed/811208): ruble-denominated cyclist fine | Excluded from default ruble retrieval |
| [848162](https://t.me/marketfeed/848162): Trump gold card | Excluded from default gold retrieval |
| [996150](https://t.me/marketfeed/996150): Shutterstock executive Rik Powell appointment | Excluded from Fed-leadership topic |
| [823376](https://t.me/marketfeed/823376): OpenAI CHIPS Act tax incentives | Commercial AI topic, not debt/credit risk |

Source texts are classification evidence, not independently verified financial
claims. Regression fixtures are in `tests/fixtures/marketfeed_relevance_review.json`.

## Validation and cache deployment

127 tests pass, including existing storage, channel-isolation, pagination, and
classification tests. A full cache refresh is performed in weekly date chunks
to limit database write-lock duration. Metadata and indexed tags are updated
together; the fingerprint covers both configuration files. Requests use the
current files, so a rule-only change does not require restarting the running MCP.

All 274,353 cached messages were refreshed, with zero stale classifications.
A second full-window cache check performed zero reclassifications. Live MCP
checks verified nine included/excluded archive examples using the promoted
fingerprint, with no additional Telegram fetches and no service restart:

```text
95369f1a5c6e9dd2b488192014ffb58c16498ca11bc57e74099b764d2696cf8c
```

Detailed comparison/refresh artifacts are saved under
`research/reviews/general/classification_review/` (local, Git-ignored). The refreshed weekly
Nasdaq report is `research/reviews/nq/supporting_files/marketfeed_nasdaq_weekly.md`.

## Limits

Direct, macro, and weak indicate retrieval relevance, not price direction or
influence strength. Messages can match several assets. Repeated source headlines,
price-action updates, and digests are retained. The commentary marker only
recognizes certain wrap/digest phrases; it is not a reliable novelty detector.
Co-occurrence within a bounded span can still connect unrelated phrases, and
unfamiliar entities or indirect references can be missed. Use raw search or
`min_relevance="weak"` when broader recall is required.

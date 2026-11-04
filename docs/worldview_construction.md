# Compact worldview construction

This finite, file-only workflow builds an opening instrument worldview. It does not classify the incoming news stream, publish an MCP view, fetch Telegram, modify the cache, recalculate Oil/NQ results, or manage services.

The first profile is MX1! / RUB-denominated IMOEX. Its default pilot window is April 12 inclusive to October 12, 2026 exclusive, UTC. MarketTwits supplies direct Russian index/equity evidence; Market Feed supplies separately labelled supporting context. RTS broadcasters, the listed Moscow Exchange company and isolated price ticks are not treated as index-driver proof.

## Preparation without an LLM

`python -m twits_mcp.worldview_builder prepare --output research/worldview_construction/mx/mx_worldview_opening_20261012_compact_v2`

Preparation reads SQLite in read-only mode. It saves a frozen profile, generic/asset prompts, candidate audit with original text, exact excerpt offsets, excluded/copy/selected reasons, selected-source inventory and bounded model-visible evidence packet. Once frozen, changed prompts/profiles require a new output directory. Explicit input timezone offsets are normalized to UTC.

Direct index mentions, broad equity references, national policy context and cross-asset evidence have distinct lexical selection roles. These roles are not causal classifications. Candidate topic patterns organize date/topic sampling; they are not a fixed list of true drivers. Unmatched evidence has an exploration allocation. Date strata, recent examples and lexical counterexamples prevent the packet from consisting only of repeated recent bullish claims.

Daily digests, calendars, obvious promotions/satire and cause-free index ticks are audited but excluded. Same-day text copies, ignoring URLs/whitespace/case, share an earliest representative. Changed numbers, negations, wording and later-day recurrences remain separate. This is conservative presentation grouping, not semantic event deduplication; existing downstream deduplication is unchanged. Topic quotas reduce repetition of ideas without claiming to prove two reports are the same event. Different-source claims are not independent confirmation by default.

The MX profile caps the packet at 96 excerpts and 52,000 characters (each excerpt at most 600 characters). An excerpt remains a verbatim source span and is explicitly marked when incomplete. The reviewer must inspect full cached originals where qualifier/context loss could matter. Candidate audit exposes misses; absence from a sampled packet is not evidence a driver did not exist.

## One construction and at most two targeted revisions

`python -m twits_mcp.worldview_builder request --output research/worldview_construction/mx/mx_worldview_opening_20261012_compact_v2 --key-file <private-key-file>`

Model: `deepseek/deepseek-v4-pro-0813`, Baidu FP8, explicit `reasoning: {"enabled": false}`, 6,500 total completion-token ceiling, strict provider routing without fallback, provider price ceiling and a finite $1 construction budget. One request replaces monthly map/reconciliation calls. The output uses source IDs; quotations are attached locally from cached originals rather than generated again. Disabling rather than merely lowering reasoning is intentional: the first MX attempt spent its entire 6,500-token budget on reasoning without producing JSON. The correction remains recorded and counts toward the three-attempt limit. See [OpenRouter's reasoning controls](https://github.com/OpenRouterTeam/docs/blob/main/guides/best-practices/reasoning-tokens.mdx).

The original request is saved as `attempt_01.json` before transport starts. A repeated main invocation returns the latest saved attempt without another request. Interrupted requests remain explicit/unknown and are never silently resent. There are no automatic transport retries. Each actual transport attempt, including a failed call, consumes one of the three total attempts. Unknown charges are reserves, not reported spending.

Structural validation checks asset, exclusive cutoff, unique driver IDs, source references, source timestamps, explicit linkage and pattern bases. Cosmetic missing pattern-basis fields remain `unspecified_requires_review`; they do not trigger another paid call. A reviewer may correct only those basis fields locally, recording the exact change and rationale. Source IDs or claims are not silently invented/repaired.

## Source review and feedback

Review the original source texts and the unselected candidate audit, not just the model's prose. Required checks are encoded in `REVIEW_CHECKS`:

- Source grounding and correct index versus company/cross-asset distinction.
- Evidence-backed driver prominence; inferred transmission is not established index sensitivity.
- Generic conditional positive/negative patterns with meaningful scale, surprise or breadth.
- Fundamental developments separate from market reactions and scenarios.
- UTC cutoff, event freshness, proposals/claims/forecasts and retrospective availability preserved.
- Contradictions, sparse periods and selection omissions considered; repost counts are not impact weights.
- No subsequent-price confirmation requirement or guaranteed future price response.

If a substantive issue remains, save a feedback JSON file with `source_attempt_hash` equal to the SHA-256 digest produced by `topic_router_benchmark.digest` of the latest complete attempt, a nonempty `issues` array and optionally a narrow `prompt_amendment`. Include source IDs and the concrete problem. Then:

`python -m twits_mcp.worldview_builder request --output <frozen-output> --key-file <private-key-file> --feedback-file <feedback.json>`

The next request contains the compact evidence, previous output and targeted feedback. A review can supply at most 12 additional pre-cutoff sources from the existing candidate audit, each with `id`, exact `source_hash` and `reason` in `additional_evidence`. Their verbatim spans, UTC dates and audit hashes are checked; promotions/satire are rejected. Supplements are retained across revisions, recorded in the attempt, and attached in acceptance without mutating the initial frozen packet. The supplemented packet is capped at 60,000 characters. This supports a documented sampling correction without another history fetch or a fresh construction budget.

Preserve valid driver IDs. Maximum: initial construction plus two revisions across the entire worldview, not per month/topic/stage. After the limit, unresolved results remain pending; do not keep retrying or silently promote them. A source reviewer may resolve verified residual wording issues using the explicit correction protocol below; acceptance then describes the reviewed result, not an automatically accepted model reply. A feedback `request_overrides` may explicitly disable reasoning after a token-budget failure, but cannot change model/provider or enable a larger unbounded reasoning budget.

## Acceptance and outputs

Save a review file with the exact latest `source_attempt_hash`, `decision: "accept"`, no blocking issues and every required check explicitly `true`. Include concrete notes and reviewed source IDs. If needed, `local_pattern_basis` entries have `driver_id`, `field`, `index`, `basis` and a nonempty `reason`; the original model response remains unchanged.

Explicit source-bound text corrections use `source_corrections`: each has an allowed `path`, `before_hash` of the exact current value, `replacement`, `evidence_ids` from the actual model-visible packet, and a nonempty `reason`. Permitted paths cover summary, uncertainty/regime text, driver interpretation/prominence/linkage, individual insufficient-for-high criteria, and pattern wording/basis/direction. They cannot add drivers, change their IDs, replace evidence references, change the instrument/cutoff or silently introduce unseen sources. Corrections are applied to a separate reviewed result, revalidated, stored in full and counted in the report. If the reviewer cannot resolve a claim from supplied sources, leave it pending rather than assert a passed check.

`python -m twits_mcp.worldview_builder accept --output <frozen-output> --review-file <review.json>`

Acceptance performs no model calls. It produces `worldview.json` (model/cutoff/availability/review and full evidence provenance), `topic_cards.json` (lean retrieval context), `report.md` and `summary.json` (counts, tokens, cost, request time). Fundamental and reaction patterns stay separate. Generic and MX-specific prompts are under `config/worldview_construction/`; add another asset profile and asset prompt to reuse the workflow.

This does not make MX worldview messages available in MCP. Publishing and subsequent headline selection/deduplication/judging are separate tasks.

## SI / USD-RUB profile

`config/worldview_construction/si.json` and `asset_si.txt` reuse the same six-month window and Pro construction/review limits. Positive means upward USD/RUB (weaker RUB); negative means downward USD/RUB (stronger RUB). SI is the Russian currency future here, not silver. Spot, official fixes, CNYRUB proxies and futures basis are distinguished. Official net FX operations must not be added twice to ministry gross operations; higher oil prices do not establish realized conversion of export receipts. Sanctions and peace headlines have no automatic directional sign.

The profile uses asset/FX selection roles, excludes routine digital-ruble and fixing notices, and reserves recent direct-reference slots before filling the historical topic quotas. This reserve is optional and does not alter existing MX profiles or frozen packets. Exclusions remain in the candidate audit. The accepted construction is saved under `research/worldview_construction/si/si_worldview_opening_20261012_compact_v4`; earlier preparation-only directories contain no model requests. Use `worldview.json` for the full reviewed framework and `topic_cards.json` for compact retrieval context. This construction does not wire SI into a headline judge or MCP.

## BTC / Market Feed only

`config/worldview_construction/btc.json` and `asset_btc.txt` construct a BTC-USD framework using only channel `-1001263412188` (`marketfeed`). The default opening window remains April 12 inclusive to October 12, 2026 exclusive, UTC. MarketTwits rows are excluded before evidence selection. The model/provider, request budget, bounded source packet and source-review protocol are shared with MX/SI. Positive means upward BTC-USD pressure; negative means downward pressure.

Bitcoin-specific review distinguishes ETF net flows from turnover/AUM, purchase hints from actual buys, policy proposals from implemented access, custody transfers from sales, and liquidation reactions from new fundamental triggers. Crypto equity moves, altcoin activity, small hacks, holder statistics and digital-asset branding do not establish a BTC-wide driver by themselves. Macro/geopolitical transmission remains conditional and can change across regimes. ETF flows, price reactions and liquidation amplification should be linked when describing one episode. Approved results are saved in `research/worldview_construction/btc/btc_worldview_opening_20261012_marketfeed_v1`. This is framework construction only, without headline classification or MCP publication.

## Gold / GD

`config/worldview_construction/gold.json` and `asset_gold.txt` reuse the Market Feed-only six-month opening window and Pro construction/review pipeline. The asset is labelled `GD` as requested; direction is measured against USD gold. No GD exchange, contract currency, multiplier, basis or settlement specification is inferred. A local-currency contract would need its separate FX transmission.

Gold review separates haven demand from the opposing oil/inflation/rate channel; nominal yields from real yields; Treasury debt buybacks from Fed QE; and physical reserve additions from valuation changes or custody relocations. Routine local premiums, mine/company news, fund AUM, analyst targets and price tables are not automatically global gold drivers. New material commitments need not await execution or price confirmation. The reviewed framework and evidence are saved in `research/worldview_construction/gold/gold_worldview_opening_20261012_marketfeed_v2`; the first directory is preparation only. Framework construction does not run headline classification or publish an MCP view.

## Gold story artifact v2

The user-requested **story revision v2** is a separate editorial/schema revision of the reviewed Gold framework, not another model construction run. The reviewed artifact lives in `research/worldview_construction/gold/gold_worldview_story_v2_20261012_reviewed`. The directory without `_reviewed` is the superseded initial retrieval preview. The original compact-construction directory remains unchanged; its `v2` folder suffix was a preparation version, not this story schema.

Six top-level stories retain understandable world facts: Iran/Hormuz, US rates/Treasury yields, USD, fiscal/currency confidence, central-bank gold buying, and private gold investment demand. Shared mechanics, story links, evidence, conditional positive/negative patterns and separate reaction examples appear in `worldview.json`. `result.stories` intentionally replaces legacy `result.drivers` here; consumers must check `schema_version` rather than silently falling back to old flat keywords. Source cutoff, prior model availability, parent hash and this editorial revision's current availability are distinct.

`topic_cards.json` is bound to the full worldview hash. Its `term_groups` contain literal phrases, not arbitrary regexes. Each topic's `retrieval.any_of` is an OR of clauses; each clause's `all_of` is an AND of concept groups; terms inside each group are OR alternatives. Matching is case insensitive, normalizes hyphens, respects word boundaries and requires the entire clause within a 40-word span. Split digests into atomic headlines before applying this preview matcher. `direct_asset` and tightly anchored `macro_bridge` alternatives support news without a gold mention. Matching is not proof of semantic relevance, novelty or significance.

`python -m twits_mcp.worldview_stories --source <original-construction-directory> --spec config/worldview_construction/gold_stories_v2.json --output <new-directory>`

This finite command copies reviewed evidence, validates references, writes versioned artifacts and previews Boolean matches on the 101 previously supplied evidence records. It refuses to overwrite an existing directory and makes no model/network/DB/service calls. `retrieval_preview.json` records matching clauses/terms and pending impact/event identity. A no-match enters review rather than receiving an irrelevant judgment. The preview is not a full-history relevance or missed-event evaluation. The semantic selector must assess new facts, consequences and credibility; deduplication needs earlier validated event evidence. Multiple story matches never create or independently count multiple events. New stories, funding shocks, physical demand and supply gaps retain an explicit review escape route.

No live selector/judge or MCP consumer is changed by this artifact revision. A future integration must load the new schema and its shared dictionaries explicitly.

### Gold v2 historical influence guidance

The reviewed story-v2 files are enriched in place with `influence_guidance`, `historical_reactions` and `counterexamples` under each story. The previous artifacts are byte-preserved under the same directory's `history/before_influence_<hash>/`. The standalone `influence_review.json` records the prior/new hashes and source audit verification. The original compact-construction snapshot is unchanged.

`python -m twits_mcp.worldview_influence --worldview-dir research/worldview_construction/gold/gold_worldview_story_v2_20261012_reviewed --cache-dir research/worldview_construction/gold/gold_worldview_opening_20261012_marketfeed_v2 --spec config/worldview_construction/gold_influence_v2.json`

This finite offline command verifies the frozen cached-audit SHA-256, channel, source window, numerical quotation, sign and full story coverage before writing. Repeating it on an enriched artifact fails explicitly rather than creating another hidden enrichment. The curated influence spec is separate from the base story spec; rebuilding a fresh story artifact must be followed by this explicit enrichment step.

Guidance distinguishes potential influence from confidence in mechanism, relative power and isolated magnitude. Expected return percentages remain null. Every example carries its cached full text, permalink, UTC publication time, stated measurement period, attribution class and limitations. Event onset and canonical event ID remain unknown unless independently established. Source percentage moves are not event-window returns or universal high thresholds. Session, month-to-date and unspecified moves must not be pooled as comparable single-event impacts.

Shared observation IDs prevent the Treasury-buyback/yield/USD story or the ETF/official/fiscal narrative from gaining extra independent weight across stories. Counterexample types distinguish actual contrary/modest net responses from scope limits and missing isolated reaction evidence. In particular, official physical reserve data and large fund inflows without a price response are context, not invented quantified gold reactions. Short influence hints in `topic_cards.json` link back to full evidence in `worldview.json`; both artifacts' hashes are updated together. The 101-record Boolean retrieval preview, pending impact statuses, AND/OR rules, historical cutoff and MCP integration state remain unchanged. No new LLM, Telegram or service calls are made.

### Explicit opposite-pattern links

Gold story v2 now contains seven conditional positive/negative pairs (14 stable pattern IDs) across the six stories. Iran/Hormuz has two separate pairs: energy/inflation/policy transmission and haven protection. These can imply opposing signs within the same episode. Each pattern has `pattern_id`, `direction`, `mechanic_id` and reciprocal `opposite_pattern_id`. Only a pattern whose basis is `inferred_opposite` gets `inferred_from_pattern_id`; observed patterns are not relabelled as deductions. Inferred ancestry cannot be circular.

Story-level `opposite_pattern_links` provide the two pattern IDs, same-mechanic scope, conditions, invalidation criteria and qualitative confidence for each inference direction. A missing historical opposite can be considered through this conditional fallback; it is not upgraded to observed evidence, an automatic high-significance decision, or guaranteed net direction. If the source leg is hypothetical, the reversed leg remains a low-confidence inference. Surprise versus expectations, regime, timing, exposure, growth/funding and opposing mechanisms must be assessed. Whole story/event labels are never mechanically inverted.

All pairs explicitly set `magnitude_symmetry: "not_assumed"` and `expected_return_percent: null`. No historical return is negated or transferred to a future opposite event. Confidence concerns conditional directional transfer rather than numerical magnitude. Existing reaction examples, counterexamples and influence confidence are unchanged.

`python -m twits_mcp.worldview_opposites --worldview-dir research/worldview_construction/gold/gold_worldview_story_v2_20261012_reviewed --spec config/worldview_construction/gold_opposite_patterns_v2.json`

The curated spec binds to the exact pre-change worldview hash. The finite command validates reciprocal links, story mechanics, evidence references and conservative inference fields, backs up the previous artifacts under `history/before_opposites_<hash>/`, and updates full worldview, topic cards, report and summary hashes together. It refuses repeat application. `opposite_pattern_review.json` records the audit. A fresh rebuild or future changed snapshot needs its own explicitly reviewed spec binding. This is an offline metadata update with no model, Telegram or MCP calls and no change to AND/OR matching or historical cutoff.

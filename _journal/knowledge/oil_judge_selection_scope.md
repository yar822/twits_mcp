# Oil headline Judge selection scope

Updated 2026-12-08 UTC. Oil Judge v1.0 is published under the exact dataset
oil_judge_v1_worldv2_glm53low_20261208_mcp_v1. Use asset oil and this dataset ID
or configuration oil-judge-v1-worldv2-glm53-low. Live MCP verified 28,341
judgments, including 2,138 High, and 147 opt-in held rows. The findings below
describe the preceding offline selection review.

- Eleven Oil v2 dated worldviews originally selected 69,721 MarketFeed originals
  from 554,003 eligible, July 2023 to cached December 7, 2026. Batch20 and frozen
  weekly/worldview boundaries give 3,579 initial requests.
- Standalone Fed/dollar and actor/positioning/surplus vocabulary over-admits.
  June 2026 USD card explicitly excludes Fed policy as an independent factor.
  Preserve financial mechanisms in context; qualify admission of headlines.
- Supply/demand overlay `oil-supply-demand-overlay-v0.4-offline` requires original
  worldview selection plus direct Oil, physical/producer supply context, activity
  demand evidence, meaningful regional change/shipping risk, or broad trade
  change. It retains 28,650 / 1,522 initial requests. This is a research candidate,
  not accepted production settings or a new Judge prompt.
- Original direct matches (9,225) are preserved. Thirty-two selected source
  checks pass, but were used during development; they do not prove global recall.
  Remaining potential misses include diplomatic withdrawal (1088378), military
  personnel withdrawal (866726), and impending Iran-led attack (517130). Retained
  noise includes corporate sales and macro/tariff co-occurrences.
- Conservative v3 requires explicit English aliases/plurals. Product stocks,
  CPC, barrels, shipping chokepoints and warning/ceasefire reversals need explicit
  coverage. Do not normalize messages locally or assume stemming. Typed regex
  uses original lines; both representations and original hashes were verified.
- Archive, eligibility, worldviews, active settings, Background, MCP and Wind
  remain unchanged. No inference authorized by these audit artifacts. Any future
  activation needs versioned settings and run snapshots, then a properly scoped
  quality check; do not silently replace accepted worldview vocabulary.

[Review and evidence](../../research/reviews/oil/judge_selection_counts_v2_20261207_v1/supply_demand_overlay_v0_4/REPORT.md)

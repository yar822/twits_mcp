# Gold High criteria with evidence role and state scope

The opt-in candidate profile is `config/worldview_judging/gold_story_v2_2.json`, protocol `story-v2-roles` / `worldview-story-judge-v2.2`. Default v2.1 and all published history remain unchanged pending further source validation. This profile changes judge criteria only; selection/dedup criteria and the frozen six-story worldview are unchanged.

The compact response adds `er` and `sc` to every judge result. Decoding exports readable fields:

- `evidence_role`: `driver_change`, `transmission_observation`, `temporary_catalyst`, `context`.
- `state_scope`: `fed_policy`, `us_employment`, `us_inflation`, `us_growth_demand`, `treasury_yields`, `market_rate_expectations`, `treasury_funding`, `usd`, `geopolitics_energy`, `fiscal_confidence`, `central_bank_gold`, `gold_investment_flows`, `other`, `unknown`.

The scope names the originating information, not its shared downstream effect on rates. Payrolls use employment; Treasury yield observations use yields; rate odds use market expectations; authoritative Fed guidance uses Fed policy. Roles do not rewrite materiality, direction, credibility, novelty or conditional confidence and do not create trading permissions, event lifetimes or state precedence. No trading adapter is modified or run.

High explicitly admits large national data surprises, meaningful authoritative policy guidance and structural programs without requiring execution or a later Gold reaction. Routine official comments, yield milestones, auction prints and forecasts do not automatically become High. Macro surprises use supplied expectations/prior facts; unavailable baselines must not be invented. Existing pattern/opposite and source-span validation remains active.

The initial judge-only 20-headline pilot uses frozen cached novelty, own earlier facts and spans. A fresh old-prompt control receives identical inputs to the candidate. Two FP8 batches of 20 are executed, with bounded transport retries and at most one failed-only schema review per arm. No full-history, selection/dedup or strategy replay occurs.

```powershell
.venv\Scripts\python.exe -m twits_mcp.gold_role_pilot --output research/headline_judging/gold/gold_roles_v22_cached20_20261022
.venv\Scripts\python.exe -m twits_mcp.gold_role_pilot --output research/headline_judging/gold/gold_roles_v22_cached20_20261022 --execute --key-file D:\PY\202607_algo_mcp\twits_mcp\_secrets\openrouter_api.txt
```

Use a new directory for another experiment. This documented pilot already ran; do not repeat its paid calls unnecessarily. Results are in `research/headline_judging/gold/gold_roles_v22_cached20_20261022/report.md`. Qualitative Fed guidance and structural-program calibration remain unresolved; the candidate is not promoted. No MCP restart is needed for this offline experiment.

## Fuller-context v2.3 stability experiment

`config/worldview_judging/gold_story_v2_3.json` and `worldview_story_roles_context.py` add an opt-in `story-v2-roles-context` protocol with the same response schema. Consequential guidance need not be an executed decision; significant structural buybacks need not be QE. Both still require material incremental information, with conditional direction and supplied pattern conditions preserved.

The finite `gold_context_pilot` runner enriches the original 20 targets and four first-report probes using exact strictly earlier cached reports, at most eight per target. It freezes source IDs/timestamps, prompts, inputs and protected artifact hashes. Two added speech probes have source-reviewed distinct-fact novelty rather than a new LLM dedup run. Context enrichment is currently implemented by this pilot, not automatically by the general harness.

The v2.2 fuller-context control and two v2.3 forward/reverse packings have already run (six FP8 requests, $0.00934012 reported). See `research/headline_judging/gold/gold_roles_v23_context24_20261022/report.md` and `comparison.jsonl`. Strength agreement is 19/24; Warsh driver-role recognition improves, but first-event High recall and buyback High stability remain unresolved. Three auction scopes also regress. Nine targets are explicitly marked for semantic validation; there were no processing failures. Do not promote this candidate or repeat paid calls merely to obtain preferred labels.

`gold_context_review --output <existing-pilot-directory>` reproduces the offline report without model calls. Default profile, published labels, adapter and running MCP remain unchanged.

## Grouped-event v2.4 pilot

The opt-in `gold_story_v2_4.json` profile / `story-v2-grouped` protocol judges explicitly supplied same-day event packets. `gold_group_pilot` consolidates the frozen 24-headline sample into 20 units (three source-reviewed groups and 17 singletons). A packet separates pre-event baseline from exact chronological members, retains source IDs/times and quote attribution, and uses the latest-member cutoff. Its first source time must not be presented as first High availability. No automatic general-purpose event discovery or history regrouping is enabled.

Auction result format validation requires `treasury_funding` rather than `treasury_yields`; wrong model scopes fail validation rather than being silently rewritten. The prompt also distinguishes stop-through/tail versus absolute auction yield. Existing standalone yield observations and calendars do not trigger this rule.

Results: `research/headline_judging/gold/gold_roles_v24_group20_20261022/report.md`. Both main orderings retain Warsh and the August program expansion as High; all three auctions are Low/Treasury funding. One failed-only semantic review uses cited baseline/operation comparisons and brings September's operation to Medium in both orders. PCE significance and the September operation's role remain disputed. Provisional consensus is 5 High / 5 Medium / 9 Low / 1 materiality pending, with additional field disagreements explicit. Cost $0.009850744 across five requests. No promotion or adapter change.

`gold_group_report --output <existing-pilot-directory>` regenerates the report without model calls. `gold_group_review` refuses a second semantic round or a third attempt after an already-used schema review. Main and review requests remain separate and immutable. The output is a file-only pilot, not a replacement for published MCP labels.

## October 12–18 grouped week

`gold_group_week` reuses the 345 retained October headlines and cached selection/dedup lineage. Explicit source-reviewed membership adds missing earlier Fed/macro fragments and three actual bill auctions from the cache, without an all-flow selection rerun. All 345 original targets remain represented: 74 join 19 packets across 18 parent events; the resulting judge input has 293 units, including 56 added raw context/probe sources. Oversized groups become chronological update packets with prior references. CPI, PPI and retail components and revisions are preserved, and mixed-release summaries are linked rather than discarded.

Outputs are in `research/headline_judging/gold/gold_grouped_oct12_18_fp8_20261022/report.md`. The frozen v2.4 judge returned 12 High units across nine reviewed event families, 96 Medium, 179 Low and six Pending. Pending includes one remaining validation error, three semantic uncertainties and two preserved freshness flags. An overlong CPI display reason was shortened locally with all model decision codes/raw output retained; this required no extra model request. Eighteen calls (15 main, three failed-only review batches), four finite workers, FP8 batches up to 20 cost $0.030075756.

Actual October Warsh guidance is Medium/unclear, not a confirmed promise to pause; the $6bn buyback execution is Low/temporary catalyst within known capacity. Three bill auctions are Low/Treasury funding. Unsupported Williams pricing-baseline/direction and CPI relation claims remain visibly flagged. This is not a claim that every High moves price or is actionable. No full-week repeat for stability, history backfill, adapter change, publication or service restart occurred. `gold_group_week_report` regenerates the reviewed files/report without model calls; keep original and reviewed files distinct.

## August 3 through latest cache extension

`gold_group_backfill` / `gold_group_backfill_report` extend the frozen v2.4 judge through October 20, 2026, reusing the October week exactly. The 50,009-headline raw period is represented by existing cached selection/dedup results plus targeted earlier policy/release fragments and actual-auction probes. New inference covers 3,086 units (143 candidate packets); with the 293 preserved October units, combined output has 3,379 units: 61 High, 974 Medium, 2,294 Low and 50 Pending. All 3,664 previously retained source IDs remain represented. Seventy-six original upstream uncertainties remain separate; source-format recovery is not a new all-flow semantic selection pass.

Results: `research/headline_judging/gold/gold_grouped_aug03_latest_fp8_20261022/report.md`, with `combined/judgments.jsonl`, `high.jsonl`, `high_events.jsonl`, `pending.jsonl`, `upstream_pending.jsonl` and `weekly_counts.json`. `complete.json` binds the input, prompt, combined decisions, summary and reused October hashes. Original/October outputs and exported MCP manifests remain unchanged.

Known Warsh/August-buyback/September-operation packets retain reviewed membership and baseline citations. Other added packets use bounded source-format candidates (one speaker/release family, same UTC day, gap <=45 minutes, total <=2 hours); they are not verified global event identities. Packets over 12 sources become updates with strict chronology; simultaneous boundaries cannot cite same-time fragments as pre-event baseline. High source-review and operation-role flags remain explicit. No full-history stability repetition or prompt/worldview recalibration occurred.

The completed job made 182 HTTP attempts: 172 successful responses (155 main batches plus 17 failed-only review batches), seven rate limits and three transport errors. New reported cost was $0.287813128; the separate $0.20 unknown-charge reserve is not confirmed spending. Three overlong reasons were repaired locally without changing decision codes or bypassing source guards. Remaining pending includes three validation/processing failures, two preserved freshness flags and 45 other semantic/novelty uncertainties. One September operation's role remains pending independently of its Medium importance. 109 offline checks passed. Data remain file-only; adapter, MCP publication and process lifecycle are unchanged.

## Separate MCP publication: worldview_v2.2

The grouped backfill is subsequently published to `worldview_output/gold_worldview_v2_2` for `asset_twits(view="worldview_v2.2", instrument="GC1!")`. The view name is distinct from the frozen v2.4 judge version. Earlier views/publications and adapter are unchanged. New schema/dispatch code requires the owner to restart MCP; no service was started or restarted.

Publication verifies completion/input/decision hashes and uses immutable content-hashed directories with an atomic manifest switch. The reader checks file hashes, counts, provenance and source chronology. Queries perform no fetching, raw database access or model calls. One older pending row's missing availability was recovered from its cached validation outcome without changing the decision. Classification availability remains separate from publication time.

Cumulative high/medium/low thresholds return 61/1,035/3,329 completed units. Fifty pending judgments have classification=null in `review_pending`; 76 upstream uncertainties remain in `upstream_review_pending`. `metadata_review_pending`/`metadata_pending_summary` keep role/direction issues separate from importance. An unresolved evidence role is null while `model_evidence_role` preserves the raw model answer; reviewed unclear directions also preserve model direction.

Group IDs remain unit IDs, not fake Telegram IDs. `source_messages` retain individual source IDs, UTC publication times and Telegram links. Period filtering uses latest-member group completion time; earlier members are own context, not independently in-period headlines. Event group IDs/flags/cutoffs are restricted to matching units. Classification defaults High; `worldview_limit` (1–500) and `worldview_cursor` bind pagination to the snapshot/query. Omitted end uses the published classified cutoff.

In-process MCP verification returned 61 High, 50 pending and 76 upstream uncertainties; paginated all 3,329 completed units uniquely; confirmed October's 12 High/six pending and the older v2's unchanged 42 High. Evidence: `research/mcp_checks/gold_worldview_v22_exposure_20261022/verification.json`. Sixty-three archive/channel/service tests passed, with synchronization forbidden in the new-view tests. No LLM calls or Telegram reload were needed.

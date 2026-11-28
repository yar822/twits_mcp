# Asset-news candidate copy filtering

2026-11-04T18:55:13.904898Z — Combined master now structure-only digestv2 + unchangedFuzzy80/2h. config/filter_digest.json schema2 has headings/counts, no region/company/topic vocabulary; active handler message_filter_pipeline_v1 has VERSIONv2-structure.574,430masterrowscovered, MarketFeed368,024eligible/89,513dup/1,378digest, Markettwitsunchanged. Prioracceptedflagsarchived;141tests/checks pass. Userrestartrequiredtoactivateupdateddownloadhandler. [Evidence](../../research/filters/marketfeed_structure_v2_20261104_v2/REPORT.md).


2026-11-04T18:04:56.545483Z — Digest vocabulary nowconfig/filter_digest.json, duplicate threshold/window stillconfig/filter_duplicate.json. Combinedpipelinev1.1-config pins accepted digestsettingsfullJSON/hash and source; zero-change metadataadoption preserves574,430decisions.458,915textreplay+580reviews unchanged/144tests/audit0gaps. Userrestartneededforsettingsreader. [Guide](../../docs/marketfeed_message_filters.md), [evidence](../../research/filters/digest_settings_move_20261104_v1/REPORT.md).


2026-11-04T17:13:39.074110Z — **Operational table is now message_filters_current**, MarketFeed digestfirst then unchangedFuzzy80%/2h; legacyduplicate names are read-only views omitting digests. Use message_filter_pipeline_v1.require_ready plus message_filters_ready skip_processing=0 in one read transaction.580hashreview registry;1,044digests cannot anchor,61old duplicate skips restored,89,579current duplicate skips;368,292eligible MarketFeed records. All574,430masterrawkeyscovered; MarketTwits originalduplicatefields/policystate unchanged. Archiveprevious_filters.sqlite3 outsideSQL. Newdownload dispatch requires userrestart, notperformed. Other inference/published snapshots untouched. [Guide](../../docs/marketfeed_message_filters.md), [evidence](../../research/filters/marketfeed_digest_duplicate_20261104_v2/REPORT.md).


2026-11-04T16:31:39.631084Z — Editable duplicate parameters are now `config/filter_duplicate.json`: threshold_percent80, window_minutes120 only; other rules remain code. Incremental v1.1-config validates file values against accepted SQL policy; edits require explicit policy migration rather than mixing history. Known-parent metadata adoption preserved574,430flags/policy/checkpoints.100tests; zero missing/changed/orphan/queued. User restart required for settings-reader reload, not performed. [Evidence](../../research/dedup/filter_duplicate_config_20261104_v1/REPORT.md).


2026-11-04T15:38:52.038353Z — **Incremental SQL updates now enabled**, superseding full-channel invalidation/rebuild guidance for normal new arrivals. `duplicate_filter_pending` queues raw writes atomically; download fences defer newest-first batches until complete coverage; completion/cache-hit hooks drain oldest-first with2hretained context. SQLite serializes atomic append/queue/checkpoint commits. Existing572,271flags unchanged; acceptedRF80/2hpolicy unchanged. Historical edits/deletes/backfills hold reconciliation, no implicit history rewrite; legacy full replacement blocked. `require_ready` plus ready view in same read transaction prevents omitted pending inputs. Explicit cold audit/requeue checks missing/changed/orphan flags; no full scan every minute.153tests;100real messages0.0855sisolated matching replay. SQL triggers active; existing MCP/collector needs user restart for Python hooks (not performed); no new service/scheduler. [Guide](../../docs/current_duplicate_filter_sql.md), [evidence](../../research/dedup/sql_incremental_rapidfuzz80_2h_20261104_v1/REPORT.md).


2026-11-04T15:15:29.530496Z — **Accepted operational SQL policy: RapidFuzz80% /2h**, per user selection. `message_duplicates_current` in existing raw SQLite holds one keep/skip decision per message; `message_duplicate_filter_state` holds per-channel current/stale coverage/policy, and `message_duplicates_ready` exposes current matching flags only. Consumers check state and query view in one read transaction; missing/stale never means keep. Finite `python -m twits_mcp.duplicate_filter_store --database data/market_twits.sqlite3 --output <new-audit-dir>` stages full channels, conflict-checks raw/master identities, archives prior master and atomically installs. Raw insert/delete/text/time/key edits invalidate channel; views-only changes do not. No automatic arrival worker, digest gate or downstream/MCP integration yet. All572,271raw hashes and90,212skip pairs verified;89tests pass. No raw edits/services/restart. Historical standalone default-overlap code and experiments preserved; do not mistake their defaults for selected SQL policy. Digest exclusion must precede anchors when integrated, requiring recalculation. [Guide](../../docs/current_duplicate_filter_sql.md), [evidence](../../research/dedup/sql_current_rapidfuzz80_2h_20261104_v1/REPORT.md).


2026-11-04T13:59:07.446492Z — **Selected standalone command is now `twits_mcp.overlap_dedup_v13` v1.3.1**, default80%word overlap/2h/plurals plus modest HTML/invisible/&/wrapper/publisher cleanup. No article or possessive deletion. RapidFuzz3.14.6is optional (`--scorer rapidfuzz --threshold .95` conservative starting option), not the default; score is not word-overlap percentage. RF preserves literal short-text guard and numeric occurrence counts after real actual/previous-value false100matches. Final fullfeed skipped:37,970overlap80;44,444RF80;37,525RF90;33,783RF95. Background565default/561RF80.81tests/full integrity/runtime replay pass. User's extra-detail acceptance retained, no blanket semantic certification. No MCP/judging workflow integration or service restart. [Evidence](../../research/dedup/formatting_rapidfuzz_evaluation_20261104_v1/REPORT.md).

2026-11-04T13:11:07.755219Z — Normalization/library research (selected80%/2h/plurals unchanged): punctuation is already ignored with financial tokens preserved. Candidate HTML/invisible cleanup, &→and, anchored wrappers and publisher-spacing fixes; a/an/the removal must protect $A/$AN and showed only29net extra fullfeed skips with false location association, so no blanket article stripping. Preserve negation/modality/time/direction connectors. RapidFuzz token_set_ratio fits containment and spelling similarity: background12→16skips atRF80, but scores differ from word overlap and need own calibration; no fullfeedRFtest or production switch. Avoid generic default_process for financial signs. Possessive removal can trigger shorter-text guard cliff. [Evidence](../../research/dedup/normalization_library_pilot_20261104_v1/REPORT.md).

2026-11-04T12:55:16.606416Z — **Current user selection for the standalone filter is80%/2h with conservative English noun plurals**, after user accepted the observed behavior for evaluation. Use `twits_mcp.overlap_dedup_v12` v1.2.1, not historical v1.1 defaults. Pinned local WordNet noun dictionary normalizes prices/tariffs/companies and preserves gas/news, explicit tags/tickers, unknown/ambiguous forms. Existing guards plus identical-Counter requirement for fragments<4tokens (real AT CLOSE false match) remain. Final577background→565kept;259,585fullfeed→221,728kept/37,857skipped; same-guard no-plurals37,483skipped.69tests/full mechanical verification pass. User acceptance selects evaluation policy, not a claim of full semantic certification. No MCP/inference integration or service restart. [Evidence](../../research/dedup/plural_overlap_80pct_2h_20261104_v1/REPORT.md).

2026-11-04T12:37:26.714675Z — **Correctness audit qualifies previous recommendation:**90%/1h is safer than80%/2h but the complete32,645skip set is not certified. Every pair passes mechanical rules; only13,757current records are ordered-text copies/covered excerpts or individually reviewed repeats. Manual review flags32substantial additions,9unmarked ticker corrections and15ambiguous expansions;18,832remain individually unverified.100%shorter-text containment can remove new facts (909679injured sailors,931884additional PCE figures) and implicit ticker corrections(814809SMFT→MSFT). Preserve/review all non-certified records; do not treat containment as factual equivalence or raise threshold as sole repair. Risk-selected sample is not a precision estimate. No filter/default/output activation. [Evidence](../../research/dedup/word_overlap_validation_20261104_v1/fullfeed_skip_correctness_audit_v1/REPORT.md).

2026-11-04T12:23:54.030527Z — Parameter check:80%/2h versus90%/1h gives background12vs11skips, fullfeed37,553vs32,645. Sole new background removal687042contains an updated price plus quoted old headline, so100%containment is questionable. Fullfeed wrongly matches different locations(Qeshm958970/Isfahan959020)at83.33%/~95min. Keep90%/1h; changed thresholds/windows can alter retained anchors and restore some prior skips. Existing short-text100%guard remains active. [Evidence](../../research/dedup/word_overlap_validation_20261104_v1/background_80pct_2h_assessment/REPORT.md).

2026-11-04T10:35:02.065897Z — New **standalone offline** `twits_mcp.overlap_dedup` v1.1 complements, but does not replace, full-wording-copy-v1. Use shorter-text multiset overlap, default90%/60min, oldest retained original only. Source/optional supplied asset partitions; no asset/event inference. Refined numeric/negation/correction/short-text safeguards; audit every skipped source and preserve original text. Validated577background→566kept;259,585marketfeed Oct20,2025–Nov1,2026→226,940kept/32,645skipped. 80%trial has verified false association; retain90%. Strong paraphrases still missed (only1of5user pairs at90%). Added details can be suppressed by design; bag-of-words is not factual-equivalence proof.61tests/full accounting checks pass. No production integration or settings activation. [Guide](../../docs/word_overlap_dedup.md), [reviewed evidence](../../research/dedup/word_overlap_validation_20261104_v1/REPORT.md).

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

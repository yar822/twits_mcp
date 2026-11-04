# Light worldview judge v2.9 — digest eligibility

Prepared offline,28October2026. Parent judgev2.8;worldview reference remains
Goldv2.5.4 observed-reviewed-v1. No model rerun,artifact migration or activation.
Existing frozenv2.8 initial/recovery runners continue to describe their original
plans;they are not hot-patched or silently switched to this new judge.

The new prepared system prefix is
`config/worldview_judging/light_worldview_judge_v2_9_gold_v2_5_4_20251020_system_prompt.txt`.
Its mechanism/observed-strength suffix is byte-for-byte unchanged from the
source-reviewed v2.5.4 reference. The new bundle pins its hash,worldview hash,
20October2025exclusive cutoff and original actual availability separately from
this preparation time. No prefix is written into any saved run/worldview folder.

## New versioned workflow

Use `worldview_judge.light_digest_pipeline_v1` and the pinned
`config/worldview_judging/light_digest_workflow_v1.json` for new authorized plans.
It contains no provider calls or saved-run writes:

1. `select_sources(raw,rules,done,start,end)` applies the shared
   news-digest-exclusion-v1 gate **before** worldview rules,unmatchedGold fallback
   and1%unmatched control. Then perform the existing48hfull-wording deduplication.
   Exclusions retainID,fulltext,hash,stage andrule in a local audit;they are not
   technicalpending. Standalone events need not mentionGold or show a price move.
2. Accepted-source reuse is independently gated. Preserve every nondigest cached
   judgment and its original judge/run provenance. Digest rows remain in original
   run evidence but cannot enter the new eligible reuse set. Do not relabel reused
   v2.8 rows as executedv2.9 outputs.
3. `batch_sources` checks eligibility again on direct/preselected inputs. It
   returns minimal numericID/fulltext batches and a separate exclusion audit.
   Future initial execution must freeze this new plan and v2.9 prefix rather than
   modifying an older frozen plan. No existing run is prepared or executed here.
4. Validate responses using light-seven-field-contract-v2.9.0. Seven fields/order
   remain unchanged;`kind=excluded` is new,with emptytopics,uncleardirection,null
   strength and an exclusion reason. A model-recognized unmarked digest can use
   this kind. It is distinct from unrelated,price_only,semanticuncertain and
   technicalfailure. No historical labels are automatically converted.
5. `recover` retains the strict v1 syntax decoder and exact-ID canonical-text
   audit,then uses the new v2.9 validator. Correction calls still require exact
   or whitespace-equivalent text alignment. Excluded outputs are accepted results.
6. After the full initial plan,`eligible_corrections` verifies the round barrier
   and excludes all accepted rows(includingexcluded/semanticuncertain),digest
   inputs and held rejections/uncertain delivery. Pass only its eligible errors
   to the existing v2 correction-round controller,max3isolated attempts/source.
   Retain its failure-scope,cooldown,circuit-breaker and no-fallback rules.

The prompt repeats the generic digest exclusion before relevance/grading.
Asset-focused reports with multiple related drivers remain eligible. Ordinary
phrases such as "Gold slips as markets digest the Fed decision" are not digest
headings. High/Medium/Low calibration and mechanism inference are unchanged;
background's observed-price-response requirement is not imported.

## Status and use

This is prepared source/configuration for the next authorized run,not an activated
replacement for a running v2.8 experiment. The source-only layout,cache setup and
backend authorization policy are unchanged. New inference or a concrete
continuation result requires its own frozen run/provenance. Offline tests cannot
establish v2.9 model quality. Original saved artifacts remain untouched.

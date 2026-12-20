# Worldview construction v2.5.14: mechanism grouping

Gold construction uses the selected instrument settings, Background v4 r2,
the shared eligible-message loader and a frozen run snapshot. New harness
`worldview-construction-runner-v1.17-grouping-local-recovery` is selected through
`python -m worldview_create.job`; previous runners and accepted views remain intact.
The completed five-window pilot executed frozen v1.16 (`construction_v17.py`).
The successor v1.17 (`construction_v18.py`) adds deterministic, audited repair of
observed private JSON shape variants before strict validation. Raw responses and
repair logs remain separate; this repair cannot invent evidence or topic choices.
Its readiness is offline tests and replay of native pilot responses, not a new
model-executed comparison. New runs select a 128,000-token output allowance;
existing snapshots retain their original allowances and audited continuations.

The public topic schema remains `light-worldview-v2.5.4`. Construction returns
`worldview` plus private `construction_audit`; refinement returns those fields
plus `changes`. The runner validates and saves the audit separately. It never
adds that audit to the judge reference or public topic cards.

The prompts define one primary causal process per card. Data, speeches and
decision formats are usually triggers within a process. Different causal paths
can be separate cards if their reaction evidence qualifies; common catalysts
are explicitly shared episodes. Six synthetic examples explain merge/split and
reaction-evidence boundaries. They are instructions, not historical evidence.
Candidate discovery without reported reactions remains possible; standalone
inclusion still requires the general material USD Gold reaction criterion.

The pipeline is:

1. Prepare and freeze settings, prompts, code, source IDs/text hashes, decisions,
   filter exclusions and loader policy/build. No inference during preparation.
2. Independently construct candidates, group processes, assess reaction evidence,
   write cards and return a short family/candidate decision audit.
3. Review all cited original sources and actual matcher behavior. Validate the
   audit's evidence IDs, family/card mapping and standalone eligibility.
4. Build `outputs/consistency_review.json` with
   `grouping_audit_v1.build_continuity(run, previous_run)`. The preceding run must
   have the same instrument and a strictly earlier cutoff. Its artifacts are
   hash-bound. Compare exact shared source text and candidate dispositions,
   without treating earlier acceptance as authority. Only concise family labels
   and nonbinding findings enter refinement, after the independent draft. No
   later-cutoff worldview content may enter earlier construction/refinement.
5. Refine using original current-window evidence and source/continuity findings.
   Return corrected public-schema cards and an updated private audit. Differences
   need source-based explanations, not matching counts or prescribed topics.
6. Perform final source, lexical and cross-window review. Seal
   `outputs/final_grouping_review.json` with `decision: accept`, empty
   `blocking_issues`, exact `worldview_sha256`, `audit_sha256`, and
   `continuity_sha256`. Record how any flags and material split/merge issues were
   resolved. The finalizer rejects absent, changed or unresolved reviews.
7. Finalize and register accepted immutable snapshots through the existing
   promotion helper, preserving actual availability separately from cutoff.

Every run uses the selected backend and shared Relay admission. The current
authorized pilot uses GLM-5.3 Max with no cross-backend substitution. Preserve
every response. Explicit rejected rate requests can use bounded same-backend
recovery; terminal output-cap responses need local recovery or an audited
application-level continuation. They are not undelivered network requests.
Uncertain deliveries cannot be blindly replayed.

Pilot cutoffs are July/November 2023, March 2024, June/October 2026. The first
three current evidence payloads exactly match the old series. The two 2026
payloads differ because Background r2 is broader: comparisons to their older
saved outputs do not isolate prompt effects. The new June/October pair can
still be audited for consistency under one prompt/model/data-selection setup.
Topic counts and exposed lexical cases are not measures of predictive quality.

## Accepted pilot and MCP coverage

All five builds passed source/grouping review and registration on December 3,
2026. Topic counts are 1/1/1/7/5. Source-qualified local revisions preserve GLM's
final topic choices; June received one additional same-model source correction.
Thirteen actual GLM calls include three terminal 65,536-token caps; bounded
same-model continuations used 128,000 where needed. No Sol substitution occurred.

Gold's default construction family is now `light-worldview-v2.5.14`. Only the
five pilot cutoffs exist in that family. An intermediate date selects its latest
eligible pilot; access other previously saved cutoffs with the explicit older
construction version or snapshot ID. No old snapshots were relabeled.

See the [final report](../research/worldview_construction/gold/gold_grouping_v2514_glm_max_20261203_v1/REPORT.md),
[exact snapshot IDs and provenance](../research/worldview_construction/gold/gold_grouping_v2514_glm_max_20261203_v1/series_manifest.json)
and [live verification](../research/worldview_construction/gold/gold_grouping_v2514_glm_max_20261203_v1/verification.json).

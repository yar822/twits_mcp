# Gold news selection: manual quality findings

Updated: 2026-10-26 UTC. Scope: prompt v2, GLM-5.3 Low; first400 pilot plus
Jan19–Feb8 weekly tests. Manual source-only review, no new backend inference.

## Current conclusion

Do not describe semantic selection as having little or no serious mistakes.
All687 candidate texts were read:644 classified (77 include,532 exclude,35
uncertain),43 pending. After the user's live-speech clarification, conservative
findings are7 false-positive includes among77 selected records, plus2 missed
qualifying candidates. The original count8 included876651; that finding is
withdrawn under the clarified policy, as recorded in the correction below.30 additional
specificity/attribution questions are borderline, not proven errors. Duplicate
headlines are not independent accuracy trials.

The source/result association checks passed for all644 classifications; all687
stored source texts matched the read-only archive and their hashes. The main
issue is semantic selection, not swapped IDs or silent quote edits.

## Lessons for the next prompt/harness revision

- User clarification: Gold moving WHILE an identified speaker is actually
  speaking can qualify even without the remarks (876651). Preserve that event
  link without inventing statement contents or independently proven causation.
  This also changes the manual-only reference for pending816073 to include,
  without altering its original pending processing status. Future/scheduled
  speeches and unrelated speech paragraphs do not satisfy this rule.
- Do not assign a copper/oil/stock catalyst to Gold just because Gold appears
  nearby in the same sentence or digest (844126).
- Trade optimism, possible tax changes, unspecified dovish signals and a rumored
  nomination do not establish a concrete hard-fact catalyst. Preserve uncertainty
  and reported claim status; never fill gaps using neighboring sources/date.
- Do not reject actual explained moves merely because the headline starts
  PRICE FORECAST (822697) or ICYMI. Gold slumping after CME raises margins is a
  qualifying retrospective explanation (855763 was missed as uncertain).
- Five selected quotations need more continuous source context:869593/869600
  omit tariff details,858340/858348 omit the Venezuela action,876210 omits
  Tether identity/measured buying. Full-source validity and standalone quote
  informativeness are separate checks.
- Repeated malformed source_id strings leave two whole20-source batches pending.
  A future revision could return integer source indices mapped locally to full
  IDs, with complete/unique/range checks. This is a proposal, not implemented.

The43 pending records consist of40 malformed-JSON batch sources and three
verbatim quotes missing explicit Gold identity; the latter were correctly blocked.
Do not turn failures into exclusions or silently repair stored responses.

Subsequent user clarification permits precious-metal group moves for Gold.
The explicit-Gold rejection above describes the old policy, not the clarified
one. New generic runs should use the configured group reference pattern. Keep
event specificity/attribution checks separate from asset identity; group
eligibility does not make unconfirmed policy speculation an actual decision.

Setup3/v2.2 changes scheduling, not prompt semantics. Its offline tests do not
establish that these semantic errors are fixed. Prepare a new immutable prompt
revision and separately authorized held-out test before broad production reuse.
Manual proposals are review evidence only; original classifications/cache remain
unchanged and unpublished. The review did not independently verify real-world
truth of the archived news or recall outside the candidate set.

[Audit report](../../worldview_judge/results/gold/gold_evidence_manual_audit_20261026_v1/REPORT.md),
[all source reviews](../../worldview_judge/results/gold/gold_evidence_manual_audit_20261026_v1/source_reviews.jsonl),
[clear findings](../../worldview_judge/results/gold/gold_evidence_manual_audit_20261026_v1/clear_findings.jsonl),
[integrity checks](../../worldview_judge/results/gold/gold_evidence_manual_audit_20261026_v1/summary.json).

[User-policy correction](../../worldview_judge/results/gold/gold_evidence_manual_audit_20261026_v1/corrections/20261026_live_speech/REPORT.md).
The earlier [Gold v3 draft](../../config/worldview_construction/gold_evidence_select_v3_draft.txt)
is retained as a superseded proposal. User requested generic style instead of
case-specific rules: use the [shared asset v3 draft](../../config/worldview_construction/asset_evidence_select_v3_draft.txt)
and [prompt-design guidance](asset_news_selection_prompt_design.md). Both remain
review-only; active selector still uses promptv2. Audit findings should supply
evaluation cases rather than a growing list of prompt exceptions.


2026-10-26 20:10 UTC: Retrieval recall correction: profilev2.1 still misses real archived
movement wording,including increase/decrease,dips,rocket,pull-back,break and
surging/gaining inflections. At least16 movement/state cases missed in full
archive; three include explicit Trump/CPI attribution(807397/922280/932909).
Earlier selected checks do not prove completeness. Audit/revise before the full
v6.2.1 run and recompute2254-based workload. All findings are offline; no filter
activation. [Audit](../../worldview_judge/results/gold/gold_movement_filter_audit_20261026_v1/REPORT.md).


2026-10-26 20:21 UTC: Retrieval correction implemented: default Gold profile nowv2.4,
with immutablev2.1/v2.2/v2.3 preserved. Missing increase/decrease,dip/spike,
surging/gaining,pull-back,rocket and punch/underpin/through-the-roof/crosses forms
covered.212 tests;16 known+5 additional archive controls pass;0 prior candidates
lost. After same48h copies:2249 retained,179 own-sourcev6.2.1 reusable,2070 new.
765 no-movement and27 subject exclusions remain; numeric-only grids/flow-only
without price response are still outside lexical gate. Selected re-audit is not
universal recall proof. No LLM inference in fix.
[Validation](../../worldview_judge/results/gold/gold_filter_v2_2_validation_20261026_v1/REPORT.md).


2026-10-26 20:29 UTC: Correction to prior selected recall checks: full review of all406
remaining narrative wordings(427rows),plus mechanical verification365pure quote
grids,found12 more broad response/state omissions underv2.4. Important825099
says a Senate shutdown deal boosts Gold;others use sends to record/reclaims.
V2.5 nowdefault,replays these12/seven controls successfully,238tests pass. No
old candidate lost;2274 after48h copies,179own-sourcev6.2.1 reusable,2095new.
Use complete narrative review rather than another vocabulary-driven sample when
checking recall. This remains current asset-reference coverage,not every future
phrase/alias;numeric-only and flow-only boundaries explicit.0 LLM calls.
[Complete review](../../worldview_judge/results/gold/gold_filter_v2_4_complete_exclusion_review_20261026_v1/REPORT.md).
# 2026-10-28 08:48 UTC — Digest/standalone overlap and own-source rationale check

Consolidatedv6.2.1 includes62namedMarketNewsDigests among682includes(9.1%);
allclassifications contain188named digests:62include/108exclude/18uncertain.
Atleast24included digests have manually reviewed,already-included Gold-focused
counterparts from the same catalyst/episode. Different price marks/windows or
extra facts can remain;this is not proof that all24digests can be dropped. Full
message48hcopy filtering plus source-ID consolidation does not perform semantic
event/passagededup. Named-digest counts exclude general multi-asset market wraps.

Confirmed false inclusion744028:video/newsletter promotion;the saved rationale's
Gold$3291/tariff response is absent from own source. Keep original label/evidence
until an explicitly versioned correction;check reason grounding independently
of JSON/ID/hash validation. No inference or tool changes in this review.
[Evidence](../../research/reviews/gold/v621_digest_overlap_20261028_v1/REPORT.md).


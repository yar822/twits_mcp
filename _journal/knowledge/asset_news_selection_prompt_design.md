# Shared asset-news selection prompt design

Updated: 2026-10-26 UTC. User preference: short, generic instructions reusable
across Gold, Oil, NQ, BTC, IMOEX and other instruments. Avoid accumulating
instrument-specific examples and exceptions from every review finding.

Use one template with asset name/aliases supplied from settings. Keep the task
to observed asset response plus an identifiable actual event, exclude/uncertain
boundaries, own-source evidence and exact-quote/identity output requirements.
Brief live-event updates can qualify without restating the event's contents.
Keep output to source_id, decision and evidence_quote; version and save the
rendered prompt, asset settings, model and harness provenance outside the output.

User clarified that precious-metal group moves qualify for Gold (2026-10-26).
Use [Gold asset settings](../../config/worldview_construction/gold_evidence_asset_v1.json)
with the generic template: aliases and evidence-reference pattern both include
precious metals. The validator must match the configured scope; silver-only
reports do not qualify on that group policy. No asset-specific examples need to
be added to the shared prompt. Selector v2.4 accepts explicit template/settings,
freezes them and uses their reference pattern and instrument identity.

[Generic v3 draft](../../config/worldview_construction/asset_evidence_select_v3_draft.txt)
supersedes the over-specific Gold v3 proposal. It is not activated. Current Gold
selector still defaults to promptv2; explicit generic candidate preparation is
now supported, while asset-specific candidate filtering still needs its own
settings. Saving a template does not automatically promote it for all callers.

User standing backend choice (2026-10-26): **ZCode CLI / GLM-5.3 Low** for
requested asset-news selection tests/processing. Recorded in AGENTS.md; do not
ask again within this scope. This does not authorize unsolicited inference,
other task types or backend fallback.

The first candidate live test was attempted on the prior three Gold weeks,
with an earlier diagnostic casepack prepared as well. Its first seed request
failed pre-TLS with ECONNRESET/no HTTP response; no candidate classifications
were produced, and remaining calls were not started. No quality conclusion or
promotion is justified. Frozen sources/template/settings and baseline hashes
are saved for an explicitly requested continuation; do not overwrite or
automatically resend the failed execution.
[Attempt report](../../worldview_judge/results/gold/gold_generic_v3_weekly_comparison_20261026_v1/REPORT.md).

Subsequent recovery produced partial results, not a clean pass. The short generic
candidate newly includes several price/co-movement and generic-condition reports;
the previously flagged rumor remains included. Do not promote it yet. User's
group policy was replayed separately against3 old rejected proposals; no claim
is made that an alias-expanded prompt was tested. The shared transport stop
prevented the third week and older regression casepack completing.
[Partial comparison](../../worldview_judge/results/gold/gold_generic_v3_weekly_comparison_20261026_recovery1/REPORT.md).


2026-10-26 13:38 UTC update: a fresh alias-expanded generic run now **has** been
tested on the first two weeks; the earlier limitation above describes the older
run only. Group-reference869524 passes. Coverage81/192 validated: W04 all63
returned with1 bad quote; W05 first20 returned with1 bad quote,109 followers
blocked. Among8 new validated inclusions versus matched v2 rows,6 are clear
generic-condition false positives,2 borderline. Both quotation failures used
invented ellipses. Do not promote. Seed-wide validation can halt an entire week
on one bad quote; retain this observed limitation when planning future harness
recovery. No live retries/quote repairs were added in this experiment.
[Fresh comparison](../../worldview_judge/results/gold/gold_generic_v3_first_two_weeks_20261026_v1/REPORT.md).


2026-10-26 13:53 UTC: genericv4 has now tested all192 sources
once across the same two weeks. All six targeted condition-only errors exclude;
group/Powell controls pass, Warsh rumor uncertain.178 validated,14 unresolved
(5 nonbreaking-space quote mismatches;9 prose-before-JSON). Independent untouched
batch diagnostics completed W04 coverage without replaying failed outputs.
Do not promote:2 clear included-source errors remain(asset identity and borrowing
another market's event),3 borderline, plus an unaccepted reverse-causal proposal.
The stricter prompt improves these six cases, not a general quality guarantee;
verbatim-copy instructions alone did not prevent whitespace normalization.
[V4 results](../../worldview_judge/results/gold/gold_generic_v4_first_two_weeks_20261026_v1/REPORT.md).


2026-10-26 14:37 UTC: genericv5 adds only requested-asset
response and event-before-response boundaries. Selectorv2.5 adds audited local
output recovery([rules](asset_news_output_recovery.md));208 offline tests pass,
old14 failure rows recover mechanically without promoting judgments. Live test
Feb2–8 has60/95 valid;Feb9–15 not started after shared pre-TLS transport stop.
Three of4 includes still have ambiguous cross-asset attribution; only3/16
predefined controls reached. Do not claim the new boundaries are fully validated
or promote the candidate. Preserve the stop/checkpoint; no automatic resend.
[V5 test checkpoint](../../worldview_judge/results/gold/gold_generic_v5_next_two_weeks_20261026_v1/REPORT.md).


2026-10-26 14:58 UTC: included-only generic attribution verification tested on four W06
inclusions plus Powell control using GLM-5.3 Low, no prior labels in input.
Both positive controls retained; two near-duplicate crude/Gold digests excluded,
but the ambiguous Warsh/USD/Gold headline remains included. All three had manual
expectation uncertain; verifier returned no uncertain labels. The pass can remove
some false inclusions but this five-case diagnostic does not prove dependable
attribution or preserve worldview uncertainty. Do not enable it automatically.
[Verifier test](../../worldview_judge/results/gold/gold_attribution_verifier_5case_20261026_v1/REPORT.md).


2026-10-26 15:04 UTC: same verifier5-case test without batching returned4/5 same labels.
One near-duplicate oil/Gold digest reverted to include while its counterpart stayed
exclude; ambiguous Warsh source still included. Both controls retained. No quality
advantage observed; no uncertain outputs. Same-model individual verification alone
is not an established fix for attribution; retain targeted result/limitations.
[Single-headline test](../../worldview_judge/results/gold/gold_attribution_verifier_single_headline_20261026_v1/REPORT.md).


2026-10-26 16:23 UTC: direct v2/v5 prompt comparison identifies specification loss beyond
asset specialization: v2 has651 words/4727 chars, v5 has294 words/2106 chars.
Reusable distinctions worth restoring are concrete catalyst categories(policy/
data/geopolitics/measured flow), confirmed announcement vs implementation,
positive same-source digest resolution(with an existing explicit asset link),
source-reported attribution vs verified causality, and operational uncertainty
when event+asset response exist but their connection needs inference. Both
already prohibit borrowing causes; that rule is not absent in v5 and wording
alone is not a proven fix. Prefer generic adaptation of v2's decision logic over
case-by-case patches. Keep permitted precious-metal groups in asset settings and
retain user-approved named live-event updates; do not import v2's outdated
Gold-only group restriction. No prompt/model change or inference in this review.


2026-10-26 16:27 UTC: [genericv6 draft](../../config/worldview_construction/asset_evidence_select_v6_draft.txt)
now implements the comparison recommendation(472 words): portable catalyst
categories, announcement/implementation and claim-status distinctions,
event+asset-present/link-ambiguous→uncertain, positive same-source digest
resolution. Preserves allowed groups and named live-event updates. Same output
fields/quote bound; no per-case exceptions. Gold pipeline preparation/manifest
verification and cross-asset placeholder rendering checked offline. V5 unchanged;
active Gold default stillv2; v6 is not yet LLM-tested or promoted. Use explicit
prompt_template with matching asset_settings for any authorized future run.


2026-10-26 16:41 UTC: v6 tested all287 sources once across
the3 prior weeks;258 valid,29 pending(8 uncertain-with-quote,1 apostrophe,20 JSON).
15/16 cache hits. Two disputed oil/Gold cases now uncertain;Warsh/USD879233
model-uncertain but output-invalid. Six generic controls and miners/tech errors
exclude, but rumor877859 reverts to include and4 further speculation/generic
rows remain included. Do not promote v6: more uncertainty use is not a clean
quality pass, and cached HTTP200 is not source-schema correctness.
[V6 results](../../worldview_judge/results/gold/gold_generic_v6_three_weeks_20261026_v1/REPORT.md).


2026-10-26 16:50 UTC: user explicitly accepts uncertain/exclude decisions despite unused
quotations. Selectorv2.6 normalizes unused evidence to null with original audit;
no prompt revision needed. Local v6 replay recovers8 uncertain rows,266/287 valid,
21 genuinely unresolved. Earlier29-pending figure describes old validation only;
all3 disputed attribution rows now validate uncertain. Semantic false includes
still require separate assessment.221 offline tests,no new inference.
[Derived v6 coverage](../../worldview_judge/results/gold/gold_v6_noninclude_quote_revalidation_20261026_v1/REPORT.md).


2026-10-26 17:29 UTC: [v6.1 draft](../../config/worldview_construction/asset_evidence_select_v6_1_draft.txt)
replaces v6's ending only: one short source-grounded reason,then decision; wire
fields id,reason,decision. No evidence_quote. Source input remains source_id
integer+text. Selectorv2.9 requires explicit output_layout=REASON_LAYOUT
(id_reason_decision_v1); CLI --output-layout id_reason_decision_v1. Older
prompts keep default quote layout. New scope freezes layout; reasons persist in
local canonical source_id/reason/decision caches and reports. Key order requested
but not a failure condition.257 offline tests,no LLM run or quality conclusion.
Do not convert historical quotes into reasons or silently mix output schemas.


2026-10-26 17:45 UTC: v6.1 live-tested on Jan19–Feb1,
192 original sources,batches20,GLM-5.3 Low,new numeric ID/text-only context.
143 valid/49 malformed-JSON pending.139/142 matched v6 labels unchanged;Tether
now valid without quote, but rumor877859/speculation878131/2 remain includes.
Reasons-before-decision observed, no precision improvement established. Two
stray numeric-ID quotes and one placeholder-ending response are new failure
evidence, not output-token exhaustion. Do not promote or invent missing reasons.
[V6.1 results](../../worldview_judge/results/gold/gold_generic_v6_1_first_two_weeks_20261026_v1/REPORT.md).


2026-10-26 18:08 UTC: genericv6.2 adds rumor/speculation->uncertain priority even
when a move is attributed to it; same-source digest context cannot confirm
speculation or invent linkage. Six focused controls pass(three corrected
uncertains; Tether/group/Powell retained includes). A populated output-example
ID was copied into one response; harness rejected it. Prefer v6.2.1's plain
schema description with only current-request IDs permitted. V6.2.1 criteria
unchanged; one-source rerun successful, broad reliability not yet established.
Keep v6.1/v6.2 immutable. Combined192 records have mixed explicit provenance,
not192 new-prompt judgments. Research only, no default/published rollout.
[Recovery report](../../worldview_judge/results/gold/gold_v6_2_pending_recovery_20261026_v1/REPORT.md).


2026-10-26 19:42 UTC: Full v6.2.1 rerun on192 Jan19–Feb1 candidates fixes three known
rumor/speculation false includes and retains20 clear positives. Not a clean
no-regression pass:878029/30 (same nominee-report story) now uncertain; their
own text never says rumor, but model reasons call it one.875822 newly includes
Trump weak-currency signals; Gold attribution remains a boundary case. Do not
infer all reports are rumors; distinguish source-reported claim status from
outside/neighbor context. Keep generic style; no prompt change or promotion
made here. All192 now use v6.2.1, unlike previous mixed recovery coverage.
[Full comparison](../../worldview_judge/results/gold/gold_generic_v6_2_1_full_two_weeks_20261026_v1/REPORT.md).


2026-10-26 20:00 UTC: User clarified875822(Trump signals comfort with a weaker currency) is
a reasonable include. Withdraw it as a suspected false inclusion; reported policy
communication can explain a simultaneous Gold rally without isolating each asset.
Keep frozen historical review unchanged. Nominee-report878029/30 concerns remain
open in WV-001. No prompt revision or manual relabeling follows this clarification.

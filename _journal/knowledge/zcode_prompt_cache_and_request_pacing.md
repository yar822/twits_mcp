# ZCode prompt cache and request pacing

Updated: 2026-10-26 UTC. Scope: Gold source selection using ZCode CLI / GLM-5.3 Low.

## Current guidance

Keep shared instructions in a stable system prefix and changing news batches in
the user message. Current selection prompt v2 uses a 4,727-character shared prefix
with an ephemeral cache marker. Preserve request/response usage evidence; a
failed request without usage is unknown, not a cache miss.

Worker concurrency and actual provider concurrency differ: shared per-key pacing
and circuit breakers still control starts. More workers do not establish higher
throughput or better cache reuse. Check actual request timestamps and counters.

**Working recommendation from the completed tests: setup3.** Process one real
batch to successful completion and validate it, then release the remaining
batches with one-second normal start spacing. Retain existing backoff and stop
limits; do not release followers if the seed fails. This is evidence-backed
operating guidance for the tested route, not a guaranteed cache hit.

**Implemented from direct Gold source selection v2.2:** new runs use this schedule
by default. The selector validates and caches the first uncached batch before
submitting followers, and explicitly selects one-second normal ZCode spacing.
Existing degraded pacing, cooldowns, fatal stops and backend authorization remain
active. Other adapter callers retain their default pacing. No additional model
call is made when all sources are already cached under the same scope.
The manifest and `scheduling.json` preserve the policy and actual gate metadata.
Old frozen results remain untouched; new implementation/dependency hashes mean
no implicit cache migration from earlier versions. The implementation was
verified offline; no new inference was performed as part of this code change.

[Selector](../../worldview_create/evidence_selection.py),
[adapter](../../llm_backend/adapters/zcode.py),
[scheduling documentation](../../docs/cli_concurrency.md#gold-source-selection-setup3).

Subsequent revisions: v2.3 adds up to3 proven pre-delivery connection attempts;
v2.4 accepts explicit generic template/asset settings with a matching quote
reference pattern. These are transport/identity changes, not automatic semantic
fixes. The short candidate remains unpromoted after new false positives appeared.
See [network recovery](zcode_network_transport_and_vpn.md) and
[asset prompt design](asset_news_selection_prompt_design.md) for current scope.

Scheduling/cache improvements do not establish semantic selection quality. A
subsequent manual review originally flagged8 false-positive includes among77
selected records; user clarification accepting identified live-speech reactions
withdraws one, leaving7, plus2 missed candidates. See
[Gold selection quality](gold_news_selection_quality.md) before further scaling.

Record seed cache reads separately from subsequent requests. In the latest
follow-up both seeds missed cache, and **5/6 subsequent requests hit** (4,480
cached tokens). The one miss remains evidence against a guarantee. No arbitrary
extra delay after completion has been validated. CLI startup additionally delayed
the first subsequent request by approximately5–8 seconds in these tests.

Latest classification coverage: **Jan26–Feb1:129/129 valid**; **Feb2–8:73/95
valid,22 pending** (20 malformed-JSON batch, two quotes failing explicit Gold
reference). HTTP200/cache hits do not establish usable classifications. Exact
prompt/harness/model provenance and weekly coverage are in the processing index
linked below; no automatic repair, retry or publication is implied.

## Evidence and limits

- The August 24–30 v2 test reported zero cache reads on all three responses even
  though an earlier response finished before subsequent starts. Warm-first
  scheduling alone is not a demonstrated fix.
- The first-400-source pilot used 20 jobs of 20 sources. Eleven provider requests
  started with 30-second pacing and peak observed in-flight count three. Four
  succeeded; three reported 896 cached tokens each (2,688 total). All three later
  successes hit cache. This establishes reuse, not a stable 75% production rate
  or an optimal prompt/concurrency setting.
- Seven pre-TLS resets triggered the shared stop; nine queued jobs were blocked.
  Keep valid saved classifications and explicit pending records. Do not retry,
  change backend or reset a stop implicitly. Historical backend choices do not
  authorize new inference scopes.
- Subsequent authorized continuation: 11/13 HTTP200 responses reported cache
  hits with 30-second start slots. One of those HTTP200 responses was invalid
  JSON: HTTP success/cache telemetry and usable classification are separate.
- Explicit one-second experiment on the 100 remaining sources: five starts
  0.999–1.014 seconds apart, five HTTP200, no transport errors; only 1/5 responses
  reported a cache hit. This does not demonstrate improved caching. Sources,
  cache history and sample sizes differ; neither spacing is proven optimal.
  One-second pacing was experiment-local; default production policy unchanged.
- Timing audit correction: the first request of that one-second wave already
  reported 896 cached tokens; the other four reported zero. Existing prefix reuse
  was therefore possible before the wave, and cold-start timing alone does not
  explain all misses. All five starts preceded completion of any response.
- Combined pilot coverage is 380 valid / 400, with 20 pending after a malformed
  source_id made the response invalid JSON despite end_turn. Preserve originals;
  no automatic repair or further retries. Combined research artifacts retain
  provenance; they are not published MCP results or an implicit cache migration.

[Week report](../../worldview_judge/results/gold/gold_evidence_selection_aug24_30_glm53_low_20261026_v2/REPORT.md),
[pilot report](../../worldview_judge/results/gold/gold_evidence_cache_pilot_20x20_20261026_v1/REPORT.md).

[Continuation report](../../worldview_judge/results/gold/gold_evidence_cache_pilot_20x20_20261026_resume1/REPORT.md),
[one-second report and combined classifications](../../worldview_judge/results/gold/gold_evidence_cache_pilot_20x20_20261026_one_second_v1/REPORT.md).

## Warm-first scheduling: documented behavior and completed tests

[Claude documentation](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
states that a cache entry becomes available once the first response begins.
That is Claude's contract, not a guarantee for GLM on an Anthropic-compatible
endpoint. [Z.ai caching guidance](https://docs.z.ai/guides/capabilities/cache)
describes implicit reuse and sequential completed-request examples, but does not
specify a first-token cache-publication boundary on our route.

The previously proposed first-output versus completion comparison was executed
in the weekly tests below, followed by two setup3 replications. The working
recommendation above supersedes its earlier status as an unexecuted proposal.
Keep first streamed model output, headers and completion as separate events.
Earlier completed-request cache misses and the later setup3 follower miss remain
valid negative findings: there is no established propagation delay or guaranteed
hit rate, and the tests do not establish causal superiority over first-output
gating on matched inputs.

### Subsequent weekly gate tests (2026-10-26 UTC)

- Jan19–25,63 sources/four requests: first nonempty thinking delta released
  followers; actual starts followed6.191s later due to CLI startup, then1.010/
  1.017s apart. All three followers started before seed completion. Cache0/4.
- First80 of129 Jan26–Feb1 sources/four requests: validated completion released
  followers; first follower6.411s later, then1.013/1.001s apart. Cache4/4,
  including3/3 followers,3,584 tokens. The seed already hit896 tokens: this test
  began with reusable cache, unlike the observed first-output test.
- These observations do not prove completion gating caused the better hit rate.
  Different sources, prior warming and unknown provider cache state are confounds.
  Both tests had four HTTP200 and no transport failures. First-output gate was
  reasoning output, not the first final-answer text token.

[Gate experiment report](../../worldview_judge/results/gold/gold_cache_gate_week_tests_20261026_v1/REPORT.md).

### Setup3 follow-up replication (2026-10-26 UTC)

- Remaining49 Jan26–Feb1 sources: seed cache read0; following requests1/2 hits.
  Three HTTP200 in32.749s, all49 valid. Week05 now complete129/129 including
  the preserved prior80 classifications.
- All95 Feb2–8 sources: seed cache read0; following requests4/4 hits. Five
  HTTP200 in41.098s;73 valid,22 pending (20 malformed-JSON batch plus two quotes
  referring only to PRECIOUS METALS, rejected by explicit Gold-reference rule).
- Both seeds missed cache;5/6 subsequent requests hit,4,480 cached tokens total.
  This supports reuse after completed-seed gating, but the remaining miss means
  gating is not a guarantee. Existing provider cache state remains uncontrolled;
  this is not a matched causal comparison against first-output gating.
- Actual follower gaps1.013–1.015s, no transport errors/429. First followers
  started5.073s/8.446s after gates because CLI startup is additional latency.
  HTTP/cache success and valid JSON/source grounding remain separate checks.

[Follow-up report and merged weeks](../../worldview_judge/results/gold/gold_completion_gate_followup_20261026_v1/REPORT.md).

### Weekly processing lookup

New weekly runs are indexed in
[evidence_processing_index.jsonl](../../worldview_judge/results/gold/evidence_processing_index.jsonl).
Look up exact UTC range, selected versus full-week counts, scope/coverage status,
model/reasoning and prompt/harness hashes. Index rows point to immutable evidence
and now include the follow-up scopes and cumulative week05 coverage. Historical
partial records remain intact; use later coverage records and their provenance
when resolving current week status. This index does not cover all historical
runs. An HTTP200 or processed batch does not establish that every source passed
validation.


### 2026-10-26 15:04 UTC — Short verifier, single-headline comparison

Same5 texts and1547-char verifyv1 system prefix as old5-source batch; explicit
outgoing prefix hashes/cache markers match. Five one-headline requests completed
HTTP200,0 retries,0/5 cache reads. Starts30.002–30.017s apart under retained
shared degraded pacing; completed-seed gate does not override it. Reported input
1746(batch)→3042(singles),74.2% more; wall14.146→142.465s includes pacing/CLI.
No quality gain(4/5 same; one questionable digest re-included). Do not claim
successful context caching or normal1s throughput from this test. Minimum prefix
threshold/cache-miss cause remains unverified; no padding was introduced.
[Evidence](../../worldview_judge/results/gold/gold_attribution_verifier_single_headline_20261026_v1/REPORT.md).


### 2026-10-26 16:41 UTC — V6 prefix achieves warm hits

V6/GLM-5.3 Low,3 weeks/287 headlines/batches20,16 HTTP200: first coldmiss,
15/15 subsequent hits(15/16 overall),640 cached tokens each/9600 total. One
identical outbound system prefix/ephemeral marker across all16. Completion-gated
real seeds;4 initial30s slots preserved shared backoff,12 later1s slots after
controller recovered itself. Independent untouched-batch diagnostics included;
not all starts are parallel followers. No padding/reset/warmup-only request.
This demonstrates cache reuse for v6 in this run, not a minimum-length threshold
or global optimum. Short verifier's earlier0/5 remains a separate observation.
Schema/semantic validity is separate:258/287 accepted,29 unresolved.
[Evidence](../../worldview_judge/results/gold/gold_generic_v6_three_weeks_20261026_v1/REPORT.md).


### 2026-10-26 17:11 UTC — Minimal source payload in selectorv2.7

Current user message is compact JSON sources:[{source_id,text}] only. The
fixed system prompt includes asset references; instrument/time/hash/permalink
are not sent with sources. IDs retain namespace for uniqueness, source text
including digest paragraphs stays exact. Full metadata remains local for date
filtering,quotes,lookup and downstream worldview/background use. Scope freezes
input_layout=source_id_text_only_v1; no implicit old inference-cache migration.
Old16 bodies/287 sources shrink138361→84914 characters(-38.63%). Actual GLM
input-token saving,quality effect and new cache-hit behavior remain unmeasured;
no live calls were made. System prefix itself was not changed.
[Before/after](../../worldview_judge/results/gold/gold_v6_id_prefix_revalidation_20261026_v1/payload_examples.json).


2026-10-26 17:21 UTC update: user wants only the numeric message ID on the wire.
Selectorv2.8 input_layout=numeric_message_id_text_only_v1 sends
{"sources":[{"source_id":876651,"text":"original source text"}]}.
No namespace/channel metadata for single-channel input. The full canonical ID
stays local in inputs/cache/results; source_id_maps.json records each request's
numeric→canonical map and is output-hash protected. Mixed channels require an
explicit channel_id mode(0/1) before support is enabled; accidental mixing is
rejected.244 offline tests passed; no live inference in this change.


2026-10-26 17:22 UTC: [AGENTS.md](../../AGENTS.md#minimal-llm-judgment-input) now makes
minimal model input a project-wide design rule: allowlist task-required fields,
numeric ID+original text for source judgment, all audit metadata local. Only add
metadata when the judgment actually depends on it and record why in protocol.
Keep shared instructions in system and preserve the original evidence text.


2026-10-26 17:45 UTC: v6.1 compact numeric input test,
11 HTTP200/13 connections/2 safe retries:7/11 cachehits,640tokens each/4480
total. Prefix and marker identical across requests, but no uniformly warm
sequence. Existing recovery produced5 normal1s and8 degraded30s connection slots;
6 untouched-batch diagnostic calls were sequential. Do not attribute lower hit
rate than v6 solely to smaller payload; provider cache state uncontrolled.
All192 wire inputs verified to contain only integer source_id and full text.
[Evidence](../../worldview_judge/results/gold/gold_generic_v6_1_first_two_weeks_20261026_v1/REPORT.md).


2026-10-26 19:42 UTC: Full genericv6.2.1 Jan19–Feb1 test:11initial requests,batches20,
8workers,setup3 with existing shared degraded pacing.10/11 cache hits;all9
followers hit. One separate1-item ID correction also hit:11/12 total,8448tokens
(768each). Four proven pre-delivery retries,16connections/12HTTP200; summed run
elapsed599.199s. Initial191 valid,final192/192; cache success does not prevent
wrong numeric output IDs or semantic ambiguity. Not a controlled comparison of
spacing policies; no guarantee or production promotion.
[Report](../../worldview_judge/results/gold/gold_generic_v6_2_1_full_two_weeks_20261026_v1/REPORT.md).

### 2026-10-26 22:56 UTC — Full-archive v6.2.1 completed

2,274 Gold candidates complete (179 reused, 2,095 new). Across three preserved
checkpoints: 126/129 successful responses reported cache hits (97.7%); 98,176
cached tokens. All 138 logical request records have the same system prefix and
minimal numeric source_id/text inputs. Setup3 completion-gated real seeds,
main batches 20; continuation used two workers with shared degraded pacing and
cooldowns, rather than guaranteed one-second starts. Summed execution 119.6 min;
wall time including repair/setup gaps 139.6 min. Transport and content recovery
contribute to runtime; do not treat this as clean inference throughput or proof
of an optimal spacing policy. Cache hits do not establish semantic correctness.
[Metrics](../../worldview_judge/results/gold/gold_v6_2_1_full_archive_20261026_resume2/metrics.json),
[report](../../worldview_judge/results/gold/gold_v6_2_1_full_archive_20261026_resume2/REPORT.md).

2026-10-27 07:10 UTC: March–September backfill with identical v6.2.1 prefix,
setup3 seeds and two workers reported83/92 successful-response cache hits
(90.2%),64,192 cached tokens. All93 request payloads,including one interrupted
unknown-delivery request,share one system prefix. Hits were not uniform despite
stable prefix/layout;cache state remains uncontrolled. Shared controller moved
between normal1s and degraded30s pacing as connection conditions changed.
Do not attribute miss differences solely to batching or spacing. Wall44.8min
includes interruption/recovery;completed-phase execution33.1min excludes the
interrupted phase. Full1,206-source classification completed;cost unavailable.
[Metrics](../../worldview_judge/results/gold/gold_v6_2_1_mar01_sep21_20261027_v1/metrics.json),
[interruption accounting](../../worldview_judge/results/gold/gold_v6_2_1_mar01_sep21_20261027_v1/interrupted_request_accounting.json).


### 2026-10-27 17:10 UTC — Judge v2.5 / restored Gold same600

Stable17,986-character cooked system prefix with ephemeral marker,source_id/text
only user batches.30requests/30connections,28cachehits(93.3%),91,392readtokens,
3,264perhit;two misses inclinitialseed. Initialpartialseed18valid/2textfailures
held followers;untouchedbatches1/2partial,batch3fullyvalidreleased2workers.
No warmup-only requests or source replay. Normal1s shared spacing requested;
cooldowns/degradedstate preserved. Knowninput133,953inclcache/output99,532;
cache-writecounterabsent,cashcostunknown.**519validated/81pending**,
including2HTTP200malformed batches:cache success does not establish usable labels.
Compared previous25/29HTTP200hits,not a controlled cache optimization experiment.
[Audit](../../worldview_judge/results/gold/gold_light_judge25_mechanisms2_same600_low_20261027_v1_untouched1/FINAL_AUDIT.json), [semantic assessment](../../research/reviews/gold/light_judge25_mechanisms2_same600_20261027_v1/REPORT.md).


### 2026-10-27 22:54 UTC — Judge v2.7 / Gold v2.5.3 same600

30 logical requests/30 connections,allHTTP200;29cachehits(96.7%),148480readtokens,
5120perhit. First real batch20/20valid,completed before all follower attempt starts;
2workers,normal1s shared pacing subject to degraded/cooldown/fatal. Exact frozen
prefix with ephemeral marker; numericID/fulltext-only sources. No warmup-only
request,replay,fallback or fatal reset.13.1min wall,knowninput191043inclcache,
output104071;cachewritecounter absent,cashcostunknown. Larger prefix increases
input versus prior133953 despite higher hit rate.507valid/93technicalpending;
cache/HTTPsuccess does not ensure schema or semantic validity. Previous28/30hits
is uncontrolled,not causal evidence of an optimal schedule. [Audit](../../worldview_judge/results/gold/gold_light_judge27_world253_same600_low_20261028_v1/FINAL_AUDIT.json).

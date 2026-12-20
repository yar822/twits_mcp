## 2026-12-03T13:48:27.857776Z — Intact result-row recovery around non-source malformed placeholders

Q4BTCjob:all20sourcesexhausted3JSONcorrectionsbecauseoneextraneousmalformedrowinvalidatedwholeobject. FinalHTTP200/end_turnresponsehad20completevalidexpectedrowsandonecorruptunknown796192_placeholder_checkrow. Newbackground-intact-row-recovery-v1parsesonlyoriginalcompleteJSONrowobjectswithincomplete resultscontainer; no value/IDrepair. Quarantineonlynon-sourcebadfragment,failiffragmentcontainsanyexpectednumericID,requireeveryexpectedIDonce/strictkeys/schema/noambiguousduplicates,exactoriginalrequest+promptbinding.34tests(3newparserguards)andsealedlocalrecoveryresolve20withoutadditionalAPI. Original599accepted andallattemptbudgets/historypreserved; availabilityislocalrecoverytimewithoriginalresponsetimekept. Scopeisversionedlocalpostplanrecovery,notglobalrunner/defaultmigration. [Proof](../../research/background_selection/btc/btc_v12_20251001_20260101_glm53low_20261203/recovery_intact_rows_v1/evidence/recovery_proof.json) · [Protocol](../../research/background_selection/btc/btc_v12_20251001_20260101_glm53low_20261203/recovery_intact_rows_v1/protocol.json).

## 2026-12-03T11:58:12.161361Z — Scoped terminal-SSE recovery exception, BTC universal pilot

OneHTTP200GLMresponse deliveredcompleteclosedtextblocks + explicitmessage_delta.end_turn but lackedmessage_stop/HTTPclose. Clientv1 waited601s thenIncompleteRead and held20; it was not safe to resubmitall20. Newauditedrunner1.3 freezesrawstream/hash/exactoriginalrequest/prompt/IDs; locallyrecovers15valid,correctsonly5schemafailureswithpriorbudget0, preserves280completed. Normaluncertain/partialstreams remainheld; end_turn plusclosedblocksandverifiedHTTP/requestbinding is required, not merely an intact-lookingJSON prefix. NewscopedSSEterminalwrapper testsframing boundaries andquotedtextfalsepositives; oldfrozenclients preserved.30tests/livecontinuationcomplete0pending; not aglobaltransport/defaultpromotion. [Receipt](../../research/background_selection/btc/universal_v1_marketfeed_20261203/terminal_seed_receipt.json) · [Finalprotocol](../../research/background_selection/btc/universal_v1_marketfeed_20261203/run_direct_recovered/protocol.json) · [Metrics](../../research/background_selection/btc/universal_v1_marketfeed_20261203/execution_metrics.json).

# Asset-news output recovery

Updated: 2026-10-26 UTC. User authorized narrow local formatting recovery;
this does not authorize extra model calls or retries of invalid model output.

Current policy update,2026-10-26 UTC: selectorv2.6 accepts valid uncertain/exclude
without checking unused evidence_quote. Missing or non-null quotes become null
in canonical output; ignored original model selection is kept in
selection_normalization. Identity, duplicate/unknown keys, decision validity and
include evidence remain strict. This is the user's explicit policy; do not
block a seed for an irrelevant noninclude quote. Prompt can still request null.

Selector v2.5 introduced (and v2.6 retains) freezing `output_recovery` in the prompt/model/harness cache scope.
Old caches and failed requests are not rewritten or implicitly migrated.

- JSON: the selector enables `ZCodeCLI(allow_json_commentary=True)`; other adapter
  callers remain strict by default. Extract one intact object only after HTTP200,
  `end_turn`, and no timeout. Do not repair arbitrary syntax or choose between objects; the explicit source-ID exception below is separately audited.
  Ambiguous containers, duplicate keys, incomplete objects and nonfinite values
  are rejected. Original SSE/text remain saved; offsets and text hashes accompany
  `response_recovery`. Selection schema and source identity checks still apply.
- Include quotes: only a unique Unicode-whitespace-equivalent contiguous passage can be
  restored. Case, punctuation and every non-whitespace character must match.
  Save the exact original source slice, offsets and original model quote in
  `evidence_recovery`. Ambiguous, invented, joined, wrong-asset and over-limit
  quotations remain pending. Never interpret failed validation as exclude.
- Both are deterministic parsing operations, not semantic verification. A source
  can pass structural checks while explaining the wrong asset or reversing cause
  and effect. Keep manual quality review separate from recovery counts.

208 offline tests passed. Replaying the previous v4 failures recovered5 whitespace
quotes and9 rows behind a prose-prefixed JSON object, with zero new LLM requests.
Replay rows are diagnostic only: the old margin-after-price-fall proposal878718
remains semantically wrong and was not promoted into accepted data.

[Selector](../../worldview_create/evidence_selection.py),
[JSON parsing](../../llm_backend/parsing.py),
[recovery tests](../../tests/test_evidence_output_recovery.py),
[offline replay](../../worldview_judge/results/gold/gold_generic_v5_next_two_weeks_20261026_v1/offline_recovery_replay.json).


V2.6 verification:221 offline tests passed, including normalization audit on cache
reuse and release of followers after a normalized uncertain seed. Eight v6
pending uncertain rows revalidate without model calls;266/287 now valid,21
pending. Original model/prompt/harness lineage retained; new validator separately
versioned. These are derived research outputs, not rewritten historical caches.
[Revalidation evidence](../../worldview_judge/results/gold/gold_v6_noninclude_quote_revalidation_20261026_v1/REPORT.md).


2026-10-26 17:11 UTC: user authorized a narrow source-ID syntax repair. Selectorv2.7
opts into ZCode allow_source_id_repair; all other callers remain opt-out.
Only source_id:"namespace":"namespace:id" with the full exact ID supplied in
that request can lose the redundant namespace token. The prefix must match;
never guess IDs or edit evidence strings. Repaired JSON must contain all IDs
once, no ambiguous objects/duplicate keys. Existing schema/evidence validation
still applies, after complete HTTP200/end_turn/non-timeout only. Record exact
edits/offsets/hashes; raw stream/text unchanged. No LLM retry or arbitrary repair.
237 offline tests pass;1 field repair recovers20 real rows,286/287 now valid;
1 include apostrophe mismatch remains. This supersedes the previous21-pending
snapshot via new derived files, not rewritten caches or semantic relabeling.
[Repair evidence](../../worldview_judge/results/gold/gold_v6_id_prefix_revalidation_20261026_v1/REPORT.md).


2026-10-26 17:29 UTC: reason-first output is a separate selectorv2.9 layout,
id_reason_decision_v1,selected explicitly for v6.1. It maps numeric id to local
source_id and validates reason(nonempty) and decision; quote validation/recovery
and redundant source_id-prefix repair are disabled in this layout. Intact JSON
recovery remains available on completed successful streams. Legacy quoted
output still uses its existing rules. Do not manufacture reasons from archived
quotes.257 offline tests cover new and legacy modes; no live inference performed.


2026-10-26 18:02 UTC: selectorv2.10 enables a separate allow_numeric_id_repair flag,
including reason layout. Remove only a stray quote after a supplied integer
id/source_id(eg id:873073" before comma). Do not edit inside reason strings,
guess an unknown ID or reconstruct placeholders/missing classifications. Every
expected ID must exist once; extra well-formed unknown rows remain quarantined,
not assigned to inputs. The v6.1 W04 bad batch contained20 correct IDs plus an
extra872269; a repaired response can retain the20 valid rows without accepting
the extra. Tail9 repair retained8 valid rows;1 extra-field row needs rejudgment.
272 offline tests cover parsing/gating/identity protections; raw artifacts stay
immutable and repair edits/offsets/hashes are saved. User explicitly requested
processing the pending rows and revised-prompt judging,not transport replay.


2026-10-26 18:08 UTC:49 pending resolved:28 local numeric-quote repairs,21 fresh
model judgments. Do not accept a well-formed but wrong current-batch ID: one
model row echoed a populated prompt-example ID; it remained pending until an
explicit single-source rerun. V6.2.1 removes populated examples. Never relabel
that output as the missing input. Final192/192 complete,originals preserved.
[Evidence](../../worldview_judge/results/gold/gold_v6_2_pending_recovery_20261026_v1/REPORT.md).


2026-10-26 19:42 UTC: Removing populated example IDs does not eliminate ID errors. Full
v6.2.1 rerun produced valid JSON but changed878603 to878605 once. Guard rejected
unknown ID and retained8 valid tail rows; separate unchanged-prompt single-item
correction completed the missing row. Initial191/192 vs final192/192 must remain
separate. Never infer the intended ID from reason text. No parser change needed.
[Evidence](../../worldview_judge/results/gold/gold_generic_v6_2_1_full_two_weeks_20261026_v1/REPORT.md).

2026-10-26 22:56 UTC: Full-archive v6.2.1 finished with 2,274 valid decisions,
zero pending. The resumed harness retained valid rows from otherwise invalid
responses and judged missing/invalid rows in batches of 10, then individually
after repeated content failures (cap five judgments/source). Current checkpoint
restored 1,479 decisions and completed its remaining 795 through 19 scopes.
A scope's stopped_on_failure status can coexist with useful valid rows, or even
zero pending after local reconciliation. Use the validated aggregate and weekly
completion records to assess the overall job; preserve raw scope statuses.
Do not equate uncertain decisions with processing failures. No manual label or
unknown-ID reassignment was used. Identity/schema checks do not prove semantics.
[Final report](../../worldview_judge/results/gold/gold_v6_2_1_full_archive_20261026_resume2/REPORT.md).


2026-10-26 20:21 UTC: Retrieval-profile revisions change asset_profile_sha256 in cache
scope even when judge prompt/model/source are identical. Do not pretend old
keys match new scope. For user-authorized reuse,validate old records under their
original frozen scope,check exact own-source text/ID and unchanged judge
contract,and retain an explicit import/provenance record when new-scope cache
is built. Do not inherit from a skipped duplicate. Current offline inventory:
179 reusable afterv2.4/48h copies; no cache import performed.
[Contract](../../worldview_judge/results/gold/gold_filter_v2_2_validation_20261026_v1/reuse_contract.json).

2026-10-27 07:10 UTC: March–September v6.2.1 run completed1,206/1,206.
Completed model responses can omit decisions even with end_turn;retain valid
rows and correct only unresolved inputs. One20-source batch needed batches10
then a16-source individual pass;all recovered without changing the prompt.

A local worker interruption left one request without result.json. Do not infer
not_sent from absent output or an earlier presend retry: a later connection
attempt may have delivered. Here the user explicitly approved fresh judgment
of those20 despite possible duplicate processing. Exact original request/hash
and approval were recorded;only that known interruption was bypassed by a
new continuation scope. All20 completed;original delivery remainsunknown.
This creates no standing authorization to replay other unknown requests.
Report terminal-record metrics separately from interrupted logical requests.
[Authorization](../../worldview_judge/results/gold/gold_v6_2_1_mar01_sep21_20261027_v1/explicit_interrupted_rejudgment.json),
[accounting](../../worldview_judge/results/gold/gold_v6_2_1_mar01_sep21_20261027_v1/interrupted_request_accounting.json).

# Light worldview and judge workflow — v2.7 preparation

Status: judge v2.7 and its pure validator are prepared offline. The user is
updating the worldview and will notify this chat when it is ready. No worldview
is selected for this judge, no new cooked prefix or execution runner is prepared,
and no judging is authorized by this preparation. No monitoring or automatic run.

## Responsibilities

- Worldview: economic scope, conditional mechanisms, possible directions,
  offsets, measurement distinctions and evidence limitations. No importance bands.
- Judge: relevance/kind, High/Medium/Low calibration and source-only reasoning.
- Validator: structural/source-identity/enum constraints; it does not determine
  economic relevance or accuracy.
- Local workflow: historical boundaries, retrieval provenance, exact versions,
  pending technical failures, comparison and any separately authorized publication.

The seven output fields remain source_id,text,topics,reason,direction,kind,strength.
The kind enum changes prospectively from other to unrelated. Existing prompts,
validators, cached results and experiments retain their original contract.

## Worldview preparation — planned real-example addition

Keep construction -> source review/checks -> refinement -> final checks, with two
planned model calls rather than a new multi-stage model workflow. Construction
and harness prompt changes are owned by the separate worldview task; this document
does not claim they have been implemented.

Before refinement, apply draft keywords offline to the same historical window.
For the Gold snapshot discussed here that is 2025-04-20 inclusive to 2025-10-20
exclusive at00:00UTC. Review roughly12–16 complete real sources: relevant matches,
wrong-scope matches, relevant misses found through independent discovery, and
wrong-topic matches. Do not use matched sources alone to assess coverage.

Verify dates locally and freeze examples/diagnostic expectations before refinement.
On the wire use numeric source_id/full original text plus only task-needed matched
topics and reviewed diagnostic findings; audit metadata stays local. Preserve full
text, including digest passages. Choose manageable originals instead of truncating.
Label reviewer findings as development feedback, not authoritative causal truth.

Preserve the original266 causal sources unless an expanded evidence set is explicitly
chosen. Extra retrieval examples must not become causal support or eligible citations
merely because they are pre-cutoff. Freeze separate allowable evidence IDs. Exclude
the later same600 evaluation texts from pre-cutoff construction/refinement feedback.

Send development failures and the reviewed examples to the planned refinement call.
Hold confirmation examples out of model feedback; previously observed confirmation
sets are development/regression evidence for future revisions, not unseen validation.
Report scope, wording and intended-topic checks separately. Schema validity is required;
keyword scores and word targets are diagnostics. Keep a concise human causal review.

## Pairing gate — wait for the user

After the user notifies that the updated worldview is ready:

1. Inspect its exact artifact, cutoff, actual availability and evidence window.
2. Review mechanisms, coverage and diagnostics. Do not silently pick an older build
   or the latest folder. Record the selected artifact/hash explicitly.
3. Create a new versioned combined prefix with saved judge v2.7 and the selected
   allowlisted semantic reference. Preserve previous cooked prefixes.
4. Pin prompt, reference, contract v2.7 and dependency hashes in a new run protocol.
   `light_contract_v27.py` is available but not wired into old frozen runners.
5. Run inference only when authorized. Readiness notification alone is not an
   automatic inference trigger; follow the user's actual instruction.

## Candidate retrieval and judging

Keywords nominate sources; matches and routing labels stay local and do not prove
relevance. Use a discovery/review lane for unmatched wording and coverage gaps.
Do not label every keyword miss irrelevant or use keyword matching as a grade.

Judge each source independently from numeric source_id and complete original text:

| Kind | Meaning | Required output |
|---|---|---|
| driver_information | Applicable mechanism and interpretable driver information | high/medium/low/pending; direction assessed separately |
| price_only | Isolated Gold-price observation without driver fact | strength null; direction unclear |
| unrelated | Clearly unrelated content; no defensible Gold-driver connection | topics []; strength null; direction unclear |
| uncertain | Potentially meaningful, but interpretation/coverage unresolved | strength pending; topics only where applicable |

Wrong routing, an unfamiliar actor, missing Gold words or a missing dedicated card
do not alone establish unrelatedness. Low means little consequential driver
information; unrelated is rejection. A price-led headline with a concrete driver
is assessed on that driver. A potentially meaningful coverage gap can be uncertain.
Reject unrelated sources without inventing reasons, mechanisms or topic assignments.

Source-level importance is separate from novelty and duplicate suppression. Do not
borrow peer facts or reduce strength because another batch item covers the event.
Any later deduplication/story reconstruction needs its own explicit protocol and
must preserve source judgments; none is added by this preparation.

## Execution policy for a later authorized experiment

Use the standing asset-news backend ZCode CLI/GLM-5.3 Low unless the user changes it.
Keep the exact shared system prefix stable, sources in the user message, and use
the existing ephemeral marker. Validate a real completed seed before followers;
retain established two-worker/normal1s shared pacing, degraded pacing, cooldowns
and fatal stops. No extra warming-only call or unsupported cache guarantee.

Keep full raw response evidence. Existing narrow, versioned formatting normalization
may be reused with explicit provenance; do not repair source words, punctuation,
topic names or grades. Delivered malformed JSON/ID/text failures become technical
pending, never unrelated. No automatic replay of failed delivered requests, fallback
or fatal reset. Only proven pre-delivery recovery follows existing bounded policy.

## Reporting and compatibility

Report valid counts by kind/grade, technical pending separately, and paired-valid
comparisons. Do not automatically relabel old other outputs as unrelated: old other
included a broader no-usable-driver category. Historical mappings require explicit
review; broad null-grade comparisons are not proof of semantic equivalence.

Track exact source sets and batches. A fixed600 comparison reuses sources and bypasses
retrieval, so it does not measure filtering coverage. Evaluate source-independent
wording/order behaviour explicitly if later authorized. Cache usage and schema checks
do not establish judging quality. Publication, default activation and service management
remain separate actions; this workflow launches no services.

Current inputs: [judge v2.7](../config/worldview_judging/light_worldview_judge_v2_7_draft.txt),
[manifest](../config/worldview_judging/light_worldview_judge_v2_7_draft.json),
[contract](../worldview_judge/light_contract_v27.py),
[offline tests](../tests/test_light_contract_v27.py).

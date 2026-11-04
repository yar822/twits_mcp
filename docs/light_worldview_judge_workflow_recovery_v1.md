# Light judge workflow: recovery and post-plan corrections v1

Updated 2026-10-28 UTC. This supersedes the execution/recovery section of the
frozen v2.7 preparation document for new, authorized seven-field light judging
research. Old prompts, runners, results and published datasets remain unchanged.

## Execution sequence

1. Freeze the source plan, exact judge/worldview, cutoff/actual availability,
   numeric-ID/full-text input, backend, contract, harness and dependency hashes.
2. Process **every planned initial batch**. Preserve all successful judgments and
   original request/response evidence. A pending technical output is not unrelated.
   Semantic uncertain/pending is a valid judgment and is not a retry target.
3. After the complete initial pass, run local recovery on saved responses. Verify
   the initial batch barrier before any corrective request. Recovery does not
   resend sources or change importance/direction/topic labels.
4. Form a queue of only unresolved technical source failures.
5. Run corrective round 1 on isolated sources, retaining the same stable system
   prefix and adding a small technical check instruction in the user message.
   Send just numeric `source_id` and full original `text` as source data. Do not
   send neighboring headlines, timestamps, provenance or previous model reasoning.
6. Complete the entire round before collecting its remaining failures for round
   2, then round 3. Maximum **three corrective calls per source after its initial
   attempt**, not three transport attempts or three total calls. Never reprocess
   an accepted source to seek a different grade. All unresolved failures after
   the budget remain explicitly pending; no endless retry or fallback.
7. Save a new recovery result and comparison, coverage by phase, raw/provenance
   links, attempt histories, cache usage, elapsed time and pending reasons.
   Published MCP results and defaults require separate authorization.

## Local recovery contract

`light-seven-field-recovery-v1.0` preserves the seven final fields and all topic,
kind, direction, strength and reason checks from contract v2.7.0. Numeric IDs must
be exact expected integers, unique per output. Never infer an ID from a suffix,
position, text similarity or a matching set size. One wrong ID does not invalidate
other correctly identified rows. Duplicate IDs remain invalid for that source;
unknown rows remain in the audit. Duplicate JSON keys, truncated containers,
nonfinite constants and ambiguous JSON are not guessed.

The final `text` is the original source text joined locally by validated ID.
Returned text differences alone no longer reject an initial judgment; preserve
the returned text in recovery provenance. A correct ID permits mapping, not proof
that the model understood the source. Missing/non-string text still enters the
corrective queue. Do not silently fill an omitted field in an accepted model row.

Supported syntax normalization is deliberately narrow: remove a whole enclosing
Markdown fence, wrap a whole results array, and repair one parser-diagnosed
malformed `text` key (`" "text":` to `"text":`) at an object-key boundary. Retain
hashes and exact edits. Do not edit string values, IDs, topics, reasons or grades,
or synthesize truncated output. More repair patterns require a new version and
tests. Recovery never treats an HTTP200 as proof of a usable result.

## Corrective alignment and backend boundaries

An isolated correction must return exactly the requested ID and all seven fields;
the echoed text must match the original exactly or differ only in whitespace.
Unexpected IDs, missing fields or altered source text remain technical failures.
Review reasons against source content when evaluating quality; no schema check can
prove semantic correctness. The corrective instruction asks the model to read the
source independently, check ID/text alignment and return complete JSON.

Default backend within authorized asset-news processing: ZCode CLI / GLM-5.3 Low.
Use a real validated correction seed before two-worker followers, normal shared
one-second starts, existing degraded pacing/cooldowns and fatal stops. No warm-only
request. Stable system prefix is unchanged across initial and corrective requests;
the technical feedback and source live in the changing user message. Each round
has distinct local provenance, even if the same source needs another correction.

Corrective calls are explicit application-level source judgments after **completed**
delivered outputs fail validation. They are not transport recovery. Auth/quota,
backend fatal stops, partial/incomplete streams and uncertain delivery stop the
correction workflow, not another semantic round. Only proven pre-delivery transport
failures follow the existing bounded same-backend transport policy. Never clear a
fatal stop. Preserve interrupted requests; do not blindly rerun the command.

## Implemented command

After a compatible finite parent run has completed its entire initial plan:

```powershell
.venv\Scripts\python.exe -m worldview_judge.light_postprocess_v1 prepare --parent <completed-run> --output <new-recovery-run> --max-corrections 3
.venv\Scripts\python.exe -m worldview_judge.light_postprocess_v1 run --output <new-recovery-run>
```

Preparation performs local recovery only. `run` sends the explicitly authorized
corrective requests. The default budget is three; `--max-corrections 0` permits
local recovery without inference. The command validates parent seals and requires
the full original batch plan to have completed. It does not launch or change any
service. Do not apply it indiscriminately to a different contract or published
dataset. Earlier frozen runners retain their original behavior; new light judging
experiments use this post-plan phase rather than altering frozen code in place.

Code: [output recovery](../worldview_judge/light_output_recovery_v1.py),
[round controller](../worldview_judge/light_retry_workflow_v1.py),
[finite command](../worldview_judge/light_postprocess_v1.py),
[tests](../tests/test_light_recovery_workflow_v1.py).

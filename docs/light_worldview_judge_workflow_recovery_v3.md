# Light judging recovery workflow v3

Updated 28 October 2026 UTC at the user's request. Supersedes v2's isolated
corrections and strict correction text-echo alignment. Earlier workflows,
implementations, raw responses and frozen results remain historical evidence.

1. Complete the entire planned initial pass, retaining every request outcome.
   Rejected and uncertain-delivery requests remain held without replay;
   untouched work continues while the backend is usable.
2. Recover all saved completed responses locally before making corrective calls.
   Use the existing bounded JSON syntax decoder. An otherwise valid row with
   the exact unique expected numeric source ID is accepted. Original text is
   joined from local provenance, including when the model changes or omits its
   text echo. Preserve the returned echo, presence flag and raw response in audit.
   Never guess, repair or coerce IDs; never repair judgment values.
3. Preserve every previously accepted judgment unchanged. Never retry an
   accepted row, semantic `uncertain` row, unrelated row or price-only row.
   Wrong/missing/duplicate IDs, invalid judgment fields and unrecoverable
   completed JSON remain technical failures eligible for correction.
4. Correct remaining eligible sources in batches of up to 20 and 50,000 JSON
   payload bytes, without truncating text. One oversized source may stand alone.
   Send only numeric ID and complete original text per source. Put generic
   technical instructions in the user envelope; retain the stable system prefix
   and ephemeral cache marker. Use one fully valid real seed batch, then two
   workers and normal shared one-second pacing, preserving adaptive cooldowns.
5. Finish a correction pass before the next. Retain valid rows from partial
   batches and queue only unresolved IDs. Allow at most three corrective
   requests per source after its initial attempt, including earlier continuation
   attempts. A continuation never resets the budget. Transport connection
   attempts are tracked separately and are not additional model judgments.
6. Hold content-rejected or uncertain-delivery batches without replay. Genuine
   authentication/quota/backend-wide failure stops the affected backend. Keep
   shared fatal stops, bounded proven pre-delivery transport recovery and the
   selected backend. No fallback, response obfuscation or forced acceptance.
7. Save accepted/pending/held/exhausted outputs, original text, availability,
   request IDs, cumulative budgets and cache telemetry. Audit complete coverage,
   unchanged earlier judgments and protected artifacts. Never publish implicitly.

Current modules: `light_output_recovery_v2.py` (validation/text join),
`light_batch_correction_v3.py` (batch/round/budget controller),
`light_postprocess_v3.py` (Gold continuation and persistence). Economic judge
instructions, seven output field names/order, worldview and High/Medium/Low
calibration are unchanged. This is a processing revision, not a new economic
judge prompt or worldview construction version.

The runner recognizes `stop_after_active.json` in its output folder: stop new
scheduling, drain active requests, checkpoint and exit. Inspect the saved state
and create an audited continuation before any later inference; do not blindly
rerun its `run` command. No services are managed by this finite runner.

The completed initial Gold run and stopped isolated recovery remain separate.
New batch20 outputs use `...20260220_low_20261028_v3_recovery_v2`.
The initial runner's automatic v2 postprocessing remains frozen; new runs must
choose this v3 recovery workflow explicitly rather than silently invoking it.

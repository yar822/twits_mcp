# Adaptive unattended headline judging v1.4

The stable `python -m worldview_judge.job` launcher freezes the selected runner,
settings, exact reviewed worldview/reference/prefix and source input. A real
fully validated seed batch runs alone. Afterward `concurrency=8` is the starting
capacity and `concurrency_cap=10` is the executor ceiling, not an immediate target.

The existing `llm_backend.capacity_learning_v1` policy controls capacity:
300 seconds of actual saturated processing with native completions can establish
a healthy level and permit a one-slot increase. An ordinary HTTP429/code1302
rejection cuts one slot; rejections submitted before the same incident started
are grouped. Honor Retry-After, exponential backoff, the canonical shared key
gate and a 300-second increase freeze. Three failed probes of the same higher
level lock at the last confirmed healthy level. Checkpoint resume retains the
limit/freeze/probe history and resets unfinished healthy-observation time.

Only explicit ordinary concurrency rejections with no output can enter bounded
rate recovery (`max_rate_limit_attempts=4`). Their attempt evidence is preserved,
they do not consume schema correction attempts, and an exhausted rate budget
stops the backend. Quota1308, authentication and other account-wide failures
stop; no fatal reset or alternative provider is allowed. Partial/uncertain
delivery and content rejection remain held without replay. Existing bounded
proven-pre-delivery connection recovery remains unchanged.

All planned initial sources precede up to three batched failed-ID-only schema
correction rounds. Exact expected unique ID joins canonical original text; valid
semantic uncertainty is accepted. The seven output fields and judge calibration
are unchanged. Curated source inputs can preserve their reviewed eligibility;
this is local provenance, never sent to the model. Both historical and new
reference separator formats are validated against the exact JSON reference.

The pre-cutoff warm-up uses the existing exact-window retrospective acceptance
and is prepared separately from the post-cutoff main period. Frozen jobs and
existing publications are never rebased. No publishing, daemon, scheduling or
service lifecycle is part of the inference runner itself.

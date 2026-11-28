# Offline recovery from saved partial judge responses

Runner v2.12 checks saved Python API HTTP 200 streams when delivery is
incomplete. It verifies the recorded request, weekly prefix, source payload and
stream-derived text. Fully closed JSON records can be accepted by exact,
unique numeric ID with the frozen validator. Original source text is joined
locally, and the request outcome records the stream and response hashes.
A partial response never qualifies as a fully validated seed.

Incomplete or ambiguous records remain held. Provider content rejections
remain in the audit queue. The existing corrective LLM rounds apply to
technical failures from completed responses.

For a completed frozen weekly run, create a separate reconciled dataset
without changing the checkpoint or contacting a model.

```powershell
.venv/Scripts/python.exe -m worldview_judge.reconcile_partial_v1 --run <run> --output <separate-folder>
```

The command writes the combined seven-field judgments, High subset, recovered
records, unresolved records and a hash-bound reconciliation manifest. Running
it again on the same evidence produces identical outputs.

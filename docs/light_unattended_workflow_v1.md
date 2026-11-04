# Unattended headline judging v1

One finite job performs the initial pass, bounded local recovery, post-plan
batch corrections, integrity checks and final exports. It needs no chat polling,
follow-up prompts, service, scheduled task or recurring automation.

Inputs are **already selected headlines**, in JSONL with `source_id` and full
`text`. Numeric IDs or existing `marketfeed:123` local IDs are accepted at
preparation; IDs must be unique. Optional local metadata stays local. If a row
contains `publication_time`, its timestamp must fall within the requested UTC
window. Without timestamps, date membership is the upstream selector's
responsibility. This runner does not replace keyword retrieval or story analysis.

Run a new, explicitly authorized job:

```powershell
.venv\Scripts\python.exe -m worldview_judge.unattended_v1 run --run worldview_judge/results/gold/my_new_job --asset gold --sources path/to/selected_sources.jsonl --start-utc 2025-10-20T00:00:00Z --end-exclusive-utc 2026-02-21T00:00:00Z
```

Use `prepare` with those same arguments for **offline preparation only**. `run`
is preparation plus finite execution. The default credential location is the
project's `_secrets/zcode_api.txt`; `--key-file` may override its runtime location.
Credentials and key-wide runtime state are never copied into job settings.

Resume or inspect an existing job:

```powershell
.venv\Scripts\python.exe -m worldview_judge.unattended_v1 resume --run worldview_judge/results/gold/my_new_job
.venv\Scripts\python.exe -m worldview_judge.unattended_v1 status --run worldview_judge/results/gold/my_new_job
```

Resume retains the same frozen scope, source text, prompts, worldview, validator,
backend and correction budget. Active settings promoted later do not rebase it.
The CLI launches a copied Python/Node runtime from the run folder. Its backend
still uses the project's shared key-wide rate controller directory; a frozen
runtime must not create a separate job-local pacing gate. Installed Python,
Node and ZCode CLI remain external runtime prerequisites.

The selected judge bundle determines the validator. The current v2.9 digest
gate produces local `excluded` outcomes before requests; these and semantic
`uncertain`, unrelated or price-only outcomes are completed, not retry targets.
The seven output field names/order and importance calibration do not change.

## Automatic processing

1. Snapshot active settings and copied resources, then freeze the selected input,
   paired system prefix and complete selected Python/Node harness modules. Fail
   before inference on unknown assets, hash changes, mismatched contracts or an
   incorrectly bound prefix/reference/worldview. Record cutoff and actual
   worldview availability separately; dates before the cutoff are rejected.
2. Acquire an OS-owned run lock and use a single SQLite checkpoint writer.
   Dispatch up to20 sources/50KB per request, preserving full text. An oversized
   single source stands alone. Validate a real seed, then use two workers and
   the frozen shared request pacing/cache configuration.
3. Save each raw response before validation. Recover supported JSON wrappers or
   narrowly diagnosed syntax issues. Join canonical original text using exact
   unique expected numeric IDs; changed/missing echoes never trigger requests.
   Preserve echoes and raw response evidence. Never repair IDs or judgment values.
4. Keep valid rows from partial batches. Complete the full initial pass before
   calling the model for remaining technical failures. Batch only unresolved IDs,
   finish each correction pass before the next, and allow at most three
   corrective requests/source. A crash/resume does not reset the budget or repeat
   a completed source within a pass. Accepted judgments are immutable.
5. Continue untouched sources after request-specific content rejection or
   uncertain delivery, holding affected inputs without replay. Preserve bounded
   proven pre-delivery transport recovery and shared cooldowns. Authentication,
   quota, shared fatal stops or genuine backend-wide errors stop scheduling and
   drain active work. No backend fallback or automatic fatal reset.
6. On resume, accept saved complete responses before scheduling. Claims that
   never created an execution request envelope are safely released. An envelope
   without proven completed output stays held; the runner never assumes it was
   undelivered. This means uncertain completion can require later reconciliation.

Place `stop_after_active.json` in the run directory, or press Ctrl+C, to stop
scheduling and drain active requests. Remove the stop flag before an explicit
resume. Abrupt process loss releases the OS lock; it does not authorize replay
of requests whose delivery is unknown. No daemon or automatic relaunch is added.

## Final output

`REPORT.md` and `summary.json` show accepted counts, kinds/importance, held,
exhausted, untouched and remaining technical failures, cache/token telemetry and
elapsed time. Dollar cost and missing provider usage remain unknown.

`judgments.jsonl`, `judgment_provenance.jsonl`, `high.jsonl`, `pending.jsonl`,
`held.jsonl`, `exhausted.jsonl`, `untouched.jsonl` and `technical.jsonl` preserve
the results and separate remaining work. The audit requires unique IDs, canonical
text, unchanged accepted rows, correction limits and complete source accounting.
The checkpoint is `checkpoint.sqlite3`; request evidence stays under `requests/`.

Terminal exit codes: 0 completed without pending; 2 completed with pending;
3 backend/local failure; 4 stopped after active requests. Preflight integrity or
preparation failures fail before model calls and retain diagnostic evidence.
`status` is read-only and never calls a model. No output is published to MCP.

Earlier historical runners/results remain frozen. This is a processing component,
not a new economic judging prompt, worldview build or measured quality upgrade.

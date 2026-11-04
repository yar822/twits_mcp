# Settings-driven unattended judging v1.2

Use `python -m worldview_judge.job` as the stable entry point. New `prepare`/`run`
jobs resolve the selected instrument's runner from active settings and verify its
path/hash/interface. Existing `resume`/`status` jobs use their frozen protocol and
runtime without reading active settings or importing the current runner.
The workflow's explicit `runner_resource` names its chosen entry in the shared
resource inventory; different instruments can select different versioned entries.

```powershell
.venv\Scripts\python.exe -m worldview_judge.job prepare --run worldview_judge/results/gold/example --instrument gold --sources path/to/selected_sources.jsonl --start-utc 2025-10-20T00:00:00Z --end-exclusive-utc 2026-02-21T00:00:00Z
.venv\Scripts\python.exe -m worldview_judge.job run --run worldview_judge/results/gold/another_job --instrument gold --sources path/to/selected_sources.jsonl --start-utc 2025-10-20T00:00:00Z --end-exclusive-utc 2026-02-21T00:00:00Z
.venv\Scripts\python.exe -m worldview_judge.job resume --run worldview_judge/results/gold/example
.venv\Scripts\python.exe -m worldview_judge.job status --run worldview_judge/results/gold/example
```

`prepare` is offline; `run` prepares and executes an authorized finite job.
`--asset` remains an alias for `--instrument`. The input is preselected JSONL;
the runner does not add keyword retrieval or alter upstream selection.

Actual operational values belong in
`instruments.<instrument>.workflows.worldview_judging.defaults` in active settings.
`--overrides <json>` is explicit, validated and frozen. There are no hidden runner
fallbacks. Missing parameters, unknown parameters or unsupported values fail before
model calls. The selected capability manifest declares supported limits/enums,
not another set of operational defaults.

Settings currently select batch_size20, batch_max_bytes50000, concurrency2,
max_correction_rounds3 and normal_interval_ms1000. Supported concurrency is1..2;
batch size1..20; corrections1..3. Positive batch_max_bytes controls batching;
an oversized single source stands alone without truncation. CLI transport supports
the explicitly configured GLM-5.3 Low / 32768-output profile; unsupported backend,
model, provider, layout or schedule changes fail rather than silently falling back.

The checkpoint reads the job's frozen correction limit; the code's three-attempt
ceiling remains a safety invariant. Exact IDs, immutable accepted judgments,
held uncertain/rejected requests, validated real seed, round barriers, shared
cooldowns and genuine backend-wide stops remain invariant processing rules.

Protocol and summary record applied settings, explicit overrides, selected
resource hashes and settings/instrument revisions. REPORT.md lists applied
parameters and peak dispatched requests. The run's copied settings/runtime
remain authoritative throughout processing and resume; active-file edits affect
new jobs only. A material change to an existing job needs a new audited continuation.

The parent runner v1.1/state v1.0 and every old snapshot remain preserved.
Runner v1.2 lives in unattended_v3.py; checkpoint v1.1 in unattended_state_v2.py.
The shared settings schema v2 adds the optional positive batch_max_bytes field;
old snapshots retain their original resolver. No judge prompt, seven output fields,
importance calibration, worldview, publication or service behavior changes.

For recovery, final exports, stopping, credentials and exit codes, see the
[original operating guide](light_unattended_workflow_v1.md). No polling, daemon,
scheduled task or automatic relaunch is required or created.

# Background recovery v1

Use this runner with a new frozen Background v6.2.5 selection. It uses the configured direct ZCode Python API through shared Relay. The worker ceiling is 10 and Relay owns global admission and pacing. The runner writes a sealed protocol with its client dependencies, transport and recovery policy before processing.

Prepare the workflow snapshot with the requested dates, run candidate preparation and render the selection prompt as usual. Then prepare the recovery runner offline.

```powershell
D:/llm-runtime/python.exe -m worldview_create.background_recovery_v1 prepare --settings-run <run>
```

When inference is authorized, use the same command with `run`. Use `resume` after an interruption. An OS lock excludes concurrent execution. The runner verifies the frozen inputs and retains each request and outcome. An interrupted request without a reconciled delivery result is held.

A completed response goes through local JSON recovery and exact-ID validation. The seed must validate before follower admission. If necessary, the runner corrects the seed's unresolved IDs first. It then finishes the initial follower pass and makes up to three corrective attempts per remaining output-pending ID. Accepted include, exclude and uncertain judgments are preserved. Rate-limited, rejected and uncertain-delivery cases are recorded separately from output corrections.

Under `<run>/background-recovery-v1/`, `attempts/` records local recovery and per-request outcomes. `decisions.jsonl` joins accepted judgments to original source text. `pending.jsonl` records unresolved IDs, reasons and consumed correction attempts. `summary.json` gives final counts and output hashes. The runner does not publish Background snapshots.

The recovery runner is a separate versioned entry point. Existing active settings and completed pilot outputs retain their recorded versions.

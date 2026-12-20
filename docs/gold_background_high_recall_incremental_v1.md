# Gold Background: high-recall candidates and exact reuse

Active candidate preparationv3.5/profileGoldv3.0 selects all configured asset-reference matches AFTER the accepted shared digest/duplicate reader. It adds no economic-word or issuer-name gate. The unchangedv6.2.9 prompt/fullGLM-5.3Low judges materiality and rejects quote boards, forecasts and irrelevant meanings. No shared flags are loosened. Other instruments/workflows retain their selected settings.

Selected Backgroundrunner2.1 freezes active settings, copied resources/runtime, exact originals/eligibility and optional parent-reuse manifest. Compatible complete parents must have the exact rendered prompt, fullmodel/reasoning/backend and original IDs/text/timestamps/permalinks. Their summaries/decision bytes and sealed candidate inputs are validated. Reused include/exclude/uncertain decisions retain reasons, requestIDs and original selection availability; technical unresolved parents are rejected. Current eligibility is applied before reuse. No source missing from the new candidate set is injected. Overlapping parents, changed originals, changed prompt/model or malformed judgments fail before inference.

Each initial run validates a real new seed, then uses shared Relay admission8/cap10. Only new IDs are sent, with numericID+fulltext. LocalJSON recovery and bounded corrections preserve accepted results and unknown-delivery holds. Resume uses original frozen runtime/inputs; do not rebase on new flags. No new service is launched.

Preparation through the selected active runner (defaults must select this exact module):

```powershell
.\.venv\Scripts\python.exe -m worldview_create.background_job_v21 prepare --run <new-run> --instrument gold --start-utc <UTC-start> --end-exclusive-utc <UTC-end> --reuse-manifest <sealed-parent-manifest.json>
.\.venv\Scripts\python.exe -m worldview_create.background_job_v21 run --run <new-run>
```

A reuse manifest uses schema background-exact-judgment-reuse-v1 and parents entries with project-relative run, relative summary, summary_sha256. Older accepted artifacts remain immutable. Omit reuse_manifest for a fresh authorized run. Snapshot creation does not itself authorize inference.

Completed decisions are written to root and consolidated/. Each reused row adds reused_from audit provenance. The summary distinguishes reused_count/newly_judged_count and records candidate_preparation, runner pipelineversion and the new settings revision. accepted_background.json is an unpublished descriptor, not a publication command.

## Adding to the saved Background

Do not append to the currently published JSONL or overwrite its hashes. Build the new consolidated candidate universe and decision file, validate current originals and exact reused judgments, then publish as a new immutablev4revision. Source publication dates and original judgment timestamps remain separate from the new dataset publication/build time. Reuse does not claim contemporaneous availability of retrospective classifications.

A separate v2 publisher preserves lineage and uses the actual runner pipeline tag; the original publisher remains unchanged for audit/legacy runs.

```powershell
.\.venv\Scripts\python.exe -m twits_mcp.background_promotion_v2 validate --run <completed-new-run> --revision <new-v4-revision>
.\.venv\Scripts\python.exe -m twits_mcp.background_promotion_v2 identity
.\.venv\Scripts\python.exe -m twits_mcp.background_promotion_v2 publish --run <completed-new-run> --revision <new-v4-revision> --expected-index-sha256 <current-index-hash> --reason <publication-reason>
```

Validate performs no publication. Publish is a separate authorized operation and atomically switches the existing registry, preserving prior descriptors and append-only journal. Existing MCPv4 reader hot-loads the new pointer; a service restart is unnecessary for data-only publication. This workflow does not modify built worldviews or already completed headline judgments.

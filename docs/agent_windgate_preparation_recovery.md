# Wind Gate GLM preparation recovery

Discovery and binding preparation now resolve the explicit GLM configuration
through workflow_selection_v2. Legacy bindings/selection remain unchanged.
This repairs the exact pre-selection Unknown workflow configuration failure.

Read-only plan:

```powershell
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs --registry research/external_jobs preparation-recovery-plan --request-id <id>
```

Save an action containing exactly version=external-preparation-recovery-v1,
request_id and the returned plan_sha256, then run:

```powershell
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs --registry research/external_jobs preparation-recovery-apply --request-id <id> --action-request <action.json>
```

This is local preparation only. It never grants inference authorization. The
original request and failed receipt stay intact. The prepared child has the same
request identity; a sealed link integrates status/outputs/act and exposes
preparation_recovery provenance. Reapplying is idempotent. Nonmatching failures,
previous run/action/delivery evidence, changed source hashes and chained links
fail closed. Partial recovery preparation is retained, never blindly replayed.

Agent Windgate's week_worker acknowledges only this verified prepared recovery,
retains its failed coordinator row in a sealed audit table, and then uses the
normal execution path under existing operator inference authorization. No budget
reset, accepted-judgment replacement, default promotion or publication occurs.
No MCP restart needed for this standalone interface.

Evidence: research/mcp_checks/preparation_recovery_20261207_v1/REPORT.md.

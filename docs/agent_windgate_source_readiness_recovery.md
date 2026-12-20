# Source-readiness preparation recovery v1

The standalone `twits_mcp.external_readiness_recovery_v1` extension handles a
specific pre-execution Gold GLM headline failure: a nonempty selection was
prepared, then the Background-observation reader reported `Source download
incomplete`. It preserves the original failed entry and prepares an additive
child under the same request ID and SHA. No inference, downloads, filtering,
publication, default changes or service actions occur in this extension.

Planning requires the exact retained failure, valid snapshot/source hashes and
no protocol, checkpoint, action or execution evidence. The current shared reader
must be ready and return the original eligibility provenance. Preparation uses
the normal unchanged boundary in private function namespaces: only the target
entry is redirected; accepted Background/worldview dependencies still resolve in
the original registry. No global routing is patched.

The child must be cleanly prepared with no actions/unknown deliveries. Original
selected sources and filter provenance must match byte for byte before an atomic,
sealed link makes normal `status`, `outputs` and `act` use the child. Frozen
reads do not consult subsequent live download fences. Existing requests and
failed artifacts remain unchanged. A failed/interrupted child is retained; the
extension does not automatically reprepare it or chain another recovery.

Example workflow from this checkout:

```powershell
$id = 'gold-jun20-reuse-online-v1-headlines-af7c116caa97f7697cfa'
.venv/Scripts/python.exe -B -m twits_mcp.external_readiness_recovery_v1 plan --request-id $id --output research/mcp_checks/source_readiness_recovery_20261211_v1/production_plan.json
.venv/Scripts/python.exe -B -m twits_mcp.external_readiness_recovery_v1 apply --plan research/mcp_checks/source_readiness_recovery_20261211_v1/production_plan.json
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs status --request-id $id
```

This exact case is already recovered and processed: four accepted judgments.
Repeating apply reopens the existing link; it does not launch a new preparation
or model call. Use a new reviewed plan for a different eligible failed request.
Other errors, unknown deliveries, changed eligibility/configuration, empty
selections and jobs with execution evidence remain held under their own recovery
contracts. Models, reasoning, batch20 and consumed budgets are unchanged.

Wind Gate retains its failed coordinator row separately. Stop that worker while
idle before acknowledging the sealed preparation with its guarded
`wind_gate.preparation_adoption_v2` command, then start it normally. That command
does not manage services and refuses a handoff while the worker's lifetime lock
is held. No MCP restart is needed for this standalone interface.

Evidence: [verification](../research/mcp_checks/source_readiness_recovery_20261211_v1/isolated_verification.json),
[plan](../research/mcp_checks/source_readiness_recovery_20261211_v1/production_plan.json),
[initial prepared status](../research/mcp_checks/source_readiness_recovery_20261211_v1/production_prepared.json).
The versioned component and each copied preparation boundary are sealed; future
changes need another version rather than editing this activated component.

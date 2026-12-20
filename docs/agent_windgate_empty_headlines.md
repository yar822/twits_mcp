# Verified empty headline selections

Zero selected headlines is successful only when the input, shared-reader result,
frozen settings and exact routing rules have been verified. A missing file,
unready/incomplete filtering, malformed input, missing worldview, routing failure,
unknown flag or unexpected dispatch never becomes an empty success.

This adds a versioned **preparation component**, `verified-empty-preparation-v1`,
and local completion extension `external-empty-headline-v1`. Frozen v2.18,
existing requests, recipes, active defaults, model/reasoning choices and Relay
are unchanged. There is no new HTTP service and no MCP restart is needed.

## New jobs: explicit normal empty-result preparation

Discover the component with the existing standalone CLI:

```powershell
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs discover --configuration windgate-gold-glm-v1
```

Read `result.preparations["verified-empty-preparation-v1"]`. Add its version and
exact SHA256 to a **new** normal `worldview_judging` / `windgate-gold-glm-v1`
request:

```json
"preparation": {
  "version": "verified-empty-preparation-v1",
  "sha256": "<discovered component SHA256>"
}
```

Use the existing `prepare --request ...` command. The new field participates in
the stable request identity. Configuration and complete resource maps remain
those of the existing GLM recipe; no setting is promoted or merged from defaults.
A component hash mismatch fails before preparation. Requests without this field
retain their old behavior, including the legacy error on an empty selection.
Do not add this field to an already submitted request: use the completion
extension below for that original identity.

The component reuses the selected v2.18 preparer, shared `load_messages` reader,
normalization, literal worldview/direct-asset matcher and mandatory settings
snapshot. A nonempty preparation delegates unchanged to its frozen runner.
Only v2.18's exact declared empty stop may enter the independently verified
empty-result branch. It validates all remaining worldview/reference/prefix,
model/configuration and routing bindings, rather than treating an exception as
proof of zero work. Truly empty input still requires an existing hash-bound
input file and a successful shared-reader readiness check.

The verified empty branch finishes during preparation, with **no execute/resume
action, model call, inference authorization or budget consumption**. Its durable
local receipt is committed automatically under action ID
`verified-empty-preparation-v1`. Repeating prepare after an interruption finishes
the same local action without re-preparing or changing its authorization clock.
The internal `prepared_empty` receipt is distinct from an executable model plan;
public status becomes `completed` only after the final empty-output receipt.

No protocol/checkpoint is invented for a selection that stopped before one
existed. The new preparation component, proof and completion adapter are copied
and hash-bound separately. The legacy preparer's diagnostic remains preserved
as forensic evidence; effective completion clears the public preparation error.

## Existing failed request: read-only plan and local apply

Exact production case:

```text
gold-jun20-reuse-online-v1-headlines-e8cd928a8392ec40c67f
[2026-12-02T03:00:00Z, 2026-12-02T04:00:00Z)
13 raw inputs; 13 retained by shared filtering; 0 worldview/direct-Gold matches
```

The saved root receipt is `preparation_failed`. There is a settings snapshot,
original input, successful shared-reader provenance and per-source routing
audit, but **no protocol, runtime, checkpoint or model dispatch**. These absences
are verified, not repaired by manufacturing a protocol or replaying preparation.

```powershell
$id = 'gold-jun20-reuse-online-v1-headlines-e8cd928a8392ec40c67f'
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs --registry research/external_jobs empty-headline-plan --request-id $id
```

Operation `empty_headline_plan` returns the exact request/plan hashes, original
state, selected/applied configuration identities, frozen input/filter inventory,
worldview/reference/prompt/routing identities, effective settings, raw and
selected counts, zero model calls and evidence hashes. The verifier checks:

- standard settings snapshot seals and the immutable named recipe's original
  configuration commitment, without reading active defaults;
- original/effective request equivalence except the documented run-local resource
  projection, exact scope/cutoff and input file hashes;
- saved reader code, accepted policy/build, complete source IDs/text hashes,
  explicit keep/exclude flags, counts, inventory seal and exclusions. No new
  eligibility filter or live reclassification is performed;
- frozen worldview, canonical reference prefix, judge/validator bundle and
  original routing implementation, replaying the same literal matcher against
  the retained sources. The saved per-source audit must match;
- the exact known empty preparation failure, its phase and absence of processing
  state, execution intents, protected-stop diagnostics or possible deliveries.

If evidence is insufficient, mismatched or not empty, the operation fails closed.
An old zero-retained filter stop can be audited without a nonexistent later-stage
routing file; all frozen routing resources must still validate. No missing
readiness or input evidence is filled from current SQL/defaults.

After separately authorizing production local apply, prepare this JSON with a
fresh plan hash and a stable action ID:

```json
{
  "schema_version": "external-job-v1",
  "recovery_version": "external-empty-headline-v1",
  "action_id": "gold-dec02-0300-local-empty-v1-01",
  "request_sha256": "66065f4066c215cf262587bac8c62055c29a4082d8a1d96919ded1711aa25474",
  "plan_sha256": "<fresh plan_sha256>",
  "authorization": {
    "inference": false,
    "authorized_by": "<local apply authorization reference>",
    "authorized_at_utc": "<actual UTC authorization time>"
  }
}
```

```powershell
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs --registry research/external_jobs empty-headline-apply --request-id $id --action-request C:/jobs/local-empty-authorized.json
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs --registry research/external_jobs outputs --request-id $id
```

There is no inference flag; `inference:true` is rejected. Apply locks the original
boundary/processing/runner owners, checks exact plan/request CAS, persists intent,
copies the verifier/adapter and writes only a new immutable namespace inside the
original run:

```text
external-empty-headline-v1/<sha256(action_id)>/
  adapter.py, verifier.py, plan.json, intent.json
  judgments.jsonl, judgment_provenance.jsonl
  FINAL_AUDIT.json, summary.json, receipt.json
```

Both JSONL files contain **zero bytes** (SHA256
`e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`).
No unrelated/excluded rows are created for the 13 unselected sources. The final
sealed receipt activates the result; intermediate files never count as outputs.
Repeated apply returns the same receipt. Same-action recovery can finish after
an interruption using the copied code, while stale/tampered evidence and live
owners reject it. Final commit availability is recorded when the receipt is
actually committed, including after a crash, never backdated to preparation or
the source window. Original failure receipts/files remain unchanged.

## Effective status and downstream compatibility

Standard `status` and `outputs` expose the normal two hash-bound artifact kinds
`accepted_judgments` and `judgment_provenance`, with absolute contained paths,
actual availability, original request/configuration and frozen model/worldview
identities. Example effective result (abbreviated):

```json
{
  "state": "completed",
  "computation_complete": true,
  "counts": {
    "raw_input_count": 13,
    "filter_eligible": 13,
    "eligible": 0,
    "accepted": 0,
    "unresolved": 0,
    "new_model_calls": 0
  },
  "coverage": {
    "complete": true,
    "completeness": "local_inputs_only_not_telegram_collection"
  },
  "empty_completion": {
    "explanation": "no eligible headlines",
    "forensic": {"state": "preparation_failed"}
  }
}
```

The selected primary remains GLM-5.3 Low, backup off. The original published
worldview provenance is returned unchanged in `execution_plan.worldview_source`;
the actual execution transport is null because no inference was executed.
The receipt/summary retain scope, input/routing identities and settings. Empty
local coverage never establishes Telegram collection or upstream completeness.
Publication remains `not_requested_by_interface`.

Read-only inspection of Wind Gate's current `twits_adapter_v2` confirms its output
verifier/parser accepts both empty JSONL artifacts, provided completion, model,
published-worldview, configuration, containment, hashes and availability pass.
An isolated exact-case test runs that unchanged verifier successfully. No output
format change is required for adopting this existing failed request's revision.

For **future** jobs, Wind Gate's current strict request allowlist rejects the new
`preparation` field. Its separate integration change must allow/validate that
optional version/hash, attach it from discovery before freezing new requests,
and preserve it in request identity/cache bindings. Existing failed requests
must keep their original payload and use local apply; do not replace/reprepare
the hour or skip a hole. Live coordinator adoption/availability checks remain
Wind Gate's responsibility. This task does not edit that project or agent-loop.

## Tests and limitations

The shared schema adds `empty_preparation`, `empty_headline_plan`,
`empty_headline_action`, `empty_headline_receipt` and the job's `empty_completion`.
The portable fixture is `tests/fixtures/external_jobs_v1/empty_headlines_v1.json`.
Bounded delivery-disabled tests cover truly empty verified input, nonempty zero
matches, matches that must not become empty, missing/unready/corrupt evidence,
new preparation and interrupted preparation, old failure preservation, CAS/locks,
duplicate/crashed apply, non-backdated availability, schemas, compatibility and
the exact production snapshot applied only in an isolated clone.

Scope is deliberately narrow: GLM Wind Gate profile and frozen preparer v2.18,
one committed empty revision per job, no inference/transport/correction budget
extension, no reconciliation of unknown delivery, no publication/promotion or
service management. Dependency/configuration mismatches require explicit new
support, not a fallback. Production apply and live Wind Gate verification are
separate from this implementation handoff.

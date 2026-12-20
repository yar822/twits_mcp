# Standalone Background recovery for agent-windgate

Extension `external-background-recovery-v1` adds two finite commands to
`external-job-v1`. Existing prepare/act/resume requests, recipe identities,
economic prompts and frozen runners remain unchanged. It supports the selected
`background-runner-v2.0-selected-frozen` with the frozen `python_api` transport.
It neither publishes outputs nor changes approval, configuration or Relay.

## Read-only plan

From `D:/PY/202607_algo_mcp/twits_mcp`:

```powershell
$id = 'gold-jun20-online-v2-background-520793cb8c5cab1efcf4'
.venv/Scripts/python.exe -m twits_mcp.external_jobs --registry research/external_jobs recovery-plan --request-id $id
.venv/Scripts/python.exe -m twits_mcp.external_jobs --registry research/external_jobs status --request-id $id
```

`recovery-plan` returns operation `recovery_plan`, extension version, exact
request/parent protocol/plan/adapter hashes, source IDs/text hashes, per-task
original/latest execution request identities, evidence-file hashes, consumed
connections, reserved connections, remaining original connection/correction
allowances, proposed additional allowances, blockers and next allowed action.
`plan_sha256` commits the full internal plan, including frozen accepted rows and
request messages omitted from the public response. It is an opaque CAS identity;
do not recompute it from the abbreviated public response. Replan after any
change. Status includes this recovery progress without the large evidence map.

Classification is independent of the legacy held label:

| Classification | Allowed operation |
|---|---|
| `proven_pre_send` | Bounded authorized retry within remaining or explicitly added allowance |
| `saved_response` | Local exact-ID validation/adoption; no inference |
| `unknown_delivery` | Hold; requires source/request-bound reconciliation evidence |
| `recovery_action_delivery_unknown` | Hold; no dispatch proof, reserve planned allowance |
| `request_rejected` | Hold separately; do not rewrite or repeatedly submit the request |
| `protected_stop` | Preserve stop; block network recovery, allow verified local adoption |

A timeout/retryable flag alone never proves safe delivery. The verifier checks
the original intent/outcome seal, execution spec and request/result hashes,
frozen config/prompt, numeric IDs/full original texts, every child connection,
exact outbound body, complete concatenated audit, safe-pre-send connect-phase
errors and absence of response events/content. Missing/contradictory evidence
stays held; source/hash/model conflicts fail. Local validators must match their
sealed parent versions, otherwise recovery fails closed. No active settings or
current message eligibility is substituted.

## Exact production diagnosis, read only

The requested run contains 1471 frozen candidates, 1431 accepted decisions and
40 unresolved sources. `correction_1_00006` and `correction_1_00007` each cover
20 of those sources. Verified execution IDs are:

```text
d04ab15ee681aaf3340ff65c71102aaf75627da8e2a38f01326980c5314a0989
ef445e5aa7ee334dfb1f768d63194634fb0e1ef816892308be150f9ae2568481
```

All six child failures have `safePreSend:true`, `phase:connect`, and no model
response events/content. Request/result and outbound bodies match their exact
frozen inputs. Both classify `proven_pre_send`. Each has consumed **3 of 3**
original connection attempts. Each has zero submitted corrective attempts and
three remaining corrective submissions per source. A connection attempt and a
completed/submitted correction are separate budgets. Ordinary frozen resume
returns the partial summary, and replaying its saved outcomes retains holds.

The proposed finite recovery is **one additional connection per batch**, at most
two new connections total, GLM-5.3 Low with no backup, through existing shared
Relay admission/pacing and frozen transport. It requires new explicit inference
and additional-allowance authorization. The current task does not grant that
authorization. No production recovery has been performed.

Read-only evidence and a deliberately incomplete authorization template are in
`research/mcp_checks/background_recovery_20261201_v1/`. The captured plan hash
is specific to the adapter/evidence at capture; always obtain a fresh plan.

## Explicit finite action

Build an action JSON using the fresh plan's request/plan hashes and exact
`proposed_additional_connections` map. Example shape (replace placeholders only
after authorization):

```json
{
  "schema_version": "external-job-v1",
  "recovery_version": "external-background-recovery-v1",
  "action_id": "gold-jun20-background-recovery-v1-01",
  "request_sha256": "0333c6c00f54a6405a9382cdedb7296bd542409371c5cb4b86090281fc959325",
  "plan_sha256": "<fresh plan_sha256>",
  "additional_connections": {
    "correction_1_00006": 1,
    "correction_1_00007": 1
  },
  "authorization": {
    "inference": true,
    "authorized_by": "<explicit operator authorization reference>",
    "authorized_at_utc": "<actual authorization UTC timestamp>"
  }
}
```

Only after explicit authorization, the caller runs:

```powershell
.venv/Scripts/python.exe -m twits_mcp.external_jobs --registry research/external_jobs recover --request-id $id --action-request C:/jobs/background-recovery-authorized.json --authorize-inference
```

For a plan containing only `recover_saved_response` tasks (or local completion
finalization), use `inference:false`, `additional_connections:{}` and omit
`--authorize-inference`. Mixed plans may adopt saved responses and perform their
explicitly authorized pre-send tasks in one finite action. A protected backend
stop blocks network work, including untouched recovery tasks.

Each action persists its identity, full plan, adapter/bootstrap hashes and
finite allowance **before** launching. The adapter runs with the original sealed
runtime; requests use the existing durable executor and shared Relay transport.
It acquires the original run's owner lock, preserves settings usage metadata,
reserves intent before each dispatch and never touches original outcomes,
requests, summaries, holds or budgets. Current action results and raw execution
evidence are additional files under the external receipt's extension directory.

Replaying the same returned action returns its saved receipt without dispatch.
Changing its payload is an identity conflict. A crash with no conclusive delivery
record stays held even when dispatch may never have occurred. A fully saved
response left before an outcome write can be adopted in a **new local** action,
bound to that exact source/request evidence. Missing receipts never authorize
resending. Genuine unknown delivery has no generic 'clear hold' or 'force retry'
switch; this version leaves source-bound provider reconciliation to a future
explicitly verified adapter. Never change action IDs to bypass an exhausted
budget. Another failed proven-pre-send attempt increases cumulative connections;
another allowance always requires a fresh plan and explicit authorization.

An action response uses operation `recovery_action`:

```json
{
  "schema_version": "external-job-v1",
  "operation": "recovery_action",
  "result": {
    "action_id": "gold-jun20-background-recovery-v1-01",
    "recovery_version": "external-background-recovery-v1",
    "returncode": 0,
    "finished_at_utc": "<actual completion time>",
    "plan": {
      "original_accepted": 1431,
      "recovered_accepted": 40,
      "unresolved": 0,
      "completion_ready": true,
      "computation_complete": true,
      "next_allowed_action": "none",
      "output": {"kind": "accepted_background", "sha256": "<actual hash>", "available_at_utc": "<actual availability>"}
    }
  }
}
```

This example abbreviates the plan/artifact fields. Exit 0 means the finite
invocation returned, not necessarily complete source coverage. Inspect the
returned plan/status. Contract/integrity errors use the existing error envelope
and exit 3; argparse retains exit 2. A child failure has its return code and
saved logs in the receipt; inspect blockers before taking another action.

## Accepted output and continuing judging

Only complete, verified original-cohort coverage yields an unpublished
`background-job-output-v1` descriptor. New merged decisions preserve every
original accepted row exactly, join recovered decisions to original sources and
retain each execution ID and actual selection availability. The descriptor seals
the original summary/decisions/pending inventory, original runtime/protocol,
prior recovery actions, current plan/action and recovery artifacts. Completion
availability is recorded at actual finalization, never the evidence cutoff or
the old partial-summary time. Partial runs cannot be used as accepted evidence.

```powershell
.venv/Scripts/python.exe -m twits_mcp.external_jobs --registry research/external_jobs outputs --request-id $id
```

After `computation_complete:true`, use the **same original Background request
ID and request hash**, with the newly returned `accepted_background` SHA256, in
the next headline judging preparation's existing `input_bindings.background`.
Keep the exact accepted published worldview pin and Terra Low/backup off from
the main guide. No construction job, promotion or publication is needed.

The machine-readable request/response definitions are in
[`external_jobs_v1.schema.json`](../src/twits_mcp/external_jobs_v1.schema.json),
definitions `background_recovery_action`, `background_recovery_plan`,
`background_recovery_task`, `background_recovery_status`. The
[synthetic wire fixture](../tests/fixtures/external_jobs_v1/background_recovery_v1.json)
contains no usable production authorization. Isolated tests cover frozen partial
resume, two-batch pre-send recovery, exact accepted-row preservation, local saved
responses, unknown/rejected/protected outcomes, budget exhaustion/cumulative
allowances, duplicated actions, interrupted dispatch, hashes and availability.

Limitations: no automatic malformed-output corrective campaigns, provider
reconciliation API, stop clearing, budget reset, service management, publication
or active-default changes. A new compatibility adapter is required for a
different frozen runner/transport/validator family. Standalone CLI activation
uses the updated checkout directly and requires **no MCP restart**.

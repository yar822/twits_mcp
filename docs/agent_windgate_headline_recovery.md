# Durable local headline recovery for agent-windgate

Extension `external-headline-recovery-v1` is an opt-in standalone CLI interface.
It commits an additional immutable result revision without modifying the original
checkpoint, accepted exports, requests, outcomes, frozen runtime or corrections.
It performs **zero model calls** and does not publish, promote settings, clear
stops, operate Relay or manage services. No MCP restart is needed.

## Supported scope and exact case

The initial adapter supports frozen runner
`light-unattended-runner-v2.18-reference-background`, seven-field contract
`light-seven-field-contract-v2.9.1-digest-v3`, GLM-5.3 Low / `python_api`, with
backup disabled. Other runner/model/validator families fail closed.

Request `gold-jun20-reuse-online-v1-headlines-f23929421be2deb56bc1` has 90 sources,
89 accepted judgments and exhausted source 1087635, error `Invalid topic names`,
with all three corrections consumed. The original summary's `completed` means
the computation phases ended; it does not establish full accepted coverage.

The latest owning request token is `f5044249401c4fd3b0b8c476f8a748bf`, execution
ID `7d1e85c2c23f5db30547650eceb88d44fec414bb52870accae453a0aec6fca7e`.
Its complete HTTP 200/end-turn response was available at
`2026-12-01T15:58:33.253903Z`. The exact original hashes are:

| Binding | SHA256 |
|---|---|
| Protocol | `d1c82a6bfc657c94640968978b4f3058f3ee9fbf459542ad968a2c32f5256886` |
| Reference | `a0e401cd35439ead8ebeb17169c7cb993785507bfe2c5a2478872d07e278bf34` |
| Raw response | `ff805e810611fc922c8126d84800df67cd23d0affb170b33429a1c0d90a2f615` |
| Frozen validator | `eed6a811b3991b035f96803fe35cf3ccd1f7cc8883b233d1078658d8758d6fbb` |
| Accepted cohort | `de523c86b9de6f45312324a749ec6c2c18280165b37ba8bf911a94119037b1da` |

The only allowed edit removes literal subtopic `Equity and banking stress` from
`topics`, retaining the already selected unique parent
`Geopolitical escalation and safe-haven flows`. The conditional-threat source,
Medium/positive driver judgment and reason are not reassessed. This is a
technical acceptance repair, not evidence that the economic judgment is correct.

## Read-only plan

```powershell
$id = 'gold-jun20-reuse-online-v1-headlines-f23929421be2deb56bc1'
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs --registry research/external_jobs headline-recovery-plan --request-id $id
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs --registry research/external_jobs status --request-id $id
```

The plan returns operation `headline_recovery_plan`, `new_model_calls:0`, exact
request/protocol/checkpoint/source-inventory/accepted-cohort/reference/validator
and adapter hashes, selected model/prompt identities, owning request/response
bindings, proposed edits, original counts, consumed/remaining corrections,
blockers and `next_allowed_action`. Raw payloads and private retrieval content
remain inside MCP. `plan_sha256` commits additional MCP-owned original rows and
candidate judgments omitted from the public projection: treat it as an opaque
compare-and-swap identity, not a hash of the abbreviated response.

Planning verifies the standard frozen settings/protocol seals and checks:

- the complete frozen source inventory, original accepted judgments/provenance,
  original final integrity audit and cumulative correction accounting;
- the **latest owning attempt** for each candidate, its request/result hashes,
  checkpoint outcome, protocol/token/model/effort, exact weekly prefix, source
  IDs/full texts and outbound request;
- HTTP 200, completed delivery, end-turn metadata and response-finished audit,
  original raw response hash and parsed content;
- exact frozen topic hierarchy and validator bytes. Only an unambiguous literal
  child whose exact parent is already selected may be removed; the entire
  resulting row must pass the frozen contract.

Child-only, ambiguous, invented/case/whitespace labels, duplicate IDs/topics,
remaining contract errors, held/unknown delivery, incomplete output and protected
stops do not become candidates. A conflicting OS owner rejects planning/apply.
The read-only plan never creates lock files or rewrites job state.

## Explicit local apply

Create an action JSON using a fresh plan's request/plan hashes:

```json
{
  "schema_version": "external-job-v1",
  "recovery_version": "external-headline-recovery-v1",
  "action_id": "gold-nov30-local-topic-repair-v1-01",
  "request_sha256": "57a67b016fe24b8b3d3296124f9ff9d2f194a1bf2ec249ad0ca60f5f09003515",
  "plan_sha256": "<fresh plan_sha256>",
  "authorization": {
    "inference": false,
    "authorized_by": "<local apply authorization reference>",
    "authorized_at_utc": "<actual UTC authorization time>"
  }
}
```

After separately authorizing production local apply:

```powershell
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs --registry research/external_jobs headline-recovery-apply --request-id $id --action-request C:/jobs/local-headline-repair.json
```

There is no inference flag; `inference:true` is rejected. This action does not
authorize another corrective request, even when the original budget is exhausted.
Implementation/testing and production activation are separate. The checked-in
synthetic fixture and audit template are not production authorizations.

The adapter acquires the boundary, processing-owner and runner locks, rechecks
the exact plan, and writes under:

```text
<original run>/external-headline-recovery-v1/<sha256(action_id)>/
  adapter.py, repair.py, plan.json, intent.json, commit_clock.json
  judgments.jsonl, judgment_provenance.jsonl, pending.jsonl
  FINAL_AUDIT.json, summary.json, receipt.json
```

Copied adapter/repair bytes and parent dependency identities remain sealed.
All original accepted rows and provenance are reused unchanged. The recovered
item records its original model-response availability, owning request, model,
prompt/runner/validator/reference/worldview identities, exact edit and original
3/3 budget through the sealed plan and provenance. The new final audit validates
the full merged cohort, canonical texts, preserved accepted rows and unchanged
checkpoint/budgets. The original audit is never replaced or relabeled.

Only the final atomic, hash-sealed receipt activates a revision. Partial output
files are not results. A repeated action returns the same receipt; a changed
payload is an identity conflict. After a crash, retry the **same action**: local
work can finish deterministically without any model dispatch. An interrupted
action resumes through its copied adapter/repair after a checkout upgrade; stale
parent evidence still rejects it. A committed revision cannot be recreated with
another action ID. Corrupt code, plan, outputs or original evidence fail closed.

`commit_clock.json` records local validation/acceptance time. The public receipt
and artifact `available_at_utc` record actual final receipt commit time, so a
crash/restart cannot backdate effective availability to the old response or an
earlier uncommitted output. Original accepted items retain their original clocks.

## Public status/output and Wind Gate adoption

Apply returns operation `headline_recovery_action` and a receipt containing:

```json
{
  "recovery_version": "external-headline-recovery-v1",
  "new_model_calls": 0,
  "original_counts": {"total":90,"accepted":89,"unresolved":1},
  "effective_counts": {"total":90,"accepted":90,"unresolved":0},
  "recovered_source_ids": [1087635],
  "computation_complete": true,
  "available_at_utc": "<actual receipt commit time>",
  "outputs": ["<hash-bound accepted_judgments and judgment_provenance artifacts>"],
  "receipt_sha256": "<receipt identity>"
}
```

This example abbreviates the normal receipt fields. Standard `status` and
`outputs` verify the receipt, original checkpoint/evidence and every revision
artifact before exposing effective results:

```powershell
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs --registry research/external_jobs outputs --request-id $id
```

`headline_recovery.forensic` retains the original 89 accepted / one exhausted
status and 3/3 corrections. Effective counts become 90 accepted only after commit.
Before apply, status points to `headline-recovery-plan`; interrupted actions
expose their original action IDs and plan hashes. A plan for a committed revision
returns `next_allowed_action:none` and a compact `committed_revision` identity.
Other holds remain held. Partial repairs never expose a complete accepted output.

Wind Gate should consume the same original request identity and the new artifact
hashes through its existing adapter, enforce containment inside the original run,
and record the recovery receipt/revision and actual availability. It can then
advance the existing accepted frontier. Do not prepare a replacement job, rerun
89 accepted items, resume the original checkpoint to 'install' the revision, or
interpret missing judgments as neutral. Publication/registration remains separate.

## Validation and remaining scope

Schema definitions `headline_recovery_action`, `headline_recovery_plan`,
`headline_recovery_candidate`, `headline_recovery_receipt` and
`headline_recovery_status` are in the shared external-job schema. The portable
wire fixture is `tests/fixtures/external_jobs_v1/headline_recovery_v1.json`.
Tests cover full 89+1 preservation, partial repairs/other holds, exact production
data in an isolated clone, stale/tampered/cross-bound evidence, latest ownership,
protected stops, locks, duplicate actions, crashes at intent/output/receipt,
copied-code resume, schema compatibility and actual availability. All delivery
is disabled; a separate production plan is read only.

This extension implements the immediate durable local-repair stage. The optional
future prevention runner remains separately versioned and unselected: wire the
existing `topic_recovery_v1.correction_feedback` into a new runner, with the exact
validator error, rejected output and allowed literal values for unresolved IDs
only, preserving model, budgets and shared Relay. Do not patch frozen v2.18 or
silently promote that future runner. Wind Gate coordinator/dashboard adoption
belongs to that project and is not modified here.

Other limitations: one committed local revision per job in this extension;
unsupported errors/hierarchies stay unresolved; no provider reconciliation,
semantic remapping, fourth correction, stop clearing, default promotion or
service management. Dependency incompatibility rejects recovery rather than
substituting current code or defaults.

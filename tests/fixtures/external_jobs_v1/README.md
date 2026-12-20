# External job v1 fixture

`wire.json` contains a complete synthetic request and prepare/status/outputs
responses, validated against the shipped JSON Schema. `C:/fixture` is a display
path template, not an installed job or a relocatable frozen run. Hashes of the
headline and accepted judgment files are real; request hashes use the same
canonical JSON algorithm as the CLI. This fixture has no credentials.

`test_external_jobs.py` builds the isolated settings snapshot, stub launcher disk
contract and read-only SQLite checkpoint at a temporary path, then transitions
it from prepared/untouched to completed/accepted. No model or message delivery
is possible. Additional tests use a real shared-loader Background preparation
and the existing read-only publication pool verifier against synthetic data.

Run from the checkout:

```powershell
.venv/Scripts/python.exe -m pytest tests/test_external_jobs.py -q
```

The source/judgment content is synthetic and makes no model-quality claim.

`windgate_chain.json` adds the GLM Low → Sol Medium → Terra Low recipe and
request/output pins. Its resource/configuration hashes are explicitly synthetic;
its artifact hashes and upstream canonical request hashes are real. The adjacent
Background, worldview/reference and manifest files demonstrate unpublished local
output bindings with distinct evidence cutoffs and actual availability times.
`test_external_job_pipeline.py` exercises real preparations, snapshots, shared SQL
eligibility, construction validation and headline routing in a temporary project,
with subprocess/network/message/model delivery disabled.

`published_worldview_pin.json` supplies the exact requested June Gold snapshot
ID/SHA256, original GLM-5.3 Max model identity, canonical reference/manifest hashes
and actual November availability. It demonstrates the alternative published input
without inventing a construction-job pin. The published-input tests use synthetic
sealed acceptance fixtures for isolated rejection/preparation checks and audit the
real snapshot read-only. No approved artifact bytes or approval flags are changed.

`background_recovery_v1.json` adds synthetic read-only recovery-plan and finite
action wire shapes. Its placeholder identities are not production authorizations.
`test_external_background_recovery.py` uses durable isolated execution records
with delivery disabled to verify pre-send proof, saved-response adoption,
preserved decisions, cumulative allowances, crash holds and accepted completion.

`headline_recovery_v1.json` supplies portable headline recovery plan/action wire
shapes, with synthetic request/action identities and no production authority.
`test_external_headline_recovery.py` verifies durable local commit, original
89-row preservation, 3/3 consumed budgets, effective outputs and crash semantics
with network/model/process delivery disabled. The exact production job is also
applied only to a temporary clone; the production plan remains read only.

`empty_headlines_v1.json` demonstrates the versioned plan/local action for a
verified empty selection. Raw input count (13) is separate from zero routed
eligibility/acceptance/unresolved counts. Wire identities are illustrative, not
production apply authority. Tests use actual shared-reader readiness/flags on
temporary SQL, valid empty JSONL artifacts, and an isolated copy of the exact
failed production request. No model or service delivery is permitted.

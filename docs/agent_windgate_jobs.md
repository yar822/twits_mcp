# Same-machine jobs for agent-windgate

Contract `external-job-v1` is implemented by `python -m twits_mcp.external_jobs`.
Run it from the twits_mcp checkout using this project's Python environment.
agent-windgate invokes a subprocess with an argument array and reads JSON; it
does not copy economic logic, import runner/runtime modules, query eligibility
SQL itself, or operate Relay. There is no new HTTP service.

## Weekly evidence export

`python -m twits_mcp.weekly_wind_export --request -` prepares one asset-week
from an explicit `windgate-weekly-export-request-v1` JSON request on stdin.
`--dry-run` checks the same source policy and cutoff without writing a packet.
The finite CLI shares the owner-side worldview, Background, and Judge readers
and does not call Telegram, inference or publication tools. A `waiting_evidence`
receipt identifies a missing compatible worldview or coverage interval.

The request binds the exact weekly wire recipe and the per-series source policy
hash. The owner chooses a pre-cutoff available worldview in that family and, for
the judged-headline workflows, one compatible registered publication that covers
the entire requested week. MOEX selects the newest eligible worldview in that
bound Judge series. Each selected headline retains its original grading
worldview. Gold v23 runs its hash-matched historical keyword
matcher on eligible originals from the covered archive and combines those with
accepted Background. The exported worldview projection excludes private rules.

The packet is committed once to
`research/windgate_weekly_exports/v1/<series>/<week>.json` with its canonical
SHA-256. A repeated matching request returns the preserved packet's identity.
The six three-agent workflows and their scheduler remain owned by Wind Gate.

## Weekly evidence preparation

Run the finite owner command from this checkout. Send the **same request** from
the Monday trigger and the manual button. The caller can run one subprocess per
asset and poll each subprocess's job independently.

```powershell
.venv/Scripts/python.exe -m twits_mcp.weekly_wind_preparation prepare --request - --collect
.venv/Scripts/python.exe -m twits_mcp.weekly_wind_preparation status --job-id <job_id>
.venv/Scripts/python.exe -m twits_mcp.weekly_wind_preparation outputs --job-id <job_id>
```

`prepare` takes the existing export request as UTF-8 JSON on stdin (`--request -`)
or from a file. Here is the full December 14 Gold request. For the other assets,
copy the exact series, wire recipe hash and policy from the [bound roster](../config/windgate_weekly_preparation_v1.json).
The wire `asset` is `usdrub` for the MCP instrument key `si`.

```json
{
  "schema": "windgate-weekly-export-request-v1",
  "series": "gold-v23",
  "week": "2026-12-14",
  "asset": "gold",
  "cutoff_utc": "2026-12-13T21:00:00Z",
  "local_cutoff": "2026-12-14T00:00:00+03:00",
  "recipe_sha256": "ff86c8a7afdd4b6042c6a5d29fe6b98279e67efc4f55725fddfe86bbfd722303",
  "source_policy_sha256": "d92b0d2f596e0e2f70b3c85d6e7bbbf3e7c7784b287786f2d76f7cc442640252",
  "policy": {
    "asset": "gold",
    "worldview_family": "light-worldview-v2.5.15",
    "recent": "worldview-keywords-and-background",
    "background_version": "v4"
  }
}
```

The `job_id` is the canonical SHA-256 of this object. Normalize the cutoff to
UTC with `Z` and the local cutoff to the ISO form shown above before hashing.
Canonical JSON uses UTF-8, sorted keys, compact separators and unescaped Unicode.
Source policy uses the same canonical hash. Trigger, inference authorization,
collection permission and resume identity are command options outside the job ID.
Receipts live in `research/windgate_weekly_preparation/v1/<job_id>/`.

For a preview, add `evidence_cutoff_utc` strictly inside the week preceding
the Monday forecast. The original `cutoff_utc` and `local_cutoff` remain the
forecast start. The earlier cutoff enters the canonical job hash. Preview
packets are stored under the preview job ID and bind the actual end of the
news window. The full-week request keeps its original identity.

`--collect` requests only missing ranges from the already-running local MCP
`get_messages` with `filtered=true`. Each returned range is checked again against
the owner archive. Without the flag, `prepare` uses cached data and may prepare
local child plans. `status` and `outputs` perform verified local reads. Invoke
`prepare` again on `waiting_evidence` after the cutoff or after coverage changes.

For `btc-worldv71-v1`, `mx-judge14-v1`, and `usdrub-sol-hm-v1`, `prepare`
extends each cumulative Judge Background through the **start** of the headline
week. It reuses the accepted prefix and prepares only the uncovered
half-open interval. Its [Background bindings](../config/windgate_weekly_background_v1.json)
pin BTC MarketFeed, both MOEX sources, and both USD/RUB sources, including the
December 14 staged runs. Future USD/RUB deltas use the bound typed retrieval and
the existing move-and-driver classifier. Its included decisions must carry
valid evidence labels. A label that needs source review holds that stage.

Each accepted extension records the source coverage, classifier, exact
originals, decisions, parent hash, and actual availability. The next week
reuses that per-source frontier. Concurrent requests share the same child and
delivery history, and a pending interval keeps its original retry budgets.
An empty verified delta can complete locally without inference authorization.
For BTC and MOEX, the weekly native Judge snapshot and the packet bind the same
Background descriptors. USD/RUB uses its extension for the separate Judge
context while the packet retains its worldview-anchored Background window.
The local extensions are used directly by the weekly workflow. A separately
published extension still requires the approved active Judge binding, and any
other Judge configuration change requires an explicit version decision.

Model work requires both `--authorize-inference` and `--authorization PATH`.
`PATH` is a JSON file with exactly `inference: true`, nonempty `authorized_by`,
and `authorized_at_utc` ending in `Z`. Authorization must cover the selected
upstream Background or Judge model. Keep the existing separate authorization
for the three weekly agents. With an already attempted child, review status and
add `--resume-id <new-action-id>` for an authorized resume. Action IDs use
1–128 ASCII characters from letters, digits, `_`, `-`, `.`, and `:`, beginning
with a letter or digit. Existing claims, native receipts, technical corrections
and uncertain deliveries remain in the child's durable checkpoint. Terminal
holds require owner-side reconciliation. A caller timeout can leave the child
running, so poll status after a timeout before issuing any new action.

Every command writes one JSON envelope to stdout. Exit `0` includes expected
waits. Exit `3` returns `{"schema_version":"windgate-weekly-preparation-v1",
"operation":"<command>","result":{"state":"error","detail":"<message>"}}`.
Argument syntax errors use argparse exit `2`.

| Field | Type and meaning |
| --- | --- |
| `schema_version`, `operation` | `windgate-weekly-preparation-v1` and `prepare`, `status`, or `outputs` |
| `result.job_id`, `result.request` | Stable lowercase-hex SHA-256 and the canonical request |
| `result.state`, `result.stage`, `result.detail` | State, stage name and nullable diagnostic. States are `queued`, `busy`, `checking`, `preparing`, `awaiting_inference`, `processing`, `validating`, `waiting_evidence`, `version_decision_required`, `held`, and `ready` |
| `result.collections` | Collection receipts with channel, exact interval, intent time and state. Returned receipts include actual observation time, MCP coverage and filter binding |
| `result.children` | Stage, child kind, plan and protocol SHA-256, runner, effective settings, checkpoint counts, unresolved Judge rows and unreconciled deliveries. A reused staged run includes `staged_run` |
| `result.inference_actions` | Stage, action ID, authorization, protocol hash, start and nullable outcome. A returned outcome includes `returncode` and `finished_at_utc`. Verified empty work uses `verify-empty` and may have null authorization |
| `result.packet_path`, `result.packet_sha256`, `result.prepared_at_utc` | Null before `ready`. At `ready`, the absolute canonical export path, canonical packet SHA-256 and actual completion time |
| `result.evidence` | Present only on `outputs`. Null while pending, otherwise the exact `{ "packet": { ... }, "sha256": "..." }` export envelope |

`ready` supplies the complete evidence for the weekly agents. The packet preserves
the cutoff even if preparation finishes later. Gold uses its v23 raw keyword
matcher and fills only uncovered v4 Background intervals with the bound local
Gold classifier. Brent and Nasdaq-100 reuse matching saved Judge coverage and
judge the missing interval with their selected asset prompt, retrieval and
cumulative Background. USD/RUB tracks the saved Judge coverage per source.
BTC and MOEX use the separately selected prospective recipes and retain their
archive bindings for saved results. Local evidence output uses the export path above and
does not register or publish Judge, Background or worldview datasets. The caller
uses the existing packet validator and retains ownership of scheduling and the
Long, Short and Reconciler runs. No MCP reload is needed for the owner CLI.

[December 14 readiness and version decisions](weekly_wind_readiness_20261214.md)

### Weekly Gold Background recovery

The existing Gold `prepare` call runs the frozen Background classifier with
GLM-5.3 Low, batch size 20, and the same three connection attempts per request
and three corrective submissions per unresolved source. The transport retries
proven pre-send connect failures through Relay. A completed response goes
through the local JSON repair and existing ID/reason/decision validator before
any GLM correction is considered.

`weekly-gold-background-recovery-v1` checks terminal unknown deliveries when
`prepare` advances the existing job, including calls without inference
authorization. It searches the child's receipts and other Weekly Gold
Background receipts for the exact frozen request. It checks the original IDs,
texts, model, prompt, outbound body, response stream and validator. It can
follow saved corrections whose inputs bind the exact unresolved subset. A
batch with no matching complete, validated response remains Held. The original
run and its accepted decisions remain intact. The recovery descriptor links the
saved receipts and records actual completion separately from the weekly cutoff.

`children[].background_recovery` reports the original accepted, recovered and
pending counts. Each batch reports its request ID, transport classification and
phase, connection count and limit, sanitized error summary, and any hold reason.
The receipt references are retained in the local recovery audit. `status` and
`outputs` read saved progress. `prepare` performs recovery only while a packet
still needs to be sealed. The finite CLI uses the checkout on its next invocation.

### Partial headline packets

Pass `--allow-partial` to `prepare`, `status`, and `outputs` to opt in. The
canonical request and job ID are identical. A settled headline Judge with
audited accepted decisions and terminal gaps may return `partial_ready`.
The partial envelope has its own immutable file and hash.
`proofs.recent.complete` is false, and `proofs.recent.headline_coverage`
identifies the accepted, expected, unresolved and selected counts with the
unresolved original IDs, sources and publication times. Worldview, Background
and original-source coverage still have to pass. The usual grade filter
applies to accepted decisions only.

Before the first partial seal, an active primary or backup delivery, queued
backup, or protected stop keeps the job waiting or held. Recovery can still
complete the job at the same cutoff. Once all required decisions are accepted, a later
`prepare` returns the complete packet as `ready`. The usual outputs route
prefers it and the original partial file remains sealed for audit. Callers
that omit the flag continue to receive complete packets only.

### Sonnet 5.5 Low for GLM request rejections

New GLM Judge preparations can seal `headline-judge-execution-sonnet-1301-v1`
for the native and forward runners. Set `enabled` to `true` in the owner
[activation file](../config/judge_sonnet_1301_v1.json) after approving use of the
Claude subscription for Judge backup. The next `external_jobs prepare` or
Weekly Wind Gate `prepare` for a new Judge child seals the configured policy.
For a directly prepared Judge run, run
`python -m worldview_judge.judge_execution_v1 --run RUN` before the first
execution, then use the regular Judge resume command. The finite preparation
commands read the activation file on each invocation.

A confirmed primary HTTP 400 with provider code 1301 queues one
`claude-sonnet-5-5` Low request through shared Relay. The backup uses the saved
system and user messages byte for byte. GLM neither retries the rejected batch
nor waits for Sonnet to finish before proceeding with other batches. The
durable backup ID references the primary request and receipt. After a restart,
the worker reconciles recorded delivery. An unresolved backup stays held.
Relay retains its protected stops and account limits.

Weekly `status` exposes the `sonnet_backup` object on the Judge child.
`external_jobs status` exposes the same object on the job. It reports affected,
recovered and unresolved headline counts, plus the number of batches in each
state. The sealed mixed result contains one provenance record per accepted
headline. Weekly preparation seals the canonical evidence packet once every
required judgment is accepted. A caller can opt in to an independently sealed
partial packet when the unresolved cases are terminal.

The December 21 Brent preview has a separately sealed recovery plan. Its
original evidence cutoff is December 19 at 00:47 Istanbul. The plan retains
114 accepted GLM judgments and binds the 20 rejected headlines to one Sonnet
request. Run `python -m worldview_judge.brent_preview_sonnet_recovery_v1
execute --entry ENTRY --authorize-inference --authorization APPROVAL_REFERENCE`
only after explicit approval of that plan. A complete recovery seals the preview
packet with the original cutoff.

## Wind Gate Gold configuration and immutable input chain

The opt-in configuration `windgate-gold-v1` supports the complete finite chain:

| Stage | Explicit model | Selected runner |
|---|---|---|
| Background | ZCode CLI / GLM-5.3 Low | `background-runner-v2.0-selected-frozen` |
| Construction | Codex CLI / gpt-6.1-sol Medium | `worldview-construction-runner-v1.15-bound-inputs-sol` |
| Headline judging | Codex CLI / gpt-6.1-terra Low | `light-unattended-runner-v2.17-bound-inputs` |

```powershell
.venv/Scripts/python.exe -m twits_mcp.external_jobs discover --configuration windgate-gold-v1
```

This selects [a separate configuration](../config/workflow_configurations/windgate_gold_v1.json),
not an active-settings promotion. Existing defaults and frozen jobs retain their
original choices. The economic prompts remain Background v6.2.9, construction
v2.5.13 and judge v2.9.16. Backup is **disabled**; neither Sol construction nor
Terra judging can silently substitute another model. Construction uses the
native CLI's existing 32,768 output allowance and an explicit Medium flag.
Headline demand limits inherit active settings (currently 8/10); shared Relay
still owns admission and provider/account pacing.

For each new request, add `"configuration_id": "windgate-gold-v1"`, and use
the configuration hash and complete workflow resource map from that discovery.
Requests without this field retain the original active-settings behavior,
including preparation-only Background support where no runner is selected.
The selected recipe and dependencies are hash-pinned; mismatch fails rather
than merging newer defaults. New bound jobs must use one registry **inside this
checkout**, for example `research/external_jobs`, because existing resource
contracts use repository-relative immutable references.

Prepare Background with explicit scope/cutoff and the usual resource map. Its
`execute` and `resume` actions use the same request-bound authorization object,
inference flag and durable action identities described below. Preparation
selects the current shared-loader candidate and prompt preparers, then freezes
the selection, source dependencies, transport and recovery policy. Execution
uses the run's isolated bootstrap and existing Relay-backed durable executor,
exact-ID local JSON recovery, validated seed gate and three corrective attempts
per technically unresolved source. Request-specific rejections/unknown holds
remain separate; untouched sources may supply a new seed. Authentication/quota
stops, unknown delivery, consumed correction reservations, original start time
and every attempt survive resume. There is no automatic replay of interrupted
intents. `status` includes completed request outcomes and in-flight intents.

A complete Background result returns an `accepted_background` artifact: a local,
unpublished descriptor sealing decisions, scope, model identity, per-source
selection availability and actual completion availability. It has no publication
timestamp. Source IDs/texts must still match the exact frozen candidate inventory.
Incomplete runs expose pending/held data and cannot be bound as accepted evidence.

For construction, add an explicit `input_bindings.background` pin:

```json
{
  "request_id": "gold-background-closed-window-v1",
  "request_sha256": "<Background request hash>",
  "outputs": {"accepted_background": "<accepted_background artifact SHA256>"}
}
```

The Background scope must cover the configured construction lookback through
the exclusive worldview evidence cutoff. The constructor continues to use only
pre-cutoff `include`/`uncertain` evidence through the shared loader and freezes
the resulting inventory. Original selection availability is retained separately
from evidence publication time. Construction still requires source/retrieval
review, refinement and exact final acceptance; this interface does not fabricate
those reviews or auto-accept the model's output.

Accepted construction now returns three immutable artifact kinds:
`accepted_worldview`, `accepted_reference`, `accepted_reference_manifest`.
For judging, supply both an accepted Background pin (for cumulative weekly
context) and `input_bindings.worldview`:

```json
{
  "request_id": "gold-sol-construction-v1",
  "request_sha256": "<construction request hash>",
  "outputs": {
    "accepted_worldview": "<worldview SHA256>",
    "accepted_reference": "<reference SHA256>",
    "accepted_reference_manifest": "<reference manifest SHA256>"
  }
}
```

Keep `input_bindings.sources` for the headline JSONL and `resources` for the
selected recipe. The exact accepted reference must match the canonical reference
of that worldview; its manifest must match the accepted review/diagnostics and
artifact hashes. The preparation layer renders the **selected judge prompt**
with that unchanged reference and creates a run-local bundle pin. It does not
reuse a prefix belonging to another worldview or rewrite evidence. The headline
evidence cutoff must match the bound worldview and must not follow the headline
start. Background coverage is checked by the existing weekly context builder;
its actual availability is recorded separately from `background_published_at_utc`,
which is null for an unpublished local output.

Construction-job pins must be complete, same-instrument outputs from this registry
with the exact request/output hashes and recipe model identities. Published
worldviews have the separate verified option below. There is no
"latest output" lookup. Selected input bytes, their original paths and the
complete effective configuration are sealed before processing. The response's
`configuration_sha256` identifies the requested selectable configuration;
`applied_configuration_sha256` identifies its frozen run-local input binding.
`configuration_id` distinguishes opt-in selection from the active-settings path.
`effective_request.json` and `selected_configuration.json` are receipt-pinned
audit records, never active settings or mutable runtime overrides. New runners
continue to use standard workflow settings snapshots and usage recording.

The chain can consume accepted local outputs without publishing them. Existing
publication/registration remains a separate authorized operation; in particular,
the new local Background descriptor is an input contract, not an MCP Background
publication descriptor or an automatic call to the older publisher. A future
public export must pass that publication workflow's own layout/review checks.

This remains a finite cached-data pipeline, not a downloader or streaming
service. Online callers must compare each recorded `available_at_utc` with their
actual decision time; a historical evidence cutoff never establishes historical
availability. Settings or output binding changes require a new request/run,
not rebasing an existing run. No override, inference, promotion, publication or
service action follows discovery or preparation.

## Accepted published worldview alternative

For `windgate-gold-v1` headline judging, `input_bindings.worldview` accepts either
the existing construction-job pin or this exact-ID published pin:

```json
{
  "worldview_id": "gold/gold-light-worldview-v2.5.13-source-reviewed-v2_cutoff_2026-06-20_4afc61f3edbe",
  "worldview_sha256": "4afc61f3edbee4966e3f2aa011e7fe4acee5201f145763c3407bfc42949d7530"
}
```

Keep `configuration_id: "windgate-gold-v1"`, workflow `worldview_judging`,
instrument `gold`, the accepted `input_bindings.background` job pin, the headline
`sources` pin, and the complete resource/configuration hashes from discovery.
Set `evidence_cutoff_exclusive_utc` to `2026-06-20T00:00:00Z`; the headline
start must be at or after that cutoff. The Background scope must still support
the existing weekly context checks. No construction-job ID is needed or created.
Mixed published/job pin fields are rejected, and an unavailable ID/hash never
falls back to a default, preference from another cutoff, or a new build.

The named snapshot's original model is **ZCode CLI / GLM-5.3 Max**, not Sol.
Its evidence window is `[2025-12-20T00:00:00Z,2026-06-20T00:00:00Z)` and its
recorded actual availability is **2026-11-18T11:36:15.640837Z**. This option
explicitly uses that accepted source identity. It leaves the construction recipe
unchanged and keeps headline judging **gpt-6.1-terra Low, backup disabled**.
For online decisions, the original availability remains authoritative; the June
evidence cutoff does not imply the result existed in June.

Read-only verifier `published-worldview-job-binding-v1` requires an exact
hash-bound `reviewed_research_reference` in the v3 publication map and checks:

- the immutable saved snapshot and original accepted source bytes, instrument,
  schema/construction version, model/backend/reasoning, cutoff and availability;
- the original accepted review, exact reviewed content, structural diagnostics,
  original preparation seal/protocol, sealed local source catalog, and model
  evidence payload with unchanged IDs/text and strictly pre-cutoff dates;
- the canonical reference, original reference manifest and original prefix hash
  and reference contents, including original companion judge identity.

The reference hash is
`a0e401cd35439ead8ebeb17169c7cb993785507bfe2c5a2478872d07e278bf34`;
its original manifest hash is
`a827138f33c2dd20994feadb255706ddb9efd4e706b1937016600dec6e3c80c3`.
The reference's original companion judge v2.9.4 is retained as provenance. The
new run renders the selected v2.9.16 judge prompt with that unchanged canonical
reference; it does not reuse the older judge prompt as its current instructions.
Historical evidence eligibility is not recalculated against today's SQL flags.
Payload bytes are hash-checked as originally saved, including CRLF formatting;
reserializing equivalent JSON is not a valid original-byte seal.

Preparation copies all 14 checked acceptance/reference/publication artifacts,
the verifier source and a `published_acceptance.json` proof into hash-pinned
run resources. `execution_plan.worldview_source` reports the exact ID/hashes,
original source model, evidence window and actual availability. The standard
frozen protocol records the selected worldview hash/cutoff/availability and the
Terra binding. Resume/status use those copies and never re-resolve the publication
map or reset recovery budgets/unknown-delivery holds.

This verifies the preserved acceptance; it does not issue a new approval or
modify `live_use_approved`, registration status, defaults or publication state.
Support is limited to the sealed v2.5.4 accepted-artifact layout used by this
snapshot, including its preserved original inputs and adjacent reference files.
Legacy/unsealed layouts and saved snapshots without an exact publication witness
fail closed. The construction-job pin remains supported with its original checks.

The [published pin fixture](../tests/fixtures/external_jobs_v1/published_worldview_pin.json)
records the requested ID/hash and verified expected metadata. The
[isolated tests](../tests/test_published_worldview_binding.py) cover real judging
preparation, original evidence/ref seals, rejection cases, frozen reads, approval
preservation, a read-only audit of the exact requested Gold snapshot, and actual
Terra preparation using its unchanged accepted bytes in an isolated checkout.

## Commands

Verified empty headline selections have a normal opt-in preparation component
`verified-empty-preparation-v1`, plus `empty-headline-plan` / `empty-headline-apply`
for the same identity of an existing failed preparation. The
[empty-result guide](agent_windgate_empty_headlines.md) covers the request pin,
zero-call artifacts, local versus ingestion coverage, durable completion and
Wind Gate's small future-request allowlist change. Existing frozen v2.18 and
default recipes remain unchanged; no MCP restart is required.

Opt-in headline recovery adds `headline-recovery-plan` (read only) and
`headline-recovery-apply` (explicit zero-model-call local commit) under
`external-headline-recovery-v1`. See the
[headline recovery guide](agent_windgate_headline_recovery.md) for frozen
ownership proof, strict topic repair, crash-safe receipts and effective output
adoption. Original checkpoints/budgets and existing commands remain unchanged;
production apply is separate from implementation and needs no MCP restart.

Background recovery adds `recovery-plan` (read only) and `recover` (explicit
finite action), under extension `external-background-recovery-v1`. See
[the recovery handoff](agent_windgate_background_recovery.md) for exact commands,
schemas, budget authorization, production diagnosis and holds. Ordinary
Background `resume` deliberately retains its frozen partial-summary behavior;
it is not this continuation mechanism. No MCP restart is needed.

```powershell
.venv/Scripts/python.exe -m twits_mcp.external_jobs discover
.venv/Scripts/python.exe -m twits_mcp.external_jobs schema
.venv/Scripts/python.exe -m twits_mcp.external_jobs prepare --request C:/jobs/request.json
.venv/Scripts/python.exe -m twits_mcp.external_jobs status --request-id windgate-gold-20260101-judge-v1
.venv/Scripts/python.exe -m twits_mcp.external_jobs outputs --request-id windgate-gold-20260101-judge-v1
```

All valid commands return one JSON document on stdout. Worker stdout/stderr go
to per-action log files in the local receipt folder. Argument syntax errors use
normal argparse stderr/exit 2. Contract/integrity errors return operation `error`
and exit 3. A saved preparation failure returns operation `prepare`,
state `preparation_failed`, exit 2. Successful reads/preparation exit 0. `act`
returns the existing worker's exit code and a JSON action receipt; a return code
alone does not establish accepted coverage. Worker exceptions/lost child results
leave an action intent for inspection.

The optional **global** `--registry <absolute-folder>` argument must precede the
command. Default: `research/external_jobs` inside this checkout. Configure one
registry for all agent-windgate callers and keep it through application restarts.
Changing/deleting the registry loses its deduplication history. Do not copy,
relocate or edit run containers; existing protocols can contain absolute paths.

The machine-readable [JSON Schema](../src/twits_mcp/external_jobs_v1.schema.json)
contains `$defs.request`, `$defs.action`, `$defs.response`, `$defs.job` and
`$defs.artifact` (JSON Schema 2020-12). `schema` emits those same bytes as JSON.
Paths are local absolute paths, hashes lowercase SHA256, timestamps explicit UTC
ISO strings ending `Z`. Use canonical timestamps such as `2026-01-01T00:00:00Z`.
The resource map must assert **every** resource selected by that workflow.
Unknown request fields, missing resources and mismatches fail; no instrument,
model, binding or date fallback exists.

## Discover and prepare

`discover` validates the active configuration/resources and returns its
`configuration_sha256`, per-instrument workflow/prompt versions, validation
status, effective model/backend/reasoning/limits, selected runner resource,
versioned path/hash inventory, and explicit input role bindings. Active choices
are separate from published MCP defaults and dated snapshots. Discovery does
not establish model quality or authorize execution. Resource versions absent
from an old resource descriptor remain absent; its exact hash/path is still
returned. Do not infer a version from a filename.

Build a request by copying `input_bindings.resources` from the exact selected
discovery result. For example, this client fragment creates a judge request:

```python
import hashlib, json, pathlib, subprocess

project = pathlib.Path(r'D:\PY\202607_algo_mcp\twits_mcp')
python = project / '.venv/Scripts/python.exe'
base = [str(python), '-m', 'twits_mcp.external_jobs']
def call(*args):
    p = subprocess.run([*base, *args], cwd=project, text=True,
                       capture_output=True, check=False)
    return p.returncode, json.loads(p.stdout)

_, discovery = call('discover')
d = discovery['result']
w = d['instruments']['gold']['worldview_judging']
sources = pathlib.Path(r'C:\jobs\sources.jsonl').resolve()
request = {
    'schema_version': 'external-job-v1',
    'request_id': 'windgate-gold-20260101-judge-v1',
    'workflow': 'worldview_judging', 'instrument': 'gold',
    'start_utc': '2026-01-01T00:00:00Z',
    'end_exclusive_utc': '2026-01-02T00:00:00Z',
    'evidence_cutoff_exclusive_utc': w['asset_settings']['prepared_prefix_cutoff_exclusive_utc'],
    'expected_configuration_sha256': d['configuration_sha256'],
    'input_bindings': {
        **w['input_bindings'],
        'sources': {'path': str(sources),
                    'sha256': hashlib.sha256(sources.read_bytes()).hexdigest()},
    },
}
request_file = pathlib.Path(r'C:\jobs\request.json')
request_file.write_text(json.dumps(request), encoding='utf-8')
code, prepared = call('prepare', '--request', str(request_file))
```

Date intervals are `[start_utc,end_exclusive_utc)`. Headline JSONL uses numeric
`source_id`, full unchanged `text` and local `publication_time`; see the
[shared loader](shared_message_loader.md). Preparation copies original source
bytes, then delegates SQL eligibility, topic/direct-asset admission, weekly
Background, minimal model payloads and all runner freezing to the existing
judge launcher. The evidence cutoff must exactly match the configured prepared
worldview pair and must not follow the headline start. This v1 boundary does not
offer retrospective warm-up exceptions or arbitrary worldview/prefix overrides.

For `worldview_creation`, omit `input_bindings.sources`. Supply the exact
construction start and exclusive cutoff, with `end_exclusive_utc` equal to
`evidence_cutoff_exclusive_utc`. The start must match the configured calendar
lookback. Selected evidence, prompts and companion bindings come from the asserted
resource map. Preparation delegates to `worldview_create.job prepare`.

For `asset_background`, likewise omit `sources` and set evidence cutoff equal to
exclusive end. Preparation creates the mandatory workflow settings snapshot,
then invokes the **selected** `background_candidate_harness` CLI with
`--settings-run`. It does not hardcode a historical candidate implementation.
The shared loader checks cached SQL readiness and freezes original IDs/text
hashes, exclusions and policy/build/loader provenance. It never downloads or
recalculates flags. Missing coverage/readiness must be resolved separately.

Preparation returns the frozen `request_sha256` for subsequent action binding.
Its `execution_plan` exposes the actual runner version, frozen primary and
optional backup model identities, transport and worldview hash/availability.
Review this complete plan before authorizing an action; discovery's defaults
alone do not enumerate runner-added backup bindings.
It checks the snapshot against the expected configuration again after the
underlying launcher completes. If configuration changes during preparation,
that request remains failed/non-executable; its evidence is retained. A new
request identity is required for a changed plan. No active settings or usage
metadata are changed by discovery/preparation/status.

## Execution and explicit authorization

The caller must obtain explicit task authorization outside this interface. A
saved configuration, receipt or API key is not authorization. The authorization
object records the caller's assertion/provenance; this local CLI is not an
authentication server or a security barrier against a trusted local operator.
Use the prepared request hash verbatim:

```json
{
  "schema_version": "external-job-v1",
  "action_id": "windgate-gold-20260101-start-v1",
  "action": "execute",
  "request_sha256": "<64 hex characters from prepare>",
  "authorization": {
    "inference": true,
    "authorized_by": "<operator/task authorization reference>",
    "authorized_at_utc": "2026-12-01T12:00:00Z"
  }
}
```

Only after authorization:

```powershell
.venv/Scripts/python.exe -m twits_mcp.external_jobs act --request-id windgate-gold-20260101-judge-v1 --action-request C:/jobs/start.json --authorize-inference
```

| Workflow | Action | Existing implementation |
|---|---|---|
| Headline judging | `execute` (first), `resume` (subsequent) | `worldview_judge.job resume` on the already prepared frozen run |
| Construction | `construct`, `refine` | `worldview_create.job construct/refine` |
| Construction | `resume_construct`, `resume_refine` | `worldview_create.job resume --stage construct/refine` |
| Construction | `finalize` | `worldview_create.job finalize`, no inference |
| Background with selected recipe | `execute`, `resume` | Frozen `worldview_create.background_job` bootstrap |
| Background with original active defaults | none | Candidate preparation only if no compatible runner is selected |

For `finalize`, set `authorization.inference` to **false** and omit the inference
flag. Source/retrieval/final reviews must already exist in the formats required
by the [construction runner](worldview_construction_runner_v1.md). This boundary
does not invent reviews or auto-accept a worldview. Construction phases remain
separate finite actions. Judging runs its complete frozen initial/recovery/
correction plan, including the configured Sonnet backup where enabled; the
authorization must cover that complete plan. There are no backend overrides or
fallbacks introduced here. No keys are accepted in requests or copied into runs;
existing configured credential resolution applies.

These are foreground finite worker processes, suitable for a supervised CLI
caller. Use a second invocation of `status` while the worker is running. Caller
timeouts/crashes are **not** proof that a child exited or a model was not sent.
There is no detach/cancel/kill/service lifecycle API.

Every preparation uses existing snapshots; every execution/resume delegates to
the frozen bootstrap and existing recovery/OS-owner locks. The actual runner
records workflow usage and actual Relay release/instance. This interface does
not start Relay, change admission policy, renew deadlines itself, reset budgets,
clear protected stops or reconcile/resend unknown deliveries. Existing frozen
transport and seed/recovery state stay authoritative. Snapshot mismatch fails
before action launch; active settings are never reread to rebase a saved job.

## Deduplication and interrupted calls

`request_id` is the caller's stable logical plan identity. Repeating identical
`prepare` returns its current status, even after active settings change. Reusing
that ID for different JSON fails. Failed/interrupted claims are retained and
never automatically re-prepared. Request hashes use canonical UTF-8 JSON with
sorted keys and compact separators, independent of JSON file formatting.
Source paths and exact timestamp strings are part of the identity.

Each action also needs a stable `action_id`. An OS lock excludes concurrent
boundary actions; a durable intent is written **before** spawning. Repeating a
returned identical action yields the saved response and makes no worker call.
The receipt is historical; use `status` for a fresh view. Repeating an intent
whose result was lost fails closed. Inspect its job/checkpoints first; an
authorized resume uses a **new** action ID and explicit resume action. A new
`execute` or repeated first construction-stage action cannot bypass that
requirement. The existing runner remains responsible for source-bound delivery
reconciliation and preserves unknown holds. A preparation crash/incomplete
claim requires operator reconciliation or a separately audited new request.

Deduplication covers callers sharing this registry and contract. It cannot stop
an operator using another registry or invoking a legacy launcher independently.
The worker's existing locks provide a second ownership check.

## Status, outputs and publication

`status` and `outputs` share the read-only job response schema. They return:

- frozen request/configuration/workflow/model identities and absolute run path;
- checkpoint counts, grouped failure records with source IDs/scopes and consumed
  correction counts, plus in-flight/unreconciled request tokens and held unknown
  deliveries (an in-flight request is not asserted to be a failed delivery);
- action receipts and diagnostic file identities, including task progress,
  delayed scheduling/Relay snapshots and saved failures where available;
- date/evidence scope and accepted coverage; `computation_complete` is true only
  for complete audited accepted outputs, including valid semantic uncertainty;
- artifact identity `sha256:<hash>`, bytes hash, local path and recorded actual
  availability. A local artifact identity is not a registered MCP snapshot ID.

`counts` and `failures` describe the **primary** checkpoint and preserve its
history. A completed merged judge pool can therefore coexist with original
held-source records. `coverage.accepted`, `coverage.complete` and optional
`coverage.model_bindings` describe the final pool. The read-only existing
publication verifier validates that pool against both immutable checkpoints.
Primary-only outputs require a passed final audit and exact checkpoint/output
agreement. Construction outputs require final acceptance plus the exact
worldview/reference/prefix/review hash bindings. Drafts are not accepted outputs.
Technical failures, held requests and valid semantic `uncertain` judgments
remain distinct. Partial runs expose diagnostics/counts, not a complete output
claim. Terminal computation with unresolved sources is `completed_with_unresolved`.

Availability comes from actual saved final-audit/worldview availability timestamps,
as used by the existing publication mechanisms. It is never inferred from the
evidence cutoff, filesystem modification time or the time a caller reads status.
Archive coverage means the frozen local inventory, **not** complete Telegram
collection or proof that results were available on their historical dates.
Concurrent file/checkpoint updates may cause a transient fail-closed read; retry
the read without launching/resuming a worker.

Publication always returns `state: "not_requested_by_interface"` and
`registry_checked: false`. This describes this interface's actions, **not** a
claim that the artifact has never been published elsewhere. No public-registry
mutation is implemented here. After separate explicit publication authorization,
use the existing validated mechanisms and retain their returned exact IDs:

- [Background](gold_background_mcp_publication.md):
  `twits_mcp.background_promotion identity/publish`.
- [Worldview](mcp_worldview_publication.md):
  `twits_mcp.worldview_promotion --asset ... --source ...` (registration/default
  policy and settings pins remain in that helper).
- [Judge](judged_messages_mcp.md): `twits_mcp.judge_promotion build` for a local
  validated dataset; then separately `identity`, `register` and/or `promote`
  with registry compare-and-swap. Computed judgments are not implicitly public.

## Remaining v1 limits

Active defaults still select candidate v3.4 and prompt v6.2.9 without a
Background execution runner. Those original requests remain
`prepared_candidates_only`. Select `windgate-gold-v1` explicitly for the new
compatible Background runner. Historical recovery v1 remains v6.2.5-only and
is never substituted or changed in place.

Only configured instruments and explicit accepted input pairs can be prepared.
No overrides, arbitrary unreviewed evidence descriptors, segmented judge
chains, legacy-job adoption, warm-up risk exceptions, new publication wrapper,
cross-machine relocation, or service operations are included. Construction can
consume the configured saved Background evidence and judging can consume the
configured weekly Background on the original active-settings path. The opt-in
chain freezes explicit accepted output bindings inside each run. It never writes
those bindings to upstream active settings; promotion still uses the existing
instrument-scoped settings workflow outside this interface.

## Fixtures and validation

The [fixture folder](../tests/fixtures/external_jobs_v1/) contains one synthetic
headline, accepted judgment/provenance and audit timestamps. The [boundary
tests](../tests/test_external_jobs.py) construct isolated settings, preparation,
status and completed-output responses, validate the wire schemas, exercise the
real Background shared-loader path on temporary SQL and the existing merged-pool
publication verifier, and test authorization/deduplication/unknown-delivery
behavior. Subprocess execution, socket connections and workflow-use marking are
disabled in those tests. No production settings, keys, messages or publications
are modified.

```powershell
.venv/Scripts/python.exe -m pytest tests/test_external_jobs.py -q
.venv/Scripts/python.exe -m pytest tests/test_external_job_pipeline.py tests/test_sol_construction_transport.py -q
```

No MCP restart is needed: this is a standalone CLI, and no existing pinned
launcher, economic prompt, frozen runtime or persistent service was changed.

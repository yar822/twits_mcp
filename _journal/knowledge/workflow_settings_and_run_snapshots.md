# Active workflow settings and immutable run snapshots

## 2026-12-01T10:46:12Z — Selected Background partial runs need explicit recovery

Verified frozen runner v2.0 returns any existing summary, including partial;
ordinary resume and saved held outcomes do not recover those sources. Use the
standalone `external-background-recovery-v1` extension's read-only plan, then an
explicitly authorized finite action. A retryable timeout alone is insufficient:
require exact frozen request/source hashes, every child outbound body/audit,
connect-phase safePreSend proof, and no response evidence. Empty response
metadata may be `{}` or null; nonempty metadata/content contradicts pre-send.

Consumed connections remain cumulative, separately from submitted corrections.
The observed two-batch case exhausted 3/3 connections per batch; propose one
additional connection each but never infer its authorization. Preserve partial
summaries, requests, accepted rows, holds and protected stops. Crash intents
without conclusive records stay held; fully saved responses may be adopted
locally under exact source/request bindings. Genuine unknown delivery still
requires a future verified source-bound reconciliation adapter. Only complete
original-cohort coverage yields a new unpublished accepted descriptor with
actual finalization availability and original/recovery lineage. Reuse the same
Background request identity and new output hash for downstream Terra Low
preparation; no construction rebuild or MCP restart.
[Guide](../../docs/agent_windgate_background_recovery.md),
[read-only plan](../../research/mcp_checks/background_recovery_20261201_v1/production_plan.json).

## 2026-12-01T06:35:00Z — Published accepted inputs can bypass construction

For `windgate-gold-v1` judging, `input_bindings.worldview` may be an exact
`worldview_id`/`worldview_sha256` published pin instead of a construction-job pin.
Keep the accepted Background-job binding and Terra Low/backup off. The source
model is verified from its original accepted artifact/protocol, not forced to
the recipe's Sol construction model. Requested June GLM `4afc61f3edbe` source
availability remains 2026-11-18T11:36:15.640837Z, separately from its June cutoff.

The new read-only adapter verifies original acceptance/evidence and canonical
reference seals, then freezes copies plus model/cutoff/availability provenance.
Do not fabricate a construction job or alter approval flags. Resume never
re-resolves publication/source files; holds and budgets remain source-owned.
Original payload files may use CRLF: compare original byte hashes and separately
validate their JSON content, without reserializing to claim byte identity.
Legacy/unsealed publication layouts fail closed. Existing named recipe identity,
active defaults and original construction-job resolver remain unchanged.
[Contract](../../docs/agent_windgate_jobs.md),
[audit](../../research/mcp_checks/published_worldview_binding_20261201_v1/verification.json).

## 2026-12-01T00:10:00Z — Opt-in Wind Gate prerequisite chain

Supersedes the Background preparation-only limitation **for explicitly selected
`windgate-gold-v1` jobs**. Active defaults remain unchanged. Discover that named
configuration, assert its complete resource/configuration hashes, and pin prior
accepted request/output hashes for Background → construction → judging. The
recipe uses GLM Low / Sol Medium / Terra Low and disables backup. Standard
settings snapshots are produced from an isolated configuration/resource projection;
no global settings are temporarily replaced. Runs seal the applied binding and
resumes ignore the later selectable file/active choices.

Background runner v2.0 supports current v6.2.9 preparation/execution/resume using
shared Relay, exact-ID recovery, preserved histories/correction budgets and held
unknown intents. Request-specific seed rejection may advance untouched sources;
protected stops cannot be cleared by resume. Accepted local descriptors expose
availability without pretending to be published. Construction v1.15 and judge
v2.17 consume those exact inputs; source acceptance reviews remain explicit.
New bound registries must be inside the checkout. No inference, promotion,
publication or service startup follows selecting/preparing a recipe.
[Contract](../../docs/agent_windgate_jobs.md),
[recipe](../../config/workflow_configurations/windgate_gold_v1.json),
[isolated tests](../../tests/test_external_job_pipeline.py).

## 2026-11-30T22:59:00Z — External callers use the versioned job CLI

`python -m twits_mcp.external_jobs` is the same-machine boundary for agent-windgate.
Discover current settings and assert their configuration identity plus complete
resource hash map during preparation. Persist one registry and stable request/
action IDs. Status/output reads verify frozen inputs; execution requires a
request-bound authorization receipt and an explicit inference flag. Lost action
results require inspection and a distinct explicit resume identity, never replay
of the initial launch. Existing runners retain recovery, holds, cumulative
budgets, shared Relay and real usage marking. Final model identities, including
runner-selected backup, are in prepared `execution_plan`.

Background supports candidate preparation only: current active prompt v6.2.9 has
no settings-selected execution runner; historical recovery v1 accepts v6.2.5.
Publication is separate through existing promotion helpers. No legacy adoption,
arbitrary binding overrides or active-settings changes are implicit. Verified
22 isolated tests with all delivery disabled; broader checks exposed unchanged
stale judge/settings fixtures. [Contract](../../docs/agent_windgate_jobs.md),
[fixture](../../tests/fixtures/external_jobs_v1/wire.json).

2026-11-04T21:44:57.279590+00:00 — Supersedes the earlier downstream source-path gap: new Gold preparations now use shared message_loader, candidatev3.3/constructor1.13/headline runner2.9; settings102/98. SQL digest/Fuzzy eligibility gates saved include+uncertain evidence and frozen full archive refinement/retrieval examples; original/raw audit sources remain intact. Active Backgroundreader pins nowr5. Resume uses frozen inputs, no SQL reread/legacy digest reclassification. Reader needs no scorer package.114tests and actualfinitepreps pass,0calls; no MCP restart needed. [Guide](../../docs/shared_message_loader.md), [evidence](../../research/filters/shared_message_loader_20261105_v1/REPORT.md).


## 2026-10-31T22:53:38.835952Z — Construction companion judge resource must remain separate from paired active judge

Verified preparation failure: constructiongenericcompanion role followed active October-worldview-paired judge resource and correctly failed contract preflight. Scopedrev25 repair selects construction_companion_judge_bundle for creation only; do not replace active judge binding when preparing a different worldview. Genericv2.9.4bundle SHA1483da4723893b4220237c9ad78ad842cf763047b6030077d22c6dbc3a1f442b matches immutableconstructionbundle. Frozen Februaryrev25 used for both realcalls; activecurrentrev28 adds readiness/publication pin and never rebases run. A raw derivative with material source corrections receives a separately named reviewedartifact/correctionlog; retain raw and preparedprotocol status, record later completion separately. [Binding correction](../../research/reviews/gold/worldview_20260220_construction_20261101_v1/binding_correction.json), [completion](../../research/worldview_construction/gold/gold_light_worldview_v2_5_7_20260220_max_20261101_v2/outputs/COMPLETION.json).

## 2026-10-31T21:00:30.940284Z — Current construction launcher is settings-driven

New construction preparation uses python -m worldview_create.job and the instrument worldview_creation.runner_resource, currently worldview-construction-runner-v1.0 for Gold. Pass --instrument,--cutoff-exclusive-utc,--run; lookback/prompts/backend/model/limits/resource roles resolve from frozen settings. Prompt changes under supported observed-strength schema, dates and configured assets need no runner edit; processing/schema/backend capability changes require a new runner version. Only ZCodeCLI supported in runner v1, no fallback. Explicit resume dispatches isolated saved bootstrap; do not rebase old runs or use the historical fixed construction driver. Preparation/verify/status never mark use. Existing historical preparations retain their original commands/protocol. [Guide](../../docs/worldview_construction_runner_v1.md),[verification](../../research/reviews/gold/construction_runner_v1_20261031_v1/verification.json). Supersedes earlier guidance that every prompt/date change needs a new task-specific construction runner. No inference/publication/service authorization from registration.

2026-10-28T13:09:10.442487Z — **Current guidance changed to instrument settings v2.**
Read instruments[asset].workflows; only Gold configured, no fallback. Instrument
promotions preserve other instruments/usage; independent revisions and update
times. Main/instrument last_used records real starts/resumes with exact snapshot
revision/hash; preparation/validation/dry-run do not count. Usage excluded from
configuration identity; prefer identity + expected-configuration-sha256 for CAS.
New snapshotsv2; oldv1 snapshots remain immutable/resumable. New unattended runner
v1.1 (unattended_v2.py) now provides scoped preparation and use tracking; this
supersedes earlier 'needs new runner' guidance below. Old runner/jobs unchanged.
Metadata write failure is separately warned and cannot block verified frozen work.
142 tests passed; no actual provider calls or main usage events. last_used stays
null until real work. [Usage](../../docs/workflow_settings.md),
[evidence](../../research/mcp_checks/instrument_workflow_settings_20261028_v2/verification.json).

Updated 2026-10-28T11:53:17.781368Z UTC. Verified: config/active_workflows.json is the current-choice
index; do not derive defaults from filenames/chat or stale creation statuses in
frozen bundles. Single promotion history: _journal/WORKFLOW_SETTINGS_CHANGELOG.jsonl.
Current background v6.2.2, construction v2.5.4, judge v2.9; new digest prompt/judge
versions are selected for future preparation, not claimed model-tested. Saved
background remains corrected v6.2.1; existing v2.8 jobs resume unchanged.

Use twits_mcp.workflow_settings to validate, promote with expected active SHA,
and create a NEW run container with settings/ snapshot before processing. Resume
verifies its saved copies/external manifests, never reads active settings. Active
changes cannot rebase running work. Copies include prompts/config/code; additional
input/dependency/worldview bindings must still be frozen by the audited runner.
This utility does not launch inference or retrofit historical runners. Prepared
v2.9 APIs and fixed construction driver still need a task-specific new runner.
Promotions are not backend authorization, inference launches or service reloads.

60 offline checks passed. Snapshot test examples are not inference runs. No model
or service actions; no restart needed for the settings utility.
[Usage](../../docs/workflow_settings.md),
[verification](../../research/mcp_checks/active_workflow_settings_20261028_v1/verification.json).

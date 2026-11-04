# Instrument-scoped active workflow settings

`config/active_workflows.json` is the single current-choice file. Its
`active-workflows-v2` structure is:

```text
schema_version, revision
last_updated_at_utc, last_used_at_utc, last_use
resources                         # Explicit shared path/hash inventory
instruments
  gold
    revision
    last_updated_at_utc, last_used_at_utc, last_use
    workflows
      asset_background            # Version/defaults/resources/asset_settings
      worldview_creation
      worldview_judging
```

Only Gold is configured. Oil/BTC/etc get explicit independent instrument entries
when their workflows are agreed; they never inherit Gold settings. Asset references,
filters, prompts, model settings and worldview bindings sit under that instrument's
workflow. Shared resource definitions are permitted, but changing a resource used
by another instrument is a collateral change and is rejected by a scoped promotion.
Use a new resource reference for the evolving instrument instead.

## Current Gold choices

- Background selection: generic_asset_v6_2_4_draft, candidate profile v2.8 /
  preparation v3.2; shared digest policy v3. Offline checked; v6.2.4 not model-executed.
  Saved downstream evidence remains corrected v6.2.1 with original provenance.
- Construction prompts: light-worldview-v2.5.7, unchanged by this digest update.
  Accepted dated v2.5.7 references and their availability remain in the worldview tracker.
  The new processing bundle pairs unchanged construction/refinement prompts with judge2.9.5;
  no existing worldview was rebuilt or relabeled.
- Judging: light-worldview-judge-v2.9.5-draft, digest processing bundle v1.8-market-movers, new instrument-aware
  settings-driven unattended runner v1.8-digest-v3 through `python -m worldview_judge.job`.
  Its explicit per-workflow `runner_resource` selects unattended_v9.py.
  Transport recovery uses three attempts per cycle, a 600-second wait after failed
  cycles, and a 3600-second deadline without successful native accepted progress.
  Startup checks have a separate budget; probes retain 60-second exponential
  base delay and a 15-second credential-free timeout. Authentication,
  quota and uncertain-delivery holds remain protected. See
  [transport recovery](light_unattended_workflow_v9.md). Existing frozen jobs retain
  their original runner; adopting recovery requires an audited continuation.
  Prompt model quality
  remains untested; runtime/settings behavior is offline-tested with mocks.

Models/defaults are preserved: ZCode CLI / GLM-5.3 Low for selection/judging,
20-source batches/eight starting workers with a hard cap of ten, validated real seed then 1-second normal spacing,
32,768 output cap and 1,200-second timeout. Construction records the agreed Max,
six-month/65,536-output profile. Promotion or a stored profile is not inference
or backend authorization. Existing v2.8 jobs and frozen runtimes are untouched.

The separately referenced `config/worldview_publication.json` still chooses saved
MCP snapshots. Configuration does not silently publish a new worldview.

## Timestamp meaning

| Field | Meaning |
|---|---|
| File last_updated_at_utc | Most recent configuration promotion |
| Instrument last_updated_at_utc | Most recent promotion affecting that instrument |
| File last_used_at_utc | Most recent recorded real processing start/resume |
| Instrument last_used_at_utc | Most recent recorded start/resume for that instrument |
| last_use | Run path, workflow/version, snapshot/current revisions and identity hashes |

All timestamps are UTC ISO strings ending Z. `last_used_at_utc` starts null: offline
validation, preparation and snapshot examples are not actual processing starts.
Usage does not change revisions or last_updated_at_utc. The configuration hash
excludes usage metadata; full file-byte hashes still preserve exact snapshots.
`used_current_instrument_settings` states whether an older resumed snapshot actually
matches today's instrument configuration. Updating another instrument does not
make an otherwise identical Gold configuration stale.

## Validate, identify, promote

```powershell
.venv\Scripts\python.exe -m twits_mcp.workflow_settings validate
.venv\Scripts\python.exe -m twits_mcp.workflow_settings identity
.venv\Scripts\python.exe -m twits_mcp.workflow_settings promote --instrument gold --candidate <candidate.json> --expected-configuration-sha256 <identity-hash> --reason "Agreed change"
```

Copy the active file for a candidate; replace only the selected instrument's
choices and intentionally update resource hashes. No old-version/draft catalog is
kept in active settings. Unreferenced resources are pruned; resources still used
by another instrument remain. Each instrument's revision evolves independently;
file revision advances on every promotion. Another instrument's entire entry,
including update/use timestamps, is preserved. Existing usage metadata is merged
from the latest locked file rather than overwritten by a stale candidate.

Promotions validate contracts/paths/hashes, compare configuration identity, lock
writers and atomically replace the active file. File SHA compare-and-swap remains
supported via --expected-sha256, but operational uses can change it; prefer the
configuration hash. The one append-only `_journal/WORKFLOW_SETTINGS_CHANGELOG.jsonl`
records instrument, UTC time, reason, old/new choices/resources and revisions.
Intent then applied/failed events share a promotion_id. Reconcile interrupted
intents/stale locks explicitly; do not erase them to force progress.

`migrate` converts a legacy v1 registry through an audited promotion. Historical
settings snapshots are never migrated in place. Downgrading a v2 active file to
v1 is rejected.

## New runs and immutable snapshots

```powershell
.venv\Scripts\python.exe -m twits_mcp.workflow_settings snapshot --run <new-run-folder> --workflow asset_background --instrument gold
```

`--asset` remains an alias for --instrument. Construction/judging use workflow
names worldview_creation/worldview_judging. Optional --scope <json> records dates
and exact worldview binding; --overrides <json> records effective overrides.

```text
<run>/settings/
  active_workflows.json        # Exact full active-file bytes at preparation
  resolved_settings.json      # Selected instrument/workflow, revisions, identities
  manifest.json               # Hashes of snapshot files
  files/                      # Selected prompt/config/code copies
```

Snapshot schema is run-workflow-settings-v2. Only that instrument/workflow's
resources enter the copied bundle. Large existing datasets stay external with
pinned manifest references. A legacy preparation API may use a new child output
directory inside the new run container. Never store keys/.env/runtime credentials.

New runners consume only resolved settings and copied run_path files during work.
Additional run-specific input manifests, rendered prompts/worldviews and complete
execution dependencies still belong in the runner's frozen protocol. Existing
frozen code snapshots are evidence, not automatically relocated applications.

```powershell
.venv\Scripts\python.exe -m twits_mcp.workflow_settings resume --run <existing-run-folder> --workflow asset_background --instrument gold
```

Resume verifies snapshots without consulting active settings. Both v1 and v2 run
snapshots are supported. Do not change frozen overrides/scope. Frozen historical
runners remain unchanged. For newly prepared judge jobs, runner v1.2 implements
settings-driven concurrency, payload limits and correction budgets while retaining
usage tracking and recovery invariants. Operational values live in defaults;
the runner capability manifest declares supported limits only. Unsupported or
unknown parameters fail before inference. See
[runner notes](light_unattended_workflow_v3.md).

## Recording actual use

Call `mark_run_used(run, project=...)` only when actual processing starts/resumes,
after frozen preflight. Snapshot creation/resume verification/status never calls it.
Current unattended workers do this automatically. Other new runners must do so
at their processing boundary; old frozen runners are not retrofitted.

```powershell
.venv\Scripts\python.exe -m twits_mcp.workflow_settings mark-used --run <run-folder>
```

For preparation/simulation use --dry-run; it does not update metadata. This command
does not start processing or authorize requests. It records a known processing
start only. A per-run settings_use.jsonl records use outside immutable settings.
Metadata writers serialize with promotions and wait at most two seconds for a
busy lock. Failure is explicit; the new worker writes usage_tracking_warning.json
and continues its verified frozen job, never rereading live execution settings.

Migration/verification performed no LLM or Telegram calls, changed no saved data,
and managed no services. No service restart is needed for the settings utility.

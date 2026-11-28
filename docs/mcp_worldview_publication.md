# MCP worldview publication

## Construction default and dated snapshots

The default is a construction workflow/prompt version, not a dated worldview. Gold currently uses `light-worldview-v2.5.7`. Its October and February outputs are different immutable snapshots of the same construction version. Their `source-reviewed-v2` and `source-reviewed-v1` labels identify saved revisions, not separate prompt defaults.

Publication schema `worldview-publication-v3` stores:

```json
{
  "default_construction_versions": {"gold": "light-worldview-v2.5.7"},
  "snapshot_preferences": {
    "gold": {
      "light-worldview-v2.5.7": {
        "2025-10-20T00:00:00Z": {"worldview_id": "<October ID>", "worldview_sha256": "<hash>"},
        "2026-02-20T00:00:00Z": {"worldview_id": "<February ID>", "worldview_sha256": "<hash>"}
      }
    }
  }
}
```

Construction identity comes from the sealed manifest construction.prompt_version or explicit artifact prompt_version. Conflicting values fail closed. Legacy snapshots lacking both retain creation_version as their identity. Review names are never parsed to guess a prompt version. Manifests and original artifacts remain unchanged; the public reader exposes both creation_version (saved revision) and construction_version.

## MCP requests

Use asset and date, optionally pinning an exact snapshot with worldview_id. Exact-ID-only access also remains supported:

```json
{"asset":"gold","as_of":"2025-10-20"}
{"asset":"gold","as_of":"2026-02-20"}
{"asset":"gold","as_of":"2026-02-20","construction_version":"light-worldview-v2.5.7"}
{"asset":"gold","as_of":"2026-06-20","construction_version":"light-worldview-v2.5.13","worldview_id":"gold/gold-light-worldview-v2.5.13-sol-medium-reviewed-v1_cutoff_2026-06-20_8ffdf4b7aa1b"}
{"worldview_id":"<exact ID from list_worldviews>"}
```

Asset lookup requires as_of, including when worldview_id is supplied. Asset-only requests fail with a required-date message. The date must be a valid YYYY-MM-DD UTC day, with asset keys case-insensitive. A date or construction_version requires asset and as_of together. Exact-ID-only access requires neither a date nor a default.

Reader `worldview-evidence-date-lookup-v5` treats optional worldview_id as an exact snapshot override. It validates the snapshot's asset, any explicit construction_version, and an exclusive evidence cutoff <= requested UTC day start. A mismatch fails without selecting another snapshot. The ID selects that specific saved revision even if a newer eligible cutoff or a different default exists. If construction_version is omitted, the pinned snapshot supplies its construction identity. Actual availability is returned separately and does not block retrospective access. Selection metadata records requested_worldview_id and the actual construction identity. Thus GLM and Sol can use identical asset/date/version fields, adding worldview_id to select Sol explicitly.

Without worldview_id, the reader chooses the explicit construction version or the instrument default FIRST. It then selects the latest saved exclusive evidence cutoff <= requested UTC day start within that version. Thus 19 February 2026 selects the October snapshot, while 20 February selects February. This retains the established latest-eligible-cutoff policy; it does not require an exact cutoff match.

A newer snapshot from another construction version never displaces this result. If that selected version has no eligible snapshot, status is no_eligible_worldview with null manifest/worldview. An asset without a configured construction default returns no_default_construction_version; an explicit construction_version can still be used. No other version, asset, future evidence or global snapshot fallback is used. The tool never constructs missing content.

Same-version, same-cutoff revisions use snapshot_preferences, bound to exact IDs and hashes. These preferences also apply to explicit construction-version requests. Without a preference, multiple revisions remain ambiguous_worldview; use an exact ID. Corrupt or cross-version preferences fail closed. Import time and lexical sorting are never tie breakers.

Selection metadata includes selected_construction_version, construction_version_source, requested_date, UTC boundary, exact selected ID and available_by_requested_date. Evidence cutoff differs from actual construction availability: these snapshots were constructed retrospectively in October 2026. Their historical cutoffs do not establish historical availability.

list_worldviews returns defaults as instrument-to-construction-version mappings and default_kind=construction_version. Rows include creation_version, construction_version, is_default_construction_version, is_default (the same family marker) and is_preferred_snapshot. Multiple dates can therefore be marked as belonging to the default construction version.

## Accepted build completion

Standing user authorization in [AGENTS.md](../AGENTS.md#worldview-registration-and-default-promotion) requires registration and construction-version promotion after a user-authorized build is accepted, unless explicit scope says otherwise. Run:

```powershell
.venv/Scripts/python.exe -m twits_mcp.worldview_promotion --asset gold --source <accepted-folder>/worldview.json
```

Helper worldview-quick-promotion-v2 validates exact reviewed/refined content, final_review.json, bound structural diagnostics and sealed pre-cutoff evidence. It registers unchanged bytes, records the accepted revision preference for that version/cutoff and selects the construction version. Another date under the same prompt leaves the construction default unchanged (default_changed=false), while adding its snapshot/preference. An accepted new prompt version becomes default unless explicitly opted out. Repeating the same completed operation is idempotent.

Use --keep-default for register-only requests: no default or snapshot-preference changes. --review-file and --evidence-file support alternate layouts. Preserve research-only/do-not-publish instructions and concurrent explicit default changes. Prepared/draft/failed/intermediate artifacts are ineligible. Original source publication flags remain immutable; publication state is in the map and audit records.

The helper migrates only the selected instrument from legacy snapshot pointers/preferences, retaining each selection under its recorded construction identity. Other instruments remain unchanged, including legacy entries awaiting their own migration. Atomic publication replacement uses a prior-hash conflict check and lock. Active publication pins update through scoped workflow_settings.promote; shared pins affecting another instrument fail before mutation. Owned-pointer rollback and explicit partial-commit reconciliation records remain supported. Audit events append to _journal/WORLDVIEW_PUBLICATION_CHANGELOG.jsonl and the settings changelog.

No frozen job, active judge binding, headline publication, service or LLM call changes. Existing unattended finalizers must explicitly invoke this helper; registration/promotion is not silently injected into frozen runtimes.

## Public content and deployment

The default detail=topics returns names, conditional effects, mechanisms and uncertainty. It omits observation/evidence lists and grading instructions. All four public detail modes (topics, compact, evidence, full) pass through recursive keyword/retrieval exclusion. Original source prose is preserved; private routing/matching fields remain local. Exact-ID access uses the same policy for every asset.

Public layout remains worldview-topics-effects-v1. Internal exact artifact/judge readers and hashes are unchanged. Data maps are read from disk; the reader and MCP schema code require the user to restart an already running server. The agent must not manage that service. After restart, validate dated October/February access, asset-only rejection, list family markers, optional exact-ID overrides with dated constraints, exact old IDs and keyword exclusion live. Finite in-process MCP tests do not establish that a running server has reloaded.

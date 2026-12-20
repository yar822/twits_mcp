# Project instructions

## Shared message eligibility for new preparations

- MCP search uses phrase-aware v4 through `search_normalization_registry_v2`,
  `message_reader_v4` and `message_matching_v3`. Its stored word text is exactly
  conservative v3; finite reviewed full-phrase families match original text.
  Existing pinned workflows and `twits_mcp.search_normalization` retain v3;
  do not silently migrate or edit their hash-pinned implementations. New v4
  consumers use the versioned shared reader/matcher, never local morphology.
  See `docs/shared_search_normalization_v4.md`. V1/v2 data is retired from the
  live store; DB guards reject legacy writers. Keep frozen historical artifacts
  and the small deletion audit intact. The standalone v1/v2 derived-data archive
  was permanently deleted at user request; do not recreate it. New MX construction
  selects v6.3-simple / compact runner1.1 (`simple_constructor_v1_1`, shared
  `universal_inputs_v6` preparation and conservative v3). The 2025-10-20 simple
  Low experiment and Max rebuild are source-reviewed and registered, with one
  model call each. Current selected effort is Max; Medium is unsupported by this
  endpoint. Public default remains v6.1 by explicit user
  choice; v6.3 is available by exact ID or explicit construction version. The
  stopped v6.2 Max run must not be blindly resumed/replayed. Private vocabulary
  received an audited local review with branch-local exclusions and both-sided
  original-news checks; do not describe all final rules as native model output.
  For v6.1/v6.2 use the frozen keyword-guard acceptance wrapper, not its parent
  source sealer alone. Simplified v6.3 uses compact source review, the deterministic
  typed-schema projection and local topic/story-packet checks; no mandatory full
  model refinement or model keyword generation. See `docs/mx_simple_worldview_v1.md`
  and the latest MX knowledge note for run and validation links.
  Do not point new preparations at retired normalizers or silently rebase frozen
  runs. Component filenames such as `message_loader_v2` and
  `message_search_store_v1` are independent of normalizer versions.

- Existing v3-pinned preparation readers and retrieval consumers use the public
  entry point `twits_mcp.message_reader.load_messages` (`load` is an alias).
  Its default `normalized=True` joins stored search text to complete originals;
  it delegates eligibility to the source-specific loaders described below and
  never downloads or computes normalization. Pin `normalizer_id` and freeze
  returned normalized inputs/provenance for new runs. `normalized=False` is the
  explicit original-only compatibility representation. Do not add independent
  lemma readers or local morphology transforms in consumers. V3-pinned literal
  retrieval uses `message_matching_v1.compile_rules`/`retrieve_messages`, which
  normalize phrases with the same version and preserve boolean/exclusion scope.
  Existing frozen loaders/runners and regex-based profiles keep their original
  behavior until an explicitly versioned migration; never rewrite regex syntax
  as prose. Shared FTS is a disposable projection of `message_search_text`.
  Duplicate filtering remains the accepted upstream policy exception. See
  [shared reader](docs/shared_message_reader.md).

- Existing v3-pinned typed-keyword workflows use `message_matching_v2` with conservative v3
  literals and explicit `{kind:"regex",pattern:...,field:"original"}` terms.
  Regex is never normalized: it matches original lines with fixed IGNORECASE.
  The bounded subset, Boolean/exclusion semantics and actor scope must survive
  compilation. Do not treat regex-looking strings as regex or infer a lossy FTS
  prefilter. Matcher v2 is independent of the retired normalizer v2. Legacy
  literal matcher v1 and frozen runs remain unchanged. See
  [typed keyword matching](docs/shared_typed_keyword_matching.md).

- For MarketTwits, use the versioned shared dispatcher
  [`twits_mcp.message_loader_v2.load_messages`](src/twits_mcp/message_loader_v2.py).
  It reads the same master flags and supports the accepted content-only policy;
  it delegates other sources to the existing loader. Existing Gold/BTC frozen
  resources and `message_loader.py` remain unchanged. See
  [MarketTwits integration](docs/shared_message_loader_v2.md).
- For other sources, use [`twits_mcp.message_loader.load_messages`](src/twits_mcp/message_loader.py)
  for new Background selection, worldview/context construction (`include` and
  `uncertain` evidence), and headline-judge input preparation. We created it
  because raw SQL and saved selections otherwise bypass the accepted digest and
  duplicate rules. Do not implement another eligibility filter or treat missing
  flags as a keep. Raw SQL remains allowed for inspection, verification and audit.
- `message_filters_current` owns eligibility/reasons. MarketFeed uses structural
  digest/aggregate exclusions, then RapidFuzz 80% / 120 minutes against earlier
  retained originals across the full channel. Other sources use their own policy.
- MarketTwits uses `config/filter_markettwits.json` and
  `markettwits_filter_pipeline_v1`: accepted calendar/ad tags,
  promotions, calendars/reminders, price/chart-only and known noise formats.
  Deduplication is disabled (`duplicate_decision='not_applied'`), with no general
  length cutoff. `#обзор` and `#today` alone are not excluded (user reversals, 2026-12-04);
  independent content exclusions still apply to review-tagged posts.
  Legacy `digest_*` columns hold its content decisions/reasons.
  Completed downloads process only queued new/changed/deleted IDs, including
  late inserts, without rewriting unrelated history. Changed settings require
  an audited policy migration. Do not use legacy global table-rebuild commands
  after this source-policy schema extension; see the integration guide.
- Successful MCP downloads/refreshes automatically queue new raw messages and
  update their flags after the range completes. Raw messages remain intact.
  Cached reads and saved Background snapshots do not refresh/download themselves.
  The shared reader checks readiness; it performs no downloads or recalculation.
- Freeze scope, original IDs/text hashes, exclusions, policy/build and loader
  identity in each new run. Resume existing runs from their frozen inputs; never
  rebase them on newer flags. See [the API and workflow guide](docs/shared_message_loader.md).
- MCP headline retrieval: use `get_messages(..., filtered=true)` or
  `search_messages(..., filtered=true)` for eligible headlines. Raw mode remains
  the default for audit/inspection. Keep mode and page limit unchanged with a
  cursor; restart pagination on a changed filter policy/result set. `asset_twits`
  is temporarily unregistered. See [MCP filtered reads](docs/mcp_filtered_messages.md).

## Relay startup message — user clarification, 2026-11-04

- Show only the running Relay release/PID and configured backends at MCP startup; omit the list of other installed releases. The user's earlier “latest version only” wording referred to this message, not deleting release files. Preserve prior releases under the existing audit/rollback rule below; the prior retention override was a misunderstanding and is revoked.

## Active workflow settings and run snapshots

- Standing user instruction (2026-12-05): headline judging uses **20 headlines
  per initial batch**, including MX. Never change this batch-size setting on
  your own, including for pilots, quality fixes, grounding concerns or speed.
  A different configured batch size requires an explicit user instruction.
  Smaller actual requests are permitted only for an incomplete final batch
  within a frozen week, the existing payload-byte limit, or the existing
  unresolved-only technical recovery rounds; these do not change batch size20.
  Address cross-headline contamination through prompt/evidence-boundary fixes
  and testing; do not silently substitute one-headline requests. Preserve
  frozen runs and use a new version/audited continuation for agreed changes.

- Authorized jobs and job sequences may run unattended: prepare, start, resume and repair them without asking again. If a job gets stuck, diagnose and resolve it within the authorized scope, using an audited continuation when needed. An expired no-progress window may be renewed without another approval; record the reason and the previous/new window. Preserve completed results, held cases, consumed retry budgets and recovery history; never duplicate a live job or blindly replay uncertain deliveries. Older runbooks or monitor prompts requiring approval solely to renew a recovery window do not add a new approval requirement. Existing backend, publication and service-ownership rules still apply.

- Standing concurrency preference (2026-11-01): all new headline judging jobs, including model pilots and comparison runs, must inherit the instrument's currently selected adaptive concurrency logic and parameters from active settings. Participating Gold judging and construction jobs now share one API-key admission budget, initially8/cap10, after each judging binding's real seed validation. This is a configured client budget, not a verified provider limit. Queued workers and delayed retries are not active API leases. Do not introduce a separate pilot/two-worker override unless explicitly requested. Freeze settings per run; changes require drained, audited continuations preserving results, holds, attempt budgets, task eligibility and recovery history, with any renewed recovery window recorded.
- Keep workflow tasks separate from API scheduling: initial batches, local JSON recovery and post-plan corrections are workflow responsibilities. **Relay** is the single active API admission service; `config/relay.json` selects its one active release and `config/relay_policy.json` owns shared capacity/pacing. Preserve prior immutable releases for audit/rollback, without selecting a scheduler release per workflow. Freeze stable `relay-rpc-v1` client code and workflow request/recovery policy, never the Relay server, runtime endpoint token or global policy. Record the actual Relay release/instance in admission and model-request audit. Network retries wait as timestamped tasks without API leases; local validation runs outside API capacity. Preserve validated seeds, consumed rate/correction budgets and recovery history through audited handoffs; record any renewed recovery window. Legacy concurrency/normal_interval_ms settings are compatibility fields, not Relay controls. Do not launch an unmigrated legacy client concurrently and assume it participates. Consult [Relay](docs/relay_scheduler.md); service lifecycle still requires user authorization.

- Before background, worldview construction or worldview judging work, read `config/active_workflows.json` alongside relevant knowledge and trackers. Select `instruments[asset].workflows[workflow]`; there are no global workflow defaults and no fallback to Gold for missing instruments. It is the single source for current choices; do not infer defaults from chat history or newest filenames. The separately referenced publication map still selects saved MCP snapshots.
- Promote agreed changes with `python -m twits_mcp.workflow_settings promote`, supplying `--instrument`, the candidate, reason and expected configuration SHA256 from the `identity` command. Each instrument has its own revision and update time; reject collateral changes to other instruments, including shared resources. Keep only current choices in active settings; preserve the append-only `_journal/WORKFLOW_SETTINGS_CHANGELOG.jsonl` and all original versioned artifacts. Promotions select configuration, never authorize inference or activate services. Retain actual testing/readiness status.
- Before every new run, call `workflow_settings.snapshot_run` (or its `snapshot` CLI) to create a new run container with `settings/active_workflows.json`, `resolved_settings.json`, hash manifest and selected resource copies. Use a child directory for processing outputs when a legacy preparation API requires a new directory. Record effective overrides, date scope and exact worldview binding before processing.
- New runners must consume resolved snapshot settings and copied resource paths, never reread active settings during processing. Snapshot creation is mandatory preparation, not an inference launcher. Freeze any additional run-specific inputs, selected worldview/prefix and complete runner dependencies in the run's existing protocol as well.
- At actual processing start/resume, record `workflow_settings.mark_run_used` (new unattended runner v1.1 does this). Preparation, validation, status checks and dry runs must not count as use. File-level and instrument-level `last_used_at_utc` identify the exact run/snapshot revision in `last_use`; using an older snapshot must not imply the newest configuration was used. Usage metadata updates do not change configuration revisions, `last_updated_at_utc` or configuration identity. Do not modify frozen settings to record use. A metadata write failure is recorded separately and must not rebase or block a verified frozen job.
- Resume with the snapshot API/CLI in explicit resume mode; do not rebase the run on newer active settings, change its frozen overrides/scope, or silently replay uncertain-delivery requests. Preserve existing frozen legacy runs and their original settings; do not inject this mechanism into them retrospectively. Create a new audited continuation when configuration must change.
- Hash mismatches, unknown assets, contract mismatches or a prepared prefix bound to another worldview must fail before processing. Never copy secrets, keys, runtime credential state or `.env` files into settings. Use the stable `python -m worldview_judge.job` launcher for new judge plans and explicit resume; active settings select the versioned runner for new jobs, while resume uses frozen code. Preserve all parent runners and frozen runtimes. Do not execute fixed historical construction runners as new jobs.

## Worldview registration and default promotion

- Standing user instruction (2026-11-01, clarified): the default is the construction workflow/prompt version, not a dated worldview snapshot. After a user-authorized build/revision is source-reviewed and accepted, register its immutable snapshot and select its construction version as the instrument default unless explicitly told otherwise. Building another date under the same version adds a dated snapshot without changing the default construction version. Research-only, do not publish, register only, keep-default or an explicit default selection override this rule. Do not ask for a separate publication command after an authorized accepted build.
- Keep construction identity distinct from saved output/review revision. Use sealed construction.prompt_version or the artifact's explicit prompt_version; reject conflicts. Legacy artifacts without either retain their exact creation_version as their construction identity. Never infer it by stripping a filename, review suffix or sorting versions. Preserve exact snapshot IDs, hashes, cutoff/lookback, actual availability, review status and all original artifacts. Draft, failed, partial and superseded intermediate outputs cannot become defaults.
- config/worldview_publication.json schema v3 stores default_construction_versions[asset] and snapshot_preferences[asset][construction_version][exclusive_cutoff]. The default selects the prompt family. MCP get_worldview requires asset plus as_of (YYYY-MM-DD UTC), unless an exact worldview_id is provided. Select the default or explicit construction version FIRST, then the latest eligible exclusive cutoff <= requested UTC day start within that version. Never fall back to a different version, instrument or future cutoff. Return no_eligible_worldview or no_default_construction_version clearly. Actual availability remains separate.
- Multiple accepted revisions at the same version/cutoff use an explicit hash-bound snapshot preference; otherwise return ambiguity. construction_version refers to the prompt/workflow identity, while worldview_id selects an exact saved revision. list_worldviews exposes both identities; is_default and is_default_construction_version mark every snapshot belonging to the default construction version, not one global snapshot. defaults maps instruments to construction versions.
- Use python -m twits_mcp.worldview_promotion --asset <asset> --source <accepted-worldview.json> as the completion step. It validates adjacent review/diagnostic/evidence seals, registers unchanged bytes, records the accepted cutoff preference, and promotes the construction version. --keep-default registers only, without changing the default or revision preferences; --review-file and --evidence-file support alternate layouts. Record the exact returned snapshot ID. It makes no model calls. Existing unattended/frozen finalizers do not gain this behavior implicitly.
- Registration/promotion must be idempotent, atomic with publication conflict detection, and preserve concurrent explicit selections and unrelated instruments. Update publication hash pins through instrument-scoped workflow_settings.promote; never modify frozen snapshots. Preserve append-only publication/settings journals and original accepted artifacts. Promotion does not change active/frozen judge bindings, publish headline judgments, run inference or manage services. Every public detail mode recursively excludes private keyword/retrieval fields. Consult [MCP publication workflow](docs/mcp_worldview_publication.md).

## Service process ownership

- Do not start, restart, or replace long-running processes such as the MCP server, Telegram collectors, or background workers unless the user explicitly asks you to manage that process.
- When code or configuration changes require a running service to reload, inform the user that they need to restart it themselves. Provide the appropriate command if useful; do not execute it.
- Use unit tests, mocks, and finite commands for verification. You may query an already running service, but do not launch a service solely for testing.
- Do not stop a user-managed process unless explicitly instructed. If you launched a service during the task, disclose that and stop it when requested.
- Do not create scheduled tasks, startup entries, or other automatic service launch mechanisms without an explicit user request.

## LLM backend selection

- For user-requested asset-news selection tests and processing in this project, use **ZCode CLI / GLM-5.3 Low** by default. The user gave standing authorization on 2026-10-26; do not ask again within this scope unless they change the choice.
- Other inference tasks require an explicit backend choice; do not assume OpenRouter as a default.
- Keep the selected backend; do not fall back to OpenRouter or another backend without an explicit backend choice. Diagnose failures and perform bounded same-backend recovery within the already authorized task without asking for confirmation again. A failed source or batch does not by itself require stopping the entire dataset.
- Classify the failure's scope from the actual response and delivery evidence, not just a generic `fatal_backend` flag. For a request-specific rejection, preserve the response, mark the affected sources pending and continue untouched batches when the backend is otherwise usable. In particular, ZCode HTTP 400/code 1301 is a content rejection for that request, not evidence of an account-wide outage. Keep rejected inputs in a separate audit queue; do not rewrite, obfuscate or repeatedly resubmit them to force acceptance.
- Preserve every attempt and respect shared pacing, cooldowns and circuit breakers. Automatically replay as a transport retry only failures proven to precede delivery. Completed malformed JSON and schema failures use local recovery and the separate post-plan corrective rounds; they are not transport retries. Hold uncertain-delivery or partial-output requests for reconciliation without resending them blindly; unrelated untouched work may continue if the backend remains usable.
- Stop the affected backend for unresolved authentication, exhausted quota or a genuine account/key-wide failure; do not repeatedly send the same failing request. Resume within the existing task authorization when the underlying condition is confirmed resolved, retaining the diagnosis and continuation record. Do not erase an unrelated or unresolved shared stop to force progress. Report remaining blocked sources after bounded recovery rather than abandoning unaffected work.
- When a frozen runner stops too broadly on a request-specific error, prepare a new audited continuation version that reuses completed responses and resumes only eligible untouched work. Preserve the frozen runner and all original attempts; never silently restart the original plan or rejudge accepted sources.
- Backend choices and the standing default apply only within their authorized scope. They do not authorize unsolicited runs; historical results or saved API keys alone do not authorize requests.

## Minimal LLM judgment input

- Build model input from an explicit allowlist of fields needed for the judgment. Do not serialize full database rows, internal records or files when the task needs only their selected text and IDs. This reduces token use and irrelevant context.
- For headline/source judgment, send only the numeric message ID and original text by default: `{"source_id":876651,"text":"original source text"}`. Keep asset references and shared instructions in the stable system prompt rather than repeating them per item.
- Keep timestamps, channel/source names, URLs, hashes, file paths, pipeline versions and other audit metadata local. Add a field to model input only when that particular judgment depends on it; record the reason in the task's protocol. Do not include metadata merely because it is available.
- For a single channel, omit channel identifiers and source-name prefixes from the model payload. If channels are intentionally mixed, use a separate small integer `channel_id` such as `0` or `1`, with the full channel mapping kept local.
- Preserve the complete selected source text, including relevant digest passages and dates stated within it. Simplify the envelope, not the evidence; do not truncate or rewrite source text just to reduce fields.
- Maintain local ID mappings and full provenance so model responses can be matched to original messages, validated, cached and reused downstream without sending that metadata to the model. Freeze the input layout in experiment/cache provenance when it changes.

## Storage rules

See [README.md — Folder structure](README.md#folder-structure) for canonical locations.

- Keep accepted worldviews and frozen prompt/harness bundles immutable; use new names for revisions.
- Keep new judge experiments separate from published MCP results. Do not publish implicitly; the separate `major` datasets remain in `research/major`.
- Preserve historical evidence and provenance. Move or rewrite archived records only when requested, retaining a relocation or correction record.
- Keep journal entries concise and link evidence in its existing folder instead of copying it into `_journal`.

## Worldview version tracking

- Every worldview returned through MCP must omit keyword lists and retrieval/matching rules at every nesting level, including explicit legacy detail modes. Default public content contains topics and conditional expected effects. Keep retrieval vocabulary local and preserve original saved artifacts; enforce this policy in the shared public reader for all assets and future versions.

- Maintain `_journal/WORLDVIEW_VERSION_TRACKER.md` as the index of worldview construction versions and built snapshots. Check it before construction or revision work; update it when a version is created, renamed, superseded, tested or accepted.
- Record the exact version name, UTC update time, parent/previous name, status, main change and prompt/bundle/result links. For built snapshots also record the asset, cutoff/lookback, actual construction availability, backend/model/reasoning and prompt/harness versions.
- Use new versions for material prompt, output-schema, input-layout or processing changes. Preserve accepted artifacts and frozen bundles; retain old paths or an explicit rename/relocation record so historical provenance remains valid.
- Distinguish draft prompts from executed results. Never relabel an older worldview as an unexecuted newer prompt version. Track cutoff separately from version and actual availability; never use future-cutoff evidence for earlier snapshots or judgments.

## Judge version tracking

- MCP judging defaults are separate from inference settings. `config/judge_publication.json` selects one explicit published configuration per instrument (judge, worldview construction family, backend/model/reasoning and contract), plus its preferred immutable dataset. Never select the newest filename or silently fall back across configurations/instruments/cutoffs. Use `python -m twits_mcp.judge_promotion` to validate/register datasets and separately promote defaults with registry compare-and-swap identity; retain old snapshots and the append-only publication journal. Date-aware reads use eligible worldview cutoffs at UTC day start and each headline's own dated segment. `historical_cutoff` permits retrospective computation; `strict_available` additionally requires actual publication/worldview/judgment availability. Exact dataset selection does not bypass `as_of`. Keep explicit digest exclusions outside public news; held/technical cases are opt-in and never Low. Registry/default changes hot-load without restarts; tool/code changes require the user to restart the service. Consult [judging publication guide](docs/judged_messages_mcp.md).

- Maintain [`_journal/JUDGE_VERSION_TRACKER.md`](_journal/JUDGE_VERSION_TRACKER.md) as the index of judging prompt, output-contract and harness versions, with links to their experiments and publications. Check it before judge preparation or revision work; update it when a version is created, renamed, superseded, tested, accepted or activated.
- Record the exact judge version name, UTC update time, parent/previous name, status, main change, input/output contract and prompt/bundle links. For executed runs also record the asset/source and publication window, selected worldview ID/hash/cutoff and actual availability, backend/model/reasoning, harness/validator/layout versions, result/evaluation links, completed versus pending counts and publication status.
- Keep judge versions separate from worldview construction versions, backend choices, run names and MCP export aliases. A different worldview with unchanged judging instructions is a new experiment, not automatically a new judge version. Never describe an old run as testing a newer unexecuted judge draft.
- Use new versions for material judging prompt, output-schema, input-layout, validation or processing changes. Preserve previous prompts, frozen bundles and run evidence; retain old paths or explicit rename/relocation records. Distinguish draft, prepared, partial/stopped, completed, reviewed/accepted and activated/published states. Offline checks do not establish model quality, and saved versions or tracker entries do not authorize inference, publication or service management.

## Light headline output recovery

Use [`worldview_judge/job.py`](worldview_judge/job.py) for new authorized unattended
jobs. It resolves the instrument's explicit `runner_resource` from active settings;
currently client runner v2.2-relay-client in `unattended_v12.py`. See
[the workflow](docs/light_unattended_workflow_v12.md) and
[full usage guide](docs/light_unattended_workflow_v1.md).
It freezes resolved settings/runtime and the judge's matching validator, uses a
durable checkpoint/OS owner lock, completes recovery/corrections automatically,
and writes final accepted/held/exhausted/untouched results. Do not substitute a
fixed historical Gold runner or require chat polling to advance job phases.
Use explicit `resume` for existing checkpoints; never rebase them on new active
settings. Component registration and offline tests do not authorize inference.

For new authorized seven-field light headline judging runs, follow
[`docs/light_worldview_judge_workflow_recovery_v3.md`](docs/light_worldview_judge_workflow_recovery_v3.md):
finish all planned initial messages, recover saved responses locally, then make
up to three corrective attempts per remaining technically unresolved headline in
post-plan rounds. Apply the frozen batch size (up to20), payload limit and worker
count selected through the shared scheduler, with a fully validated
real seed batch before concurrent followers. Count prior correction attempts
toward the same per-source limit. Accept an otherwise valid judgment by its exact,
unique expected numeric ID and join original text locally; changed or omitted
model text alone must never trigger a retry. Preserve the returned echo in audit.
Wrong/duplicate IDs and invalid judgment fields remain pending. Retain every
attempt. Do not retry accepted or semantic uncertain judgments.
These application-level corrections are distinct from transport retries. Apply
the failure-scope rules above: request-specific rejected sources stay in an audit
queue while untouched work continues; genuine backend-wide failures stop that
backend. Content rejections are not malformed-output correction targets. Hold
partial/uncertain delivery without blind replay. These rules supersede broader
stop-on-any-backend-error wording in older frozen workflow documents and runners;
implement changes through a new continuation version rather than editing them.
Use a new recovery result version and preserve frozen parent runs. This workflow
does not authorize unsolicited inference, publication or service management.

## Changelog and research journal

Keep this project's progress records in `_journal/`:

- `CHANGELOG.md`: material changes to MCP behavior, configuration,
  storage, schemas and processing workflows. Record what changed,
  its effect, verification, relevant files and any required manual restart.
- `RESEARCH_JOURNAL.md`: material experiments and findings. Record the
  question, instrument/date range, baseline versus candidate, worldview/
  prompt version, backend/model/settings, results, limitations and decision.
  Include cost and processing time when measured.

Before substantive work, read the relevant recent entries. Update the
appropriate record when a meaningful milestone is reached. For interrupted
work, record the checkpoint, remaining work/blocker and next step.

## Reusable knowledge

- Before substantive work, check `_journal/knowledge/` for relevant topic notes alongside recent journal entries.
- Keep reusable findings and current operating guidance in that folder. Name each file to match its topic and content; update an existing relevant note before creating another.
- Keep notes concise, date substantive updates in UTC, distinguish verified observations from hypotheses, and link evidence in its existing location. Record changed conclusions explicitly; keep chronological experiment history in the research journal.
- Never store secrets in knowledge notes. Saved findings do not override backend authorization or service ownership rules.

## Backlog

- Save user-requested backlog tasks in `_journal/backlog_worldview.md`. Keep open tasks and their updates in that file, with newest tasks first.
- Record the UTC date/time, status, relevant prompt/pipeline/model versions, scope, reason for the task, required change, verification criteria and links to existing evidence.
- Include message content alongside IDs so the issue is understandable without opening artifacts. For a long list, show up to three representative messages and link the complete list.

Keep entries concise, dated in UTC and newest first. Preserve previous
entries; add linked corrections rather than silently rewriting conclusions.
Record useful negative and unchanged findings.

Link reports and evidence in their existing folders; do not copy large
artifacts into `_journal`. Routine tests, reruns and cosmetic changes need
no separate entry unless they change a conclusion or operational behavior.


## 2026-11-02 — Shared Relay HTTP transport default

For any new Relay client, use llm_backend.relay_transport.make_executor and
config/relay_transport.json (currently python_api). Freeze the resolved choice
in run settings/protocol before processing; explicit zcode_node is supported.
Current selected headline runner2.3 and constructor1.7 copy Python dependencies
and profile. Existing snapshots retain their copied transport; never silently
switch an active/resumed job. Relay server remains Node and is unchanged: this
selection changes outbound model HTTP only. No automatic backend fallback.

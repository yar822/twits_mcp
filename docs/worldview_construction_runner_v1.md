# Versioned settings-driven worldview construction

Use `python -m worldview_create.job`. New preparation selects
`instruments[instrument].workflows.worldview_creation.runner_resource` from active
settings. The runner version is `worldview-construction-runner-v1.0`, implemented
in `worldview_create/construction_v1.py`. Historical drivers and saved runs are
preserved. This does not start services, select new source judgments, publish a
worldview or authorize model requests.

## Configuration and versioning

The construction workflow explicitly selects the runner resource. Its
`asset_settings.construction_bindings` maps runner, profile, evidence, bundle,
construction_prompt, refinement_prompt, diagnostics, judge_bundle and judge_prompt
to resources in that workflow. The profile contains the instrument, display name,
direction definition, source, channel ID and local archive path. No instrument
falls back to Gold. The evidence resource pins a dataset manifest, not a newest
filename lookup.

Operational values come from `defaults`, combined with recorded overrides:
backend, model, reasoning, provider identification, timeout, output allowance,
calendar lookback, evidence decisions, input layout, pre-delivery connection limit
and normal pacing. Required or unsupported values fail before model requests.
Runner v1 supports ZCode CLI through the existing budget-aware executor and the
light-worldview-v2.5.4 observed-strength schema. These are capabilities, not
default choices. A different prompt version with the same contract, different
dates, configured asset, reasoning or supported token allowance needs no runner
edit. Different processing behavior or an unsupported schema/backend requires a
new runner version. No backend fallback is performed.

## Prepare without inference

```powershell
.venv\Scripts\python.exe -m worldview_create.job prepare --instrument gold --cutoff-exclusive-utc 2025-10-20T00:00:00Z --run research/worldview_construction/gold/<new-name>
```

The start is computed by subtracting the configured calendar months from the
exclusive cutoff, clamping the day for shorter destination months. Gold's current
six-month setting gives 2025-04-20T00:00:00Z. `--start-utc` may assert this value;
a mismatch fails. `--overrides <json-file>` explicitly records permitted run
overrides, including a different calendar lookback.

Preparation uses the mandatory snapshot API, verifies the dataset seals/coverage,
filters include/uncertain according to settings, and checks original text against
the read-only archive. Model evidence contains only numeric source_id and full
text; metadata remains local. Retrospective selection availability is preserved.
The original source selection version is not relabelled as the current draft.

The run freezes settings, rendered prompts, local provenance, causal evidence,
pre-cutoff archive review pool, diagnostics, pure schema validator and complete
local code dependency closure. Python/Node/ZCode and optional undici dependencies
are pinned externally by hash; no credentials or mutable rate-controller state
are copied. Old accepted worldviews and old worldview-bound judge prefixes are
not construction inputs. Preparation and verification do not record actual use.

## Execute and review

```powershell
.venv\Scripts\python.exe -m worldview_create.job verify --run <run>
.venv\Scripts\python.exe -m worldview_create.job status --run <run>
.venv\Scripts\python.exe -m worldview_create.job construct --run <run> --key-file <external-private-key-file>
```

Construct makes one model request using the frozen backend choice, after
preflight. The durable existing executor retains every attempt and preserves
failed/uncertain delivery. There are no automatic semantic retries or guessed
JSON completions. Existing key-wide pacing, cooldowns and stops remain shared
with other project work. Actual processing start/resume records snapshot use;
a metadata failure is reported separately without rebasing the job.

Review `outputs/draft.json`, `draft_checks.json`, `draft_archive_scan.json` and
the original inputs before refinement. Create:

- `outputs/source_review.json`: `draft_sha256`, `source_payload_sha256`,
  `draft_checks_sha256` and `findings` (a list of concise strings).
- `outputs/real_headline_review.json`: `draft_sha256`, `archive_scan_sha256`,
  `causal_evidence_expanded: false`, and 1–12 reviewed examples with source_id,
  unchanged text, matched_topics and finding. Extra metadata is stripped before
  model input. Confirmation examples stay withheld. These examples repair
  retrieval; they cannot become additional causal citations.

```powershell
.venv\Scripts\python.exe -m worldview_create.job refine --run <run> --key-file <external-private-key-file>
```

Refinement retains the exact construction system/evidence prefix. It adds the
frozen refinement prompt and allowlisted reviewed findings. It makes one planned
request. Structural/lexical diagnostics do not establish model quality.

After reviewing the refined result and cited source evidence, create
`outputs/final_review.json` with `decision: "accept"`, `blocking_issues: []`,
`accepted_sha256` of refined.json, `diagnostics_sha256` of refined_checks.json and
`live_use_approved: false`. Unrecorded semantic changes are not accepted.

```powershell
.venv\Scripts\python.exe -m worldview_create.job finalize --run <run>
```

Finalization performs no inference. It saves the reviewed worldview with actual
availability, local retrieval rules, stripped judge reference and a companion
judge prefix bound to the new worldview hash/cutoff. It does not publish through
MCP or judge headlines. The cutoff is never represented as actual availability.

## Resume and immutable versions

```powershell
.venv\Scripts\python.exe -m worldview_create.job resume --run <run> --stage construct --key-file <external-private-key-file>
```

Use `--stage refine` for an interrupted refinement. Repeating construct/refine
without explicit resume fails. Identical completed executor requests are reused;
failed/uncertain requests remain held for reconciliation, not blindly replayed.
Review feedback cannot change an existing stage's request identity.

Verify, status, resume, execution and finalization launch the run's copied
bootstrap with isolated Python, verify all frozen hashes before importing code,
and do not read active choices. A settings promotion affects only new runs.
Existing legacy preparations use their original protocol/commands; they are not
retrofitted, migrated, resumed by this launcher or silently rebased.

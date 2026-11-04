# Claude through Relay

Status: offline verified, no Claude model requests performed by this change.
New headline runner **2.4** (`unattended_v14.py`) and constructor **1.8**
(`construction_v9.py`) support explicit ZCode or Claude backends. Prompt versions,
validators, source text, selected worldviews, existing results and publication
defaults are unchanged. ZCode/GLM remains the active inference default.

## Runtime and admission

One active Relay service serves both backends. Release `relay-1.1.0` accepts
ZCode key gates and Claude account gates while retaining `relay-rpc-v1` and the
identical scheduler implementation from `relay-1.0.0`. Each backend/account/key
uses a separate budget under the same policy: initial8/cap10, one-second starts,
fair admission, adaptive rate reductions and recovery. Multiple Claude jobs for
the same subscription share one account budget; they do not each get eight
slots. ZCode and Claude budgets are independent, not a combined global ten.

New workers use dedicated Python `D:\llm-runtime\python.exe` for orchestration.
GLM requests use its Python HTTPS transport. Claude requests use the official
standalone `C:\Users\Test\.local\bin\claude.exe`; add that executable separately
to application VPN rules if required. Relay remains a Node admission service,
with no model prompts, credentials or inference inside the server.

Claude admission identity is a hash of account/organization IDs read locally,
never OAuth tokens, email, login files or API keys. Preparation freezes that
identity, the native executable path/hash, requested model/effort and complete
runner/transport dependencies. Account or executable changes fail closed and
require an audited continuation. Claude auto-updates can therefore invalidate
a prepared job; do not rewrite its seals to bypass that check.

## Subscription and failure handling

The adapter retains the existing first-party **Pro** subscription and disabled
paid extra usage checks. No API-key fallback is supported. Tools, hooks, MCP,
session persistence and CLI transport retries are disabled as in the previous
adapter. Actual eligibility of supported model IDs still requires a separately
authorized native test; catalog/local configuration is not a live entitlement.

The old 10/30-second admission controller is not invoked by Relay Claude jobs.
Drain old non-Relay Claude jobs before cutover. Their recorded protected stops
and cooldowns are imported on first account-gate creation without modifying
the old state. Authentication/quota stops and temporary rate/server cooldowns
are scoped to the affected account. No stop is automatically cleared.

One Relay lease covers one native model invocation, with heartbeat and release
before local result recovery. This does not assert visibility into the CLI's
individual HTTP requests. Normalized HTTP status fields and invocation counts
are labeled in saved results; the original CLI stdout/result is retained.
Temporary explicit rate rejections with no generated output become delayed,
budgeted workflow tasks outside API capacity. Quota exhaustion stops the account.
Request-specific400 responses stay held. CLI timeouts, crashes, truncated stdout
and ambiguous connection failures stay held without blind resubmission.

Completed end-turn text, including malformed JSON, is preserved unchanged for
headline local recovery and up to three existing per-source corrective rounds.
Exact IDs join original text locally. A real, fully validated seed precedes
parallel followers; seed identity now includes backend/account/executable.
Construction retains its two-stage review protocol and durable supervisor;
temporary rate rejections use timestamped generations with a cumulative budget.
Completed construction schema failures remain saved for review, never transport
retries. Existing frozen runs retain all old code, settings, holds and budgets.

## Manual service cutover

Do this only after participating jobs and legacy Claude clients are drained.
Project service ownership requires the user to perform the restart; installation
and offline verification do not replace the live service.

```powershell
Set-Location D:\PY\202607_algo_mcp\twits_mcp
$llmPython = 'D:\llm-runtime\python.exe'
& $llmPython -m llm_backend.relay drain
& $llmPython -m llm_backend.relay stop
# Stop refuses active leases. If it fails, do not select or launch a replacement.
$relaySelectorHash = (Get-FileHash config\relay.json -Algorithm SHA256).Hash.ToLowerInvariant()
& $llmPython -m llm_backend.relay.select_release --release relay-1.1.0 --expected-sha256 $relaySelectorHash
& $llmPython -m llm_backend.relay start
& $llmPython -m llm_backend.relay status
```

Verify every command succeeds before continuing. Selection verifies immutable
release files, refuses any remaining endpoint, uses selector compare-and-swap,
and appends its journal. It never starts/stops services. Rollback uses the same
drain/stop/select/start sequence with `--release relay-1.0.0`, after all Claude
leases/jobs are drained. Prior ZCode scheduler state and policy remain unchanged.

## Explicit backend selection for a new job

The stable launcher accepts an override file at preparation. Examples below
prepare only; neither performs inference or changes the GLM default.

```powershell
& D:\llm-runtime\python.exe -m worldview_judge.job prepare --instrument gold --run <new-run> --sources <sources.jsonl> --start-utc <UTC-start> --end-exclusive-utc <UTC-end> --overrides config/workflow_overrides/claude_sonnet46_low_judge.json
& D:\llm-runtime\python.exe -m worldview_create.job prepare --instrument gold --run <new-run> --cutoff-exclusive-utc <UTC-cutoff> --overrides config/workflow_overrides/claude_sonnet46_low_construction.json
```

These examples explicitly pin Sonnet4.6Low, not a subscription/catalog alias.
The adapter also accepts the already supported explicit Sonnet5.5/Haiku5.5 IDs
with Low effort. Construction Claude output is capped at32768 rather than the
GLM constructor's65536; its conservative local context limit is200000 and is
identified as an assumption, not installed-provider metadata.

New authorized headline execution uses `worldview_judge.job run` or explicit
`resume --run <prepared-run>`. Construction uses `construct`, `refine`, or
explicit `resume --stage ...`; Claude needs no `--key-file`. ZCode still needs
its key. Snapshot settings are never reread from active configuration during
processing. Live Claude smoke tests, production runs, default backend changes
and publication are separate actions, not implied by this implementation.

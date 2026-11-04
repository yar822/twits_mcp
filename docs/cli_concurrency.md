# Shared Claude and ZCode concurrency harness

Both backends use the existing `twits_mcp.worldview_harness` queue, process
pool, checkpoints, decoder, main pass and one failed-only review pass. No
separate classification runner or background service was added.

| Setting | Claude CLI | ZCode CLI |
|---|---|---|
| Worker cap | 8 | 8 |
| Batch size | 20 headlines | 20 headlines |
| Ready-made profile | `llm_backend/config/claude_son55_low.json` | `llm_backend/config/zcode_glm53_low.json` |
| Profile model | Sonnet 5.5 Low | GLM-5.3 Low |
| Authentication | Saved official Claude Pro login | Explicit subscription API key through ZCode |
| Default start spacing | 10 seconds, shared across workers | 10 seconds, shared across workers |
| Throttled start spacing | 30 seconds | 30 seconds |
| First/repeated rate-limit pause | 10 / 30 seconds minimum | 10 / 30 seconds minimum |
| Recovery | Five clean minutes **and** ten clean successes | Same |
| Inline transport retries | None | Up to2 reconnects for proven pre-delivery failures only |
| Paid/backend/model fallback | None | None |

Eight workers means up to eight concurrent CLI attempts, not eight new starts
every ten seconds. Starts are spaced across the entire worker group. Without
throttling, eligible starts are approximately at 0, 10, 20, ... seconds.
The last-start interval, cooldown and Retry-After delay all apply, so the
effective first wait after a rate limit can exceed ten seconds.

## Shared implementation

- `src/twits_mcp/cli_rate_limit.cjs` contains the process-safe controller,
  atomic state updates, dynamic wait checks, recovery and fatal-stop latch.
- `zcode_rate_limit.cjs` re-exports it for compatibility with existing runs.
- ZCode's `zcode_key_guard.cjs` calls it immediately before the HTTP request.
- Claude's `claude_adapter.py` calls the same implementation through the
  local `cli_rate_bridge.cjs` and Python `cli_rate_limit.py` wrapper immediately
  before launching the unmodified native CLI. Node performs no network or
  authentication operations in this bridge.

The Python bridge uses the bundled local Node runtime already used by the
ZCode adapter. No Node package installation is required. If the controller
cannot run or its lock cannot be obtained, inference does not proceed ungated.

## Backend boundaries and failures

Backend choice remains explicit for each inference task. One harness invocation
selects one backend; this is not a load balancer that sends a failed Claude
request to ZCode or OpenRouter. Separate Claude and ZCode runs can coexist.

Within a run, all Claude workers use `run/rate_controller/claude_cli/`.
ZCode preserves `run/rate_controller/`. Separate runs have separate state;
this does not coordinate unrelated terminals or independent harness invocations
using the same account. Their subscription usage still shares account quotas.

For Claude, only an explicitly exposed temporary HTTP 429 is rate-retryable.
Explicit native `API Error` connection-reset/timeout/socket diagnostics and
inference subprocess timeouts also receive bounded transport recovery. They
pause new starts for 30 seconds and switch to slower pacing, using the existing
single failed-only review rather than relaunching the CLI within an attempt.
Three transport failures without a successful completed response stop the
backend. Authentication-preflight timeouts and unknown failures remain fatal.
Subscription session/week/usage-credit exhaustion is a fatal quota condition,
including when its status is 429. Ambiguous CLI/auth/backend failures stop.
Raw HTTP headers are not always exposed by the native CLI; an exposed numeric
Retry-After value is honored, otherwise the configured cooldown applies.
ZCode retains its existing 429/1302 distinction from quota errors.

A rate-limited main batch remains saved and may enter the existing single
failed-only review pass. There are no recursive reviews or hidden transport
retries. A rate-limited review remains pending. Successful semantic pending
judgments are preserved rather than reclassified automatically.

Quota/auth failures latch the controller into a stopped state so waiting
workers cannot launch another request. Already-started calls may finish.
The harness preserves their request files and raises an error. It does not
clear fatal state, log in again, enable paid credits, change models or reduce
to four workers automatically. Resolve the cause before a separately authorized
new run; do not delete state files to bypass a genuine quota limit.

Claude requires the existing Pro login and disabled paid extra usage; no API
credentials are accepted as fallback. Nominal API dollar estimates are kept
separate from actual billing, and subscription quota deltas remain unknown.

## Plans and execution

Validate/freeze a new Claude run without any inference:

```powershell
.\.venv\Scripts\python.exe -m twits_mcp.worldview_harness --backend claude_cli --policy llm_backend/config/claude_son55_low.json --input <frozen-input.json> --output worldview_judge/results/gold/<new-run> --plan
```

For ZCode, use `--backend zcode_cli` and its profile. After explicit user
authorization, `--execute` replaces `--plan`; ZCode additionally requires
`--key-file <private-key-file>`. Claude requires no key file.

To use four workers, copy the selected profile and set `workers` to 4. The
provider cap can remain 8: the global worker pool enforces the lower cap.
Choose a new output root when policy or transport provenance changes.
The existing Gold prompt, published classifications and MCP views are untouched.

## Shared fixed-system caching layout

New shared profiles use `"prompt_layout": "fixed_system_v1"` for OpenRouter,
ZCode/GLM and Claude. `worldview_harness.request_body` builds the same fixed
instruction-plus-worldview system text for every batch of a stage. Only the
frozen `worldview` field is moved: headlines, packets, earlier evidence and
validation feedback stay in the changing user message. JSON object keys in
the static worldview are serialized deterministically; values and list order
are retained. No criteria are recalibrated.

The dispatcher completes one actual batch per model/provider/system prefix
before sending parallel batches that share it. This warms the prefix without
a dummy model call. Successful cached responses seed this warm-up state on
resume. The ordinary worker caps, shared pacing, failure handling, main pass
and single failed-only review are unchanged.

- Claude CLI receives the fixed text through its existing system-prompt file;
  its native caching remains automatic. No direct Claude API or paid fallback
  is introduced.
- ZCode's one-request guard verifies the native CLI request, then preserves the
  shared system/user roles in the selected Z.ai Anthropic-compatible endpoint.
  The fixed system block carries an ephemeral cache marker. Default coding
  assistant instructions and flattened role labels are not added to the fixed
  request. `outbound_prompt.json` records the actual prompt without headers,
  credentials or native CLI metadata.
- OpenRouter gets a stable cache session key per model/provider/prefix. Explicit
  system-block markers are used for Anthropic and documented Alibaba routes;
  other routes retain automatic caching. The selected provider remains pinned
  and `allow_fallbacks=false` stays in force.

Results expose `cache_metrics` with raw provider usage, read/write counts and
whether those counters were actually reported. Missing counters remain null;
an unreported write count is not proof of zero writes. Provider support and
cache retention vary, so the layout enables reuse but does not guarantee hits.

Frozen policies that omit `prompt_layout` retain their original legacy layout
and recipe hashes. In particular, the paused `v2_son55_low` preparation and
saved GLM runs are not rewritten. A layout change requires a new run directory;
it cannot be silently mixed into an existing run's checkpoints.

The isolated three-batch GLM-5.3 Low test is stored in
`research/llm_benchmarks/glm53_low_fixed_system_cache_pilot`. It uses 60 cached units,
one sequential worker and one request per batch, with no review or full-run
resume. Its first request warms the prefix and the next two use different
headlines. Compare `summary.json` and `comparisons.jsonl` before adopting the
layout: cache hits alone do not establish equivalent classifications, and a
single generation per batch cannot distinguish layout effects from model
variability. Existing published results remain unchanged.

### Prepared Gold full-v2 Sonnet comparison

`research/headline_judging/gold/v2_son55_low` freezes the full-v2 prompt and the same cached 3,379
judgment units as `v2_glm53_low`, from August 3 through the October 20 cached
cutoff. The name `v2_son55_low` is reserved for its future separate MCP view;
preparation does not publish or add that view. Topic selection, deduplication,
packets, earlier context and 76 upstream uncertainties are reused unchanged.
Only the judge stage is prepared for Sonnet 5.5 Low.

The finite preparation wrapper uses the existing grouped-Gold runner and shared
dispatcher; it adds no inference queue or retry loop. The frozen profile has
8 workers, batches of 20, a 32,768-token output cap and one failed-only review.
It requires the official Claude Pro login with paid extra usage disabled.

Verify preparation with zero CLI/model calls:

```powershell
.\.venv\Scripts\python.exe -m twits_mcp.gold_claude_prepare --plan
```

Execution is a separate, explicitly authorized action:

```powershell
.\.venv\Scripts\python.exe -m twits_mcp.gold_claude_prepare --execute
```

Repeating execution resumes this run's checkpoints and preserves valid semantic
pending. Authentication/quota failure stops without fallback. Preparation does
not establish live account quota or model availability; the existing native CLI
preflight runs only at execution. No Telegram fetch, publication or service
restart is part of these commands.

After explicit authorization to recover a legacy connection stop, the same
finite wrapper accepts `--execute --recover-connection`. It verifies cached
native diagnostics, archives the fatal state/failed records and hashes all
existing checkpoints before resetting only that audited transport stop. It
does not clear quota/authentication failures or replay successful batches.

## Verification

### Gold source-selection setup3

New direct `worldview_create.evidence_selection` runs use pipeline v2.4. The first
uncached batch runs alone. Its backend response, source rows and cache writes
must all validate before any remaining batch is submitted. A bad seed stops the
run; independently valid seed rows are retained. If all sources are already
cached under the same scope, no seed request is made.

After the gate opens, bounded parallel waves use an explicitly configured
`ZCodeCLI(normal_interval_ms=1000)`. The existing key-wide Node controller still
enforces actual start spacing, degraded30-second pacing, cooldowns and fatal stops.
This optional adapter setting leaves other callers' default10-second spacing
unchanged. Worker and batch defaults remain8/20, with explicit up to20 workers.

The manifest/cache scope records `validated_seed_then_parallel` and1000ms normal
spacing; `scheduling.json` and the summary record seed identities, completion,
gate status/time and submitted follower batches. It is a real first batch, not
an additional warm-up inference. Prompt v2 is unchanged. New implementation/
dependency hashes distinguish revisions from old frozen runs and source-cache scopes;
historical evidence is retained without implicit migration or reclassification.
Setup3 supports reuse on the tested GLM route but does not guarantee a cache hit.

### Bounded ZCode connection recovery

The native guard permits up to3 connection attempts for one logical request.
Only temporary DNS/connect failures, connect timeouts, or an ECONNRESET explicitly
reported before secure TLS establishment can be retried. Each attempt acquires
the existing credential-wide gate and respects its cooldown, degraded pacing and
fatal stop. A retry uses a fresh dispatcher/connection. The CLI's own retries and
continuations remain disabled. No automatic stop reset or backend fallback.

Unknown-delivery socket resets, header/body timeouts, partial output, HTTP errors,
authentication/quota failures and invalid model JSON are not replayed by this
transport path. Attempt logs record safePreSend/willRetry; Python results record
connection_attempts, safe_connect_retries, delivery_status and original failures.
`inference_requests` counts attempted connections, not proven delivered inference
jobs. A successful recovery has one HTTP response despite earlier connect errors.

### Generic prompt and per-asset references

`prepare_selection` accepts a generic `prompt_template` path and `asset_settings`
dictionary together. The same template substitutes asset_name and asset_aliases;
evidence_reference_pattern controls local quote identity validation. Rendered
prompt, template, settings, hashes and instrument identity are frozen per run.
The CLI exposes `--prompt-template` and `--asset-settings` for preparation.

The Gold profile `config/worldview_construction/gold_evidence_asset_v1.json`
explicitly permits precious-metal group moves per user instruction. It does not
make silver-only reports Gold references. Alias matching is an identity check,
not proof of a concrete event or causal attribution. Legacy default promptv2 and
its explicit-Gold default validation remain available unchanged; generic-candidate
runs supply the new profile explicitly and are not promoted implicitly.

Use mocked Claude/ZCode transports for main/review/resume checks and local
Node processes with millisecond test intervals for pacing. The tests verify
eight-process shared spacing, existing waiters observing new throttling,
Retry-After, recovery, backend isolation, fatal stops and quota-vs-rate handling.
No live inference or service restart is needed to test the controller.

# Shared LLM execution

This is the canonical Python package for finite model requests. Importing it performs
no authentication, inference, scheduling, or process startup.

```text
llm_backend/
  execution.py       explicit configuration, one-shot execution, saved outcomes
  pool.py            fair concurrent dispatch, worker/provider caps, budgets, resume
  files.py           UTC timestamps, hashes, atomic records
  parsing.py         generic JSON and text-stream parsing
  prompt_layout.py   reference layout and provider cache metrics
  rate_limit.py      process-safe CLI pacing bridge
  runtime/           mutable ZCode/Claude rate-controller state (ignored, not packaged)
  adapters/
    openrouter.py    one HTTP attempt on the explicitly selected route
    zcode.py         GLM API-key transport through the existing guarded CLI
    claude.py        existing subscription-only CLI transport
    *.cjs            shared rate controller, bridge and network guards
```

Worldview prompts, headline selection/deduplication, stage orchestration, schema
validation and trading rules remain in their workflows. `fixed_messages`, the old
worldview-specific layout, stays in `twits_mcp.prompt_layout`; generic layout helpers
are shared here. The active headline harness is `worldview_judge/harness.py`; its
thin dispatcher adapter uses the shared request pool.

## API

The local OpenRouter key is `_secrets/openrouter_api.txt`; `.env` records its
absolute path as `OPENROUTER_API_KEY_FILE`. For shared execution and CLI workflows
that require an explicit key path, pass that file as `key_file` / `--key-file`.
This configures credentials only; backend selection still requires authorization
for each inference task. `_secrets/` is excluded from Git.

```python
from llm_backend.execution import ExecutionConfig, execute
from llm_backend.prompt_layout import reference_messages

config = ExecutionConfig(
    backend="zcode_cli", model="GLM-5.3",
    provider_slug="zcode-cli", provider_response_name="Z.ai via ZCode CLI",
    reasoning_effort="low",
)
messages = reference_messages(instructions, frozen_reference, current_input)
# A live call requires user authorization for this task and selected backend.
result = execute(config, messages, root=new_output_directory,
                 provenance={"workflow": "my-workflow/v1"},
                 key_file=private_key_path)
```

Every independent worker can call the same API. API-key transports automatically
share their credential's controller across runs. There is no retry, fallback backend,
worldview rebuild or automatic failed-result review inside `execute`.

ZCode and OpenRouter derive the controller from backend plus the key's contents:
`runtime/<backend>/credentials/<fingerprint>/state.json`. The fingerprint is
domain-separated SHA-256; the key is never saved in runtime state or manifests.
Different filenames, runs, models, providers and workers using that same key share
the gate. Different keys/backends remain separate. Legacy directory hints cannot
override API-key pacing. No key needs to be read during plan-only or mocked runs.

ZCode keeps its existing ten-second normal spacing and thirty-second slow spacing.
OpenRouter starts requests at least 0.5 seconds apart normally and five seconds
apart after rate limiting, honoring longer provider Retry-After cooldowns. It
shares cooldowns and authentication/quota stops across providers.
This is not a claimed vendor requests-per-minute or concurrency limit; none is
verified for OpenRouter; these are configured pacing settings. The shared bridge
requires the existing local Node runtime.
Schema/request failures remain run-level; credential stops cannot be cleared by
another run's success. Account quotas shared by multiple distinct keys require an
explicit account grouping; no such grouping is inferred.

`runtime_state.reconcile_key` performs explicit offline migration with source and
destination locks, conservative maxima/cooldowns/failures, and preserved stops.
It keeps the originals and byte-identical snapshots plus a manifest, never resets
a live gate, and is idempotent. Historical paths in request records remain unchanged.

Claude uses subscription login, not an API key. Its standalone adapter uses
`runtime/claude_cli/state.json`. Its concurrent dispatchers retain run gates under
`runtime/claude_cli/runs/<scope>/`;
`rate_limit.scoped_rate_directory(backend, run_root)` derives its stable path.
These subscription gates and their saved stop conditions are unchanged by API-key
reconciliation. Explicit subscription directory overrides remain supported.
Migration manifests map the original locations to the relocated state files.
Request prompts, responses, journals, classification checkpoints and audit logs
remain with their original run; they are evidence, not shared runtime state.

For concurrent prepared requests, use `pool.PoolPolicy`, `ProviderRoute`, `Request`,
`RequestDispatcher` and `worker_pool`. Supply an explicit backend/model/provider,
a body factory, and request identities derived from the complete request and its
configuration/provenance. Identities are also checkpoint keys: do not reuse an ID
for different input. `Request.group` controls fair scheduling and provider affinity;
`payload` is opaque to the pool. Body construction runs in the controller process;
the selected transport runs in spawned workers with independent request streams.

The pool owns global/provider caps, finite cost reservations, bounded transport
attempts, prefix warmup, request journals and checkpoint reuse. CLI routes allow
one transport attempt and never fall back to another backend. The caller chooses
when to submit a failed-only review; the pool does not create reviews or decide
headline stages. Worldview validation and main/review barriers remain in
`worldview_judge.harness.Dispatcher` and the surrounding workflow.

Exactly identical completed calls reuse their saved outcome and original availability.
Failed or interrupted calls remain explicit; they are never resent automatically.
Generic parsing does not prove citation accuracy, novelty, or market significance.
The calling workflow must validate those fields before using a parsed response.

## Compatibility and records

The old modules remain usable:

- `twits_mcp.llm_execution` aliases `llm_backend.execution`.
- `twits_mcp.llm_transport` aliases `llm_backend.adapters.openrouter`.
- `twits_mcp.zcode_adapter` aliases `llm_backend.adapters.zcode`.
- `twits_mcp.claude_adapter` aliases `llm_backend.adapters.claude`.
- `twits_mcp.cli_rate_limit` aliases `llm_backend.rate_limit`.
- `twits_mcp.worldview_harness` aliases `worldview_judge.harness`; its old CLI
  and `twits-worldview` entry point remain usable.

These are the same module objects, preserving existing monkeypatch points and
adapter identity. Legacy `src/`-only research imports also resolve the root package.
Old `.cjs` paths delegate to the packaged canonical resources.

New shared-execution records use `shared-llm-execution/v2` and hash the actual
canonical Python/Node dependencies. V1 records and frozen experiment bundles are
unchanged. To avoid accidentally repeating a request after code relocation,
`execute` rejects an old-executor output root and requires a new explicitly chosen
root. This does not reclassify or rewrite any historical results.

The wheel explicitly includes this root package, all three adapters and all Node support
files, alongside `twits_mcp` and the active `worldview_judge` harness. Saved results,
frozen version bundles and credentials are excluded. There is no separate environment or background service.
Running MCP processes are user-managed; reload updated imports on the next manual
restart when needed.

## Explicit execution profiles

Canonical JSON profiles are packaged under `llm_backend/config/`:

- `claude_son55_low.json`: Sonnet 5.5 Low, 8 workers, batches of 20, fixed-system caching.
- `zcode_glm53_low.json`: GLM-5.3 Low, 8 workers, batches of 20, fixed-system caching.
- `openrouter_deepseek_fp8.json`: the saved DeepSeek/provider policy, explicitly OpenRouter.

The judge CLI requires `--policy` for both plan and execute. Execute also requires
`--backend`, matching that profile. No unmentioned backend/model is selected.
Profiles are defaults for new experiments; `execution_binding.json` and `recipe.json`
retain the resolved per-run settings. Saved request records remain the authority
for actual token caps, usage and provider responses. Secrets are never bundled.

Original `config/worldview_harness_*.json` copies are retained for historical callers
and hash provenance. They are not deleted or silently rewritten. New examples use
the canonical paths. Worldview criteria and prompts do not belong in these profiles.

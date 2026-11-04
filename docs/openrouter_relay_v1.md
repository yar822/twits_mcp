# OpenRouter/DeepSeek through Relay

Status: implemented/offline verified; paid execution and Relay1.4 activation are
separate. GLM remains the active default. Existing frozen jobs, prompts,
worldviews, validators and publications are unchanged.

## Route and key

OpenRouter calls originate directly from **D:\llm-runtime\python.exe**, using
verified Python HTTPS to `https://openrouter.ai/api/v1/chat/completions`.
Relay only admits requests; Node does not make the model HTTP call.

The worker reads `_secrets/openrouter_api.txt` locally at processing time.
Preparation never reads/copies the key. No secrets or model inputs are sent to
Relay. All OpenRouter jobs with that key share its one admission budget;
other providers retain independent budgets.

`config/openrouter_relay_v1.json` is the copied/frozen routing resource:

- Model: `deepseek/deepseek-v4.1-flash-1017`.
- Only upstream: `inference-net/fp8`, response provider `InferenceNet`, FP8.
- Fallbacks disabled; routing/parameter requirements enforced.
- Prompt/completion price ceilings:0.2/0.6USD per million tokens, retained from
  the existing saved policy. These are ceilings, not a quote or total-run budget.
- Context1040000 and output ceiling65536 from the checked provider configuration.
- Wire reasoning is explicitly **disabled**, preserving the existing OpenRouter
  body behavior. The workflow's legacy `reasoning: low` field is a compatibility
  value here, not a claim of low-effort thinking in the API request.

The public catalog check confirms this model/tag/provider/quantization and
supported parameters; it does not validate the saved key, balance, entitlement,
live routing or model quality. Evidence is linked in the implementation report.
The older multi-provider/20-worker saved profile is preserved but not selected.

## Scheduling and safety

MCP-managed **relay-1.4.0** adds canonical OpenRouter credential gates and the
third profile in `config/relay_provider_policies_v2.json`: start8/cap10/1s.
The old two-provider profile file is unchanged for historical releases and safe
rollback. Existing ZCode/Claude effective policies and fingerprints are unchanged.
MCP still starts/stops Relay; lifecycle1.3 behavior is retained verbatim.

New judge processing2.5/unattended_v15 and constructor1.9/construction_v10
freeze routing/caps/runtime dependencies. Their default model remains GLM.
Real validated seed admission, three corrective rounds, source ID joins, holds
and prior budgets remain intact. Complete malformed model JSON goes to local
headline recovery/corrections outside API capacity. Raw HTTP envelope/model text,
actual provider/model, usage/cache fields and reported cost are retained.

Only positively proven connect-before-send failures are transport retry targets.
Send resets, partial reads, incomplete responses and uncertain delivery stay
held; no blind replay. Temporary429 honors Retry-After and adapts this key's
capacity.401/402 protect the affected key; explicit moderation403 holds only
the rejected sources. Routing/model mismatch stops the job without accepting
the output or switching providers. No automatic credential-stop clearance.
Legacy non-Relay OpenRouter clients must be drained before sharing the key;
they do not participate in Relay's lease budget. Existing legacy key stops and
cooldowns remain in the same key gate and are never reset by this integration.

## Activate once after stopping MCP

The currently running MCP/Relay service is not replaced by this implementation.
Stop MCP normally first and wait for its Relay child to exit. Then run:

```powershell
Set-Location D:\PY\202607_algo_mcp\twits_mcp
$relaySelectorHash = (Get-FileHash config\relay.json -Algorithm SHA256).Hash.ToLowerInvariant()
& D:\llm-runtime\python.exe -m llm_backend.relay.select_release --release relay-1.4.0 --expected-sha256 $relaySelectorHash
uv run twits-mcp streamable-http --host 127.0.0.1 --port 8020
```

Selection verifies seals/profiles, refuses any live endpoint and journals the
change. Do not separately start Relay. Profiles activate through the selected
release, not a workflow snapshot. Later profile migrations use the selected
profile file; OpenRouter is keyed under runtime/openrouter/credentials.

## Explicit use for a new authorized workflow

Prepare only (no model calls):

```powershell
& D:\llm-runtime\python.exe -m worldview_judge.job prepare --instrument gold --run <new-run> --sources <sources.jsonl> --start-utc <UTC-start> --end-exclusive-utc <UTC-end> --overrides config/workflow_overrides/openrouter_deepseek_judge.json
& D:\llm-runtime\python.exe -m worldview_create.job prepare --instrument gold --run <new-run> --cutoff-exclusive-utc <UTC-cutoff> --overrides config/workflow_overrides/openrouter_deepseek_construction.json
```

New authorized execution uses the stable launchers' run/resume or
construct/refine commands. The default project key path needs no key argument;
an explicit `--key-file` overrides its local path without copying contents.
Resume uses frozen routing/caps, never current profile edits. No inference,
publication, backend-default change, balance check or paid probe is authorized
merely by registering/preparing this implementation.

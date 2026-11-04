# OpenRouter provider preferences

2026-11-03 update: ordered routing is now integrated into versioned clients and
registered for new runs. See [current integration and MCP activation](openrouter_routes_v2.md).
The pending-runtime description below records the earlier settings-only state.

`config/openrouter_model_routes.json` records user-selected provider orders:

| Model | First | Second |
| --- | --- | --- |
| `deepseek/deepseek-v4.1-flash-1017` | `deepinfra/fp8/priority` | `deepseek` |
| `deepseek/deepseek-v4-pro-0813` | `deepseek` | `baidu/fp8` |

Each model permits fallback only between its two listed endpoints. No fallback
to other providers or models is requested. Both endpoint lists were verified
through the public OpenRouter catalog on 2026-11-03; no key or paid call was used.

These preferences are saved settings, **not active routing**. The existing
OpenRouter Relay client accepts only its frozen single-provider binding. A new
version must consume and freeze this model-route map, validate either returned
provider, and resolve model-specific price caps/reasoning/output limits before
activation. DeepSeek reports unknown quantization, so a global FP8 filter would
incorrectly exclude it. Existing snapshots and the original Flash/InferenceNet
profile are preserved.

Catalog sources: [Flash endpoints](https://openrouter.ai/api/v1/models/deepseek/deepseek-v4.1-flash-1017/endpoints),
[Pro endpoints](https://openrouter.ai/api/v1/models/deepseek/deepseek-v4-pro-0813/endpoints).

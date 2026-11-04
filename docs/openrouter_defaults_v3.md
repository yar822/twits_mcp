# OpenRouter model settings

New judging runner2.7 and construction runner1.11 freeze
`config/openrouter_model_routes_v3.json` for explicit OpenRouter jobs.

| Model | First provider | Second provider |
| --- | --- | --- |
| DeepSeek V4.1 Flash 1017 | `deepinfra/fp8/priority` | `deepseek` |
| DeepSeek V4 Pro 0813 | `deepseek` | `baidu/fp8` |

There are **no price caps**. The request omits `provider.max_price`.
Reasoning is **default**: the request omits `reasoning`, `reasoning_effort` and
`thinking`, letting OpenRouter/model/provider defaults apply. This does not
guarantee reasoning is disabled or select a fixed effort level.

Use the explicit override for authorized new preparations:
`config/workflow_overrides/openrouter_deepseek_flash_v3.json` or
`config/workflow_overrides/openrouter_deepseek_pro_v3.json`.
GLM workflow defaults remain unchanged. Existing frozen jobs retain their old
price/reasoning policy; changing a saved job requires an audited continuation.

Model HTTPS still uses `D:\llm-runtime\python.exe`, the existing project key
and Relay1.4 shared OpenRouter admission budget. Ordered provider fallback stays
inside the requested model, restricted by the endpoint allowlist. Output limits,
validated seed admission, raw response audit and uncertain-delivery holds remain.

These are client/settings changes: an already running Relay1.4/MCP does not need
a restart. Stable launchers select the registered clients when preparing new jobs.
No paid inference is performed by installation or preparation.

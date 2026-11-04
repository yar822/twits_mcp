# OpenRouter DeepSeek Low reasoning

The configured default for both OpenRouter DeepSeek models is **Low**.
New judging runner2.8 and construction runner1.12 freeze
`config/openrouter_model_routes_v4.json` and send:

```json
"reasoning": {"effort": "low"}
```

| Model | First provider | Second provider |
| --- | --- | --- |
| DeepSeek V4.1 Flash 1017 | `deepinfra/fp8/priority` | `deepseek` |
| DeepSeek V4 Pro 0813 | `deepseek` | `baidu/fp8` |

Price caps remain removed. The model is fixed and provider fallback is restricted
to its listed endpoints. Python HTTPS, Relay shared key capacity, output limits,
validated seed admission and uncertain-delivery holds remain unchanged.

Use the current explicit OpenRouter overrides for authorized new preparations:
`config/workflow_overrides/openrouter_deepseek_flash_v4.json` or
`config/workflow_overrides/openrouter_deepseek_pro_v4.json`.
GLM remains the workflow backend default; this change sets the reasoning default
when OpenRouter is explicitly selected, rather than changing the backend choice.

Existing frozen runs retain their saved reasoning policy. Use an audited
continuation to change a saved run. New client/settings selection needs no MCP
or Relay1.4 restart. No inference is launched by preparation or registration.

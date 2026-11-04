# GLM-5.3-Flash through OpenRouter

The explicit OpenRouter binding is:

```json
{
  "backend": "openrouter",
  "model": "z-ai/glm-5.3-flash",
  "reasoning": "low",
  "provider_order": ["together", "baseten/fp8", "z-ai/fp8"]
}
```

`config/openrouter_model_routes_v5.json` holds the frozen route configuration.
Select `config/workflow_overrides/openrouter_glm53_flash_v1.json` for an authorized
new judging or construction preparation. Existing judge2.8/constructor1.12 clients
already support this binding; no runtime code change or MCP restart is required.

Requests go to OpenRouter with `_secrets/openrouter_api.txt`. `z-ai/fp8` is an
upstream endpoint selected by OpenRouter, never a switch to the separate Z.ai
account. The direct `zcode_cli`/`GLM-5.3-Flash` route continues to use
`_secrets/zcode_api.txt`. Backend and key identity define distinct Relay gates;
model names do not select credentials. There is no cross-backend fallback.

The wire request sends `reasoning: {"effort":"low"}`, no price caps, and provider
`order` plus `only` with fallback allowed solely between the three listed
endpoints. Returned model/provider identities must match the frozen binding.
Profile limits are1040000context/65536output; the judging executor retains its
32768output ceiling, while construction validates against its own frozen limit.

This model shares the same OpenRouter-key admission budget with DeepSeek. The
requested15start/20maximum policy is governed by the active Relay release and
[staged capacity cutover](openrouter_capacity_v3.md), not by this model profile.
Job-specific worker limits still apply. Dedicated Python owns model HTTPS;
Claude and direct ZCode routes retain their existing budgets and identities.

GLM-5.3 through ZCode remains the workflow backend default. DeepSeek profiles
are unchanged. New preparations copy the complete model map and selected binding;
saved runs retain their original settings. No model call is authorized merely
by registering this profile. See [Low reasoning](openrouter_low_v4.md) for the
existing client behavior and [OpenRouter endpoints](https://openrouter.ai/api/v1/models/z-ai/glm-5.3-flash/endpoints)
for the public provider catalog. Offline tests do not establish real account
entitlement, live model quality or billing.

# Ordered OpenRouter routes through MCP-owned Relay

New judging runner 2.6 and construction runner 1.10 freeze
`config/openrouter_model_routes.json` and use dedicated
`D:\llm-runtime\python.exe` for OpenRouter HTTPS. The key stays in
`_secrets/openrouter_api.txt` and is read only during processing.

| Model | First | Second |
| --- | --- | --- |
| `deepseek/deepseek-v4.1-flash-1017` | `deepinfra/fp8/priority` | `deepseek` |
| `deepseek/deepseek-v4-pro-0813` | `deepseek` | `baidu/fp8` |

The request uses provider `order` and `only` with `allow_fallbacks=true`.
OpenRouter may try the listed second provider within the same HTTP request;
no model fallback or client replay of uncertain delivery is introduced.
Returned provider/model identity must belong to the frozen binding. Response
provider names identify the provider, not its precise endpoint variant; the
endpoint restriction is enforced by the request's OpenRouter allowlist.

Flash retains price caps of $0.20 input/$0.60 output per million tokens.
Pro has separate caps of $1.40/$4.00. A provider above a cap is excluded even
when listed; DeepSeek time-dependent pricing may therefore exclude it for
Flash. Reasoning remains disabled, and no global quantization filter excludes
DeepSeek's unknown quantization. These are operational caps, not price quotes.
Model output/context limits remain frozen per run.

GLM remains the workflow default. Select either explicit override for an
authorized new preparation:
`config/workflow_overrides/openrouter_deepseek_flash_v2.json` or
`config/workflow_overrides/openrouter_deepseek_pro_v2.json`.
Stable launchers remain `python -m worldview_judge.job` and
`python -m worldview_create.job`. Resume old runs with their existing frozen
runtime and binding; never rebase them on these profiles.

Relay 1.4 supplies the OpenRouter budget, starting at 8 with cap 10 and 1000ms
normal spacing, shared by cooperating judge/construction jobs using the same
key. Claude retains its native runtime; ZCode/Claude policies remain unchanged.

A one-time `config/relay_pending_release.json` stages audited Relay 1.4 selection
for the next MCP startup. MCP first owns the lifecycle lock and waits for any
previous child to finish, then applies the selector only if its expected hash
still matches and no Relay endpoint remains. Failures stop startup rather than
starting the wrong release. Applied selection is recorded in the existing Relay
journal and the pending file becomes `relay_pending_release.applied.json`.
There is no service restart during installation. Stop/start MCP normally once;
no separate Relay command is needed. Subsequent starts retain the selected
release, with no recurring upgrade or automatic rollback.

Old releases, frozen clients, results and delivery holds remain intact. New
runtime integration is tested offline; real endpoint routing, key balance and
model quality require authorized calls after activation.

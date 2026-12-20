# Caller-selected reasoning effort

New Relay clients use `llm_backend.relay_backend_v8` for frozen bindings and
`llm_backend.relay_transport_v8` for adapter selection. Gold judging selects
runner `light-unattended-runner-v2.19-user-effort` and construction selects
`worldview-construction-runner-v1.19-user-effort`. Both stable job launchers
accept an overrides JSON with the caller's `reasoning`.

Supported Claude efforts are `low`, `medium`, and `high` for Sonnet 4.6.
Sonnet 5.5 and Haiku 5.5 additionally accept `xhigh` and `max`.
The native CLI receives the exact effort with `--effort`.

Codex Luna accepts `low`, `medium`, `high`, `xhigh`, and `max`.
Terra and Sol additionally accept `ultra`, according to the installed model
catalog. The standalone wrapper supports
`python -m llm_backend.adapters.codex_relay_v3 --effort high --output result.json`
with a prompt on stdin. The profile supplies the model when `--model` is omitted.

Direct Z.ai retains its supported `low`, `high`, and `max` values.

OpenRouter callers supply their model and effort as nonempty strings. There
is no client allowlist of those strings. The provider validates support for the
selected model. The adapter sends the value unchanged in
`reasoning.effort`. Requests still require an explicit route profile and
OpenRouter key binding. To use a model beyond the saved route map, callers
supply its entry through `openrouter_policy` when freezing a binding, or
register a new route map for workflow preparation.

For example, after selecting Claude/Sonnet for a new job, its overrides JSON
can include `"reasoning": "high"`. For an OpenRouter binding use the desired
model and effort in `model` and `reasoning`. Both values are frozen in the
run and recorded alongside request evidence. A request that differs from its
frozen effort is rejected before sending.

The current defaults continue to come from active workflow settings. Existing
prepared jobs resume with their frozen clients. Changing an existing job's effort
requires an audited continuation. Relay admission, pacing, cooldowns and budgets
apply to all efforts on the same backend account/key.

Verification used mocked native CLI and HTTPS requests, six workflow snapshots,
and stable launcher selection. No live model call was made for this change.

[Claude effort reference](https://platform.claude.com/docs/en/build-with-claude/effort)

The current standalone Codex wrapper is v3, using profile
`llm_backend/config/codex_luna_low_v2.json` and the installed desktop CLI.
A live Luna Low call on December 5, 2026 returned `LUNA_CURRENT_OK`.

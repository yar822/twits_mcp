# Python API transport for Relay

`llm_backend.adapters.python_api_relay_v1.PythonAPI` implements the existing
single-attempt transport(job) contract. Wind execution.transport selects it;
other MCP workflows and their active settings are unchanged. No restart required
for new wind processes; Relay is unchanged and must already be available.
Same Z.ai Anthropic endpoint, API key and zcode_cli credential admission namespace.
Only transport differs. No OAuth/CLI startup, Node TLS or optional SDK dependency.

Constructor receives scheduler_lease, scheduler_policy and connect_timeout_ms,
with existing Python Scheduler client. Explicit verified TLS connect precedes
HTTP send, allowing connect-only failures to be proven unsent. Any send/read
error after connect is uncertain. No internal HTTP retry/redirect or fallback.
Existing workflow owns retry limits and one conditional output correction.
Heartbeat10s, durable streamed bytes, release after stream completes/errors.
Original SSE/text/metadata, usage/cache counts and request body are saved with
same receipt contract, without storing key or authorization headers.

Wire contract matches current Node guard's model/system/user/cache_control,
thinking enabled, output_config effort, max_tokens and stream. CLI-specific
random metadata/undefined settings are omitted. Model quality and cache hit
rates are not guaranteed identical. Endpoint/key remain unchanged.

12 synthetic adapter tests passed plus29 consumer workflow tests including
Python routing/concurrency, continuation retry budget and isolated Relay RPC.
First pending real historical seed validates live response before followers.

# Relay Python API default

New runners use the shared config/relay_transport.json default (python_api).
The selected transport is frozen as protocol.api_transport; existing saved jobs
resume from their copied runner and transport. Explicit zcode_node stays supported.
Same key, Z.ai endpoint, model, prompt, cache controls and output contract. Only
HTTP transport changes. Shared Relay admission/leases/cooldowns are unchanged.
No automatic transport fallback, service restart, inference or publication.
See docs/python_api_relay_v1.md and llm_backend/relay_transport.py.

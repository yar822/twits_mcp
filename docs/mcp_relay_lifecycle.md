# MCP owns Relay

2026-11-03: an explicit one-time pending selector activates Relay1.4 on the next
MCP startup, before its child starts. See [ordered OpenRouter activation](openrouter_routes_v2.md).

After Relay readiness/ownership validation, MCP prints a startup line to stderr
showing the running Relay release/PID and configured backend profiles. Other
installed releases are omitted from this message. Configured backends do not
imply tested credentials or model availability. stderr keeps stdio MCP protocol output clean.

MCP and Relay now share one normal start/stop entry point. Start MCP with the
existing stdio or HTTP command; its selected Relay1.3 child starts automatically
before MCP serves clients. Starting either process performs no inference.

```powershell
uv run twits-mcp
# or
uv run twits-mcp streamable-http --host 127.0.0.1 --port 8020
```

The lifecycle wraps the host process, not the per-client FastMCP lifespan.
Disconnecting a client does not stop Relay. On MCP exit/Ctrl+C/stdioEOF, Relay
blocks admissions and cancels reserved-but-unsent starts, allows existing calls
to finish for up to30seconds, audits unresolved deliveries and exits. No model
worker, collector or unrelated service is killed. Scheduler SQLite state, holds,
cooldowns, learning and request receipts are never cleared.

Use `--relay-shutdown-timeout 120` to extend that grace period (1..3600seconds).
HTTP's existing `--shutdown-timeout` separately bounds connection draining.
After grace expires, the scheduler stops even if external model workers remain;
their delivery remains uncertain until saved evidence is reconciled. It is not
safe to blindly restart their model requests.

Relay is a hidden child with a parent stdin pipe. If MCP is abruptly killed,
OS pipe closure triggers the same bounded drain/exit without relying on reusable
PIDs. If Relay exits unexpectedly, a monitor requests MCP shutdown as well;
there is no invisible child-restart loop. A new MCP startup waits for a previous
dead parent's Relay to finish draining, but refuses to adopt/replace a live
unowned service or a mismatched release/configuration. A process-wide file lock
prevents two MCP hosts from owning this repository's Relay concurrently.

Current `python -m llm_backend.relay start` deliberately directs the operator to
start MCP instead. `status`, `drain` and `stop` remain maintenance diagnostics;
manually stopping the owned Relay also shuts down MCP through its child monitor.
The release selector is still the only server-release selection. Provider8/10/1s
profiles, stable relay-rpc-v1 clients, native Claude/dedicated Python model
transports, prompts and inference/publication defaults are unchanged. Older
immutable Relay releases retain their historical standalone behavior for audit.

Lifecycle audit is in `llm_backend/runtime/relay/mcp_lifecycle.jsonl`; stdout and
stderr are redirected to Relay runtime logs so MCP stdio framing stays clean.
Endpoint tokens and credentials are not written into lifecycle audit/settings.

This implementation was checked with mocked processes/RPC, finite Node lifecycle
and SQLite tests, plus a real finite OS parent-exit/pipe-closure drill. No actual
MCP or test Relay service was started for verification. The currently running
standalone Relay is stopped during installation; the user restarts MCP once to
load the new source and create the managed child. No boot entries, scheduled
tasks, inference or publication are installed by this change.

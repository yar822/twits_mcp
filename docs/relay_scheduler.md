# Relay

MCP now owns the selected1.3.0 Relay child; use [MCP/Relay lifecycle](mcp_relay_lifecycle.md)
for normal startup/shutdown. Provider-specific admission settings are
documented in [Relay provider settings](relay_provider_policies.md). Older release
descriptions below remain historical; the active selector still determines the
one running service.

## Dedicated outbound Python runtime

New jobs prepared through `python -m worldview_judge.job` or
`python -m worldview_create.job` use the independent CPython 3.13.2 installation
at `D:\llm-runtime\python.exe`, selected by `config/llm_runtime.json`.
The launchers re-execute preparation under that interpreter even when invoked
from Anaconda or the project's uv environment. Python HTTPS/SSE calls execute in
these workflow workers; the Relay Node server only handles admission.

Add **`D:\llm-runtime\python.exe`** to the VPN application's executable rules.
No PATH change, VPN configuration change, or Relay restart is part of this setup.
VPN egress still needs verification after the user adds the rule.

Each new preparation writes a hash-protected `launcher_python_runtime.json`
receipt with interpreter path, binary hash and Python version. Stable launchers
use that receipt for subsequent construction actions and judging resumes;
changing the active interpreter selection does not rebase those runs. Missing
or changed selected executables fail closed. Existing frozen runs without the
receipt retain their prior launch behavior; migrating them requires an audited
continuation. Direct calls to historical runners bypass this launcher policy.
New jobs still freeze their existing transport setting (`python_api` by default).

The dedicated installation is an independent copy of the complete local
uv-managed CPython 3.13.2 distribution, with project dependencies installed from
`uv.lock` and an editable project installation. It is not a virtual environment
or a link to the shared uv interpreter. Its local installation evidence is in
`research/reviews/gold/dedicated_llm_runtime_20261102_v1/`.

Relay is one active local scheduler service for the ZCode API key. Its name stays
Relay; `relay-1.0.0` is a release retained for audit and rollback. Only
`config/relay.json` selects the active server release. Workflow settings select
the stable `relay-rpc-v1` client, never a scheduler implementation or release.

The server verifies its release manifest, acquires exclusive durable ownership,
and listens on authenticated loopback only. Clients submit task IDs, canonical
key-gate paths and delivery metadata, without prompts or backend credentials.
The endpoint token stays in runtime and is never copied into frozen settings.
There is no automatic local-scheduler fallback.

`config/relay_policy.json` owns the shared eight-start, ten-cap capacity,
one-second spacing, fair admission, rate-limit adaptation and cooldowns.
Existing per-key SQLite capacity, cooldown and protected-stop state survives the
handoff. One global budget serves participating judging and construction jobs.
Legacy clients do not participate: drain them before switching to Relay.
No claim is made about unrelated API callers outside these clients.

Workflows retain their prompts, sources, model, output validation, batch size,
request timeout, transport retry eligibility, delayed tasks, JSON recovery and
native-progress deadline. Frozen `concurrency_cap` is a workflow demand ceiling.
Legacy `concurrency` and `normal_interval_ms` settings are compatibility fields,
not Relay controls; they are never passed as the global policy. New snapshots
contain `workflow_request_recovery_v1.json` and client code, without server code
or a server release selection. Actual Relay release/instance is attached to
leases and model-request audit events.

RPC decisions and duplicate-request receipts commit in the same transaction.
A lost admission response can be retried under the same RPC ID without creating
another lease. Model requests retain their separate delivery reconciliation;
local RPC retries never authorize replaying an uncertain model delivery.
Leases end before local output repair, freeing API slots for other eligible work.

Explicit lifecycle commands:

```
python -m llm_backend.relay start
python -m llm_backend.relay status
python -m llm_backend.relay drain
python -m llm_backend.relay stop
```

Start is idempotent, and a second live owner fails closed. Drain blocks new
admissions while allowing existing requests to finish. Stop refuses while
requests remain active. No Windows startup entry or scheduled task is installed.
A service crash does not automatically restart it or reset job deadlines;
clients fail closed and saved request evidence must be reconciled on resume.
For a release replacement: drain workflows, drain and stop Relay, verify the new
immutable release manifest, change its single active selector, then start it.
Do not change scheduling policy on live state without a compatible, audited
state migration. Prompt or worldview changes require no Relay replacement.

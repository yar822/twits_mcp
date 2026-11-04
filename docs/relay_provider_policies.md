# Relay provider settings

**Current lifecycle:** selected Relay1.3.0 starts/stops with MCP. See
[MCP/Relay lifecycle](mcp_relay_lifecycle.md); the older standalone cutover
commands below document the previous1.2.0 deployment. Provider settings and
audited state-migration rules are unchanged.

**Live since2026-11-03T17:22:17Z:** the user-authorized cutover to1.2.0 is complete.
Native Haiku5.5Low connectivity through Relay passed; no MCP restart was needed.
See [cutover/test evidence](../research/reviews/gold/relay_cutover_20261103_v1/REPORT.md).

`config/relay_provider_policies.json` holds exactly three admission settings for
each explicitly configured provider, `zcode_cli` and `claude_cli`:

| Field | Meaning | Initial value for both |
| --- | --- | --- |
| `startConcurrency` | Capacity for a fresh account/key without learned state | 8 |
| `maxConcurrency` | Hard provider admission ceiling | 10 |
| `normalIntervalMs` | Minimum interval between starts, in milliseconds | 1000 |

These are client budgets, not verified provider limits. One account/key budget
is shared across its participating jobs. Different providers/accounts retain
separate budgets. No model choice, workflow batch size or recovery budget lives
in these profiles. Observed concurrency, cooldowns and protected stops stay in
Relay's SQLite runtime state.

## Release and policy ownership

Profile-aware **relay-1.2.0** supersedes the staged1.1.0 release for this setup.
Earlier releases remain immutable. The scheduler algorithm and shared cooldown/
adaptation logic are unchanged; only effective provider policy resolution is
added. `config/relay.json` selects the one active service release and, for1.2.0,
references the provider-profile file. `config/relay_policy.json` retains shared
logic/timings and legacy admission fields for older releases/frozen clients.
For1.2.0, the explicit provider profile owns the three admission values.

The service reads both files once at startup, exposes profiles and their hash in
status, and records the provider/hash in admission audit. It does not hot-reload
edits. Client demand is clamped to the provider ceiling; a workflow's real-seed
demand of one remains one. No workflow or frozen snapshot changes are required.

## Initial activation

Current profiles match the old effective8/10/1000 policy exactly, including its
scheduler fingerprint. Existing learned capacity, cooldowns, protected stops,
queued tasks and RPC receipts therefore carry over without a state migration.
The initial replacement was performed after explicit user authorization. The
commands below document the procedure for later replacements; the project
requires explicit authorization before managing the service.

Run each command only if the preceding command succeeds:

```powershell
Set-Location D:\PY\202607_algo_mcp\twits_mcp
$llmPython = 'D:\llm-runtime\python.exe'
& $llmPython -m llm_backend.relay drain
& $llmPython -m llm_backend.relay stop
$relaySelectorHash = (Get-FileHash config\relay.json -Algorithm SHA256).Hash.ToLowerInvariant()
& $llmPython -m llm_backend.relay.select_release --release relay-1.2.0 --expected-sha256 $relaySelectorHash
& $llmPython -m llm_backend.relay start
& $llmPython -m llm_backend.relay status
```

This activates Claude account support and provider profiles together; it does
not select Claude as a model backend or perform inference. Provider model
selection/examples remain in [the Claude workflow guide](claude_relay_v1.md),
but use the1.2.0 cutover above instead of that guide's older1.1.0 sequence.

## Later changes

Drain workflows and stop Relay before editing profiles. Unknown providers,
extra fields, nonpositive/noninteger values, starting concurrency above the
maximum, and maxima above the scheduler's current10-slot safety ceiling fail
closed. Changing a profile never silently reinitializes learned capacity.

After an actual change to an existing provider, explicitly migrate its drained
state before restarting:

```powershell
$providerProfileHash = (Get-FileHash config\relay_provider_policies.json -Algorithm SHA256).Hash.ToLowerInvariant()
& $llmPython -m llm_backend.relay.provider_policy --backend claude_cli --expected-sha256 $providerProfileHash --reason 'Describe the intended admission change'
```

Repeat for `zcode_cli` only if its effective settings changed. Migration refuses
an existing service endpoint, active leases in any affected gate, unexpected
profile hashes, or changes outside the three provider fields. It preserves
tasks, ownership, RPC receipts, holds, cooldowns, stops and learned history.
Only current admission capacity above a newly lowered maximum is clamped;
historical confirmed capacity is retained. New starting concurrency applies
only to fresh gates. Each changed gate gets transaction/audit evidence in
`llm_backend/runtime/relay/provider_policy_migrations.jsonl`; retries are
idempotent. Multiple gates commit individually and must all finish migration
before restarting. No existing production state was migrated during installation.

Rollback to older releases uses their legacy base policy. If admission values
have diverged, first migrate the affected profiles back to those base values
while stopped; do not delete scheduler databases to bypass a policy mismatch.

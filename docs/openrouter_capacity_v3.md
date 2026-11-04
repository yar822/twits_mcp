# OpenRouter Relay capacity: start15 / maximum20

`config/relay_provider_policies_v3.json` configures the shared OpenRouter key
budget used by both DeepSeek models: startConcurrency15, maxConcurrency20,
normalIntervalMs1000. Claude and ZCode stay at8/10/1000. This is a client
admission budget, not a provider entitlement claim. Multiple cooperating jobs
using the same OpenRouter key share it; changing model/provider does not create
another budget.

Immutable Relay1.5 raises the scheduler's supported ceiling to20 and restricts
the new allowance to OpenRouter in the provider registry. Adaptation and rate
reduction are unchanged. Previous releases/profiles remain intact.

An explicit pending selection stages the change for the next MCP startup.
Before starting the new child, MCP verifies the target manifest and selector
hash, refuses a surviving endpoint, and preflights every OpenRouter gate for
active leases. An audited SQLite transaction changes the policy and explicitly
sets current capacity to15. It preserves confirmed history, protected stops,
cooldowns, pacing timestamps, task/lease records, job limits and RPC receipts.
Retries skip already migrated gates, then the audited selector chooses1.5.
No running service or database state is changed during staging.

For activation, drain new admissions and allow all outstanding model requests
to finish **before stopping MCP**. The operator can use:

```powershell
& D:\llm-runtime\python.exe -m llm_backend.relay drain
```

Once requests have drained, stop/start MCP normally. It performs migration and
starts Relay1.5 automatically; no separate Relay start or selection command is
needed. If active/uncertain leases remain, startup refuses migration: reconcile
them without deleting state or blindly replaying requests. Do not force an
upgrade during a live request. Service operations remain user-managed.

Existing frozen jobs retain their worker/demand limits. A single job advertising
10 can still use at most10 even when the shared Relay budget is20. Raising a
saved job's worker demand requires its own audited continuation. Seed demand1
remains1. Workflow defaults, prompts, DeepSeek Low reasoning and no-price-cap
settings are unchanged by this service capacity change.

# Shared adaptive concurrency recovery v3

`llm_backend/pool_rate_recovery_v3.py` is an explicit opt-in successor to v2.
Existing v2 imports and frozen jobs remain unchanged. No MCP workflow setting,
publication selection or service is changed by adding this module.

The provider route defines the initial ceiling. On the first distinct HTTP429
incident, temporary concurrency becomes at most ceiling minus two. A second
incident lowers the ceiling by one, resets its incident counter and applies the
same temporary cut. Both floor at one; a rejection never increases concurrency.
Requests submitted before the current incident began belong to the same burst
and do not repeatedly decrement the ceiling. Retry-After/backoff still apply to
every rejection. Ten successful post-cooldown completions restore one slot, at
most the current ceiling. The route remains the upper bound.

Ceiling, current limit, incident count, episode timestamp and applied-event
sequence are durable. Replaying an already applied rate event is idempotent.
Budgets, seed-first exact-prefix warming, per-key pacing, original completed
outputs, backend failure handling and uncertain-delivery holds remain inherited.
`processing/pause_requested.json` drains in-flight work and exits before further
submission. Remove it only when resuming the same snapshot with no other owner.

Offline tests live in the consuming agent-loop project:
`wind_gate/tests/test_adaptive_recovery_v3.py` and
`wind_gate/tests/test_high_medium_execution_v5_1.py`.
The authorized Gold wind continuation freezes a private copy under
`wind_gate/versions/gold-high-medium-wind-v5.1-r1/`; it reuses 201 completed
responses and all 205 parent attempt journals. Old v2 incidents remain parent
evidence; the explicitly new v3 policy starts its own incident counter at zero.

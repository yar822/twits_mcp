# ZCode Max reasoning output budgets and recovery

Updated 2026-10-27 22:21 UTC. Verified on Gold worldview construction v2.5.3,
ZCode CLI / GLM-5.3 Max; not an asset-selection default change.

- Shared `llm_backend/execution.py` and `adapters/zcode.py` hard-code 32,768 output
  tokens. Reasoning can exhaust that allowance before any answer: observed HTTP
  200, stop_reason=max_tokens, output_tokens=32768, zero answer characters.
  Inspect stop reason, usage and answer length before treating it as a JSON bug.
- Installed ZCode GLM-5.3 rule advertises maxOutputTokens=128000. This is local
  configuration evidence, not an independent endpoint-capacity guarantee.
- An isolated, versioned executor/CLI adapter honored a 65,536 allowance. The
  actual CLI audit confirms the cap and Max effort. Shared defaults remained
  unchanged; original Node executable, key-derived pacing/cooldowns/fatal stops
  were retained. Test both recorded request body and effective CLI guard setting.
- One explicit semantic recovery succeeded with 27,526 output tokens. Both budget
  and a deliverable-priority note changed; do not claim a cap-only experiment.
  It reused33,920cached+129uncached input tokens; failed output did not preclude
  later prefix reuse in this observation. TTL/general cache guarantees unmeasured.
- Preserve original failed attempt. Output-budget exhaustion is not transport
  recovery; never close truncated output with guessed punctuation or silently
  replay it. Use separately bounded/versioned semantic recovery within authorized
  scope, retain costs/time, and do not switch backend or clear fatal stops.

[Recovery protocol](../../research/worldview_construction/gold/gold_light_worldview_v2_5_3_20251020_max_v1/budget_recovery_protocol.json)
and [full comparison](../../research/worldview_construction/gold/gold_light_worldview_v2_5_3_20251020_max_v1/COMPARISON.md).

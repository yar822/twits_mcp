## 2026-12-06T16:05:21.552805+00:00 — Authorized longer timeout delivered all four held BTC constructions

Four explicit new construction attempts plus4planned refinements returned HTTP200/end_turn onPythonAPI/GLM-5.3Max/128000cap with isolated3600stimeouts. March/July2025construction took1223/1233s, above old1200s ceiling; no claim that timeout alone improves content or that prior unknown deliveries are reconciled. One complete answer needed1JSONdelimiter repair with exact hash reconstruction. An unrelated installedCLI/builtin update during active calls blocked legacy offline verification; dedicated offline-only adapters qualify unused installer drift after both stages complete and unchanged source/runtime checks. Do not reuse that qualification to authorize inference, accept used-runtime drift or skip incomplete-delivery holds.8offlineguard tests and16prior authorization/dependency/rate tests pass. [Requests](../../research/worldview_construction/btc/btc_v71_gold_aligned_series_20261206_v1/authorized_continuation_completion_v2.json) · [Verifier](../../research/worldview_construction/btc/btc_v71_gold_aligned_series_20261206_v1/offline_completion_review_v2.py).

## 2026-12-06T12:55:06.249388+00:00 — Max can hit transport time limit before a final answer

BTCv7.1series used128000output ceiling and1200srequest timeout. Four HTTP200streams ended onETIMEDOUT with unknown delivery,zero final-answer characters,no finish reason and no DONE; do not call this verified max-token exhaustion or malformed completed JSON. Preserve holds without blind replay. In contrast explicit complete429/code1302 is a proven rate rejection: audited same-backend recovery succeeded for two stages, retaining body, consumed budget and original attempts.7classifier tests cover rejection versus unsafe replay. No provider-wide outage or verified capacity limit inferred. [Reconciliation](../../research/worldview_construction/btc/btc_v71_gold_aligned_series_20261206_v1/delivery_reconciliation.json).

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

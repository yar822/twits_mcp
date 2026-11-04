# Opt-in Claude original-output transport v2

`llm_backend.adapters.claude_original_output_v2.ClaudeCLI` copies the existing subscription-only adapter, preserving Pro/extra-usage-disabled preflight, exact model/one-turn checks, canonical shared pacing, no tools/hooks/MCP and no inline retry/fallback. Existing `adapters/claude.py` and active MCP settings remain unchanged.

After a confirmed native `end_turn` for the pinned model and one turn, preserve original text, acknowledge controller success and record `completion_confirmed=true` even if whole-JSON decoding fails. Record the local parse warning with `raw=null`; do not synthesize JSON or signal a backend fatal for this formatting-only issue. Domain consumers remain responsible for literal field recovery and consequential missing data. Other authentication/quota/transport failures still use original shared stops.

Validated using a mocked malformed end-turn response: original text unchanged, completion preserved, success recorded and no fatal call. Test: agent-loop/wind_gate/tests/test_claude_original_output_v2.py. Used only by the separately frozen Gold Sonnet5.5 Low pilot continuation. No MCP server/service restart performed.

A prior formatting-only false shared stop was reconciled under the canonical controller lock, with native result proof, expected unchanged last-start and a before/after audit. Only fatal was cleared; pacing/cooldown/counters remained. This does not authorize clearing real authentication, quota or transport stops. Evidence: D:/PY/202607_algo_llm/agent-loop/wind_gate/reconstructions/20261029_gold_sonnet55_low_pilot_v1_r1/format_stop_reconciliation/.

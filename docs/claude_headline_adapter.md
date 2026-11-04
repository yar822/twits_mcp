# Claude subscription CLI adapter

`twits_mcp.claude_adapter.ClaudeCLI` implements the existing worldview harness
`transport(job)` interface. Selection, deduplication, validation, review and
exports remain in the harness. It is an explicitly selected backend; no provider
fallback is implemented.

The harness now supports up to eight workers. Its programmatic default remains Sonnet 4.6, Low effort,
32,768 output tokens, one turn per invocation and zero transport retries.
The normal harness still has its existing main/failed-only-review phases.
`llm_backend/config/claude_son55_low.json` explicitly selects Sonnet 5.5 Low and
eight workers. Both CLI backends share the controller documented in
[cli_concurrency.md](cli_concurrency.md).
The isolated Gold comparison bypasses those phases and makes one invocation.
Haiku 5.5 Low is also supported when explicitly selected with model ID
`claude-haiku-5-5`; the default remains `claude-sonnet-4-6`.
Sonnet 5.5 Low is supported when explicitly selected with model ID
`claude-sonnet-5-5`.

## Authentication and billing boundary

- Uses the unmodified official CLI and its existing Claude Pro login.
- Checks `claude auth status` with a restricted environment before inference.
- Requires `.claude.json` account metadata `hasExtraUsageEnabled` to be
  explicitly false. Missing/true status stops before inference. This is cached
  account metadata, not a live billing or quota measurement; keep paid extra
  usage disabled in the Claude account.
- Removes inherited API keys, alternate endpoints, external OAuth tokens,
  provider switches and runtime injections. No secret is read or exported.
- No `--bare`: that mode intentionally ignores subscription authentication.
- Disables tools, hooks, skills, MCP connections and persistent conversations.
- Any authentication, quota, CLI or incomplete-output failure stops without
  switching to an API key, model or another backend.
- An explicit temporary HTTP 429 uses the shared 10/30-second controller and
  can be reviewed once by the existing failed-only review phase. It is never
  retried inline. Subscription allowance exhaustion remains a hard stop.
- The CLI's nominal API dollar value is retained separately. It is not an
  actual charge or a measurement of subscription quota consumed.
- One turn and disabled SDK retries bound normal execution; this adapter does
  not intercept the native CLI's network traffic or claim a wire-level
  one-request guarantee.

The default executable is the official standalone native installation at
`~/.local/bin/claude.exe` on Windows (`~/.local/bin/claude` elsewhere).
It does not depend on the desktop host refreshing PATH and never silently
selects Cline's bundled SDK executable. `ClaudeCLI(cli=...)` supports an
explicit alternative installation. Saved transport results record the path.

## Existing harness

Plan only, no inference:

```powershell
.\.venv\Scripts\python.exe -m twits_mcp.worldview_harness --backend claude_cli --policy llm_backend/config/claude_son55_low.json --input <frozen-input.json> --output worldview_judge/results/gold/<new-run> --plan
```

An explicitly authorized run uses `--execute` instead of `--plan`; no
`--key-file` is needed or used. A backend selection authorizes only the task
the user requested, not an automatic full-history run.

## Saved comparison

`research/headline_judging/gold/claude_gold_v3_20261023/` contains the frozen-prompt provenance,
Claude response, locally validated classifications, cached-model comparison
and report. Run `run_pilot.py` without arguments to rebuild the comparison
offline. `--execute` refuses to overwrite an existing result.

No service start/restart or publication is part of this adapter.

## Eight-process benchmark (October 23, 2026)

An isolated finite test launched eight independent Python workers, each running
its own native Sonnet 5.5 Low CLI process with the same saved Pro login and
the same 20-headline frozen Gold v3 prompt. All eight succeeded, with 160
judgments and zero pending. They finished in 35.18 seconds wall time; both
expected High headlines were retained in every replica. Medium/Low and some
metadata varied. Most input was cache-read, so this is a warm-cache repeated
benchmark, not measured throughput for 160 unique headlines.

See `research/llm_benchmarks/claude_sonnet55_parallel_20261023/REPORT.md`. No four-worker
fallback was needed. That historical isolated benchmark started all eight
processes together, without pacing. The shared harness added afterward supports
eight workers with global 10/30-second pacing; the old benchmark is not a speed
measurement of the new paced harness.

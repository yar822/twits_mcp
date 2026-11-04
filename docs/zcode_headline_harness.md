# ZCode API-key adapter for the current worldview harness

The rate-control implementation is now shared with Claude CLI. See
[cli_concurrency.md](cli_concurrency.md). ZCode still gates actual HTTP request
starts inside its Node guard; its existing state directory and recipe policy
remain compatible. Claude gates native CLI launches through the same controller.

Use `twits_mcp.worldview_harness --backend zcode_cli`. `zcode_adapter.ZCodeCLI` implements the existing `transport(job)` interface, like `http_once`. The separate `zcode_headline_harness` entry point is removed: there is no new queue, decoder, review engine, resume system or exporter.

Existing task identities, journals, main/review checkpoints and pending exports remain authoritative. The adapter forwards supplied messages without recalibrating the worldview or changing target context. No Telegram fetch, publication or service restart is performed.

## Use

Plan only, using the same frozen input JSON as the existing worldview harness:

```powershell
.\.venv\Scripts\python.exe -m twits_mcp.worldview_harness --backend zcode_cli --input path/to/frozen-inputs.json --output worldview_judge/results/gold/new_zcode_run --plan
```

For a later explicitly authorized classification run, replace `--plan` with `--execute --key-file _secrets/zcode_api.txt`. Repeating an identical invocation reuses the existing harness checkpoints. Choosing or configuring this adapter does not authorize a classification run.

Defaults: GLM-5.3 Low, 8 worker processes, batches of 20, cap 32,768, one pinned provider. The profile is `llm_backend/config/zcode_glm53_low.json`, also returned by `worldview_harness.zcode_policy()`. `--policy` can load it explicitly; backend/profile mismatches are rejected. No provider fallback is possible. A backend/model change requires a new run directory; previous Gold/DeepSeek archives are not silently converted.

For an explicitly requested High/Max comparison, use a new output directory and add `"reasoning_effort": "high"` (or `"max"`) to a copy of the ZCode policy. Task builders can use `zcode_policy('high')`. The request, temporary CLI model configuration and guard all receive the selected effort; the audit records the sent effort. Low stays the default, with existing Low recipe identities preserved. Use a separate run directory when changing effort.

Existing task builders can use the adapter directly through their current dispatcher:

```python
from twits_mcp import worldview_harness as h
dispatcher = h.Dispatcher(root, frozen_data, h.zcode_policy(), key_file)
# Keep the existing dispatcher.run(tasks, process_pool).
```

An explicit `transport=ZCodeCLI(...)` also permits overriding Node/runtime/catalog paths for a standalone installation. Existing prepared requests can retain their frozen prompts.

## Rate handling

The retained shared Node gate controls actual starts across all workers, weeks and phases:

- Normal spacing: 10 seconds globally.
- HTTP 429/code 1302: pause new starts for at least 10 seconds and switch to 30-second spacing. Further 1302 responses require a minimum 30-second pause and reset recovery.
- Honour a longer `Retry-After`. Both spacing and cooldown apply; the first effective wait may exceed 10 seconds.
- Return to 10-second spacing after 5 clean minutes and 10 completed requests. Requests started before the last rate limit do not count toward recovery.
- Active calls may finish; waiting processes recheck state before sending. Future slots are not pre-reserved.

The existing harness runs one main pass and one failed-only review. This backend permits one transport attempt per phase, avoiding a nested retry loop. A rate-limited main batch is eligible for the existing review. Valid semantic uncertainty is not rejudged. Authentication, quota and other backend failures stop the run; no automatic fallback.

Recognized connection timeouts, resets and temporary DNS/socket failures pause new starts for 30 seconds and enter slow pacing. Their failed IDs can use the one existing failed-only review; the CLI never resends within an attempt. Three transport failures without an intervening completed response stop the backend. Unknown transport errors remain fatal. Delivery/charge after a failed connection attempt is unknown. The bundled Node Undici dispatcher raises connection establishment timeout from 10 to 120 seconds when available; the overall CLI timeout remains 1,200 seconds. Audit logs record the configured connection timeout and recovery decisions. Successful checkpoints are never replayed.

These are operating defaults, not subscription entitlements. Shared state is in `rate_controller/` under the current run. Fatal stops persist; the adapter does not erase journals or reset them to force a replay.

## Credentials and results

The adapter reads the explicitly named key file and writes a temporary personal provider configuration. HOME, USERPROFILE and the data directory are isolated, so saved OAuth credentials are not loaded. Temporary configuration/session databases are removed after each attempt. Captured logs redact the key, which is never included in the prompt or permanent request/config files.

The response uses the existing transport shape: raw JSON, provider identity, token usage, status and 1302 metadata. The current harness retains its normal `requests/`, `batches/`, judgments and pending files; CLI diagnostics are nested beneath each request. Actual subscription credits deducted remain unknown; cost is marked `subscription_quota_unreported`, and its zero cash placeholder is not a measured charge.

Verification uses synthetic transports and a mocked provider through the real Node guard. No live classification is required.

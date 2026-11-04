# Claude and ZCode model reference

Last checked: **October 23, 2026 (UTC)**.

This is a local installation/account snapshot, not a guarantee that every
listed model is covered by the subscription. A menu/catalog entry, successful
inference and support in our adapter are separate things.

## Claude Code — Claude Pro

Official standalone CLI: **2.1.309**.

Executable: `C:\Users\Test\.local\bin\claude.exe`.

Login verified: `claude.ai`, first-party provider, **Pro** subscription.
The live `/usage` screen reported **usage credits off**. Inspecting the model
menu and usage screen consumed zero input/output/cache tokens.

Models displayed in this account's `/model` menu:

| Family | Versions displayed | Local inference verification |
|---|---|---|
| Opus | 5.5, 5, 4.8, 4.7, 4.6 | Not tested |
| Sonnet | 5.5, 5, 4.6 | **Sonnet 4.6 Low and Sonnet 5.5 Low tested successfully** |
| Haiku | 5.5, 4.5 | **Haiku 5.5 Low tested successfully** |
| Fable | 5.1, 5 | Not tested; subscription/credit eligibility unverified |

The standalone CLI currently displays **Opus 5.5** as its account default.
Our adapter explicitly pins **`claude-sonnet-4-6`**, **Low** effort; installing
the newer CLI did not change the default processing model. The Sonnet Gold pilot
used CLI 2.1.141 before the standalone upgrade. A separate Haiku 5.5 Low Gold
pilot used CLI 2.1.309. No inference was performed during installation verification.

Claude aliases include `sonnet`, `opus` and `haiku`. They can change their
resolved version after updates; use an explicit version for reproducible runs.

To inspect without sending a model request:

```powershell
claude --version
claude auth status
claude
# Inside the interactive CLI:
/model
/usage
```

Selecting a model can change the CLI default; press Esc to inspect and cancel.
Listing a model does not prove it will run within included Pro limits.

Adapter: [claude_adapter.py](../src/twits_mcp/claude_adapter.py).
Usage/authentication notes: [claude_headline_adapter.md](claude_headline_adapter.md).
Installation snapshot: [installation_check.json](../research/llm_benchmarks/claude_standalone_setup_20261023/installation_check.json).

## ZCode — Z.ai subscription

Installed runtime entry point:
`D:\Program Files\ZCode\resources\glm\zcode.cjs`.

The selected provider is Z.ai. The current harness adapter uses the separately
supplied subscription API key through the official ZCode CLI. Earlier tests
also used the browser-authorized Z.ai account login.

| Model ID | Local verification | Current harness support |
|---|---|---|
| `GLM-5.3` | Gold headline runs; Low, High and Max comparisons in saved artifacts | Supported; **Low is the current default** |
| `GLM-5.3-Flash` | Gold headline runs at Low, High and Max | Supported by adapter and policy |
| `GLM-5.2` | Present in bundled provider catalog; not tested here | Not enabled in current adapter |
| `GLM-5-Turbo` | Present in bundled provider catalog; not tested here | Not enabled in current adapter |

The broad bundled catalog also contains other text, vision and provider-specific
models. Their presence does not establish access through this subscription;
they are outside our tested headline setup.

Catalog checked: `D:\Program Files\ZCode\resources\config\provider\zcode-builtin.json`.
The catalog is software metadata, not a live account-entitlement response.

Current harness settings: **8 workers**, **20 headlines per batch**, **32,768
output-token cap**, explicit selected model/provider. Actual subscription-point
deductions are not exposed by the saved inference usage records.

Adapter: [zcode_adapter.py](../src/twits_mcp/zcode_adapter.py).
Configuration and rate-limit behavior: [zcode_headline_harness.md](zcode_headline_harness.md).

## Selecting a backend for a run

- `claude_cli`: Claude Pro login; current adapter permits Sonnet 4.6 Low or
  explicitly selected Haiku 5.5 Low or Sonnet 5.5 Low,
  up to eight workers with shared 10/30-second pacing and no paid API fallback.
  It requires paid extra usage disabled. See [cli_concurrency.md](cli_concurrency.md).
- `zcode_cli`: Explicit Z.ai subscription API-key configuration; GLM-5.3 or
  GLM-5.3-Flash. Do not assume general pay-as-you-go rate limits apply to it.
- Every inference task requires the user's explicit backend choice. Saved
  credentials, available models and past runs do not authorize a new run.
- Stop and report selected-backend failures; never silently switch providers.

The saved [Gold comparison](../research/headline_judging/gold/claude_gold_v3_20261023/REPORT.md)
includes speed, token usage, classification counts and comparison limitations.
The [Haiku 5.5 comparison](../research/headline_judging/gold/claude_haiku55_gold_v3_20261023/REPORT.md)
uses the same frozen v3 prompt and 20 headlines; it retained both expected High
messages and passed seven frozen checks, with three Medium-to-Low differences
versus Sonnet. These are pilot results, not broad accuracy estimates.
The [Sonnet 5.5 comparison](../research/headline_judging/gold/claude_sonnet55_gold_v3_20261023/REPORT.md)
uses the same frozen 20-headline batch: 14.71 seconds, 2 High / 13 Medium /
5 Low / 0 pending, seven frozen checks passed. Strength and direction match
the cached DeepSeek labels on all 20 headlines; this is agreement on a small
familiar sample. The processing default remains Sonnet 4.6 Low.
Creating this note ran no inference, changed no published classifications and
did not restart MCP.

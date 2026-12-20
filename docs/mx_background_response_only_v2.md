# MX response-only Background v2

Current candidate filtering uses `mx-direct-response-candidates-v4-expanded-aliases`
for both sources (activated 2026-12-04). It adds ММВБ/MICEX/MMVB,
акции РФ/России, index spelling/spacing variants, and body-level market/index
wording when both #акции and #россия identify the source context. Hashtags alone
do not satisfy that body-level rule. The selection prompt remains v2; this
candidate-only activation does not rejudge or publish saved results. Offline
replay of the full-history frozen inventories retains every previous candidate:
MarketTwits 1,237 (last v3 run) to 1,698, MarketFeed 3 to 3. Shared content
eligibility, including #обзор exclusions and MarketTwits's disabled deduplication,
is unchanged. See `research/background_selection/mx/candidate_v4_activation_20261204_v1/offline_replay.json`.

This is the selected MX Background preparation/processing workflow. The first GLM-5.3 Low run has completed:
775 judgments, 68 include / 16 uncertain / 691 exclude, no technical pending.
Source review found semantic boundary errors, so this is not a quality-accepted
publication. No MX Background dataset is published by this setup. Gold/BTC workflow and publication choices are unchanged.

## Selection

`background_explained_response_v1.txt` supplies exactly one admission rule:
an actual target move or explained stability/weakness, with a concrete catalyst
connected to that response by the same source. The whole report is read, including
forecast-led reports. Price quotes, forecasts alone and economically significant
actions without an explained actual response do not qualify. Uncertain is for
unresolved linkage/identity/status, not a second admission route.

`mx_background_asset_v2_response_only.json` supplies benchmark, language and
attribution safeguards. It supplies no preset event explanation. It distinguishes
IMOEX/Russian equities from RTS, other named indices, exchange-company shares and
single issuers; keeps proposal/announcement/implementation distinctions; and
prevents transfer of another asset's cause to an adjacent IMOEX quote.

The source-specific candidate profiles use direct index/Russian-equity wording,
plus Russian-market wording with explicit equity-tag context. They do not require
price/cause words before judging, and do not add country, oil, Fed, policy,
sanctions, trading/access or issuer-only retrieval routes.

## Sources and execution

MarketTwits uses the accepted `message_loader_v2` content-only policy, without
deduplication or a general length cutoff. MarketFeed uses unchanged
`message_loader` eligibility, with structural compilation exclusions and the
accepted 80%/120-minute duplicate policy. Preparation consumes existing master
flags, never downloads or recalculates them, and fails closed on readiness errors.

`background_two_source_v1.py` creates the mandatory parent settings snapshot and
two frozen source jobs using the existing universal runner v1.4. Both jobs have
the exact same rendered prompt. Model batches contain numeric ID and full original
text only; original source-prefixed IDs/time/hash/URL remain local. The jobs run
as sequential source phases, with batch size 20 and the selected workers under the
same Relay budget (currently initially 8, cap 10). There is no independent per-source
API capacity and no backend fallback.

Each source validates a real seed before followers and uses the existing local
JSON recovery plus up to 3 corrective attempts for technical failures. Semantic
uncertain judgments are not retried. Delivery holds/rejections remain audited;
accepted rows are never blindly replayed. A repaired job must use an audited
continuation when the original cannot safely resume.

Parent resume verifies all frozen inputs/code/settings and resumes each source's
existing checkpoint without reading newer SQL flags. Final combination preserves
both source IDs even when their numeric Telegram IDs collide, checks full coverage,
and keeps accepted/pending outputs distinct. It does not deduplicate MarketTwits
or silently merge sources into independent-event counts. Parent `protocol.json`
and settings identify the MX prompt v2; source-job workflow labels retain the
generic runner contract. Use the actual rendered hash/profile to identify criteria.

## Ready job and commands

The offline prepared job is:

`research/background_selection/mx/response_only_v2_ready_20261204_v1/run`

Scope: January 1, 2025 through November 30, 2026 UTC. It has 775 candidates:
772 MarketTwits and 3 MarketFeed, partitioned into 40 initial batches of up to 20.
The job has now executed; `readiness.json` preserves its earlier preparation
state. Use `completion.json`, `consolidated/decisions.jsonl` and
`source_review.json` in the parent folder for the final results and annotations.
The original parent run still records 20 rate-rejected holds as historical audit;
`rate_recovery_v1` resolved them, preserving all 755 accepted parent records.
The final consolidated layer contains all 775 judgments. Do not relaunch the
original run to repair already-resolved holds.

Finite verification (no model calls):

```powershell
D:/llm-runtime/python.exe -m worldview_create.background_two_source_v1 status --run research/background_selection/mx/response_only_v2_ready_20261204_v1/run
```

The original authorized launch command (already executed; do not repeat it):

```powershell
D:/llm-runtime/python.exe -m worldview_create.background_two_source_v1 run --run research/background_selection/mx/response_only_v2_ready_20261204_v1/run
```

Use the same command with `resume` for an interrupted existing job. Do not prepare
a replacement or change frozen settings to recover it. Future date windows use a
new container and explicit start/end (exclusive) dates:

```powershell
D:/llm-runtime/python.exe -m worldview_create.background_two_source_v1 prepare --run <new-run> --start-utc <UTC-start> --end-exclusive-utc <UTC-end>
```

The active MX configuration is selected through the instrument-scoped settings
promotion journal. `config/workflow_configurations/mx_background_response_only_v2.json`
retains the tested preparation candidate; it is not an implicit runtime fallback.
Preparation and configuration promotion make no LLM calls and do not publish,
register a dataset or manage an MCP/collector service. Publication of a completed
two-source MX dataset requires a separate source-aware publication step.

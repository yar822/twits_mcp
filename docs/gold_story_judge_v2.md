# Gold story-v2 incoming-headline judge

The dedicated entry point is `twits_mcp.gold_story_judge`, now defaulting to profile `config/worldview_judging/gold_story_v2_1.json` and the simplified `worldview-story-judge-v2.1` protocol. It loads `research/worldview_construction/gold/gold_worldview_story_v2_20261012_reviewed`, verifies the full worldview/topic-card binding, and validates all opposite-pattern links. The framework label is GD; canonical processing instrument is GC1!, with direction against USD gold. No GD exchange, settlement currency or futures specifications are inferred.

This is a finite file/API-call workflow, not a collector, daemon or new MCP endpoint. Existing v1 Gold and other-instrument protocols remain the default for their existing inputs. The enriched worldview is frozen; incoming classification does not recalibrate it.

## Input and preparation

Supply JSONL records with `id`, `text` and a timezone-aware `publication_time`. Only `marketfeed:<numeric_id>` / channel `marketfeed` is accepted. For example:

```json
{"id":"marketfeed:1234567","publication_time":"2026-10-22T09:00:00Z","text":"A current incoming headline goes here."}
```

```powershell
.venv\Scripts\python.exe -m twits_mcp.gold_story_judge --headlines incoming.jsonl --output worldview_judge/results/gold/gold_v2_incoming
```

This command makes no model/network/DB calls. It writes `inputs.json`, `prefilter.jsonl`, the exact selection/dedup/judge prompt files and `preparation_summary.json`. Optional `--history earlier.jsonl` supplies genuinely earlier records for novelty; history must precede the target window. Optional `--start` / `--end-exclusive` constrain coverage. Default bounds are the first publication through one second after the last; multiple periods are split into at-most-seven-day chunks. Timestamps normalize to UTC. Inputs must be at/after the framework's October 12, 2026 exclusive evidence cutoff. Historical processing is retrospectively constructed: the artifact's actual availability is preserved separately from that cutoff.

Pipeline:

1. **Boolean routing:** OR of alternative clauses, AND across concept groups, OR within each group; full match within its bounded word window. Record matched rules/terms. V2.1 adds audited bounded macro bridges for concrete conflict/shipping incidents, physical energy disruption, US inflation/data, fiscal developments, Treasury yields/buybacks, Fed repricing and broad dollar moves. Normalize `U.S.` in these routes. Require both scoped anchor and development within 45 words. Retain unmatched direct-gold headlines, defined US macro/systemic-risk escape cases and a deterministic 1-in-20 unmatched audit sample. Everything else is logged as `not_sent_by_prefilter`, with semantic relevance/impact still pending, not proved irrelevant. Raw digest items should be split into atomic headline records upstream; otherwise independent paragraphs can contaminate interpretation. This gate is not a complete-recall guarantee.
2. **Semantic selection:** DeepSeek evaluates new consequence and relevance, not just keywords. Routing hints do not limit possible story associations or the new-driver route. Selection can keep, context, skip or remain uncertain. Significant attributed Gold market reactions have an explicit keep path; they are not generic price ticks or mere context because an earlier release exists.
3. **Novelty/dedup:** Only each target's supplied earlier records can establish updates/repeats. Preserve changing numbers, release components, expectation comparisons, event day, claim status and negation. Topic similarity is insufficient. Existing Gold source-derived release guards are reused.
4. **Story-v2 judgment:** Assess materiality separately from direction, credibility and hypothesis relation. Return related stories and channel-level pattern IDs, direction, applicability and conditional directional confidence. Infer opposites only through validated same-mechanic links and their conditions. Hypotheses/inferred opposites of hypotheses stay low confidence. Historical percentages are not forward forecasts or additive causal weights. No equal opposite move sizes are assumed. High can have mixed/unclear net direction, and most hours can have no high event.

Schema/transport failures remain explicit and get at most one failed-only review pass; successful semantic uncertainty is not repeatedly re-judged. The current wire protocol is `worldview-story-judge-v2.1`, selected by `wire_protocol: story-v2-simple`. Earlier aliases are checked, future references rejected and high judgments require exact current evidence. A known-story high fundamental requires an applicable pattern. A genuinely new driver can be assessed without inventing an existing pattern. Legacy `story-v2` inputs keep their original richer protocol; prior artifacts are not rewritten.

## Simplified judge contract (v2.1)

Every strength uses the same fields:

```json
{"r":[{"i":0,"s":"M","t":1,"d":"N","r":"S","k":"F","c":"R","a":[2],"u":[],"e":0,"why":"New inflation surprise reinforces the rate headwind"}]}
```

`a` and `u` select supplied integer pattern aliases with applicable or uncertain conditions. `e` selects an exact current-source quote span, or null; high requires a span. The harness expands story/mechanic/direction/opposite-source metadata using validated immutable pattern links. Novelty and own earlier references come from the validated dedup stage, not a second model assertion. High is disallowed when dedup novelty is unresolved. Related stories are derived from primary topic and selected patterns. A source span proves a continuous current citation, not that the materiality interpretation is correct; source review remains necessary.

Channel confidence is explicitly **low as a conservative policy default, not a case-specific model estimate** (`channel_confidence_basis`). This removes repetitive confidence codes without silently granting medium confidence. Importance remains independent of confidence and net direction. Unknown applicability remains unclear; inferred opposite links remain conditional and no equal-magnitude claim is introduced. Historical return sizes are never forecasts.

## Plan and future execution

Validate/freeze a new run without reading a key or creating workers:

```powershell
.venv\Scripts\python.exe -m twits_mcp.worldview_harness --input worldview_judge/results/gold/gold_v2_incoming/inputs.json --output worldview_judge/results/gold/gold_v2_run --plan
```

When a paid classification run is requested, execute the exact same frozen input/policy/output:

```powershell
.venv\Scripts\python.exe -m twits_mcp.worldview_harness --backend openrouter --input worldview_judge/results/gold/gold_v2_incoming/inputs.json --output worldview_judge/results/gold/gold_v2_run --execute --key-file D:\PY\202607_algo_mcp\twits_mcp\_secrets\openrouter_api.txt
```

The existing bounded harness uses DeepSeek `deepseek/deepseek-v4.1-flash-1017`, batches of 20 and up to 20 independent worker processes sharing the configured provider pool: InferenceNet FP8, Relace and Wafer MXFP4. Routing is pinned per request, bounded by concurrency/price/budget, with no silent fallback. `--policy research/headline_judging/gold/gold_story_v2_1_oct12_18_fp8_20261022/policy.json` pins this pilot to InferenceNet FP8 only and eight concurrent requests. Availability is checked by actual transport only during execution. Main pass completes before a failed-only review; transport attempts are bounded at two per request. No review-of-review or repeated tuning of successful decisions. The simplified judge completion allowance is `128 + 192 * targets` tokens (3,968 for 20); richer legacy story-v2 remains 7,808. Selection/dedup and other legacy limits are unchanged. Reasoning is explicitly disabled.

Completed output includes audited stage records, `judgments.jsonl`, `high.jsonl`, `pending.jsonl`, request/provider/cost provenance and the frozen input/prompt identities. Story-v2 judge fields include `related_stories`, `channels`, and `canonical_event_id: null`; earlier references do not automatically become canonical event IDs. Channel output includes `pattern_id`, `mechanic_id`, `application_basis`, `inferred_from_pattern_id`, `applicability`, `confidence`, and `expected_return_percent: null`. Multiple stories/channels remain one headline observation. No actionable trading signal or independent event aggregation is implied.

## Setup verification

`research/headline_judging/gold/gold_story_judge_v2_setup_20261022/ready` contains 12 actual cached sample headlines from October 12–18: 10 were routed to semantic selection and two audited as not sent. `validated_plan` is the final frozen plan, with zero LLM calls and explicit own-target routing/dedup context. The earlier `prepared`, `plan` and `ready_plan` folders are initial setup previews. The synthetic end-to-end test uses mocked transport; it is not a quality evaluation of live DeepSeek decisions. No paid sample/week job, Telegram reload, publication change or service restart was performed.

No running MCP reload is necessary for this standalone CLI. Automatic incoming collection and MCP publication/invocation require a separate integration; this task does not silently start them.

## October 12–18 v2.1 verification

The authorized pilot is saved at `research/headline_judging/gold/gold_story_v2_1_oct12_18_fp8_20261022/comparison.md`. 82 offline tests passed. A 20-headline paid regression preceded the full week; its one exact-source-span formatting failure was resolved by removing an unnecessary strength-specific citation rule and revalidating cached responses, with no extra inference.

Full-week results: 4,122 raw → 777 routed → 749 unique → 357 keep → 348 retained (6 high, 137 medium, 199 low, 6 semantic pending). Zero final judge validation failures, two selection uncertainties and three unresolved dedup validation cases. All five original high comparison records pass routing and receive valid judgments; classifications need not remain high. Reported full-week cost $0.055432; focused plus week $0.059600, all InferenceNet FP8, one main pass plus failed-only review.

The model's high reactions on October 13 and October 17 have original-market-move timing review flags; unmatched novelty is not proof of global first publication. Multiple high CPI components remain one release. See `manual_quality_review.json` and per-headline comparison for these limitations. Previous published results and MCP are unchanged; no claim of complete recall or validated trading performance is made.

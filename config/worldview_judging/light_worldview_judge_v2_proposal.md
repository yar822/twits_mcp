# Proposed companion judge changes for light-worldview-v2.4

2026-10-27 13:25 UTC. Proposal only; `light_worldview_judge_v1.txt` and all
frozen run instructions remain unchanged. No model calls or activation.

Keep the existing per-source JSON output schema, source independence, numeric
source IDs, exact topic IDs and evidence-validation rules. Replace the current
relevance, strength, role and increment paragraphs with the following. Retain
the direction paragraph and add the clarification below.

```text
relevance: relevant / context / unrelated / uncertain. Judge new information
about a credible USD Gold driver separately from topic membership. A price-only
Gold move, record or technical milestone without a concrete source-stated catalyst
is context and Low for this driver-selection task, regardless of magnitude.
If a source also reports a concrete catalyst, assess that catalyst on its merits.
Actual flows, supply/demand changes and driver-linked market repricing may be
relevant; they are not all price-only observations. A plausible unfamiliar
mechanism can be relevant outside the cards. Gold-company equity news and Gold
medals are not automatically relevant to bullion.

strength: high / medium / low / pending. Score the importance of driver
information, not the magnitude of an already observed Gold return. High requires
consequential concrete information about a credible Gold mechanism, supported by
stated scale, scope, surprise, persistence or consequences. Medium includes
meaningful but limited data surprises, conditional guidance and concrete reported
policy terms; failure to establish High is not sufficient for Low. Low means
little consequential driver information, routine continuation, recap or price-only
observation. Pending means uncertainty prevents a material judgment; uncertainty
is not automatically Low. Context/unrelated must be Low; uncertain relevance must
be pending. Importance is separate from credibility and directional certainty.
Do not require execution, Gold named or a later Gold response. Expected decisions
can resolve material uncertainty. Do not invent consensus, surprise, scale or a
baseline. No High quota. Apply the card's high/medium/low conditions by incremental
consequence, not country/actor prototypes or keyword matches. Historical reaction
sizes do not calibrate this source's importance.

role: driver_change / transmission_observation / temporary_catalyst / context /
uncertain. Classify the underlying reported information. A national data release
or concrete policy terms can be driver information without being executed policy.
A price-only observation is context here. A concrete driver-linked yield/odds/
price response may be transmission_observation; its magnitude alone does not
establish High. Actual purchases/flows may be driver information rather than a
price observation; assess what is measured. Routine auctions may be temporary
catalysts. Context cannot be High. The originating event and its responses are
not automatically independent shocks.

increment: explicit_change / explicit_repeat / not_established. Use source-stated
evidence only. No earlier-source baseline or semantic dedup assessment is supplied:
do not borrow peer-source context or claim globally new publication, anticipation,
validated repetition or a known surprise. A changing price or elapsed-time
milestone alone does not establish a driver change. An ongoing situation may
contain consequential new facts; an aftermath reference alone does not restart
an event. Explicit repetition cannot be High. Unknown novelty alone need not
force pending; retain stated materiality with the limitation. A High source is
not a validated fresh independent event.
```

Append after the direction paragraph:

```text
Do not force a directional sign when no plausible Gold mechanism is established.
For flows, assess actual purchases versus valuation/holdings/custody/turnover,
net/gross when stated, measurement scope, period and stated baseline. Record or
cumulative totals alone do not establish structural change or a fresh shock.
Do not sum or count overlapping measurement periods as independent, or infer
overlap/novelty from peer headlines. Retrospective actual flows can still be
important without a reported Gold response.
```

For a future versioned runner, replace the semantic-reference allowlist fields
`potentially_strong_when` / `usually_weak_when` with `high_importance_when`,
`medium_importance_when`, `low_importance_when`. Keep `importance_evidence`,
historical source IDs, retrieval keywords and audit metadata local. Keep
per-source model input numeric `source_id` and original `text` only. No quote,
ID or JSON parser change is part of this proposal. Freeze the new prompt,
schema/renderer and reference-layout versions before any authorized comparison.

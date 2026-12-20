# Worldview keyword construction and review

Updated 2026-12-09 UTC. Selected USD/RUB construction is
`usdrub-worldview-v2-keyword-reviewed`, runner v3.0 (`construction_v31`),
preparation v11 and acceptance v11. It is offline validated and prepared, **not
model executed**. Existing accepted worldviews retain their original identities
and private rules. Gold/BTC/MX/Oil/NQ settings are unchanged.

## Separate the economic decision from recognition

A topic is a causal process. An event class is a way news activates, qualifies,
offsets or reverses it. A topic can have several classes; a class is not a new
topic, a required roster item, independent price evidence or an importance grade.

The generic instruction block lives in
[`keyword_design_v1/instructions.txt`](../config/worldview_construction/keyword_design_v1/instructions.txt).
The asset-specific profile supplies actors, instruments, language requirements,
objects, actions and wrong senses. USD/RUB's selected catalogue is
[`usdrub_v2/catalogue_r4.json`](../config/worldview_construction/usdrub_v2/catalogue_r4.json).
Its fifteen candidate recognition classes are **not fifteen required topics**.
Only original evidence and economic review decide whether a pack is applied,
adapted, rejected or retained as qualified context.

For each retained event class, write the scope before expanding words:

| Component | USD/RUB example | What it prevents |
|---|---|---|
| Actor/event identity | Bank of Russia, Russian Finance Ministry, named official | Another country's central bank matching a bare rate/FX phrase |
| Changed object | FX purchases, export proceeds, funding liquidity | Bond purchases or corporate ruble revenue becoming FX flows |
| Action/state | Purchase, sale, pause, rejection, resumption, continuing tight policy | One-direction-only filters and missed announcements |
| Context where needed | Russian FX venue/currency or an explicitly named shared global event | Unscoped country, product or instrument ambiguity |
| Wrong-sense controls | Digital ruble, corporate amounts, near-name/suffix words | More matches being mistaken for useful coverage |

## Normalized literals and original-text regex serve different purposes

Use the shared `message_reader.load_messages` with pinned conservative v3 and
`normalized=True`. Freeze its complete originals, stored normalized text,
identities, source hashes and eligibility provenance. Do not normalize incoming
headlines again in a retrieval consumer or add local morphology.

The literal compiler normalizes phrases with the same v3 identity. It is not a
translator or synonym generator. English noun plurals are conservative, while
verbs need explicit coverage: `sell` does not supply `selling`. Ambiguous Russian
forms and unknown names may remain unchanged: `Банк России` need not retrieve
`в Банке России`. Declare the reviewed alternatives.

A typed regex is explicit, for example:

```json
{"kind":"regex","pattern":"\\bНабиуллин(?:а|ой|у|е)\\b","field":"original"}
```

It matches original lines with fixed case-insensitive Unicode semantics. It is
never normalized. Strings always remain literals, so `ослаб` is not a stem query.
Use the bounded regex subset: finite alternatives/endings, boundaries and small
finite repeats. Avoid wildcard dots, unbounded suffixes, captures/backreferences,
arbitrary lookarounds and inline flags. Compiler acceptance proves syntax, not
economic scope. Every actual pattern also needs original-text positives and
word-boundary/wrong-form negatives.

Normalization can collapse `рублей` into `рубль`; a literal currency identity
plus `вырос` can therefore admit a bank's profit stated in rubles. The direct
profile uses an original nominative-subject predicate where that distinction
matters, and separately covers phrases such as `обвал рубля`. A broad digital-
ruble exclusion must not suppress an explicit USD/RUB price headline discussing
digital currency. Test the entire OR union, not one convenient rule.

## Required review and acceptance

[`keyword_design_v1.py`](../worldview_create/keyword_design_v1.py) is reusable
across assets; languages come from the selected policy. The USD/RUB policy
requires Russian and English. The model output schema is unchanged; the review
ledger stays local.

1. Prepare/freeze settings, complete eligible originals and stored search text.
   Preparation checks every selected catalogue seed case and regex review.
2. Discover mechanisms from the original Background; select relevant lexical
   recommendations independently of whether their names appeared in the draft.
3. Generate/refine topic and dependency rules after economic decisions. Do not
   require an observed price move or target ticker for every upstream headline.
4. Bind the actual final owner IDs and **every OR branch** to a reviewed event
   class and scope-group index. A dependency's scope remains literal-only and
   consistent with its `scope_terms`. Do not infer this mapping from topic names.
5. Test each retained class in every configured language: activation,
   opposite/resolution, and wrong actor/sense. Every OR branch needs a positive
   case. Mixed-country comparisons, negated/rejected proposals and ongoing
   states deserve explicit checks. Different states do not imply fixed signs.
6. Bind every actual regex to a rationale and original-text positive/negative
   cases. Test the final topic/dependency/direct union for exclusion bypasses.
7. Replay frozen eligible originals. Compare topic routes, direct routes and
   their union. Every gain, removal or reroute needs original ID/text-hash-bound
   review, even if another route still admits the headline. Inspect unmatched
   event-language candidates and existing matches; do not optimize a count.
8. The selected acceptance v11 and constructor finalization both require the
   hash-bound `keyword_design_review` and frozen policy. Missing branch,
   language/state control, regex review, or changed-original review blocks
   acceptance. Source review and economic evidence seals remain required.

Invoke the acceptance component from the run’s verified frozen runtime in an isolated Python process, as with the existing source-review adapters; do not substitute a mutable current module for an older run.

The supplemental spec field is:

```json
"keyword_design_review": {"path":"<local review.json>","sha256":"<exact bytes hash>"}
```

The review binds `owners_sha256`, classes, regex reviews and
`original_route_reviews`. Owner keys are `topic:<actual id>`,
`dependency:<actual id>` and `direct`; projected topic branches are included.
Each class records `branches`, `scope_groups`, a rationale and labelled cases.
See the selected catalogue and direct review JSON for executable examples.
These are templates for review structure, not permission to copy all packs into
every worldview. The full output and replay records remain private.

## What the tests establish

The development record is
[`keyword_design_v2_20261209`](../research/worldview_construction/si/keyword_design_v2_20261209).
The initial source replay exposed five genuine recommendation regressions;
those reports are retained as regression checks. They concerned resumed FX
operations, trade-balance evidence, market instruments and fixing methodology.
All previous Background recommendation hits now remain recognized. All 46
Background originals are still sent regardless of recommendation hits.

Static cases and a higher admission count are not semantic recall, predictive
accuracy, independent events or improved model economics. Additional June/July
news is lexical development/replay only, never historical causal evidence for
the June20 cutoff. The new prompt family has no new LLM result yet. Promotion of
construction settings does not republish old worldviews or rebind frozen judges.
The existing publication-pin/date-preference limitation is separate.

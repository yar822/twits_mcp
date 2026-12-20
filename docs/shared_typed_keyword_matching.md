# Typed keyword matching

Current MX construction uses [v6.3 simple](mx_simple_worldview_v1.md), with one
GLM-5.3 call (currently Max) and a reused local keyword pack. The matcher/normalizer semantics
below are unchanged. Public v6.1 remains the default at the user's request; the
accepted v6.3 result is available by exact ID. The v6.1 account below is historical.

New MX preparation selects `universal-worldview-v6.1-keyword-guards` with runner
2.5 (`construction_v26`). It adds private typed keyword predicates; public
worldview fields and economic admission criteria remain unchanged. The first
source-reviewed GLM-5.3 Max build for the 20 October 2025 cutoff is now accepted
and registered as MX's default construction family. Final keywords include an
audited local vocabulary review after actual model construction/refinement.
The v6.1 revision adds explicit wrong-sense/exclusion review, both-sided original
news checks and bound direct-equity-index phrases. It does not turn keyword
matches into economic relevance judgments. See the
[workflow](mx_keyword_guard_workflow_v1.md) and
[executed build report](../research/worldview_construction/mx/mx_v61_keyword_guards_20251020_glm_max_20261205_v1/REPORT.txt).

## Two explicit term types

A string is always a literal phrase. `message_matching_v2.compile_rules` applies
the pinned conservative v3 normalizer once; matching uses the reader's stored
`normalized_text`. It does not normalize messages during retrieval.

A regex is an object with exactly three fields:

```json
{"kind":"regex","pattern":"\\brates?\\b","field":"original"}
```

The pattern is never normalized. It searches individual original-text lines
using Unicode, fixed case-insensitive matching. Regex-looking strings remain
literal; inline flags and other target fields are rejected. The same reader
record must supply both text representations and the exact normalizer ID.
There is no translation step: Russian and English vocabulary must both be
declared for the same event meaning.

## Boolean scope

`keyword_rules` is an OR list. Each rule contains AND groups; each group is an OR
list of terms. For example, either CBR alias must accompany a rate-family term:

```json
[
  [
    ["CBR", "Bank of Russia", "ЦБ РФ", "Банк России"],
    [
      {"kind":"regex","pattern":"\\brates?\\b","field":"original"},
      "ставка", "ставки", "ставок"
    ]
  ]
]
```

An object rule may contain `include`, `exclude` and `unless`. Include is an AND
group list; exclude/unless are OR lists of AND group lists. Admission requires
include and either no exclusion hit or a matching local unless branch. `unless`
does not bypass include or another rule's actor guard. Boolean literal groups
retain message-wide scope; each individual regex predicate is line-bound.

Upstream dependencies additionally require a mandatory literal-only scope group
whose alternatives are all declared in `scope_terms`. Regex action predicates
cannot replace that scope group. Matches do not assign direction or importance.

## Bounded regex subset

`keyword_regex_v1` supports literals, character classes, boundaries,
noncapturing groups, alternatives, optional and small finite repeats. Only the
word-boundary lookarounds `(?<!\w)` and `(?!\w)` are allowed. Limits are 512
pattern characters, repeat bound 32, expansion paths 256 and nesting depth 8.
Patterns must always consume text. Captures, backreferences, arbitrary
assertions, inline flags, wildcard dots, unbounded/nested repeats and large
expansions are rejected. Use explicit literal alternatives when simpler.

## Shared reader, execution and freezing

```python
from twits_mcp.message_matching_v2 import retrieve_messages

result = retrieve_messages(
    database,
    topics=topics,
    normalizer_id=pinned_v3_id,
    source="markettwits",
    start=start,
    end=end,
)
```

Scope arguments are forwarded to `message_reader.load_messages`. Eligibility
remains upstream. Retrieval scans the eligible window and records
`fts_prefilter=False`; no lossy query is guessed from regex syntax. The compiled
artifact pins matcher, regex policy and normalizer identities. Freeze originals,
stored normalized text, compiled rules and runtime dependencies together. Missing
original text or an identity mismatch fails closed.

The new typed private schema is `light-worldview-v2.5.4-typed-retrieval-v1`.
Construction/refinement, preview, diagnostics, dependency projection, acceptance
and registration explicitly support it. Public readers continue recursively
excluding keyword/retrieval data. This does not add regex arguments to MCP
`search_messages`; existing literal MCP query behavior is unchanged.

Matcher v2 is a component version, not retired normalizer v2. V3 normalization,
its stored cache, source eligibility, accepted outputs and historical frozen
runs remain unchanged. Old literal matcher v1 remains available for compatibility.

Validation evidence: [MX v6 report](../research/worldview_construction/mx/mx_v6_typed_regex_20261205_v1/REPORT.txt).

# MX v6.1 keyword guard workflow

Follow-up: the stronger [review completeness v2](mx_review_completeness_v2.md)
is implemented and tested as an offline v6.2 candidate. V6.1's technical checks
do not establish relevance clearance or complete counterevidence recall. The
existing frozen v6.1 workflow and public snapshot remain unchanged.

Current MX construction family: `universal-worldview-v6.1-keyword-guards`.
Parent: v6-typed-keywords. Constructor2.5, typed schema and conservative v3
normalization are unchanged. Gold and BTC select their own workflows.

The generic construction/refinement prompts require object-specific phrases,
explicit sense/exclusion reasoning and positive mixed-report controls. The MX
profile specifies petroleum versus food oil/crude steel, actual CBR policy versus
coupon benchmarks, equity indices versus bonds, and private securities/share
conversion versus sovereign reserves and humanitarian swaps. No named economic
topic quota or keep/drop instruction is imposed.

Use the stable `worldview_create.job` launcher with a new frozen settings snapshot
for preparation, construction and refinement. Existing jobs resume frozen inputs.
Never edit a frozen prompt or normalize incoming evidence locally. Plain keyword
strings normalize with the pinned v3 implementation; typed bounded regex uses
the original individual lines. Actual messages use their stored representation.

After model refinement:

1. Read the complete calibration originals and correct source qualifications.
   Keep essential uncertainty in the rendered topic mechanism and compact
   reaction summary. Do not equate post-event timing with a causal return.
2. Validate actual keyword rules, not just prompt intent. Review every OR branch
   for ambiguity and decide whether a scoped positive phrase or a local exclusion
   is appropriate. Independent strong positives must preserve mixed valid news.
3. Replay frozen original messages and inspect retained, removed and eligible
   nonmatching reports. Record source IDs, original hashes, include/background/
   exclude/uncertain decisions and reasons. A development sample is not a
   population precision/recall estimate. Preserve prospective reports without an
   observed price move. Record uncalibrated coverage gaps explicitly.
4. Seal with the snapshot's `mx_keyword_guard_acceptance` resource, currently
   `worldview-keyword-guard-acceptance-v1`. Import the copied resource using its
   resolved snapshot path and frozen runtime dependencies. Call
   `accept(run, spec_path, output=...)`; this wrapper validates the hash-bound
   keyword review and delegates to the unchanged source sealer. Calling the
   parent `review_acceptance_v6.accept` alone skips the additional guard.
5. The spec binds the frozen guard component, review, final candidate and direct
   companion. The review requires all29 policy controls, a decision/reason for
   every branch, and hash-bound retained AND removed original assessments. Tests
   validate bindings and control results; they cannot establish the truth of a
   reviewer's relevance labels. Source review remains necessary.
6. Register accepted bytes with `twits_mcp.worldview_promotion --asset mx --source
   <accepted-worldview.json>`. Promote readiness with a fresh MX-scoped settings
   CAS; keep processing-use metadata tied to the original snapshot. Public MCP
   reads must recursively exclude private retrieval fields.

The completed Oct20 build uses frozen snapshot247. A reviewed direct companion,
`mx-direct-admission-v5.1-equity-phrases`, was explicitly bound at acceptance and
selected for future MX snapshots. Snapshot247's original v5 companion was not
modified. The later readiness revision is251.

This is a keyword-definition and review improvement. It does not implement a
general economic-relevance model, event consolidation or directional judging.
Low-information candidates, cross-claim ambiguity and uncalibrated omissions
remain possible. See the completed report and complete removed-source review in
`research/worldview_construction/mx/mx_v61_keyword_guards_20251020_glm_max_20261205_v1`.

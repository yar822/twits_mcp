# Gold worldview evidence-based topic selection

This review procedure applies to construction prompt v2.5.11. The model
selects standalone drivers from the original evidence using the same
reaction-evidence criterion for every topic.

## Before refinement

- Review the original source text for each claim and observed move. Record
  the observed response, benchmark, window when supplied, overlapping catalysts
  and whether the same evidence supports several mechanisms.
- Write source-checkable findings for the runner's source_review.json.
  Findings may identify a topic and source IDs to pinpoint the evidence.
  Leave decisions about retaining, combining or omitting topics to the model.
  Keep any proposed topic disposition out of model-bound review findings.
- Keep headline review and matcher diagnostics about routing within the scope
  the model ultimately retains. A legacy expected match can describe an
  omitted mechanism. Treat that as a coverage difference during final review.
  Confirmation examples stay withheld under the existing runner protocol.

## After refinement

- Record the model's selected topic list and its explanations before any
  editorial work. Review factual accuracy and the name-and-mechanism view.
  Verify every reaction summary against its observations and original sources.
- If a topic-selection decision fails the general rule, record the conflicting
  evidence and leave the result unaccepted until the selection is resolved.
  An editorial topic change is a separate decision and must be disclosed.

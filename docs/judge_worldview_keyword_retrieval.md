# Worldview keyword retrieval before headline judging

For a new Gold run through `python -m worldview_judge.job`, supply the
headline JSONL and date window. Preparation checks the supplied headlines
against the shared MarketFeed SQL eligibility decisions, which exclude
digests before deduplication. It then matches eligible original text using the
topic keyword rules in the exact worldview bound to the frozen judge prefix.
A headline matching any topic enters the queue once. Matching topic IDs are
local provenance. The model receives the numeric ID and full original text
and applies its normal relevance judgment using the supplied worldview.

`inputs/keyword_retrieval.json` records each eligible ID and its matching topic
IDs, including empty lists for unmatched IDs. The same snapshot retains the
original JSONL, SQL exclusions and final matched sources. If none match,
preparation records the retrieval decisions and fails before creating a
processing queue. Resume uses the existing frozen queue and input hashes.

Gold's worldview publication default and the judge's explicit worldview
binding are independently selected. A change to the publication default does
not change which worldview supplies the judge's keyword rules.

# Unattended judge v1.8 — digest policy v3

This version integrates the shared `digest_filter_v3.py` policy and seven-field
validator v2.9.1. Recovery ownership, source-ID matching, caching, batching and
three-attempt/ten-minute/one-hour behavior remain as in
[runner v1.7](light_unattended_workflow_v8.md).

The added path requires a pre/post-market-mover heading, at least800characters,
120words, four paragraphs, three distinct ticker-led sections and company-specific
updates in at least two such sections. A quote grid alone is insufficient. Short
real news, long single-event reports and common-catalyst reactions remain eligible.
Existing v2 exclusions retain their original reason.

Use `python -m worldview_judge.job`; active settings select v1.8 for new jobs.
Older frozen jobs continue with their copied policy and runtime. No inference,
worldview rebuild, publication cleanup or service reload is implied by promotion.
The original `digest_filter.py` remains policy v2 for historical consumers; current
settings select the shared, explicitly versioned v3 module. Background candidates
use `evidence_candidates_v3_2.py` with the v2.8 candidate profile.

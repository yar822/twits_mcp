# Construction runner v1.1: scoped exclusions

New preparations use `python -m worldview_create.job prepare`. Select instrument, exclusive UTC cutoff and frozen active settings. Construct, pre-cutoff source/retrieval review, refine, final source review and finalize remain separate stages. No post-cutoff examples enter model input.

Schema v2.5.8 supports rule-local include/exclude/unless literal phrase groups. Legacy rules match identically. Inclusion must match before an exception can apply; other rules/topics remain independent. Negatives are private retrieval hypotheses, never importance calibration. All retrieval fields are removed from the judge-facing reference.

Prepare freezes the schema, matcher, prompts and transitive runtime dependencies. Resume uses frozen code without rebasing settings. Unknown/partial delivery must not be blindly replayed. Construction/refinement remain GLM-5.3 Max under the selected instrument settings. No headline judging is launched by construction.

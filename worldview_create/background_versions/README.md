# Background tool versions

`get_asset_background(..., version="v1" | "v2")` never invokes inference.

| Public version | Approach | Saved revision | Status |
| --- | --- | --- | --- |
| v1 (default) | Local patterns | v1-patterns-r3 | Corrected patterns, rule v1.2 |
| v2 | Saved updated-judge extraction | v2-judge-r1 | Partial, retrospective Gold week pilot |

`index.json` records the mapping. `v1-patterns-r1` byte-preserves the original
pattern baseline used in the earlier validation. `v1-patterns-r3` preserves the
corrected implementation. `v2-judge-r1` preserves the reader and hashes the original
frozen inputs, cached metadata and stopped execution marker in their existing
`worldview_judge/results/gold/background_metadata_aug24_30_glm53_low_v1` location.
This public v2 name does not rename the immutable `gold-story-v25-background-v1`
judge bundle or its historical protocol version.

Preserve these snapshots and evidence references; use a new revision directory
for later implementation/data changes. V2 remains partial, does not silently
generate missing metadata, and does not overwrite published judge results.

# Shared RU/EN normalization and retrieval

2026-12-09 UTC: after the owner restart, live HTTP MCP verified phrase-aware v4.
All three message tools, Russian phrase families, English noun normalization,
AI-versus-be negative and get/search cursor pagination passed with zero Telegram
fetches. Both sources have complete eligible v4 coverage at verification. See
[live evidence](../../research/normalization/shared_v4_20261209_v1/live_verification.json).
Stored word text is exactly conservative v3; only reviewed full-phrase query
families add original-line predicates. Do not deploy the earlier rewriting
`search_normalization_v4_candidate`: it lost generic component-word matches.

Use `message_reader_v4` / `message_matching_v3` / `search_normalization_registry_v2`
for new v4 consumers. Existing active hash-pinned workflows retain old v3 modules
and settings; migrate separately with versioned resources. Both share the accepted
source dispatcher and original archive. Readers never compute morphology.

English remains conservative noun singularization; RU remains known unanimous
dictionary lemmas. Unknown/ambiguous names, different verb roots and semantic event
rules still need explicit vocabulary/original predicates. Ruble amount units must
not become currency-subject evidence merely through broad normalized AND rules.

`message_search_store_v2` prepares both supported versions and reuses verified
parent projections. A DB bridge mirrors new legacy v3 inserts into v4, preserving
coverage during collector reload transitions. Exact v3/v4 writer allowlist rejects
v1/v2; preserve deletion tombstone and never recreate their deleted bulk archive.
Both live versions add storage while v3 workflows remain supported.

Verified 762,146 eligible originals, zero gaps/differences at snapshot; 258
regressions plus retirement checks. In-process MCP checks passed, no service
launch/restart. The owner collector continued adding new records during audit;
baseline hashes match after excluding only those explicit new IDs. See
[guide](../../docs/shared_search_normalization_v4.md) and
[evidence](../../research/normalization/shared_v4_20261209_v1/REPORT.md).

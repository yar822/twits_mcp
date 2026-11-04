# Construction client v1.6

Construction stages use the stable [Relay client](relay_scheduler.md), sharing
actual HTTP admission with judging. No scheduler implementation is copied into
construction snapshots. Evidence, prompts, schema, stage recovery budgets,
input layout, model, cutoff and finalization remain frozen per run. Preparation
and offline validation send no model requests. Historical frozen runners retain
their original behavior; never silently replace their runtime.

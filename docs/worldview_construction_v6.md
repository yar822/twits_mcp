# Worldview construction v1.5 with shared task admission

Same source-only construction/refinement workflow and output schema. Each sequential stage obtains admission from the same immutable per-key scheduler profile used by judging. Queued stages consume no API slots. Each connection is admitted and released separately; bounded proven-pre-delivery retries are timestamped stage tasks. Auth/quota/provider cooldowns are shared. The existing constructor supervisor retains its attempt history and no-progress deadline.

No constructor or judging request is launched by configuration promotion or preparation. Previous frozen runtimes remain unchanged. New construction jobs include the scheduler profile and dependencies in their sealed runtime.

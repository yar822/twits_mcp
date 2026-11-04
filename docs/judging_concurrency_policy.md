# Judging concurrency policy

New jobs inherit the instrument’s selected adaptive concurrency controller and settings from config/active_workflows.json, including model pilots and comparisons. Gold currently starts at8 and caps at10 after a validated real seed; shared pacing, adaptation and cooldowns still apply. Do not impose a separate two-worker pilot cap unless explicitly requested. Freeze the selection for each run; use a drained audited continuation to change an existing job.

The current Flash comparison entry is `python -m research.llm_benchmarks.gold_flash_comparison_v2`; its only inference-setting override is the explicitly requested model. Historical drivers and frozen jobs retain their original settings. AGENTS.md records the standing preference.

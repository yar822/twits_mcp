# Instrument-aware unattended judge v1.1

Parent: light-unattended-runner-v1.0, preserved in unattended_v1.py.
New source: worldview_judge/unattended_v2.py; version light-unattended-runner-v1.1.
Use instruments[asset].workflows.worldview_judging from active-workflows-v2.
Snapshot creation, runtime freezing, batching, ID-based joining, recovery, pacing,
checkpoints and held-delivery rules are unchanged. No prompt/schema/model change.

New preparation rejects unknown instruments. On actual worker start/resume, after
frozen preflight and settings checks, mark_run_used records file/instrument usage
and the exact snapshot revision/hash in the active metadata. Preparation/status/
validation and settings resume checks do not record usage. Frozen old jobs execute
their original runtime; no retrofit. The settings API can explicitly record an old
snapshot's use, identifying its original revision rather than claiming the current
configuration was used. No inference is authorized by these settings operations.

Commands are as in docs/light_unattended_workflow_v1.md, using module
worldview_judge.unattended_v2 instead of unattended_v1. No services are launched.

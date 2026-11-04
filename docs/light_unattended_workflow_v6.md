# Bounded transport recovery for unattended judging v1.5

The v1.5 runner retains the existing real seed, adaptive start8/cap10, shared
pacing, rate-limit handling, initial-pass barrier and three failed-ID-only schema
correction rounds. It adds a finite supervisor for transport-only circuit stops.

The settings contain `max_transport_recoveries=3`,
`transport_recovery_delay_seconds=60` and `transport_probe_timeout_seconds=15`.
Recovery uses exponential waits of 60/120/240 seconds, while preserving any
longer shared cooldown. A job has at most three recovery epochs; the key-wide
helper also permits at most three automatic probes in a rolling hour. No daemon
or scheduled relaunch is involved. Resume preserves consumed budgets.

A separate process using the same Node executable checks the same provider
endpoint without credentials, a prompt or a model request. An expected unauthenticated
401/405 response establishes connectivity only, not key validity. One key-wide
lease serializes probes across jobs. An exact compare-and-swap clears only an
unchanged `transport_exhausted` stop with no HTTP account status, after a successful
probe. New errors or authentication/quota stops appearing during the check are
preserved. Degraded pacing, backoff and cooldown timestamps are never reset.

Accepted outputs remain immutable. A held source becomes eligible only with
positive saved evidence that all connection failures preceded delivery, or an
explicit gate rejection before any connection. Timeout, partial output, missing
or corrupt evidence, provider content rejection, authentication and quota results
remain held. Every release gets a separate audit record; original responses and
attempts remain intact. Local model-JSON correction is a different workflow.

New jobs freeze this supervisor and helper. Older frozen jobs do not acquire new
behavior: prepare an audited continuation that imports compatible accepted results
and preserves original provenance before resuming eligible work. Recovery does
not authorize a new backend, new scope, publication or service management.

Use `python -m worldview_judge.job` for newly authorized jobs; see
[adaptive runtime](light_unattended_workflow_v5.md) for the unchanged capacity policy.

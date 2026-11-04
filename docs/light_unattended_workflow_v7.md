# Unattended judge v1.6: recovery cycles

New jobs use `python -m worldview_judge.job`, selected runner `unattended_v7.py`.
All instructions, model inputs, schema corrections, cache prefix and capacity
policy are unchanged from v1.5. Existing frozen jobs require a new audited
continuation; never replace their runtime or reset their counters in place.

Frozen settings specify three attempts per cycle (`max_transport_recoveries=3`),
ten minutes between failed cycles (`transport_cycle_wait_seconds=600`), and one
hour without successful native processing (`transport_no_progress_seconds=3600`).
The former lifetime three-epoch and shared three-probes-per-hour limits do not
apply to this version. Old budgets remain untouched as historical evidence.

Each cycle retains 60/120/240-second probe backoff and existing shared cooldowns.
A failed cycle waits ten minutes before another cycle can begin. Shared cycle
state, the canonical key lock and a common probe lease coordinate parallel jobs.
Startup health checks and transport recovery have separate cycle budgets.

The one-hour timer starts when this continuation begins processing. Only a newly
completed native model response yielding accepted judgments resets it. A health
probe, retry reservation, imported output or process restart does not reset it.
Deadlines, next-attempt times and counters survive resume. At the deadline no
new requests are dispatched; in-flight requests drain and their evidence is
retained rather than being terminated with uncertain delivery.

Only the exact unchanged transport-only stop can be cleared after a successful
credential-free probe. Authentication/quota stops, content rejections and unknown
delivery remain protected. Only positive source-bound no-delivery evidence can
release held inputs. Accepted judgments are never replayed. Recovery neither
publishes results nor manages services or selects another backend.

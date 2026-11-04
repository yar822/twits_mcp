# Fast request-local Flash transport

Research runner light-unattended-flash-fast-v1.0 uses the copied policy resource config/worldview_judging/light_fast_transport_v1.json. Connection establishment is limited to30seconds; full-response timeout remains1200seconds. Up to3positively proven pre-delivery connections use5/15second backoffs and shared start pacing. A generic reset, partial output or uncertain completion is held without replay.

Network failures stay request-local, preserving existing shared transport-stop evidence without treating it as an authentication stop. Authentication/quota stops, provider rate limits, Retry-After and existing shared cooldowns remain effective. No GET health-check prerequisite. Continue untouched work; after3consecutive failed logical requests, drain and wait10minutes. Safe held failures are reconciled once by their owning request before new cycles. Native accepted progress resets the1hour progress boundary; import, restart and probes do not.

The versioned continuation uses the same600sources, judgev2.8 and original worldviewv2.5.4. It is research-only; ordinary active judge defaults and all parent frozen runs remain unchanged. Use the stable job resume launcher for frozen child jobs, and the frozen comparison driver for the two-segment coordinator.

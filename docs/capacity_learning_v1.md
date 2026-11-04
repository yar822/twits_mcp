# Opt-in five-minute capacity learning

User-approved29October2026: start8, hardmax10, one-slot ordinary429cuts,300sincreasefreeze/healthyprocessing, threeconsecutivefailedhigher-levelprobeslocklastconfirmedhealthy. Sameburstgrouping, Retry-After, durablestate, boundedattempts, presendrecovery and nativeoriginaloutputs retained. Quota1308/authstop. No extra probe calls; use ordinary pending work only.

Implementation: capacity_learning_v1.py(purestate), pool_capacity_v2.py(opt-in10-workerZCoderoute, originalpoolunchanged), pool_rate_recovery_v5.py. Oldv3/v4remainunchanged. Confirmedlevel requires actual saturation plus nativecompletions and300s; cached/idle/prior-generation success cannot establish it. A restart resets unconfirmed observation time without changing concurrency, freeze deadline, confirmedlevel, failedstreak or learnedbound. The legacy retry successes_to_restore_one field is retained for recipe compatibility and is inactive in v5.

Used by frozen agent-loop Gold v5.4 capacityworkflow.100focusedregressions pass, including priorruntime tests. No upstreamMCPactiveworkflow/service changes. Full operational guide: D:/PY/202607_algo_llm/agent-loop/wind_gate/CAPACITY_LEARNING_V5_4.md.

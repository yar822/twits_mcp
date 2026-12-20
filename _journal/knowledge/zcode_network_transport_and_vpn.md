# ZCode network transport and Browsec routing

2026-12-07T04:58:55.383660+00:00 — Renewedquota recovery: Relay1.10.0 is staged for HTTP429/code1308 and1310. Same-key quota proof gates one audited model probe; exact stop clears only after completion. Thirty-fourofflinechecks/livequotaGETpass; liveautomaticmodelprobe pendingMCPrestart. MX `quota_resume_v1` uses existing frozen jobs and audited expired-window renewals, with results/holds/budgets preserved. [Guide](../../docs/relay_scheduler.md#renewed-zai-quota).


2026-12-03T21:27:07.449792+00:00 — Direct Z.ai GLM-5.4 access verified with the configured key and PythonAPIv2 through Relay1.9.1. Use the new execution7/binding9/factory9/stage9 bundle for explicit 5.4 calls. One Low smoke request returned HTTP200 and response model GLM-5.4; High/Max/native inference unverified. [Guide](../../docs/direct_glm54_v1.md), [evidence](../../research/llm_benchmarks/glm54_direct_access_20261204_v1/result.json).


2026-12-03T07:32:44.028066+00:00 — New effort-aware Relay clients are selected for Gold judging/construction. Claude supports model-specific effort; OpenRouter model/effort are user-defined and provider-validated. Freeze exact selections before processing; saved jobs retain frozen clients. Forty-seven offline checks and six snapshots passed. [Guide](../../docs/relay_efforts_v1.md).


2026-11-04T07:11:41Z — Added explicitOpenRouter z-ai/glm-5.3-flash Low, together→baseten/fp8→z-ai/fp8, no pricecaps. Currentprofile config/openrouter_model_routes_v5.json(settings95/Gold91), explicitoverride openrouter_glm53_flash_v1.json. OpenRouterkeyonly(_secrets/openrouter_api.txt); Z.AIupstreamdoesnotselectdirectZCodekey. DirectbackendGLM-5.3-Flash uses_secrets/zcode_api.txt and distinctbackendgate. SameOpenRouterkeysharesbudgetwithDeepSeek; separatepending15/20cutoverunchanged.21offlinechecks/real0-callpreps/isolatedverify pass, no realkeyread/inference/serviceoperation. Modeladditionneedsnorestart. [Guide](../../docs/openrouter_glm53flash_v1.md), [report](../../research/reviews/gold/openrouter_glm53flash_20261104_v1/REPORT.md).

2026-11-04T06:37:35Z — Userrequested DeepSeek/OpenRouter sharedkeycapacity start15/max20. StagedRelay1.5 + config/relay_provider_policies_v3.json, Claude/ZCode8/10 unchanged. NextMCPstartup uses auditeddrained-gatemigration/current→15 thenCASrelease selection; activeleases/endpointexistence/targethashmismatch refuseactivation. Preservehistory/stops/cooldowns/uncertainrecords/joblimits/receipts. Current1.4/live10/10 unchanged;1activelease seen, drainrequests thenMCPstop/start. Existingfrozenjobworkerlimits remain(1/10observed); aggregatecapacity20doesnotraisetheirindividualdemand.51tests includefiniteNode15→20/cap/ratedrop and mockedMCPstart. No services/inference/liveDBmigration; Low/no-pricecaps/routes/workflowsettings unchanged. [Guide](../../docs/openrouter_capacity_v3.md), [report](../../research/reviews/gold/openrouter_capacity_20261104_v3/REPORT.md).

2026-11-03T21:23:36Z (Nov4local) — User choseLow as currentOpenRouterFlash/Pro reasoningdefault, superseding provider-default choice immediatelybelow. config/openrouter_model_routes_v4.json(settings94/Gold90), judge2.8/constructor1.12 send reasoning.effort=low; no pricecaps/same providerorders/Python/Relaybudget. Existingrunsretainfrozenpolicy.71offlinechecks/0-callpreps/isolatedwireverify pass; no restartneeded orpaidcall. [Guide](../../docs/openrouter_low_v4.md), [audit](../../research/reviews/gold/openrouter_low_20261104_v4/REPORT.md).

2026-11-03T21:18:07Z (Nov4local) — User removedOpenRouterpricecaps and selecteddefaultreasoning. Currentnew-runprofile config/openrouter_model_routes_v3.json(settings93/Gold89), judge2.7/constructor1.11: omit provider.max_price and reasoning/reasoning_effort/thinking onwire. Reasoningdefault doesnotmean disabled/Low; model/provider determinesit. Flash/Pro orders unchanged. Oldfrozenjobs retain their originalpolicy.70offlinechecks/real0-callpreps/isolatedwireverify pass; liveRelay1.4 remainsrunning, noMCPrestartneeded fornewclientsettings. No keyread/inference/serviceoperation. [Guide](../../docs/openrouter_defaults_v3.md), [report](../../research/reviews/gold/openrouter_defaults_20261104_v3/REPORT.md).

2026-11-04 user clarification — “latest version only” refers to the startup message: omit other installed releases, retain running release/PID and backend names. The retention interpretation in the entry below is incorrect and revoked; no release deletion requested. AGENTS.md corrected, old release preservation remains applicable.

2026-11-03T21:01:24Z (user local date 2026-11-04) — User changed Relay server retention: future updates keep only the latest server release, superseding rollback-copy retention. Preserve audit identities/hashes, scheduler state and frozen client/workflow artifacts; clean obsolete server copies during a safe authorized cutover, protecting the running release and pending selector. Existing copies left untouched this turn because the instruction applies “next time.” Recorded in AGENTS.md.

2026-11-03T20:03:28Z — OrderedOpenRouter integration supersedes settings-only/single-provider notes below. Newjudge2.6/constructor1.10(settings92/Gold88) freeze config/openrouter_model_routes.json: FlashDeepInfraFP8priority→DeepSeek; ProDeepSeek→BaiduFP8, onlythoseendpoints, reasoningdisabled/no globalFP8filter. Flashcaps0.20/0.60, Procaps1.40/4.00USDpermillion; above-cap routes excluded. DedicatedPythonownsHTTPS, Claude staysnative. Explicitpendingselector applies1.4beforechildspawn on next normalMCPstart underownerlock/CAS; restartMCPonce, no separateRelaycommand.103offlinechecks/finiteNodechecks/real0-callpreps verified. Currentserviceunchanged/no keyread/paidcall; liveorderedroute/egress/qualitypending. [Guide](../../docs/openrouter_routes_v2.md), [audit](../../research/reviews/gold/openrouter_routes_20261103_v2/VERIFICATION.json).

2026-11-03T19:06:15Z — Explicit OpenRouter/DeepSeek clients now registered in settings91, using `D:\llm-runtime\python.exe` for HTTPS and project `_secrets/openrouter_api.txt` at processing time. Frozen InferenceNetFP8 route/no fallback/disabled reasoning and caps; separate OpenRouter key budget8initial/10cap/1s in staged Relay1.4. Current MCP-ownedRelay1.3 unchanged; activation requires manualMCPstop→select1.4→MCPstart. Old canonical two-provider profile retained; new profile is config/relay_provider_policies_v2.json.92offlinePythonchecks/finiteNodechecks/0-call preparations verified; no key validity/balance, live route, VPN egress or modelquality claim. GLM defaults and nativeClaude runtime remain unchanged. [Guide](../../docs/openrouter_relay_v1.md), [report](../../research/reviews/gold/openrouter_relay_20261103_v1/REPORT.md).

2026-11-03T17:51:22Z — User's MCP restart now verifies liveMCP20812→Relay1.3PID108144 parentbinding; freshSDKinitialize/tools-list10 passes, clientdisconnectleavesbothalive. RepeatedGET/mcp404 afterrestart can be staleSession-ID, notmissingroute: liveinvalidID404 vsfreshsessionpassed. Reconnectclient/newinitialize; noextraMCPrestart. User10054trace is PythonWindowsProactor cleanup onpeerreset and didnotterminateMCP/Relay. No exceptionhiding/eventloop/sessionpolicychange applied. No modelcalls/servicesmanaged duringdiagnosis. [Evidence](../../research/reviews/gold/mcp_http_reconnect_20261103_v1/REPORT.md).

2026-11-03T17:46:53Z — User requested coupled MCP/Relay lifetime. Selected **relay-1.3.0** is MCP-owned: normal `uv run twits-mcp` (stdio/HTTP) starts one hidden child; host exit drains30s then stops it, auditing unresolved delivery without clearing state or killing modelworkers. Parent-pipeEOF covers abruptMCPdeath; unexpectedRelayexit requestsMCPshutdown. Per-client disconnect does not stopRelay; hostlock/ownerPID+nonce prevent adoption/duplicates. `relay start` now directs users to startMCP. Current standalone1.2 was gracefully stopped and1.3 selected; **Relay is stopped pending user's MCP restart**. No new modelcall or MCPrestart performed.67uniquePythonchecks+finiteNode/realOSpipe tests pass; live managed startup still awaits userrestart. Providerpolicy/learning/defaults unchanged. [Guide](../../docs/mcp_relay_lifecycle.md), [evidence](../../research/reviews/gold/mcp_relay_lifecycle_20261103_v1/REPORT.md).

2026-11-03T17:22:17Z — **Relay1.2 is now live**, superseding pending-cutover notes below. User authorized oldRelaystop;0active/queued and gracefulstop succeeded (no force), selected1.2 and startedPID102644. ExistingZCode learned6/8 preserved, Claude/ZCodeprofiles8/10/1s active. Real nativeHaiku5.5Low direct and distinct Relay-routed tinyJSON calls passed; routed3.364s, actualCLIreportedclaude-haiku-5-5/end_turn/1turn, model audit release/instance/profilehash and0leasesafter verified. No CLI/VPN routing change; nativeclaude.exe remainsnetworkowner and dedicatedPythonorchestrates. This does not verify VPNegress, modelquality or live8–10parallel entitlement. MCP/unrelatedservices untouched; GLMdefaults remain. [Livecutover/test evidence](../../research/reviews/gold/relay_cutover_20261103_v1/REPORT.md).

2026-11-03T17:12:49Z — Current staged service is **relay-1.2.0**, including prior Claude integration plus three explicit admission fields per provider in config/relay_provider_policies.json: startConcurrency8, maxConcurrency10, normalIntervalMs1000. Same adaptation/cooldowns; separate account/key budgets. New initial values preserve previous policy identity and learned state. Later profile changes require drained/manual-stopped service and audited provider_policy migration; never delete state or reset learning. Workflow settings remain90, active service still1.0.0, no automatic replacement.16Pythonchecks+finiteNodeprofile/account checks pass;0modelcalls. Use [new1.2cutover guide](../../docs/relay_provider_policies.md) instead of staged1.1sequence; no Python/Claude runtime/VPN changes. [Evidence](../../research/reviews/gold/relay_provider_policies_20261103_v1/REPORT.md).

2026-11-03T16:52:54Z — Claude integration is offline verified/configured, **not live activated**: relay-1.1.0 adds canonical Claude-account gates alongside existing ZCode-key gates; same8start/10cap policy, separate capacity/cooldowns per backend/account/key. Judge2.4/constructor1.8 accept explicit Claude overrides while GLM defaults remain unchanged. Model traffic belongs to native `C:\Users\Test\.local\bin\claude.exe`, which needs its own VPN rule; the dedicated Python rule covers GLM HTTPS only. Legacy Claude10/30s clients do not participate and must be drained; protected legacy stops/cooldowns retained. Native stdout/timeouts do not prove pre-delivery, so ambiguous work is held without replay.54offlinechecks/0-call frozen preparations verified; no Claudeegress/entitlement/quality claim. Relay1.0.0 remains live until user manually drains/stops/selects1.1/starts. [Operating/cutover guide](../../docs/claude_relay_v1.md), [evidence](../../research/reviews/gold/claude_relay_20261103_v1/REPORT.md).

2026-11-02T19:58:52Z — Current new-job route: Python API transport with a dedicated independent CPython3.13.2 at `D:\llm-runtime\python.exe`, selected in config/llm_runtime.json by stable judging/construction launchers v1.1. This is the Windows process image to add to application VPN rules; shared uv and Anaconda executables also serve unrelated services. New preparations re-execute there and save hash-protected runtime receipts; later actions/resumes follow the receipt. Historical receipt-free runs retain their prior launch behavior. Relay admission server remains Node/relay-1.0.0 and needs no restart.28targetedchecks plus real0-call judge/construction preparations passed. VPN rule/egress and provider reliability not tested. The older Node-only “Current guidance” below is historical and applies only to Node-transport frozen jobs. [Installation/verification](../../research/reviews/gold/dedicated_llm_runtime_20261102_v1/REPORT.md).

2026-11-01T14:25:15.276850Z: Operating guidance supersedes per-job copied scheduler selection. **Relay** is the one active admission service; `config/relay.json` selects its release and `config/relay_policy.json` owns shared capacity/pacing. New cooperating judge/construction runs freeze only stable client/recovery code. Actual release is audited per request. Do not concurrently launch legacy/background clients and assume they share admission. Stop/drain/service replacement requires explicit authorization; no startup task is installed. RPC retries retain one request ID; unknown model delivery remains held. Preserve native-progress and per-source correction/rate counters when migrating. [Relay report](../../research/reviews/gold/relay_scheduler_20261101_v1/REPORT.md), [lifecycle](../../docs/relay_scheduler.md). Network fault ownership and generation-speed benefit remain unproved.

2026-11-01T14:09:32.827520Z — Implemented sharedscheduler1.0 (SQLite) andseparateworkflowtasks: selectedjudge2.1/constructor1.5,8initial/10aggregatecap/1snormalstarts. Network retriesareeligible-after tasks; onlyrate/auth/servercooldowns affectkeyadmission. LocalJSONrepair outsideAPIcapacity.54checks+0-callconstructorprep+liveFebruaryhandoff,1692reused andnativeprogressdeadline/701tasks preserved. A real1302reducedkeybudgetto7andall7leasesfilled. Old/externalclientsrequireexplicitmigration; no automaticresetofexpiredjobs. Supersedes prior per-job8/10guidanceforparticipatingnewclients. [Report](../../research/reviews/gold/shared_task_scheduler_20261101_v1/REPORT.md).

2026-11-01T13:37:48.715662Z — Shared-keyreview(proposed,notimplemented): mixedlegacy/newclients canreimpose30spacing.10Februaryrequestrecords represented2streams+8queued; noaggregatecapacityleases, andlocallearnercountsqueuesasload. Onebackendpolicy/admissionqueuewithscope-specificcooldowns isneeded;updatingoneclientdoesnotupgradeotherfrozenjobs. Flashterminal579/600atnative-progressdeadline. [Plan](../../research/reviews/gold/shared_key_recovery_concurrency_20261101_v1/PLAN.md).

2026-11-01T10:52:06.870115Z — Flash judging has research request-local fast transport v1:30sconnect-only timeout,5/15sbackoff,max3safeconnections,noGETprerequisite/globaltransportstopmutation. Genericreset/partial delivery remainsheld; auth/quota/servercooldowns/pacing retained.16offlinechecks; v3_fast reuses123accepted witholdnative-progressdeadline. Not retroactively applied to old jobs or promoted as ordinary judge default. [Verification](../../research/reviews/gold/glm53_flash_low_same600_20261101_v3_fast/VERIFICATION.json).

2026-11-01T10:50:37.175489Z — Goldv2.5.8 model build completed under constructor1.3-direct-key, snapshot62;2GLM-5.3Max HTTP200 first connections,0health probes/0transport retries in final run;25984cache tokens reused. Original266source/prompt payload preserved;9topics/38observations/55cited sources, no semantic manual edits. Result **not accepted**, no MCP default registration: full91427-headline job10275→12897(+25.5%); exclusion ablation13632→12897, but positive alias/scope losses remain.23previousHigh IDs fail positive rules, not exclusion-only conditions;LaborMinister801564waspreviousLow. Active readiness metadata67 records candidate-not-accepted without rebasing the executed62snapshot. Acceptedv257 unchanged. [Assessment](../../research/reviews/gold/worldview258_direct_key_20261101_v1/ASSESSMENT.md), [omitted High sources](../../research/reviews/gold/worldview258_direct_key_20261101_v1/filtering/OMITTED_HIGH.md).


2026-11-01T10:09:01.865547Z — New construction runner1.3 uses actual key requests with request-local network retry counts. No health-probe prerequisite or key-wide transport-only breaker; historical transport stops are retained, auth/quota still global, shared pacing/server cooldowns retained. This applies only to selected new constructor/frozen continuation, not older judge jobs.29offlinechecks; live model completion still pending. Owner105604 inherited cycle/deadline without reset. [Workflow](../../docs/worldview_construction_v4.md), [evidence](../../research/reviews/gold/worldview258_direct_key_20261101_v1/VERIFICATION.json).


2026-11-01T09:45:49.699577Z — Verified latency/health limitations in Goldv2.5.8 construction. Recovery v2 waits60/120/240s before checks:7min deliberate wait/cycle, plus up to45s checking;10min failed-cycle delay is additional. Snapshot/CAS baseline is captured at reservation before backoff, so shared changes during that wait can invalidate a later fresh probe. Observation is not logged on state_changed; consumed attempts are not necessarily failed network checks. Fresh FlashHTTP200 coexisted with construction health gating fatal=null. A healthy GET is not an authenticated inference guarantee; distinguish intermittent connection failure from continuous backend outage. Construction's manually executed helper lacked the approved outer persisted10min/1h loop; do not describe cycle_exhausted as one-hour exhaustion. Recommendations are not yet implemented; no frozen runner changed. [Diagnosis](../../research/reviews/gold/worldview258_scoped_exclusions_20251020_20261101_v1/TRANSPORT_DIAGNOSIS.md).


2026-10-31T23:52:37.353201Z — v1.6supersedesv1.5 fornewjobs:3attempts/cycle,600swaitafterfailedcycle,3600swithoutnativeacceptedprogress;startup/transportbudgetsseparate. Former3/hourandlifetime3limits remainonlyinoldfrozenruntimes. Persistentdeadlines survive resume;probes/imports/restarts do notresetprogress. Auth/quota/CAS/deliveryguards unchanged.64offlinechecks passed,newauditedcontinuationlaunched with1158reused; livecycle-policy notyetcompleted. [Guide](../../docs/light_unattended_workflow_v7.md).

2026-10-31T23:03:43.947063Z — Live continuation v1.5 credential-free health supervisor verified: first Node probe timedout15s, second succeededHTTP401 after120sbackoff; no credentials/modelinput sent during checks. One actual20-headline seed subsequently reached HTTP response. This verifies healthretry/launch only, not complete transport-stop clearance or datasetcompletion; intermittent faultowner remainsunknown. [Continuation](../../research/reviews/gold/judge294_world257reviewed_recovery_20261101_v2/REPORT.md).

2026-10-31T22:53:37.599542Z — New-judge runtime v1.5 supersedes v1.4 for newly frozen jobs. Adds bounded transport-only supervisor (3 epochs; exponential60s base;15s credential-free same-Node probe; shared3 probes/hour). Uses canonical key lock and compare-and-swap; never resets auth/quota stops, cooldowns or uncertain delivery. Positive source-bound no-delivery evidence is required before releasing held IDs. Existing frozen jobs require audited continuation. Offline verified52 checks; live transport recovery not yet verified. [Guide](../../docs/light_unattended_workflow_v6.md), [evidence](../../research/reviews/gold/transport_recovery_supervisor_20261101_v1/REPORT.md).

Updated: 2026-10-26 UTC.

## Current guidance

Python orchestrates ZCode, but a separate Node process opens provider connections.
For Browsec application routing, select the actual network executable:

```text
C:\Users\Test\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe
```

This differs from Node on PATH (`D:\Program Files\nodejs\node.exe`). Project
Python is `.venv\Scripts\python.exe`; Python on PATH is a different interpreter.
Recheck the configured executable if runtimes or adapters change. See
[adapter](../../llm_backend/adapters/zcode.py).

The adapter sanitizes proxy environment variables and sets `ZCODE_NO_PROXY=*`.
An OS/application VPN rule and an environment HTTP proxy are different mechanisms.
Adding a Python executable to a VPN rule alone does not establish Node coverage.

## Bounded recovery now implemented

User explicitly instructed recovery on transient errors. ZCode now attempts up
to3 connections per logical request, only for proven pre-delivery failures:
temporary DNS/connect errors, connect timeout, or the explicit pre-TLS reset
message. Retries use fresh connections and the same key-wide cooldown/stop.
Unknown delivery, partial output, HTTP auth/quota errors and invalid JSON are
not replayed. No backend fallback or automatic fatal-stop reset.

Live verification: two requests recovered after one pre-TLS failure each.
A later seed failed all3 attempts and reached transport_exhausted; that stop
remains recorded.13 connection attempts across9 logical requests produced8
HTTP200 responses. Recovery is useful but does not fix the underlying path.
The log cannot assign responsibility to local VPN/network/ISP/intermediary
versus provider edge. The failure precedes HTTP/model processing, not prompt
parsing or a returned rate-limit error. Keep that distinction explicit.

[Recovery and partial prompt comparison](../../worldview_judge/results/gold/gold_generic_v3_weekly_comparison_20261026_recovery1/REPORT.md).

## Evidence and limits

- Before the Node rule, serial unauthenticated Node probes produced two pre-TLS
  ECONNRESET failures (~81 seconds); Windows curl reached both server addresses.
  Later default Node control also succeeded. Neither concurrency nor a particular
  TLS configuration was established as the cause or fix.
- User then reported adding the exact Node executable to Browsec. All three
  subsequent default Node probes reached expected HTTP401 in 0.60–0.89 seconds.
  No credentials or inference were involved. VPN egress was not independently
  verified; this does not prove causality or concurrent model reliability.
- Correction from subsequent authenticated testing: the 321-source continuation
  still had four pre-TLS resets among 17 requests. Adding the Browsec rule did
  not eliminate the observed failure. A separate five-request, one-second-spaced
  attempt had no resets, but the small sample does not establish reliability.
- The earlier inference pilot stopped on `transport_exhausted`. Connection probes
  left it intact; the user subsequently authorized continuation and its stop was
  explicitly cleared once with saved before/after state. Later one-second testing
  also recorded its explicit pacing/state transition. Check current controller
  state rather than assuming the original stop is still active.
- A later generic-prompt comparison again failed on its very first seed request
  with pre-TLS ECONNRESET/no HTTP response (scope elapsed85.832s). No model output
  was available and all other calls were blocked/not started. Prior short runs
  without resets did not establish a durable transport fix. This supplies no
  evidence about the new prompt's semantic quality or cache hit rate.

[Connection report](../../research/llm_benchmarks/zai_tls_probe_20261026_v1/REPORT.md),
[after-rule results](../../research/llm_benchmarks/zai_tls_probe_20261026_v1/after_vpn_rule/results.json).

[Authenticated continuation](../../worldview_judge/results/gold/gold_evidence_cache_pilot_20x20_20261026_resume1/REPORT.md),
[one-second test](../../worldview_judge/results/gold/gold_evidence_cache_pilot_20x20_20261026_one_second_v1/REPORT.md).

[Generic-prompt attempt](../../worldview_judge/results/gold/gold_generic_v3_weekly_comparison_20261026_v1/REPORT.md).


2026-10-26 14:37 UTC: next-week genericv5 test again shows
intermittency: seed recovered on third connection after2 pre-TLS resets, but
later3 consecutive pre-TLS resets triggered shared transport_exhausted.8 total
connections/5 logical jobs,3 HTTP200,35 first-week sources undelivered; second
week48 never started. Fatal stop retained. Local JSON/quote recovery cannot fix
pre-TLS delivery failures. Owner of the connection fault remains unproven; no
HTTP/model rejection was returned for failed batches.
[Evidence](../../worldview_judge/results/gold/gold_generic_v5_next_two_weeks_20261026_v1/REPORT.md).


2026-10-26 14:58 UTC: user explicitly approved clearing transport_exhausted once for a
new five-case verifier test. Archived state and locked update cleared only fatal
transport stop/consecutive error count; preserved degraded pacing and cooldowns.
The one logical request succeeded first connection(HTTP200,14.146s). This single
success does not establish that the intermittent transport fault is fixed.
[Reset evidence](../../worldview_judge/results/gold/gold_attribution_verifier_5case_20261026_v1/explicit_transport_resume.json).


2026-10-26 20:55 UTC: Full Gold run stopped after normal1s pacing returned and eight
requests encountered pre-TLS ECONNRESET. Sharedtransport_exhausted threshold can
stop the wave before each request consumes its own3attempt allowance;all8 here
show1connection/not_sent. Two logged retry actions were blocked before a second
connection,so distinguish scheduled retry counters from physical connections.
559valid checkpoint retained;explicit reset requested,not performed. Consider
2workers on an authorized continuation while retaining cooldown/degraded pacing;
not proof that concurrency caused the resets. No blame assigned to VPN/provider.
[Transport evidence](../../worldview_judge/results/gold/gold_v6_2_1_full_archive_20261026_v1/transport_stop_review.json).

2026-10-26 22:15 UTC: User explicitly authorized restoring this full-archive Gold
task, increasing retry limits and continuing. Its continuation uses 6 connection
attempts/request, 12 shared consecutive transport failures and 2 workers;
ordinary defaults remain 3/3. Preserve cooldowns, degraded pacing and saved
attempt evidence. The current checkpoint has one audited fatal-stop restoration
carried through its parent checkpoints; authorization is task-specific.

Verified: a continuation request succeeded on its fourth connection attempt.
ENOTFOUND was previously omitted from safe-presend handling; a saved
getaddrinfo ENOTFOUND trace established DNS failure before HTTP. The guard now
recognizes it alongside other proven pre-delivery failures. Unknown delivery,
partial output, authentication and quota failures remain ineligible for this
transport replay. These observations do not establish whether the VPN, network
or provider owns the intermittent fault. Run remains active at this checkpoint.
[Continuation protocol](../../worldview_judge/results/gold/gold_v6_2_1_full_archive_20261026_resume2/protocol.json),
[DNS reassessment](../../worldview_judge/results/gold/gold_v6_2_1_full_archive_20261026_resume2/baseline/dns_failure_review.json).

2026-10-26 22:56 UTC correction to the active checkpoint above: archive processing
has finished, 2,274 valid and zero pending. Only one audited fatal restoration
was needed. Across all checkpoints, 178 physical connections for 138 logical
requests, maximum four connections for one request. All 129 returned successful
responses were retained; 40 extra physical connections differ from 42 logged
retry actions because shared stops can block a scheduled attempt. No additional
fault-owner attribution is supported by completion.
[Final metrics](../../worldview_judge/results/gold/gold_v6_2_1_full_archive_20261026_resume2/metrics.json).


## 2026-11-02T12:23:59.755077+00:00 — Explicit Python API transport for wind construction

User-authorized execution-python-api-v1 adds execution.transport=python_api or
zcode_node (missing field retains Node). New base wind construction selects
Python only; economic inputs/model/prompt/consumer unchanged. MCP shared adapter
llm_backend/adapters/python_api_relay_v1.py sends same frozen system/user,
model/effort/max tokens/cache-control to same Z.ai endpoint using existing key,
through Python verified TLS and durable SSE. Existing Relay server/policy and
same credential-level budget unchanged; no automatic transport fallback.
One attempt/lease, heartbeat/release, shared parsing/usage/local JSON recovery;
proven connection-only failures retry through workflow, uncertain delivery held.

12 isolated adapter tests and29 wind workflow tests pass (includes real isolated
Relay RPC, explicit Python routing, seed/concurrency and per-target retry cap).
Node parent drained with9parsed,22consumed attempts; nine copied receipts reused.
One exhausted proven-unsent seed gets4additional initial tries only; one partial
HTTP200stream remains held. Preserve prior attempts/deadlines and renew one-hour
native-progress window with audit. No running parent lock/active task lease.
Node recovered9responses before drain, so transport fault is intermittent;
preceding probes isolated Node TLS stalls versus working Python/curl, not exact
firewall/server/VPN ownership. Offline tests do not establish live inference.

New run: wind_gate/reconstructions/20261102_gold_price_context_low_python_v1,
continuation.json; version wind_gate/versions/execution-python-api-v1/README.md.
Pipeline will judge remaining eligible contexts then run same9presets/18episodes/
GO andnoGO/0,3,5bps with partial cases explicit. No service restart or publication.


## 2026-11-02T12:34:14.158492+00:00 — Shared Python HTTP default for all new Relay clients

User-requested shared config/relay_transport.json now defaults python_api.
llm_backend/relay_transport.py is the common selector/factory; zcode_node remains
explicit. New headline runner2.3/unattended_v13 and worldview constructor1.7/
construction_v8/stagewrapper2 freeze protocol.api_transport from the copied
profile. Wind new preparations resolve/freeze the same default; historical
missing-field snapshots still retain Node. Current participating clients are
all routed; non-Relay jobs are outside this change. Previous runner and adapter
versions remain intact. Relay service/policy/admission/key budgets unchanged.

Gold active87 selected through workflow_settings.promote; prompt/model/data/
output/defaults and background workflow unchanged.27backend+30wind tests pass;
new headline synthetic snapshot and real266source construction preparation /
isolated bootstrap verify succeed. No new inference, publication, service
restart or active-run migration. Report and evidence:
research/reviews/gold/relay_python_default_20261102_v1/REPORT.md andVERIFICATION.json.


## 2026-11-02T12:41:33.790336+00:00 — Python adapter default-factory defect corrected

Status audit found previous Python continuation stopped with9reused judgments,
18UnboundLocalError failures before HTTP send and1preserved partial-delivery hold.
A local variable named http shadowed imported http.client, affecting the default
connection factory; injected-factory tests missed it. Renamed http_status; added
a regression using the default factory lookup.28backend tests pass, including
shared-default preparation/Relay recovery tests. MCP active revision88 updates
only executor hash through promotion utility. Historical snapshots retained.

New audited continuation20261102_gold_price_context_low_python_v2_fix preserves
40attempts and9completed receipts; re-arms18proven-unsent software errors and93
untouched requests. One exhausted task receives one replacement reservation;
other limits remain, global cap968unchanged. Partial stream remains held.
Native-progress window renewal and exact request parity recorded. No semantic
judgment repair, trade change, Relay change or service restart. Prior partial
strategy results are incomplete and unsuitable for full-period comparisons.
Evidence: wind_gate/reconstructions/20261102_gold_price_context_low_python_v2_fix/continuation.json.

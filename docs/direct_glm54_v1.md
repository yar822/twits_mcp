# Direct Z.ai GLM-5.4

The direct client bundle adds `GLM-5.4` through the existing Z.ai key and
`zcode_cli` Relay admission gate. Python API and native ZCode transports
accept the model in new client versions. Low, High and Max effort remain
explicit caller choices.

For one direct request, pipe a prompt into the new entry point and choose
a fresh output directory.

```powershell
'Return {"ok":true}.' | python -m llm_backend.direct_request_v1 --model GLM-5.4 --reasoning low --run research/llm_benchmarks/my_glm54_request
```

The configured outbound transport is resolved before processing. Use
`--transport python_api` or `--transport zcode_node` for an explicit choice.
The run saves the prompt, selected binding, policy, dependency hashes, Relay
identity, original response stream and parsed result. Credentials remain in the
existing external key file. Reusing an output directory is rejected before a
new request. The wrapper makes at most one model attempt.

Programmatic callers use `llm_backend.execution_v7`,
`llm_backend.relay_backend_v9`, and `llm_backend.relay_transport_v9`.
The admission-managed stage wrapper is `llm_backend.relay_stage_transport_v9`.
The standalone profile is `llm_backend/config/zcode_glm54_low.json`.
New workflow preparations targeting 5.4 must select these client versions
and declare the model in that workflow's capability manifest.

Eighteen offline checks passed. The live Low-effort check used the configured
Z.ai key and Relay 1.9.1, returned HTTP200, reported model `GLM-5.4`, and
produced `{"glm54_access":"ok"}` in 2.67seconds. Live High/Max and native
ZCode inference remain unverified.

[Live result](../research/llm_benchmarks/glm54_direct_access_20261204_v1/result.json)

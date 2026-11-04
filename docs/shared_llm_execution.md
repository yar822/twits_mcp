# Direct Python execution reuse

`llm_backend.execution` provides one domain-neutral, explicitly configured LLM
request using existing Claude/ZCode/OpenRouter transports. It has no headline
Task schema, news collection, publishing, model default or provider fallback.
No MCP tool or service change is added. Backend choice for each inference task
still requires explicit user authorization under AGENTS.md.

The canonical implementation is now in the root `llm_backend/` package.
`twits_mcp.llm_execution` and the old adapter imports alias the same module objects;
existing imports and monkeypatch points remain compatible. See
[`llm_backend/README.md`](../llm_backend/README.md) for the layout and checkpoint
version boundary. New v2 execution records require a fresh output root when an
existing root contains v1 requests, preventing automatic duplicate sends.

Consumers supply `ExecutionConfig`, exactly one system and user message, a request
root and provenance. API-key transports derive their shared rate-controller identity
from backend and key contents; caller directory hints cannot split it. Claude
subscription consumers still supply an explicit controller directory.
OpenRouter requires explicit provider routing and
input/output price caps. There are no automatic wrapper retries. Callers needing
concurrency can use `llm_backend.pool.RequestDispatcher` and `worker_pool` for fair
scheduling, global/provider limits, budget reservations, bounded transport attempts
and journal/checkpoint reuse. Each request has a caller-supplied content-derived ID;
body construction and result validation stay with the calling workflow.

The request hash covers full messages, config/provenance and source dependency
hashes. Outcomes retain actual completion time and have integrity-checked saved
results; failed results and interrupted ownership claims are not silently resent.
Transport injection is for finite tests; injected results have a separate identity
from the real transport path.

`prompt_layout.reference_messages` builds a generic fixed-reference prefix without
requiring `worldview` or headline targets. It does not change legacy headline
`fixed_messages` output. Existing headline request shapes, batching, review and
publication are unchanged. The former `worldview_harness.http_once` is now an
import-compatible alias to the extracted `llm_transport.http_once`.

The active headline workflow now lives in `worldview_judge.harness`, with the old
`twits_mcp.worldview_harness` import/CLI preserved as aliases. Its thin dispatcher
adapter uses the shared pool. Stage order, worldview schemas and one main run plus
one failed-only review remain domain decisions; the shared pool never creates a
review automatically. Existing frozen bundles and published classifications remain
unchanged.

ZCode accepts optional `rate_controller_directory` and `request_preamble` context
fields; omitted fields preserve existing headline defaults. CLI authentication,
model restrictions, guards and quota handling remain with the existing adapters.
ZCode and OpenRouter use `llm_backend/runtime/<backend>/credentials/<fingerprint>`
across all workers/runs using that key. Active legacy OpenRouter clients also use
the shared admission wrapper. Historical scoped API-key states remain snapshots,
with explicit reconciliation manifests. Claude subscription gates remain separate.
Runtime state is ignored by Git and excluded from distributions. Saved historical
audit paths are unchanged.

Wind-specific prompts, context, state acceptance and position rules stay in
`D:/PY/202607_algo_llm/agent-loop/wind_gate`. This module only executes prepared
requests and returns a JSON-object proposal. Domain/schema validation remains
the consumer's responsibility.

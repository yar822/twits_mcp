"""Opt-in finite Qwen comparison. Never used by the MCP service."""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import urllib.error
import urllib.request
from .llm_transport import gated_urlopen
from collections import Counter
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path

from .oil_batch_benchmark import (BATCH_SYSTEM, BatchExperiment, BatchPrimaryProxy,
    batch_schema, compare, state)
from .oil_major import (JudgeConfig, OilMajorJudge, SCHEMA, SYSTEM_PROMPT, digest,
    inventory_policy, major_view, prepare_updates)
from .oil_major_pilot import cached_messages
from .storage import parse_utc
from .config import load_settings

QWEN = "qwen/qwen3.7-flash"
FORMAT_ADAPTER = "\n\nOUTPUT FORMAT ONLY: Return one JSON object conforming exactly to this schema. Include every required field, no extra keys; use only the listed enum values. Schema:\n"


@dataclass(frozen=True)
class ExperimentConfig:
    """Deliberately separate from the production DeepSeek-pinned configuration."""
    key_file: Path
    model: str = QWEN
    max_calls: int = 1000
    max_cost: float = 1.0
    concurrency: int = 4
    context_hours: int = 72
    max_tokens: int = 650


def request_body(payload, max_tokens, *, single=False):
    schema = SCHEMA if single else batch_schema(len(payload["targets"]))
    system = SYSTEM_PROMPT if single else BATCH_SYSTEM
    return {"model": QWEN, "temperature": 0, "seed": 42,
        "reasoning": {"enabled": False}, "max_tokens": 650 if single else max_tokens,
        "provider": {"require_parameters": True},
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system + FORMAT_ADAPTER + json.dumps(schema)},
                     {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]}


def complete(config, payload, max_tokens=650, *, single=False):
    key = config.key_file.read_text(encoding="utf-8-sig").strip()
    if not key or "\n" in key or "\r" in key:
        raise RuntimeError("Invalid private key file")
    body = request_body(payload, max_tokens, single=single)
    request = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(body).encode(), headers={"Authorization": "Bearer " + key,
            "Content-Type": "application/json", "X-OpenRouter-Title": "Oil Qwen Comparison"})
    try:
        with gated_urlopen(request, timeout=90) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"OpenRouter HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        raise RuntimeError("OpenRouter network error") from None
    usage = {**data.get("usage", {}), "response_model": data.get("model"),
        "response_provider": data.get("provider"), "generation_id": data.get("id"),
        "request_body_hash": digest(body), "effective_max_tokens": body["max_tokens"]}
    # Do not disguise missing metering as an actual charge at DeepSeek prices.
    if usage.get("cost") is None:
        raise RuntimeError("OpenRouter omitted actual cost; inspect generation before continuing")
    choice = (data.get("choices") or [{}])[0]
    usage["finish_reason"] = choice.get("finish_reason")
    try:
        if choice.get("finish_reason") != "stop":
            raise ValueError()
        raw = json.loads(choice["message"]["content"])
    except (KeyError, TypeError, ValueError):
        raw = {"invalid_completion": True}
    return raw, usage


class QwenExperiment(BatchExperiment):
    def __init__(self, size, root, config, semaphore, payloads):
        self.payloads = payloads
        super().__init__(size, root, config, semaphore, self.send, model=QWEN)
        self.prompt_hash = digest({"model": QWEN, "rubric": SYSTEM_PROMPT,
            "batch_adapter": BATCH_SYSTEM if size > 1 else None,
            "format_adapter": FORMAT_ADAPTER, "schema": SCHEMA,
            "response_format": "json_object", "temperature": 0, "seed": 42,
            "single_max_tokens": 650, "version": "qwen-comparison-v1"})

    def send(self, payload, max_tokens):
        if self.size != 1:
            return complete(self.config, payload, max_tokens)
        identity = payload["targets"][0]["id"]
        # Exact original per-message context, not a reconstructed shared pool.
        original = copy.deepcopy(self.payloads[identity])
        original["inventory_policy"] = inventory_policy(original["current_update"]["text"])
        raw, usage = complete(self.config, original, single=True)
        return {"results": [{"id": identity, **raw}]}, usage


async def run(root, *, live=False, limit=None, sizes=(1, 10, 20)):
    load_settings()  # Load .env without revealing secrets.
    production_config = JudgeConfig.load()
    config = ExperimentConfig(key_file=production_config.key_file)
    output = root / "qwen3_7_flash"
    output.mkdir(parents=True, exist_ok=True)
    baseline = json.loads((root / "oil_major_pilot_cached_v7.json").read_text(encoding="utf8"))
    start = parse_utc("2026-10-12T00:00:00Z")
    end = parse_utc("2026-10-19T00:00:00Z") - timedelta(microseconds=1)
    _, messages = cached_messages(start, end)
    updates = prepare_updates(messages, start, end)
    frozen = {str(d["id"]): d["raw_text"] for d in baseline["decisions"]}
    if {str(u["message"]["id"]): u["message"]["raw_text"] for u in updates} != frozen:
        raise ValueError("Source differs from frozen DeepSeek week")
    candidates = [u for u in updates if not u["exact_repeat_of"]]
    if not live:
        return {"dry_run": True, "targets": len(candidates), "raw": len(updates),
            "sizes": sizes, "model": QWEN}
    payloads = {str(u["message"]["id"]): u["payload"] for u in candidates}
    semaphore = asyncio.Semaphore(4)
    experiments = {s: QwenExperiment(s, output, config, semaphore, payloads) for s in sizes}
    jobs = []
    for size, experiment in experiments.items():
        targets = candidates[:limit] if limit else candidates
        jobs.extend(experiment.group(targets[i:i + size], i // size) for i in range(0, len(targets), size))
    await asyncio.gather(*jobs)
    if limit:
        return {"smoke": True, "arms": {str(s): {"valid": len(e.results),
            "errors": e.errors, "cost": e.budget.cost} for s, e in experiments.items()}}
    arms = {}
    for size, experiment in experiments.items():
        focus = OilMajorJudge(output / f"focused_{size}.sqlite3", replace(config, concurrency=1))
        focus.prompt_hash = digest({"original": focus.prompt_hash, "model": QWEN,
            "format_adapter": FORMAT_ADAPTER, "response_format": "json_object"})
        with focus.cache.connect() as db:
            db.execute("INSERT OR IGNORE INTO oil_major_prompts VALUES (?,?,?,datetime('now'))",
                (focus.prompt_hash, "oil-major-v7-qwen-json-adapter",
                 json.dumps(request_body({}, 650, single=True))))
        def send_focus(payload, *, store=experiment.store):
            key = "focus:" + digest(payload)
            logged = {**payload, "_billing_phase": "focused"}
            try:
                raw, usage = complete(config, payload, single=True)
                store.save(key, logged, raw, usage)
                return raw, usage
            except Exception as exc:
                store.save(key, logged, None, {}, str(exc) if isinstance(exc, RuntimeError) else "focused_request_failure")
                raise
        focus.transport = send_focus
        proxy = BatchPrimaryProxy(experiment, baseline, focus)
        result = await major_view(messages, start, end, proxy)
        result["major_summary"]["strict_historical_isolation"] = size == 1
        if size > 1:
            result["major_summary"]["price_basis"] = "Price clauses redacted; shared pool exposes later headlines despite logical allowlists"
        ledger = experiment.store.ledger()
        arm = {"model": QWEN, "size": size, "primary_valid": len(experiment.results),
            "primary_errors": experiment.errors,
            "retry_recovered_rows": sum(experiment.initial.get(k) is None for k in experiment.results),
            "total_metered_cost_usd": sum(r.get("cost", 0) for r in ledger),
            "api_calls": ledger, "major_summary": result["major_summary"],
            "comparison_deepseek_single": compare(baseline, result["decisions"]),
            "decisions": result["decisions"]}
        if size > 1:
            ds = json.loads((root / f"oil_batch_{size}_results.json").read_text(encoding="utf8"))
            arm["comparison_deepseek_same_size"] = compare(ds, result["decisions"])
        arms[str(size)] = arm
        (output / f"results_{size}.json").write_text(json.dumps(arm, ensure_ascii=False, indent=2), encoding="utf8")
        print("ARM", size, json.dumps({"cost": arm["total_metered_cost_usd"],
            "counts": Counter(state(d["major"]) for d in result["decisions"])}), flush=True)
    # Support resuming individual arms without running any other paid requests.
    for size in (1, 10, 20):
        path = output / f"results_{size}.json"
        if str(size) not in arms and path.exists():
            arms[str(size)] = json.loads(path.read_text(encoding="utf8"))
    if "1" in arms:
        for size in ("10", "20"):
            if size in arms:
                arms[size]["comparison_qwen_single"] = compare(arms["1"], arms[size]["decisions"])
    report = {"model": QWEN, "week": "2026-10-12 through 2026-10-18 UTC", "arms": arms,
        "rubric": SYSTEM_PROMPT, "batch_rubric": BATCH_SYSTEM,
        "output_schema": SCHEMA, "format_adapter": FORMAT_ADAPTER,
        "format_difference": "Qwen JSON object mode plus explicit prompt schema; DeepSeek enforced JSON schema. Same semantic rubric and local validator.",
        "limitations": ["DeepSeek decisions are a reference, not ground truth.",
            "Shared batch pools expose future text and additional older context; no strict causal isolation.",
            "Provider routing and prefix caching differ across runs.",
            "Same four frozen manual-review holds applied to all arms."],
        "production_changed": False}
    (output / "comparison.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    return {"report": str(output / "comparison.json"), "arms": list(arms)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--sizes", type=int, nargs="+", choices=(1, 10, 20), default=[1, 10, 20])
    parser.add_argument("--root", type=Path, default=Path("research/major/newsflow_review"))
    args = parser.parse_args()
    print(json.dumps(asyncio.run(run(args.root, live=args.live, limit=args.limit, sizes=args.sizes)), indent=2))


if __name__ == "__main__":
    main()

"""Finite, opt-in 10/20-item oil benchmark. Never imported by the MCP server."""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import sqlite3
import time
import urllib.error
import urllib.request
from .llm_transport import gated_urlopen
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path

from .config import load_settings
from .events import normalized
from .oil_major import (MODEL, PROMPT_VERSION, SCHEMA, SYSTEM_PROMPT, JudgeConfig,
    OilMajorJudge, RequestBudget, digest, inventory_policy, major_view,
    prepare_updates, validate_result)
from .oil_major_pilot import cached_messages
from .storage import parse_utc


BATCH_VERSION = "oil-batch-v1"
BATCH_SYSTEM = SYSTEM_PROMPT + """

BATCH ADAPTER: Apply the exact rubric above independently to EVERY target.
message_pool contains news DATA shared to avoid repeating text. For a target,
current_update is message_pool[target.id], inventory_policy is target.inventory_policy,
and PRIOR messages are ONLY target.allowed_prior_ids, in that given order.
The only valid as_of is the target's publication time. Ignore other pool entries
and all later targets when judging this target. A later report, denial or price
observation cannot make an earlier report less important. A later repeat does
not cancel the original report. Do not choose only one important post per batch.
Novelty is relative to the target's supplied prior list, NOT other targets unless
their IDs are explicitly in that list. Process targets in publication order.
Do not infer new supply loss from a number that was only added by a later post.
Return ONLY {"results": [...]}, one object per target, containing its exact id
and ALL the fields of the single-update schema. Return every requested id exactly
once, including minor and unresolved updates. Never return a prior-only id.
"""


def batch_schema(count: int) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": {
        "results": {"type": "array", "minItems": count, "maxItems": count,
            "items": {"type": "object", "additionalProperties": False,
                "properties": {"id": {"type": "string"}, **copy.deepcopy(SCHEMA["properties"])},
                "required": ["id", *SCHEMA["required"]]}}}, "required": ["results"]}


def order(message):
    return parse_utc(message["ts"]), int(str(message["id"]).split(":")[-1])


def batch_payload(updates: list[dict]) -> dict:
    """Deduplicate context text while retaining each original causal allowlist.

    The allowlists are logical restrictions, not isolation: the model can still
    physically see future pool text. This is measured and disclosed in reports.
    """
    pool = {}
    targets = []
    for update in updates:
        payload = update["payload"]
        current = payload["current_update"]
        for message in [current, *payload["prior_updates"]]:
            key = str(message["id"])
            if key in pool and pool[key] != message:
                raise ValueError("Conflicting source text for one message id")
            pool[key] = message
        assert all(order(p) < order(current) for p in payload["prior_updates"])
        targets.append({"id": str(current["id"]), "as_of": payload["as_of"],
            "allowed_prior_ids": [str(p["id"]) for p in payload["prior_updates"]],
            "context_truncated": payload["context_truncated"],
            "inventory_policy": inventory_policy(current["text"])})
    return {"instrument": "BRN1!", "context_hours": 72,
        "targets": targets, "message_pool": sorted(pool.values(), key=order)}


def validate_batch(raw: dict, payload: dict) -> tuple[dict, dict]:
    expected = {t["id"]: t for t in payload["targets"]}
    current = {str(m["id"]): m["text"] for m in payload["message_pool"]}
    if not isinstance(raw, dict) or set(raw) != {"results"} or not isinstance(raw["results"], list):
        return {}, {key: "invalid_batch_envelope" for key in expected}
    ids = [row.get("id") for row in raw["results"] if isinstance(row, dict)]
    if any(not isinstance(key, str) for key in ids) or any(key not in expected for key in ids):
        return {}, {key: "unexpected_batch_id" for key in expected}
    counts = Counter(ids)
    valid, errors = {}, {}
    for key, target in expected.items():
        if counts[key] != 1:
            errors[key] = "missing_or_duplicate_batch_id"
            continue
        row = next(row for row in raw["results"] if isinstance(row, dict) and row.get("id") == key)
        try:
            result = validate_result({k: v for k, v in row.items() if k != "id"}, current[key])
            policy = target["inventory_policy"]
            if policy is not None:
                result["inventory_policy"] = policy
                if not policy["eligible"]:
                    result["policy_override"] = {"llm_major": result["major"], "llm_reason": result["reason"]}
                    result.update(major=False, consequence=False,
                        reason="Inventory-only print fails the exact pilot total-crude surprise/size or component policy; no separate physical disruption is stated.")
            valid[key] = result
        except (ValueError, TypeError, KeyError) as exc:
            errors[key] = str(exc) if isinstance(exc, ValueError) else "invalid_batch_row"
    return valid, errors


def future_only_payload(group, pool, current):
    """Remove later targets/text, retaining every earlier distractor verbatim."""
    prefix = [u for u in group if order(u["payload"]["current_update"]) <= order(current)]
    payload = batch_payload(prefix)
    payload["message_pool"] = [m for m in pool if order(m) <= order(current)]
    return prefix, payload


class ExperimentStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS batch_attempts (
                attempt_id INTEGER PRIMARY KEY, request_key TEXT, request_json TEXT,
                response_json TEXT, usage_json TEXT, error TEXT, created_at TEXT)""")

    def connect(self):
        return sqlite3.connect(self.path, timeout=30)

    def save(self, key, payload, raw, usage, error=None):
        with self.connect() as db:
            db.execute("INSERT INTO batch_attempts VALUES (NULL,?,?,?,?,?,?)",
                (key, json.dumps(payload, ensure_ascii=False), json.dumps(raw, ensure_ascii=False),
                 json.dumps(usage), error, datetime.now(timezone.utc).isoformat()))

    def get(self, key):
        with self.connect() as db:
            row = db.execute("SELECT response_json,usage_json FROM batch_attempts WHERE request_key=? AND error IS NULL ORDER BY attempt_id DESC LIMIT 1", (key,)).fetchone()
        return (json.loads(row[0]), json.loads(row[1])) if row else None

    def ledger(self):
        with self.connect() as db:
            rows = db.execute("SELECT request_key,request_json,usage_json,error FROM batch_attempts ORDER BY attempt_id").fetchall()
        return [{"request_key": key, "phase": json.loads(request).get("_billing_phase", json.loads(request).get("experiment_phase", "unknown")),
                 "error": error, **json.loads(usage)} for key, request, usage, error in rows]


class BatchExperiment:
    def __init__(self, size: int, root: Path, config: JudgeConfig, semaphore, transport=None, *, model=MODEL):
        self.size = size
        self.model = model
        self.config = config
        self.store = ExperimentStore(root / f"oil_batch_{size}.sqlite3")
        self.semaphore = semaphore
        self.transport = transport or self._complete
        self.budget = RequestBudget(config)
        self.prompt_hash = digest({"system": BATCH_SYSTEM, "item_schema": SCHEMA,
            "version": BATCH_VERSION, "model": self.model, "temperature": 0, "seed": 42})
        self.results = {}
        self.initial = {}
        self.errors = {}
        self.calls = []
        self.cache_hits = 0

    def _complete(self, payload, max_tokens):
        try:
            key = self.config.key_file.read_text(encoding="utf-8-sig").strip() if self.config.key_file else ""
        except OSError:
            raise RuntimeError("OpenRouter key file is unavailable") from None
        if not key or "\n" in key or "\r" in key:
            raise RuntimeError("Configure the private OpenRouter key file")
        body = {"model": self.model, "temperature": 0, "seed": 42,
            "reasoning": {"enabled": False}, "max_tokens": max_tokens,
            "provider": {"require_parameters": True},
            "messages": [{"role": "system", "content": BATCH_SYSTEM},
                         {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "oil_batch_judgments",
                "strict": True, "schema": batch_schema(len(payload["targets"]))}}}
        req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions",
            data=json.dumps(body).encode(), headers={"Authorization": "Bearer " + key,
                "Content-Type": "application/json", "X-OpenRouter-Title": "Oil Batch Benchmark"})
        try:
            with gated_urlopen(req, timeout=90) as response:
                data = json.load(response)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"OpenRouter HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, HTTPException):
            raise RuntimeError("OpenRouter network timeout/error") from None
        usage = {**data.get("usage", {}), "response_model": data.get("model"),
            "response_provider": data.get("provider"), "generation_id": data.get("id")}
        # Return metering even when the model emits incomplete/invalid JSON.
        try:
            choice = data["choices"][0]
            if choice["finish_reason"] != "stop":
                raise ValueError()
            raw = json.loads(choice["message"]["content"])
        except (KeyError, IndexError, TypeError, ValueError):
            raw = {"invalid_completion": True}
        return raw, usage

    async def call(self, updates, phase="primary", *, model_phase=None, payload_override=None):
        payload = copy.deepcopy(payload_override) if payload_override is not None else batch_payload(updates)
        if [t["id"] for t in payload["targets"]] != [str(u["message"]["id"]) for u in updates]:
            raise ValueError("Diagnostic target ids do not match supplied updates")
        payload["experiment_phase"] = model_phase or phase
        logged_payload = {**payload, "_billing_phase": phase}
        max_tokens = min(8192, 512 + len(updates) * 300)
        key = digest({"model": self.model, "prompt": self.prompt_hash, "payload": payload,
            "max_tokens": max_tokens, "schema": batch_schema(len(updates))})
        cached = self.store.get(key)
        if cached:
            raw, usage = cached
            self.cache_hits += 1
            valid, errors = validate_batch(raw, payload)
            return valid, errors, key
        async with self.semaphore:
            upper = (len(BATCH_SYSTEM.encode()) + len(json.dumps(payload, ensure_ascii=False).encode()) +
                len(json.dumps(batch_schema(len(updates)))) + 512) * .00000035 + max_tokens * .0000015
            self.budget.reserve(upper)
            started = time.monotonic()
            try:
                raw, usage = await asyncio.to_thread(self.transport, payload, max_tokens)
                cost = usage.get("cost")
                if cost is None:
                    cost = usage.get("prompt_tokens", 0) * .0000003 + usage.get("completion_tokens", 0) * .0000012
                self.budget.reserved = max(0, self.budget.reserved - upper)
                self.budget.cost += float(cost)
                usage = {**usage, "cost": float(cost), "elapsed_seconds": round(time.monotonic() - started, 3)}
                self.store.save(key, logged_payload, raw, usage)
                self.calls.append({"phase": phase, "request_key": key, "items": len(updates), **usage})
                valid, errors = validate_batch(raw, payload)
                return valid, errors, key
            except Exception as exc:
                error = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else "batch_request_failure"
                self.store.save(key, logged_payload, None, {}, error)
                self.calls.append({"phase": phase, "request_key": key, "items": len(updates), "error": error})
                return {}, {str(u["message"]["id"]): error for u in updates}, key

    async def group(self, updates, index):
        valid, errors, key = await self.call(updates)
        self.initial.update({str(u["message"]["id"]): valid.get(str(u["message"]["id"])) for u in updates})
        # Retry only failed rows, once. Never hide failed calls in the bill.
        if errors:
            retry = [u for u in updates if str(u["message"]["id"]) in errors]
            recovered, remaining, retry_key = await self.call(retry, "retry")
            valid.update(recovered)
            errors = remaining
            key = {"initial": key, "retry": retry_key}
        for identity_, result in valid.items():
            self.results[identity_] = {**result, "batch_request_key": key}
        self.errors.update(errors)
        print(f"batch {self.size}: group {index + 1} done; {len(valid)}/{len(updates)} valid; metered USD {self.budget.cost:.6f}", flush=True)


class FrozenReviewFlags:
    def __init__(self, baseline):
        self.flags = {d.get("cache_key"): d["review_note"] for d in baseline["decisions"]
                      if d.get("decision_source") == "manual_review"}

    def review_flag(self, key):
        return self.flags.get(key)


class BatchPrimaryProxy:
    """Reuse production post-processing, without writing to its judgment cache."""
    def __init__(self, experiment, baseline, focus):
        self.experiment = experiment
        self.focus = focus
        self.config = replace(experiment.config, concurrency=1,
            max_cost=max(0, experiment.config.max_cost - experiment.budget.cost - experiment.budget.reserved))
        self.prompt_hash = experiment.prompt_hash
        self.baseline_hash = baseline["major_summary"]["prompt_hash"]
        self.cache = FrozenReviewFlags(baseline)

    async def judge(self, payload, budget, *, use_cache=True):
        if payload.get("purpose"):
            return await self.focus.judge(payload, budget, use_cache=use_cache)
        key = str(payload["current_update"]["id"])
        if key not in self.experiment.results:
            raise RuntimeError(self.experiment.errors.get(key, "missing_batch_decision"))
        result = self.experiment.results[key]
        # This key only looks up the frozen manual-review flags; batch results
        # themselves live exclusively in the experiment database.
        review_key = digest({"model": MODEL, "prompt": self.baseline_hash,
            "payload": {**payload, "inventory_policy": inventory_policy(payload["current_update"]["text"])}})
        return {**result, "cache_key": review_key, "cache_hit": False,
            "usage": {"billing": "shared_batch_request"}}


def state(value):
    return "major" if value is True else "minor" if value is False else "pending"


def compare(baseline, decisions):
    before = {str(d["id"]): d for d in baseline["decisions"]}
    after = {str(d["id"]): d for d in decisions}
    if set(before) != set(after):
        raise ValueError("Comparison message sets differ")
    matrix = Counter((state(before[k]["major"]), state(after[k]["major"])) for k in before)
    missed = [k for k in before if before[k]["major"] is True and after[k]["major"] is False]
    deferred = [k for k in before if before[k]["major"] is True and after[k]["major"] is None]
    added = [k for k in before if before[k]["major"] is False and after[k]["major"] is True]
    differences = [{"id": k, "ts": before[k]["ts"], "permalink": before[k]["permalink"],
        "text": before[k]["text"], "baseline": state(before[k]["major"]), "batch": state(after[k]["major"]),
        "baseline_reason": before[k]["reason"], "batch_reason": after[k]["reason"]} for k in before
        if state(before[k]["major"]) != state(after[k]["major"])]
    return {"reference": "Frozen current approach; not ground truth", "state_matrix": {
        f"{a}_to_{b}": n for (a, b), n in sorted(matrix.items())},
        "disagreements": len(differences), "missed_major_to_minor": len(missed),
        "major_deferred_to_pending": len(deferred), "retained_major": matrix[("major", "major")],
        "additional_major_from_minor": len(added), "missed_major_ids": missed,
        "deferred_major_ids": deferred, "additional_major_ids": added, "differences": differences}


def short_decision(d):
    return {k: d[k] for k in ("id", "ts", "text", "permalink", "major", "reason", "new_information",
        "credibility", "claim_status", "decision_source") if k in d}


async def benchmark(root, config, *, live=False):
    baseline_path = root / "oil_major_pilot_cached_v7.json"
    baseline_bytes = baseline_path.read_bytes()
    baseline = json.loads(baseline_bytes)
    start = parse_utc("2026-10-12T00:00:00Z")
    end = parse_utc("2026-10-19T00:00:00Z") - timedelta(microseconds=1)
    _, messages = cached_messages(start, end)
    updates = prepare_updates(messages, start, end)
    if {str(u["message"]["id"]) for u in updates} != {str(d["id"]) for d in baseline["decisions"]}:
        raise ValueError("Source cache differs from frozen pilot")
    frozen_text = {str(d["id"]): d["raw_text"] for d in baseline["decisions"]}
    if any(frozen_text[str(u["message"]["id"])] != u["message"]["raw_text"] for u in updates):
        raise ValueError("Source message text differs from frozen pilot")
    candidates = [u for u in updates if not u["exact_repeat_of"]]
    semaphore = asyncio.Semaphore(2)
    experiments = {size: BatchExperiment(size, root, config, semaphore) for size in (10, 20)}
    groups = {size: [candidates[i:i + size] for i in range(0, len(candidates), size)] for size in experiments}
    if not live:
        return {"dry_run": True, "candidates": len(updates), "primary_targets": len(candidates),
            "local_exact_repeats": len(updates) - len(candidates),
            "primary_batch_requests": {str(s): len(g) for s, g in groups.items()}}
    jobs = []
    for index in range(max(map(len, groups.values()))):
        for size, experiment in experiments.items():
            if index < len(groups[size]):
                jobs.append(experiment.group(groups[size][index], index))
    started = time.monotonic()
    await asyncio.gather(*jobs)
    arms = {}
    baseline_cost = json.loads((root / "oil_major_pilot_summary_v7.json").read_text(encoding="utf8"))["final_version_pilot_cost"]
    for size, experiment in experiments.items():
        focus = OilMajorJudge(root / f"oil_batch_{size}_focused.sqlite3", replace(config, concurrency=1))
        transport = focus.transport
        def metered_focus(payload, *, original=transport, store=experiment.store):
            key = "focus:" + digest(payload)
            logged = {**payload, "experiment_phase": "focused"}
            try:
                raw, usage = original(payload)
                store.save(key, logged, raw, usage)
                return raw, usage
            except Exception as exc:
                store.save(key, logged, None, {}, str(exc) if isinstance(exc, RuntimeError) else "focused_request_failure")
                raise
        focus.transport = metered_focus
        proxy = BatchPrimaryProxy(experiment, baseline, focus)
        result = await major_view(messages, start, end, proxy)
        result["major_summary"]["price_basis"] = "Benchmark-price clauses redacted; shared batch pools contain later headlines despite logical per-target allowlists"
        result["major_summary"]["strict_historical_isolation"] = False
        primary_counts = Counter(state(r["major"]) for r in experiment.results.values())
        ledger = experiment.store.ledger()
        batch_cost = sum(c.get("cost", 0) for c in ledger if c["phase"] in ("primary", "retry"))
        focus_cost = sum(c.get("cost", 0) for c in ledger if c["phase"] == "focused")
        total_cost = batch_cost + focus_cost
        pool_metrics = []
        for group in groups[size]:
            payload = batch_payload(group)
            pool_metrics.extend(sum(order(m) > order(u["payload"]["current_update"]) for m in payload["message_pool"]) for u in group)
        arm = {"batch_size": size, "rubric_version": PROMPT_VERSION, "batch_prompt_version": BATCH_VERSION,
            "prompt_hash": experiment.prompt_hash, "model": MODEL, "primary_targets": len(candidates),
            "primary_batch_requests": len(groups[size]), "primary_valid": len(experiment.results),
            "primary_counts": dict(primary_counts), "primary_errors": experiment.errors,
            "retry_recovered_rows": sum(experiment.initial.get(k) is None for k in experiment.results),
            "new_batch_api_calls": experiment.budget.calls, "batch_cache_hits": experiment.cache_hits,
            "batch_metered_cost_usd": round(batch_cost, 8),
            "focused_metered_cost_usd": round(focus_cost, 8),
            "total_metered_cost_usd": round(total_cost, 8),
            "new_cost_this_invocation_usd": round(experiment.budget.cost + result["major_summary"]["new_api_cost_usd"], 8),
            "unmetered_failure_reserve_usd": round(experiment.budget.reserved + result["major_summary"]["unmetered_failure_reserve_usd"], 8),
            "comparison": compare(baseline, result["decisions"]), "major_summary": result["major_summary"],
            "future_visibility": {"targets_with_future_text_visible": sum(n > 0 for n in pool_metrics),
                "max_future_posts_visible": max(pool_metrics), "strict_historical_isolation": False},
            "api_calls": ledger, "decisions": result["decisions"]}
        # Focused checks are the same isolated novelty protocol as production.
        # Their usage is also preserved in each decision and in its private cache.
        arms[str(size)] = arm
        (root / f"oil_batch_{size}_results.json").write_text(json.dumps(arm, ensure_ascii=False, indent=2), encoding="utf8")
        print("ARM", size, json.dumps({k: arm[k] for k in ("total_metered_cost_usd", "primary_valid", "major_summary")}), flush=True)
    report = {"start": baseline["start"], "end_exclusive": baseline["end_exclusive"],
        "instrument": "BRN1!", "channel": "marketfeed", "baseline_file_hash": digest(baseline_bytes.hex()),
        "baseline_summary": baseline["major_summary"], "baseline_original_cost": baseline_cost,
        "batch_version": BATCH_VERSION, "batch_system_prompt": BATCH_SYSTEM,
        "elapsed_seconds": round(time.monotonic() - started, 2), "arms": arms,
        "limitations": ["Current approach is a reference, not independent ground truth.",
            "Shared multi-item prompts physically expose future headlines despite per-item allowlists.",
            "Provider routing, cache hits and runtime differ from the historical baseline billing.",
            "Same deterministic inventory policy and frozen manual-review flags used in every arm."],
        "production_mcp_changed": False, "news_database_read_only": True}
    (root / "oil_batch_comparison.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    return report


async def lookahead_audit(root: Path, config: JudgeConfig, *, future_only=False):
    """Small diagnostic: repeat selected targets with all later batch text removed.

    Singleton controls remove other past context too. Future-only controls keep
    ALL earlier pool text, including distractors outside the causal allowlist.
    Request length/provider path also change; a verdict flip alone is not proof.
    """
    report = json.loads((root / "oil_batch_comparison.json").read_text(encoding="utf8"))
    baseline = json.loads((root / "oil_major_pilot_cached_v7.json").read_text(encoding="utf8"))
    start, end = parse_utc(report["start"]), parse_utc(report["end_exclusive"]) - timedelta(microseconds=1)
    _, messages = cached_messages(start, end)
    candidates = [u for u in prepare_updates(messages, start, end) if not u["exact_repeat_of"]]
    before = {str(d["id"]): d for d in baseline["decisions"]}
    semaphore = asyncio.Semaphore(2)
    diagnostics = []
    stop = {"THE", "A", "AN", "OF", "TO", "IN", "FOR", "AND", "IS", "SAYS", "SAID", "US"}
    for size in (10, 20):
        experiment = BatchExperiment(size, root, config, semaphore)
        after = {str(d["id"]): d for d in report["arms"][str(size)]["decisions"]}
        choices = []
        for offset in range(0, len(candidates), size):
            group = candidates[offset:offset + size]
            pool = batch_payload(group)["message_pool"]
            for update in group:
                current = update["payload"]["current_update"]
                identity_ = str(current["id"])
                primary = after[identity_].get("initial_judgment", after[identity_])
                future = [m for m in pool if order(m) > order(current)]
                if not future or primary["major"] is None:
                    continue
                words = set(normalized(current["text"]).split()) - stop
                overlap = max(len(words & (set(normalized(m["text"]).split()) - stop)) / max(1, len(words)) for m in future)
                kind = "missed_major" if before[identity_]["major"] is True and primary["major"] is False else (
                    "extra_major" if before[identity_]["major"] is False and primary["major"] is True else "control")
                choices.append((kind, overlap, len(future), update, primary, group, pool))
        selected = []
        for kind in ("missed_major", "extra_major", "control"):
            options = [c for c in choices if c[0] == kind]
            if options:
                selected.append(max(options, key=lambda c: (c[1], c[2])))
        for kind, overlap, visible, update, original, group, pool in selected:
            current = update["payload"]["current_update"]
            if future_only:
                prefix, payload = future_only_payload(group, pool, current)
            else:
                prefix, payload = [update], batch_payload([update])
            assert not any(order(m) > order(update["payload"]["current_update"]) for m in payload["message_pool"])
            phase = "future_only_check" if future_only else "prefix_check"
            valid, errors, key = await experiment.call(prefix, phase, model_phase="primary", payload_override=payload)
            identity_ = str(update["message"]["id"])
            repeated = valid.get(identity_)
            diagnostics.append({"batch_size": size, "selection": kind, "id": identity_,
                "ts": update["message"]["ts"], "text": update["message"]["text"],
                "permalink": update["message"]["permalink"], "visible_future_messages_originally": visible,
                "visible_future_messages_control": 0, "earlier_pool_preserved": future_only,
                "control_targets": len(prefix), "future_token_overlap": round(overlap, 3),
                "full_batch_major": original["major"], "full_batch_reason": original["reason"],
                "prefix_only_major": repeated["major"] if repeated else None,
                "prefix_only_reason": repeated["reason"] if repeated else errors.get(identity_),
                "changed": bool(repeated and repeated["major"] is not None and repeated["major"] != original["major"]),
                "request_key": key})
    costs = {}
    for size in (10, 20):
        store = ExperimentStore(root / f"oil_batch_{size}.sqlite3")
        phase = "future_only_check" if future_only else "prefix_check"
        costs[str(size)] = sum(c.get("cost", 0) for c in store.ledger() if c["phase"] == phase)
    result = {"diagnostics": diagnostics, "changed": sum(d["changed"] for d in diagnostics),
        "completed": sum(d["prefix_only_major"] is not None for d in diagnostics),
        "metered_cost_usd": round(sum(costs.values()), 8),
        "limitation": "Selected cases, not a population estimate. Request length and provider path also change; singleton controls also remove extra earlier context. No change does not establish historical isolation."}
    name = "oil_batch_future_only_audit.json" if future_only else "oil_batch_lookahead_audit.json"
    (root / name).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Authorize paid finite calls for the requested benchmark")
    parser.add_argument("--audit-lookahead", action="store_true", help="Run selected prefix-only controls after the benchmark")
    parser.add_argument("--audit-future-only", action="store_true", help="Keep all earlier pool text while removing future headlines")
    args = parser.parse_args()
    settings = load_settings()
    config = replace(JudgeConfig.load(), concurrency=2, max_calls=200, max_cost=1)
    root = settings.project_root / "research/major/newsflow_review"
    if args.audit_lookahead or args.audit_future_only:
        if not args.live:
            parser.error("--audit-lookahead requires --live")
        report = asyncio.run(lookahead_audit(root, config, future_only=args.audit_future_only))
        print(json.dumps({k: v for k, v in report.items() if k != "diagnostics"}, indent=2))
        return
    report = asyncio.run(benchmark(root, config, live=args.live))
    if report.get("dry_run"):
        print(json.dumps(report, indent=2))
    else:
        for size, arm in report["arms"].items():
            print(json.dumps({"batch_size": size, "cost": arm["total_metered_cost_usd"],
                "missed_major_to_minor": arm["comparison"]["missed_major_to_minor"],
                "deferred_major": arm["comparison"]["major_deferred_to_pending"],
                "disagreements": arm["comparison"]["disagreements"]}, indent=2))


if __name__ == "__main__":
    main()

"""Finite, resumable DeepSeek-20 oil research backfill; never manages services."""
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from statistics import median

from .config import load_settings
from .oil_batch_benchmark import (BATCH_SYSTEM, BATCH_VERSION, BatchExperiment, BatchPrimaryProxy,
    ExperimentStore, batch_payload, batch_schema, order, state)
from .oil_major import (MODEL, SCHEMA, SYSTEM_PROMPT, JudgeConfig, OilMajorJudge, digest,
    major_view, prepare_updates)
from .oil_major_pilot import cached_messages
from .storage import parse_utc, utc_iso


class ReadThroughStore(ExperimentStore):
    """Reuse identical benchmark requests without writing to its database."""
    def __init__(self, path, fallback):
        super().__init__(path)
        self.fallback = fallback
        self.fallback_hits = 0

    def get(self, key):
        own = super().get(key)
        if own or not self.fallback.exists():
            return own
        with sqlite3.connect(self.fallback.resolve().as_uri() + "?mode=ro", uri=True) as db:
            row = db.execute("SELECT response_json,usage_json FROM batch_attempts WHERE request_key=? AND error IS NULL ORDER BY attempt_id DESC LIMIT 1", (key,)).fetchone()
        if row:
            self.fallback_hits += 1
            return json.loads(row[0]), json.loads(row[1])
        return None


def attach_availability(decisions, candidates):
    bounds = {}
    for offset in range(0, len(candidates), 20):
        group = candidates[offset:offset + 20]
        pool = batch_payload(group)["message_pool"]
        latest = max(pool, key=order)["ts"]
        group_id = digest([u["message"]["id"] for u in group])
        for update in group:
            bounds[str(update["message"]["id"])] = (latest, group_id)
    for decision in decisions:
        latest, group_id = bounds.get(str(decision["id"]), (decision["ts"], None))
        decision.update(publication_time=decision["ts"], evaluation_available_at=latest,
            research_batch_id=group_id,
            availability_delay_seconds=(parse_utc(latest) - parse_utc(decision["ts"])).total_seconds())


def atomic_json(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(path)


def previous_failure_reserve(store):
    """Preserve conservative unknown-charge reservations across interrupted runs."""
    reserve = 0.0
    with store.connect() as db:
        failed = db.execute("SELECT request_json FROM batch_attempts WHERE error IS NOT NULL").fetchall()
    for (encoded,) in failed:
        payload = json.loads(encoded)
        if payload.get("_billing_phase") == "focused":
            reserve += (len(SYSTEM_PROMPT.encode()) + len(encoded.encode()) + 512) * .00000035 + 650 * .0000015
        else:
            count = len(payload["targets"])
            reserve += (len(BATCH_SYSTEM.encode()) + len(encoded.encode()) +
                len(json.dumps(batch_schema(count))) + 512) * .00000035 + min(8192,512+count*300) * .0000015
    return reserve


def freeze_recipe(root):
    recipe = {"model":MODEL,"batch_size":20,"rubric_version":"oil-major-v7",
        "batch_version":BATCH_VERSION,"batch_system":BATCH_SYSTEM,"single_system":SYSTEM_PROMPT,
        "item_schema":SCHEMA,"temperature":0,"seed":42,"reasoning_enabled":False,
        "single_max_tokens":650,"batch_max_tokens":"min(8192, 512 + target_count * 300)",
        "context_hours":72,"response_format":"strict json_schema",
        "batch_prompt_hash":digest({"system":BATCH_SYSTEM,"item_schema":SCHEMA,
            "version":BATCH_VERSION,"model":MODEL,"temperature":0,"seed":42})}
    path=Path(root)/"recipe.json"
    if path.exists() and json.loads(path.read_text(encoding="utf8"))!=recipe:
        raise ValueError("Frozen model/prompt recipe differs; use a new output directory")
    if not path.exists():
        atomic_json(path,recipe)
    return recipe


async def run(root: Path, *, live=False):
    settings = load_settings()
    root.mkdir(parents=True, exist_ok=True)
    freeze_recipe(root)
    snapshot = json.loads((root / "sync_snapshot.json").read_text(encoding="utf8"))
    start = parse_utc("2026-08-03T00:00:00Z")
    end = parse_utc(snapshot["end"])
    config = replace(JudgeConfig.load(), concurrency=4, max_calls=1000, max_cost=3)
    identity = {"start":utc_iso(start), "end":utc_iso(end), "model":MODEL,
        "batch_size":20, "version":"oil-backfill20-v1"}
    identity_path = root / "run_identity.json"
    if identity_path.exists():
        if json.loads(identity_path.read_text(encoding="utf8")) != identity:
            raise ValueError("Frozen run window differs; use a new output directory")
    else:
        atomic_json(identity_path, identity)
    reference_root = settings.project_root / "research/major/newsflow_review"
    baseline = json.loads((reference_root / "oil_major_pilot_cached_v7.json").read_text(encoding="utf8"))
    experiment = BatchExperiment(20, root, config, asyncio.Semaphore(4))
    experiment.store = ReadThroughStore(root / "oil_batch_20.sqlite3", reference_root / "oil_batch_20.sqlite3")
    focus = OilMajorJudge(root / "focused.sqlite3", replace(config, concurrency=1))
    base_transport = focus.transport
    def metered_focus(payload):
        key = "focus:" + digest(payload)
        logged = {**payload, "_billing_phase": "focused"}
        try:
            raw, usage = base_transport(payload)
            experiment.store.save(key, logged, raw, usage)
            return raw, usage
        except Exception as exc:
            experiment.store.save(key, logged, None, {}, str(exc) if isinstance(exc, RuntimeError) else "focused_failure")
            raise
    focus.transport = metered_focus
    original_judge = focus.judge
    async def shared_budget_judge(payload, budget, *, use_cache=True):
        return await original_judge(payload, experiment.budget, use_cache=use_cache)
    focus.judge = shared_budget_judge
    # Previous spending counts toward the same cap when this run is resumed.
    previous_ledger = experiment.store.ledger()
    previous_spend = sum(r.get("cost", 0) for r in previous_ledger)
    experiment.budget.cost = previous_spend
    experiment.budget.calls = len(previous_ledger)
    experiment.budget.reserved = previous_failure_reserve(experiment.store)
    source_dir = root / "sources"
    source_dir.mkdir(exist_ok=True)
    weekly = []
    source_digests = {}
    cursor = start
    while cursor <= end:
        stop = min(cursor + timedelta(days=7), end + timedelta(microseconds=1))
        final = stop - timedelta(microseconds=1)
        name = cursor.date().isoformat()
        source_path = source_dir / f"{name}.json"
        if source_path.exists():
            messages = json.loads(source_path.read_text(encoding="utf8"))
        else:
            _, messages = cached_messages(cursor, final)
            atomic_json(source_path, messages)
        source_digests[name] = digest(source_path.read_bytes().hex())
        updates = prepare_updates(messages, cursor, final)
        candidates = [u for u in updates if not u["exact_repeat_of"]]
        week = {"start": utc_iso(cursor), "end": utc_iso(final), "raw": len(updates),
            "targets": len(candidates), "exact_repeats": len(updates)-len(candidates),
            "primary_batches": (len(candidates)+19)//20}
        if live:
            cache_before = experiment.cache_hits
            calls_before, cost_before = experiment.budget.calls, experiment.budget.cost
            await asyncio.gather(*(experiment.group(candidates[i:i+20], i//20) for i in range(0,len(candidates),20)))
            result = await major_view(messages, cursor, final, BatchPrimaryProxy(experiment, baseline, focus))
            attach_availability(result["decisions"], candidates)
            counts = Counter(state(d["major"]) for d in result["decisions"])
            week.update(counts, cache_hits=experiment.cache_hits-cache_before)
            result["major_summary"].update(model=MODEL, batch_size=20,
                new_api_calls=experiment.budget.calls-calls_before,
                new_api_cost_usd=round(experiment.budget.cost-cost_before,8),
                batch_request_cache_hits=experiment.cache_hits-cache_before,
                strict_historical_isolation=False,
                price_basis="Price clauses redacted; batch pool physically exposes later headlines.",
                availability_basis="evaluation_available_at is latest input headline time in the original batch; excludes inference and collection delays",
                billing_basis="Use run summary/attempt ledger; all calls share the run-wide USD 3 budget")
            atomic_json(root / f"week_{name}.json", {**result, "window": week,
                "source_hash": source_digests[name], "production_mcp_changed": False})
            print("WEEK", json.dumps(week), "TOTAL_METERED", round(experiment.budget.cost,6), flush=True)
        weekly.append(week)
        ledger = experiment.store.ledger()
        manifest = {"instrument":"BRN1!", "channel":"marketfeed", "model":MODEL,
            "batch_size":20, "start":utc_iso(start), "end":utc_iso(end), "weekly":weekly,
            "source_hashes":source_digests, "max_spend_usd":3,
            "metered_cost_usd":round(sum(r.get("cost",0) for r in ledger),8),
            "new_cost_this_invocation_usd":round(sum(r.get("cost",0) for r in ledger)-previous_spend,8),
            "api_attempts":len(ledger), "benchmark_cache_hits":experiment.store.fallback_hits,
            "cache_hits":experiment.cache_hits,
            "unmetered_errors":sum(bool(r.get("error")) for r in ledger),
            "unmetered_failure_reserve_usd":experiment.budget.reserved,
            "all_windows_attempted":stop>end, "dry_run":not live,
            "strict_historical_isolation":False, "production_mcp_changed":False,
            "limitations":["Shared batch inputs expose future headlines. Use evaluation_available_at, not publication_time, for downstream signals.",
                "Information cutoff excludes actual historical collection/inference delay; no historical edit versions.",
                "Potential importance is not measured market impact. Price evaluation is a separate step.",
                "Minor and pending outputs are retained; pending does not mean irrelevant."]}
        atomic_json(root / ("summary.json" if live else "plan_preview.json"), manifest)
        cursor = stop
    if live:
        with (root / "decisions.jsonl.tmp").open("w",encoding="utf8") as export:
            for week in weekly:
                path = root / f"week_{week['start'][:10]}.json"
                for decision in json.loads(path.read_text(encoding="utf8"))["decisions"]:
                    export.write(json.dumps(decision,ensure_ascii=False)+"\n")
        (root / "decisions.jsonl.tmp").replace(root / "decisions.jsonl")
        manifest = finalize(root)
    return manifest


def finalize(root):
    """Rebuild exports and reconcile per-week billing, without any API calls."""
    root = Path(root)
    summary = json.loads((root / "summary.json").read_text(encoding="utf8"))
    if not summary["all_windows_attempted"] or summary["dry_run"]:
        raise ValueError("Complete the live run before finalizing exports")
    all_decisions = []
    weekly_results = []
    owners = {}
    for index, week in enumerate(summary["weekly"]):
        path = root / f"week_{week['start'][:10]}.json"
        result = json.loads(path.read_text(encoding="utf8"))
        if result.get("source_hash"):
            source = root / "sources" / f"{week['start'][:10]}.json"
            if digest(source.read_bytes().hex()) != result["source_hash"]:
                raise ValueError("Frozen source snapshot changed after classification")
        if len(result["decisions"]) != week["raw"]:
            raise ValueError("Incomplete weekly checkpoint")
        for d in result["decisions"]:
            if d["id"] in owners:
                raise ValueError("Duplicate message across weekly checkpoints")
            owners[d["id"]] = index
            if parse_utc(d["evaluation_available_at"]) < parse_utc(d["ts"]):
                raise ValueError("Signal availability precedes publication")
        all_decisions.extend(result["decisions"])
        weekly_results.append((path,result))
    attempts = [[] for _ in weekly_results]
    with ExperimentStore(root / "oil_batch_20.sqlite3").connect() as db:
        for request,usage,error in db.execute("SELECT request_json,usage_json,error FROM batch_attempts"):
            payload = json.loads(request)
            identity = payload["current_update"]["id"] if "current_update" in payload else payload["targets"][0]["id"]
            attempts[owners[identity]].append((json.loads(usage),error))
    for index,(path,result) in enumerate(weekly_results):
        paid = sum(u.get("cost",0) for u,e in attempts[index])
        week_counts = Counter(state(d["major"]) for d in result["decisions"])
        result["major_summary"].update(new_api_calls=len(attempts[index]),
            new_api_cost_usd=round(paid,8), cache_hits=None,
            batch_request_cache_hits=summary["weekly"][index]["cache_hits"],
            max_cost_usd=summary["max_spend_usd"],
            billing_basis="Per-week API attempts and cost reconciled to private attempt ledger; USD 3 cap is run-wide. Cache hits count batch requests, not messages.")
        summary["weekly"][index].update(new_api_calls=len(attempts[index]),
            metered_cost_usd=round(paid,8),
            **{key:week_counts[key] for key in ("major","minor","pending")})
        result["window"] = summary["weekly"][index]
        atomic_json(path,result)
    all_decisions.sort(key=lambda d:(parse_utc(d["evaluation_available_at"]),
        parse_utc(d["ts"]),str(d["id"])))
    for name,keep in (("decisions",lambda d:True),("major",lambda d:d["major"] is True),
                      ("pending",lambda d:d["major"] is None)):
        path = root / f"{name}.jsonl"
        with path.with_suffix(".jsonl.tmp").open("w",encoding="utf8") as export:
            for d in all_decisions:
                if keep(d):
                    export.write(json.dumps(d,ensure_ascii=False)+"\n")
        path.with_suffix(".jsonl.tmp").replace(path)
    counts=Counter(state(d["major"]) for d in all_decisions)
    delays=sorted(d["availability_delay_seconds"] for d in all_decisions if d.get("research_batch_id"))
    summary.update(total_messages=len(all_decisions),
        counts={key:counts[key] for key in ("major","minor","pending")},
        pending_remaining=counts["pending"], exports_written=True,
        availability_delay_seconds={"sample_count":len(delays), "median":median(delays) if delays else 0,
            "p90":delays[min(len(delays)-1,int(len(delays)*.9))] if delays else 0,
            "max":max(delays,default=0)})
    if abs(sum(u.get("cost",0) for group in attempts for u,e in group)-summary["metered_cost_usd"])>1e-7:
        raise ValueError("Run billing reconciliation failed")
    atomic_json(root / "summary.json",summary)
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--finalize-only",action="store_true",help="Rebuild completed exports without network calls")
    parser.add_argument("--root",type=Path,default=Path("research/major/oil_deepseek20_aug03"))
    args=parser.parse_args()
    report=finalize(args.root) if args.finalize_only else asyncio.run(run(args.root,live=args.live))
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    main()

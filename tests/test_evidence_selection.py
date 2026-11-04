from concurrent.futures import ThreadPoolExecutor
import copy
import json
import pickle
import sqlite3
import threading

import pytest

from llm_backend.execution import ExecutionConfig
from worldview_create.evidence_candidates import prepare_candidates
from worldview_create.evidence_selection import _request, decode_selection, partition_selection, prepare_selection, run_selection


def config():
    return ExecutionConfig(backend="zcode_cli", model="GLM-5.3", provider_slug="zcode-cli",
                           provider_response_name="Z.ai via ZCode CLI")


def sources():
    return [{"source_id": "marketfeed:1", "text": "Gold fell after the Fed raised rates."},
            {"source_id": "marketfeed:2", "text": "Gold rose 1%."}]


def answer():
    return {"results": [{"source_id": "marketfeed:1", "decision": "include", "evidence_quote": sources()[0]["text"]},
                        {"source_id": "marketfeed:2", "decision": "exclude", "evidence_quote": None}]}


@pytest.mark.parametrize("change", [
    lambda r: r["results"].pop(),
    lambda r: r["results"].append(r["results"][0]),
    lambda r: r["results"][0].update(source_id="marketfeed:99"),
    lambda r: r["results"][0].update(evidence_quote="Gold fell because of hotter CPI."),
    lambda r: r["results"][0].update(evidence_quote="Gold rose 1%."),
    lambda r: r["results"][0].update(reason="extra field"),
    lambda r: r["results"][0].update(decision="high"),
])
def test_invalid_identity_quote_and_schema_rejected(change):
    raw = copy.deepcopy(answer())
    change(raw)
    with pytest.raises(ValueError):
        decode_selection(raw, sources())


def test_order_and_uncertainty_preserved():
    raw = answer()
    raw["results"][1]["decision"] = "uncertain"
    raw["results"].reverse()
    output = decode_selection(raw, sources())
    assert [r["source_id"] for r in output] == ["marketfeed:1", "marketfeed:2"]
    assert output[1]["decision"] == "uncertain"


def test_group_only_quote_cannot_become_gold_response():
    with pytest.raises(ValueError):
        decode_selection({"results": [{"source_id": "m:1", "decision": "include",
                                      "evidence_quote": "Precious metals fell after Fed hikes."}]},
                         [{"source_id": "m:1", "text": "Precious metals fell after Fed hikes."}])


def test_explicit_group_policy_accepts_group_move_but_not_silver_only():
    from worldview_create.evidence_selection import PROJECT
    policy = json.loads((PROJECT / "config/worldview_construction/gold_evidence_asset_v1.json").read_text(encoding="utf8"))
    for text, allowed in [("Precious metals fell after Fed hikes.", True),
                           ("Silver fell after Fed hikes.", False)]:
        source = {"source_id": "m:1", "text": text}
        raw = {"results": [{"source_id": "m:1", "decision": "include", "evidence_quote": text}]}
        if allowed:
            assert decode_selection(raw, [source], reference_pattern=policy["evidence_reference_pattern"])
        else:
            with pytest.raises(ValueError):
                decode_selection(raw, [source], reference_pattern=policy["evidence_reference_pattern"])


def test_generic_settings_render_and_allow_group_seed_to_release_followers(tmp_path):
    from worldview_create.evidence_selection import PROJECT
    policy = json.loads((PROJECT / "config/worldview_construction/gold_evidence_asset_v1.json").read_text(encoding="utf8"))
    database = tmp_path / "groups.sqlite3"
    with sqlite3.connect(database) as c:
        c.execute("CREATE TABLE messages(message_id INTEGER,message_datetime TEXT,message TEXT,channel_id INTEGER)")
        c.executemany("INSERT INTO messages VALUES(?,?,?,?)", [
            (1, "2026-08-24T00:00:00Z", "Precious metals rose after the Fed cut rates.", -1001263412188),
            (2, "2026-08-24T00:00:00Z", "Gold rose 1%.", -1001263412188)])
    inputs = tmp_path / "prepared"
    prepare_candidates(database, "2026-08-24", "2026-08-31", inputs)
    root = tmp_path / "run"
    manifest = prepare_selection(inputs, root, config(), batch_size=1,
        prompt_template=PROJECT / "config/worldview_construction/asset_evidence_select_v3_draft.txt",
        asset_settings=policy)
    prompt = (root / "selection_prompt.txt").read_text(encoding="utf8")
    assert "{{" not in prompt and "precious metals" in prompt
    assert manifest["scope"]["asset_settings"] == policy
    calls = []

    def transport(job):
        body = json.loads(job[0]["messages"][1]["content"])
        calls.append(body)
        source = body["sources"][0]
        decision = "include" if source["source_id"] == 1 else "exclude"
        return {"raw": {"results": [{"source_id": source["source_id"], "decision": decision,
                    "evidence_quote": source["text"] if decision == "include" else None}]}}

    result = run_selection(root, backend="zcode_cli", transport=transport, executor_factory=ThreadPoolExecutor)
    assert result["status"] == "completed" and len(calls) == 2
    assert result["scheduling"]["gate_status"] == "open" and result["counts"]["include"] == 1
    settings_path = root / "asset_settings.json"
    changed = json.loads(settings_path.read_text(encoding="utf8"))
    changed["asset_aliases"].append("silver")
    settings_path.write_text(json.dumps(changed), encoding="utf8")
    with pytest.raises(ValueError, match="Frozen asset settings"):
        run_selection(root, backend="zcode_cli", transport=transport)


def prepared(tmp_path):
    database = tmp_path / "archive.sqlite3"
    with sqlite3.connect(database) as c:
        c.execute("CREATE TABLE messages(message_id INTEGER,message_datetime TEXT,message TEXT,channel_id INTEGER)")
        c.executemany("INSERT INTO messages VALUES(?,?,?,?)", [
            (int(s["source_id"].split(":")[-1]), "2026-08-24T00:00:00Z", s["text"], -1001263412188)
            for s in sources()])
    output = tmp_path / "prepared"
    prepare_candidates(database, "2026-08-24", "2026-08-31", output)
    return output


class Fake:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def __call__(self, job):
        self.calls.append(job[0])
        supplied = json.loads(job[0]["messages"][1]["content"])["sources"]
        decisions = {int(r["source_id"].split(':')[-1]): {**r, 'source_id': int(r['source_id'].split(':')[-1])} for r in answer()["results"]}
        raw = {"results": [decisions[s["source_id"]] for s in supplied]}
        if self.fail:
            raw["results"] = []
        return {"raw": raw, "available_at_utc": "2026-10-26T08:30:00Z", "usage": {"cost": 0}}


def test_real_execution_layer_cache_reuse_and_original_times(tmp_path):
    inputs = prepared(tmp_path)
    root = tmp_path / "run"
    cache = tmp_path / "shared_cache"
    prepare_selection(inputs, root, config(), batch_size=1, cache_root=cache)
    fake = Fake()
    result = run_selection(root, backend="zcode_cli", transport=fake, executor_factory=ThreadPoolExecutor)
    assert result["counts"] == {"include": 1, "exclude": 1, "uncertain": 0}
    assert result["new_requests"] == len(fake.calls) == 2
    assert result["status"] == "completed"
    assert run_selection(root, backend="zcode_cli", transport=fake) == result
    assert len(fake.calls) == 2
    overlapping = tmp_path / "overlapping_run"
    prepare_selection(inputs, overlapping, config(), cache_root=cache)
    reused = run_selection(overlapping, backend="zcode_cli", transport=fake)
    assert reused["source_cache_hits"] == 2 and reused["new_requests"] == 0
    assert len(fake.calls) == 2
    output = [json.loads(l) for l in (overlapping / "decisions.jsonl").read_text().splitlines()]
    assert all(r["selection_available_at_utc"] == "2026-10-26T08:30:00Z" for r in output)


@pytest.mark.parametrize("concurrency", [1, 8])
def test_schema_failure_stops_without_retry_and_cannot_be_resent(tmp_path, concurrency):
    inputs = prepared(tmp_path)
    root = tmp_path / "run"
    prepare_selection(inputs, root, config(), batch_size=1, concurrency=concurrency)
    fake = Fake(fail=True)
    result = run_selection(root, backend="zcode_cli", transport=fake, executor_factory=ThreadPoolExecutor)
    assert result["status"] == "stopped_on_failure"
    assert len(fake.calls) == 1 and result["new_requests"] == 1
    assert result["scheduling"]["gate_status"] == "blocked_seed_failure"
    assert result["scheduling"]["follower_batches_submitted"] == 0
    assert len(result["pending_source_ids"]) == 2
    with pytest.raises(RuntimeError, match="do not resend"):
        run_selection(root, backend="zcode_cli", transport=fake)
    assert len(fake.calls) == 1


def test_source_changes_and_backend_mismatch_fail_before_requests(tmp_path):
    inputs = prepared(tmp_path)
    root = tmp_path / "run"
    prepare_selection(inputs, root, config())
    fake = Fake()
    with pytest.raises(ValueError, match="backend differs"):
        run_selection(root, backend="openrouter", transport=fake)
    data = json.loads((root / "inputs.json").read_text())
    data["sources"][0]["text"] += " changed"
    (root / "inputs.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Frozen input"):
        run_selection(root, backend="zcode_cli", transport=fake)
    assert not fake.calls


def backend_failure(job):
    return {"raw": None, "error": "HTTP_None", "transport_error_code": "ECONNRESET",
            "available_at_utc": "2026-10-26T08:30:00Z"}


def test_backend_failure_crosses_process_boundary_as_safe_data(tmp_path):
    result = _request(config(), "Source-only selection", sources(), tmp_path,
                      {"test": "failure"}, None, backend_failure)
    assert result["execution_error"] == "ExecutionFailure"
    assert pickle.loads(pickle.dumps(result)) == result
    assert result["request_id"]


@pytest.mark.parametrize("concurrency", [1, 8])
def test_backend_failure_stops_and_preserves_failed_request(tmp_path, concurrency):
    inputs = prepared(tmp_path)
    root = tmp_path / "run"
    prepare_selection(inputs, root, config(), batch_size=1, concurrency=concurrency)
    result = run_selection(root, backend="zcode_cli", transport=backend_failure, executor_factory=ThreadPoolExecutor)
    assert result["status"] == "stopped_on_failure" and result["submitted_batches"] == 1
    assert result["errors"][0]["error_type"] == "ExecutionFailure"
    assert result["errors"][0]["execution_request_id"]
    assert len(list((root / "execution/requests").glob("*/result.json"))) == 1


def test_one_invalid_quote_preserves_another_source_and_its_cache(tmp_path):
    inputs = prepared(tmp_path)
    root = tmp_path / "run"
    cache = tmp_path / "shared_cache"
    prepare_selection(inputs, root, config(), cache_root=cache)

    def mixed(job):
        raw = answer()
        # Exact own-source catalyst, but no Gold response: the actual pilot defect.
        raw["results"][0]["evidence_quote"] = "the Fed raised rates."
        return {"raw": raw, "available_at_utc": "2026-10-26T08:30:00Z"}

    result = run_selection(root, backend="zcode_cli", transport=mixed, executor_factory=ThreadPoolExecutor)
    assert result["status"] == "stopped_on_failure"
    assert result["completed_sources"] == 1 and result["counts"]["exclude"] == 1
    assert result["pending_processing_counts"] == {"invalid_evidence": 1}
    pending = json.loads((root / "pending.jsonl").read_text())
    assert pending["source_id"] == "marketfeed:1"
    assert pending["original_model_selection"]["decision"] == "include"
    assert len(list(cache.glob("*.json"))) == 1
    with pytest.raises(RuntimeError, match="do not resend"):
        run_selection(root, backend="zcode_cli", transport=Fake())

    # An explicitly prepared new mock run reuses only the valid source; the bad
    # include was not cached as either an accepted include or an exclusion.
    continued = tmp_path / "new_explicit_mock_run"
    prepare_selection(inputs, continued, config(), cache_root=cache)
    fake = Fake()
    outcome = run_selection(continued, backend="zcode_cli", transport=fake, executor_factory=ThreadPoolExecutor)
    assert outcome["source_cache_hits"] == 1 and len(fake.calls) == 1
    assert outcome["status"] == "completed"
    sent = json.loads(fake.calls[0]["messages"][1]["content"])["sources"]
    assert [s["source_id"] for s in sent] == [1]


def test_semantic_uncertainty_and_extraction_failure_remain_separate():
    raw = answer()
    raw["results"][0]["evidence_quote"] = "the Fed raised rates."
    raw["results"][1]["decision"] = "uncertain"
    valid, pending, anomalies = partition_selection(raw, sources())
    assert valid == [raw["results"][1]] and not anomalies
    assert pending[0]["source_id"] == "marketfeed:1"
    assert pending[0]["processing_status"] == "invalid_evidence"


@pytest.mark.parametrize("case,valid_ids,pending_kind", [
    ("missing", ["marketfeed:1"], "missing_source_decision"),
    ("duplicate", ["marketfeed:2"], "duplicate_source_decision"),
    ("bad_field", ["marketfeed:2"], "source_schema_failure"),
    ("bad_quote", ["marketfeed:2"], "invalid_evidence"),
])
def test_identity_and_row_errors_are_isolated(case, valid_ids, pending_kind):
    raw = answer()
    if case == "missing":
        raw["results"].pop()
    elif case == "duplicate":
        raw["results"].append(raw["results"][0])
    elif case == "bad_field":
        raw["results"][0]["extra"] = True
    elif case == "bad_quote":
        raw["results"][0]["evidence_quote"] = "invented passage"
    valid, pending, anomalies = partition_selection(raw, sources())
    assert [r["source_id"] for r in valid] == valid_ids
    assert len(pending) == 1 and pending[0]["processing_status"] == pending_kind
    assert not anomalies
    assert {r["source_id"] for r in valid + pending} == {s["source_id"] for s in sources()}


def test_unknown_output_cannot_enter_valid_results():
    raw = answer()
    raw["results"].append({"source_id": "marketfeed:999", "decision": "exclude", "evidence_quote": None})
    valid, pending, anomalies = partition_selection(raw, sources())
    assert valid == answer()["results"] and not pending
    assert anomalies == [{"error_type": "unknown_or_unidentified_output_row"}]


@pytest.mark.parametrize("raw", [None, [], {"results": {}}, {"results": [], "extra": True}])
def test_invalid_response_has_explicit_pending_for_every_source(raw):
    valid, pending, _ = partition_selection(raw, sources())
    assert not valid and len(pending) == 2
    assert {r["processing_status"] for r in pending} == {"response_schema_failure"}


def test_pipeline_reports_backend_and_not_submitted_sources_separately(tmp_path):
    inputs = prepared(tmp_path)
    root = tmp_path / "run"
    prepare_selection(inputs, root, config(), batch_size=1, concurrency=1)
    result = run_selection(root, backend="zcode_cli", transport=backend_failure, executor_factory=ThreadPoolExecutor)
    assert result["pending_processing_counts"] == {"backend_failure": 1, "not_processed_after_failure": 1}
    pending = [json.loads(s) for s in (root / "pending.jsonl").read_text().splitlines()]
    assert pending[0]["transport_error_code"] == "ECONNRESET"
    assert pending[0]["processing_status"] == "backend_failure"
    assert pending[1]["processing_status"] == "not_processed_after_failure"


def test_explicit_twenty_worker_pilot_is_bounded_and_keeps_default_eight(tmp_path):
    database = tmp_path / "archive.sqlite3"
    with sqlite3.connect(database) as c:
        c.execute("CREATE TABLE messages(message_id INTEGER,message_datetime TEXT,message TEXT,channel_id INTEGER)")
        c.executemany("INSERT INTO messages VALUES(?,?,?,?)", [
            (i, "2025-10-26T00:00:00Z", f"Gold fell {i}%.", -1001263412188) for i in range(400)])
    prepared_root = tmp_path / "prepared400"
    prepare_candidates(database, "2025-10-25", "2026-10-11", prepared_root)
    default = prepare_selection(prepared_root, tmp_path / "default_not_executed", config())
    assert default["concurrency"] == 8 and default["batch_size"] == 20
    root = tmp_path / "twenty_worker_pilot"
    plan = prepare_selection(prepared_root, root, config(), concurrency=20)
    assert plan["concurrency"] == 20 and plan["source_count"] == 400
    # One validated seed is followed by nineteen remaining independent jobs.
    barrier = threading.Barrier(19)
    lock = threading.Lock()
    active, peak, calls = 0, 0, 0

    def bounded_fake(job):
        nonlocal active, peak, calls
        supplied = json.loads(job[0]["messages"][1]["content"])["sources"]
        assert len(supplied) == 20
        with lock:
            active += 1
            peak = max(peak, active)
            calls += 1
            call_number = calls
        try:
            if call_number > 1:
                assert json.loads((root / "scheduling.json").read_text())["gate_status"] == "open"
                barrier.wait(timeout=15)
            return {"raw": {"results": [{"source_id": s["source_id"], "decision": "exclude", "evidence_quote": None}
                                         for s in supplied]}, "available_at_utc": "2026-10-26T10:00:00Z"}
        finally:
            with lock:
                active -= 1

    result = run_selection(root, backend="zcode_cli", transport=bounded_fake, executor_factory=ThreadPoolExecutor)
    assert peak == 19 and calls == result["submitted_batches"] == 20
    assert result["scheduling"]["follower_batches_submitted"] == 19
    assert result["completed_sources"] == 400 and result["counts"]["exclude"] == 400
    assert result["status"] == "completed"


def test_seed_must_be_cached_and_validated_before_followers(tmp_path):
    inputs = prepared(tmp_path)
    root, cache = tmp_path / "run", tmp_path / "cache"
    prepare_selection(inputs, root, config(), batch_size=1, concurrency=8, cache_root=cache)
    fake = Fake()

    def gated(job):
        schedule = json.loads((root / "scheduling.json").read_text())
        if fake.calls:
            assert schedule["gate_status"] == "open"
            assert schedule["seed_request_id"] and schedule["seed_completed_at_utc"]
            cached = [json.loads(p.read_text()) for p in cache.glob("*.json")]
            assert [r["selection"]["source_id"] for r in cached] == ["marketfeed:1"]
        else:
            assert schedule["gate_status"] == "seed_running"
            assert not list(cache.glob("*.json"))
        return fake(job)

    result = run_selection(root, backend="zcode_cli", transport=gated, executor_factory=ThreadPoolExecutor)
    assert result["status"] == "completed" and len(fake.calls) == 2
    assert result["request_schedule"] == {"mode": "validated_seed_then_parallel", "normal_interval_ms": 1000}


def test_all_cached_needs_no_seed_or_provider_calls(tmp_path):
    inputs = prepared(tmp_path)
    cache = tmp_path / "cache"
    first, reused = tmp_path / "first", tmp_path / "reused"
    prepare_selection(inputs, first, config(), cache_root=cache)
    run_selection(first, backend="zcode_cli", transport=Fake(), executor_factory=ThreadPoolExecutor)
    prepare_selection(inputs, reused, config(), cache_root=cache)
    fake = Fake()
    result = run_selection(reused, backend="zcode_cli", transport=fake)
    assert result["new_requests"] == 0 and not fake.calls
    assert result["scheduling"]["gate_status"] == "not_required_all_cached"


def test_invalid_seed_quote_with_parallel_capacity_blocks_every_follower(tmp_path):
    inputs = prepared(tmp_path)
    root = tmp_path / "run"
    prepare_selection(inputs, root, config(), batch_size=1, concurrency=8)
    calls = []

    def invalid(job):
        calls.append(job)
        raw = answer()["results"][0].copy()
        raw["evidence_quote"] = "the Fed raised rates."
        return {"raw": {"results": [raw]}}

    result = run_selection(root, backend="zcode_cli", transport=invalid, executor_factory=ThreadPoolExecutor)
    assert len(calls) == 1 and result["submitted_batches"] == 1
    assert result["scheduling"]["gate_status"] == "blocked_seed_failure"
    assert result["pending_processing_counts"] == {"invalid_evidence": 1, "not_processed_after_failure": 1}


def test_schedule_tampering_stops_before_any_requests(tmp_path):
    inputs = prepared(tmp_path)
    root = tmp_path / "run"
    prepare_selection(inputs, root, config())
    path = root / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["scope"]["request_schedule"]["normal_interval_ms"] = 1
    path.write_text(json.dumps(manifest))
    fake = Fake()
    with pytest.raises(ValueError, match="Frozen input"):
        run_selection(root, backend="zcode_cli", transport=fake)
    assert not fake.calls


def test_default_transport_receives_one_second_policy(tmp_path, monkeypatch):
    from llm_backend.adapters import zcode
    inputs = prepared(tmp_path)
    root = tmp_path / "run"
    prepare_selection(inputs, root, config(), batch_size=1)
    fake = Fake()
    choices = []

    def create(**kwargs):
        choices.append(kwargs)
        return fake

    monkeypatch.setattr(zcode, "ZCodeCLI", create)
    key = tmp_path / "fixture-key.txt"
    key.write_text("synthetic-fixture-not-sent")
    result = run_selection(root, backend="zcode_cli", key_file=key, executor_factory=ThreadPoolExecutor)
    assert choices == [{"normal_interval_ms": 1000, "max_connect_attempts": 3,
                        "allow_json_commentary": True, "allow_source_id_repair": True,
                        "allow_numeric_id_repair": True}]
    assert result["status"] == "completed" and len(fake.calls) == 2


def test_follower_failure_stops_later_waves_without_retry(tmp_path):
    database = tmp_path / "archive.sqlite3"
    with sqlite3.connect(database) as c:
        c.execute("CREATE TABLE messages(message_id INTEGER,message_datetime TEXT,message TEXT,channel_id INTEGER)")
        c.executemany("INSERT INTO messages VALUES(?,?,?,?)", [
            (i, "2026-08-24T00:00:00Z", f"Gold fell {i}%.", -1001263412188) for i in range(1,4)])
    inputs = tmp_path / "prepared"
    prepare_candidates(database, "2026-08-24", "2026-08-31", inputs)
    root = tmp_path / "run"
    prepare_selection(inputs, root, config(), batch_size=1, concurrency=1)
    calls = []

    def transport(job):
        supplied = json.loads(job[0]["messages"][1]["content"])["sources"]
        calls.append(supplied[0]["source_id"])
        if len(calls) == 2:
            return backend_failure(job)
        return {"raw": {"results": [{"source_id": supplied[0]["source_id"], "decision": "exclude", "evidence_quote": None}]}}

    result = run_selection(root, backend="zcode_cli", transport=transport, executor_factory=ThreadPoolExecutor)
    assert calls == [1, 2]
    assert result["completed_sources"] == 1 and result["submitted_batches"] == 2
    assert result["pending_processing_counts"] == {"backend_failure": 1, "not_processed_after_failure": 1}


@pytest.mark.parametrize("concurrency", [0, 21, True])
def test_concurrency_outside_bounded_limit_is_rejected(tmp_path, concurrency):
    with pytest.raises(ValueError, match="1..20 workers"):
        prepare_selection(tmp_path / "not_read", tmp_path / "not_created", config(), concurrency=concurrency)
    assert not (tmp_path / "not_created").exists()

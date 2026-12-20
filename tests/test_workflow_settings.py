import json

import pytest
from twits_mcp import workflow_settings as w


@pytest.fixture
def active(tmp_path):
    (tmp_path / "config").mkdir()
    prompt = tmp_path / "config/prompt.txt"
    prompt.write_text("Original prompt", encoding="utf-8")
    resource = {"path": "config/prompt.txt", "sha256": w.digest(prompt.read_bytes()), "snapshot": "copy"}
    candidate = {"schema_version": w.LEGACY_SCHEMA, "revision": 1, "promoted_at_utc": "pending",
                 "resources": {"prompt": resource}, "workflows": {name: {
                     "version": "v1", "validation_status": "offline_tested_not_model_tested",
                     "resources": ["prompt"], "defaults": {"batch_size": 20, "concurrency": 2},
                     "assets": {"gold": {"instrument": "GC1!", "resources": []}}} for name in w.WORKFLOWS}}
    w.promote(candidate, reason="Bootstrap", project=tmp_path)
    return tmp_path


def promote_v2(project):
    candidate = w.load_active(project=project)
    candidate["workflows"]["asset_background"]["version"] = "v2"
    candidate["workflows"]["asset_background"]["defaults"]["batch_size"] = 10
    return w.promote(candidate, reason="Promote new prompt workflow", expected_sha256=w.digest((project / w.ACTIVE).read_bytes()), project=project)


def test_promotion_log_replacement_and_compare_swap(active):
    old = (active / w.ACTIVE).read_bytes()
    settings = promote_v2(active)
    assert settings["revision"] == 2
    assert settings["workflows"]["asset_background"]["version"] == "v2"
    assert "prepared_next" not in settings
    events = [json.loads(line) for line in (active / w.LOG).read_text().splitlines()]
    assert [e["event"] for e in events] == ["promotion_intent", "promotion_applied"] * 2
    assert events[-1]["changes"]["asset_background"] == {"previous": "v1", "new": "v2"}
    assert events[-1]["workflow_settings_changes"]["asset_background"]["previous"]["defaults"]["batch_size"] == 20
    with pytest.raises(ValueError, match="Active settings changed"):
        w.promote(settings, reason="Stale writer", expected_sha256=w.digest(old), project=active)
    assert len((active / w.LOG).read_text().splitlines()) == 4


def test_run_snapshot_survives_promotion_and_prompt_change(active):
    original = (active / w.ACTIVE).read_bytes()
    run = active / "runs/one"
    first = w.snapshot_run(run, "asset_background", "gold", overrides={"concurrency": 1}, scope={"start_utc": "2025-03-01T00:00:00Z"}, project=active)
    assert (run / "settings/active_workflows.json").read_bytes() == original
    promote_v2(active)
    (active / "config/prompt.txt").write_text("Changed original")
    resumed = w.snapshot_run(run, "asset_background", "gold", resume=True, project=active)
    assert resumed == first
    assert resumed["workflow_version"] == "v1"
    assert resumed["effective_settings"] == {"batch_size": 20, "concurrency": 1}
    assert (run / first["resources"]["prompt"]["run_path"]).read_text() == "Original prompt"
    with pytest.raises(ValueError, match="Resource hash mismatch"):
        w.snapshot_run(active / "runs/two", "asset_background", "gold", project=active)
    assert not (active / "runs/two").exists()


def test_new_run_follows_promoted_version_and_resume_rejects_overrides(active):
    oldrun = active / "old"
    w.snapshot_run(oldrun, "asset_background", "gold", project=active)
    promote_v2(active)
    second = w.snapshot_run(active / "new", "asset_background", "gold", project=active)
    assert second["workflow_version"] == "v2"
    assert second["effective_settings"]["batch_size"] == 10
    with pytest.raises(ValueError, match="Resume cannot change"):
        w.snapshot_run(oldrun, "asset_background", "gold", overrides={"batch_size": 10}, resume=True, project=active)
    with pytest.raises(ValueError, match="workflow/asset mismatch"):
        w.snapshot_run(oldrun, "worldview_judging", "gold", resume=True, project=active)
    with pytest.raises(ValueError, match="new directory"):
        w.snapshot_run(oldrun, "asset_background", "gold", project=active)


def test_tampered_snapshot_and_changed_external_reference_fail(active):
    candidate = w.load_active(project=active)
    candidate["resources"]["prompt"]["snapshot"] = "reference"
    w.promote(candidate, reason="External resource", expected_sha256=w.digest((active / w.ACTIVE).read_bytes()), project=active)
    run = active / "run"
    w.snapshot_run(run, "asset_background", "gold", project=active)
    (active / "config/prompt.txt").write_text("Changed external")
    with pytest.raises(ValueError, match="External run resource changed"):
        w.verify_snapshot(run, project=active)
    (run / "settings/resolved_settings.json").write_text("{}")
    with pytest.raises(ValueError, match="snapshot changed"):
        w.verify_snapshot(run, project=active)


def test_invalid_candidate_does_not_change_active_or_log(active):
    before = (active / w.ACTIVE).read_bytes()
    log = (active / w.LOG).read_bytes()
    candidate = w.load_active(project=active)
    candidate["resources"]["prompt"]["sha256"] = "bad"
    with pytest.raises(ValueError, match="Resource hash mismatch"):
        w.promote(candidate, reason="Invalid", expected_sha256=w.digest(before), project=active)
    assert (active / w.ACTIVE).read_bytes() == before
    assert (active / w.LOG).read_bytes() == log


def test_atomic_replace_failure_keeps_valid_old_config_and_audit(active, monkeypatch):
    before = (active / w.ACTIVE).read_bytes()
    def fail(*args):
        raise OSError("simulated replace failure")
    monkeypatch.setattr(w.os, "replace", fail)
    with pytest.raises(OSError, match="simulated"):
        promote_v2(active)
    assert (active / w.ACTIVE).read_bytes() == before
    assert json.loads((active / w.LOG).read_text().splitlines()[-1])["event"] == "promotion_failed"
    assert not (active / "config/.workflow_settings.lock").exists()


def test_lock_prevents_parallel_promotion(active):
    with w.promotion_lock(active):
        with pytest.raises(ValueError, match="already locked"):
            promote_v2(active)


@pytest.mark.parametrize("relative", ["../outside.json", "C:/secret.txt", "/root/file.json", "config\\secret.json"])
def test_paths_stay_within_project(active, relative):
    candidate = w.load_active(project=active)
    candidate["resources"]["prompt"]["path"] = relative
    with pytest.raises(ValueError):
        w.validate(candidate, project=active)


@pytest.mark.parametrize("override", [{"api_key": "secret"}, {"batch_size": 0}, {"concurrency": 21}, {"batch_size": True}])
def test_invalid_overrides_fail_without_run(active, override):
    with pytest.raises(ValueError):
        w.snapshot_run(active / "invalid", "asset_background", "gold", overrides=override, project=active)
    assert not (active / "invalid").exists()


def test_all_workflows_snapshot_and_no_unknown_asset_fallback(active):
    for name in w.WORKFLOWS:
        assert w.snapshot_run(active / name, name, "gold", project=active)["execution_authorized"] is False
    with pytest.raises(ValueError, match="No active"):
        w.snapshot_run(active / "unknown", "asset_background", "oil", project=active)


def test_concurrent_promotion_during_snapshot_keeps_one_settings_generation(active, monkeypatch):
    original = w.local_path
    switched = False
    def during_copy(root, relative):
        nonlocal switched
        if relative == "config/prompt.txt" and not switched:
            switched = True
            promote_v2(active)
        return original(root, relative)
    monkeypatch.setattr(w, "local_path", during_copy)
    result = w.snapshot_run(active / "run", "asset_background", "gold", project=active)
    assert result["workflow_version"] == "v1"
    assert w.load_active(project=active)["workflows"]["asset_background"]["version"] == "v2"


def test_contract_mismatch_rejects_promotion(active):
    bundle = active / "config/bundle.json"
    bundle.write_text(json.dumps({"output_layout": "wrong"}))
    candidate = w.load_active(project=active)
    candidate["resources"]["bundle"] = {"path": "config/bundle.json", "sha256": w.digest(bundle.read_bytes()), "snapshot": "copy"}
    candidate["workflows"]["asset_background"]["contracts"] = [{"resource": "bundle", "keys": ["output_layout"], "equals": "required"}]
    with pytest.raises(ValueError, match="contract mismatch"):
        w.promote(candidate, reason="Incompatible", expected_sha256=w.digest((active / w.ACTIVE).read_bytes()), project=active)


def test_changed_resource_during_copy_leaves_no_run(active, monkeypatch):
    original = w.local_path
    calls = 0
    def change_after_validation(root, relative):
        nonlocal calls
        if relative == "config/prompt.txt":
            calls += 1
            if calls == 2:
                (active / "config/prompt.txt").write_text("Changed during copy")
        return original(root, relative)
    monkeypatch.setattr(w, "local_path", change_after_validation)
    with pytest.raises(ValueError, match="changed during snapshot"):
        w.snapshot_run(active / "run", "asset_background", "gold", project=active)
    assert not (active / "run").exists()


def test_real_active_choices_and_snapshots(tmp_path):
    active = w.load_active()
    # Instrument-scoped workflows select their own resource names and contract
    # paths; legacy global construction_bundle/judge_bundle aliases may be absent.
    for selected in active['instruments']['gold']['workflows'].values():
        for contract in selected.get('contracts', []):
            value=w.read(w.PROJECT/active['resources'][contract['resource']]['path'])
            for key in contract['keys']:
                value=value[key]
            assert value==contract['equals']
    for workflow in w.WORKFLOWS:
        r = w.snapshot_run(tmp_path / workflow, workflow, "gold")
        assert r["active_settings_sha256"] == w.digest((w.PROJECT / w.ACTIVE).read_bytes())
        assert w.verify_snapshot(tmp_path / workflow) == r
        assert "api_key" not in json.dumps(r)


def test_real_prepared_prefix_cannot_be_used_with_other_worldview(tmp_path):
    with pytest.raises(ValueError, match="different worldview"):
        w.snapshot_run(tmp_path / "run", "worldview_judging", "gold", scope={"worldview_sha256": "different"})
    assert not (tmp_path / "run").exists()

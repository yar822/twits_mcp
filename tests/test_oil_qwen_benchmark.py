import asyncio
import json
from pathlib import Path

import pytest

from twits_mcp.oil_major import JudgeConfig, SCHEMA, SYSTEM_PROMPT
from twits_mcp.oil_qwen_benchmark import (QWEN, ExperimentConfig, QwenExperiment,
    request_body)


def test_json_adapter_preserves_rubric_and_limits():
    payload = {"current_update": {"id": "1", "text": "Oil"}, "prior_updates": []}
    body = request_body(payload, 9999, single=True)
    assert body["model"] == QWEN
    assert body["response_format"] == {"type": "json_object"}
    assert body["max_tokens"] == 650
    assert body["reasoning"] == {"enabled": False}
    assert body["seed"] == 42 and body["temperature"] == 0
    assert body["messages"][0]["content"].startswith(SYSTEM_PROMPT)
    assert json.dumps(SCHEMA) in body["messages"][0]["content"]
    assert json.loads(body["messages"][1]["content"]) == payload
    # The experiment must not relax production's model restriction.
    with pytest.raises(ValueError):
        JudgeConfig(model=QWEN)


def test_single_transport_uses_original_context_not_shared_pool(tmp_path, monkeypatch):
    from twits_mcp import oil_qwen_benchmark as module
    original = {"current_update": {"id": "1", "ts": "2026-10-12T00:00:00Z", "text": "A new oil report"},
        "prior_updates": [{"id": "0", "text": "Earlier"}], "as_of": "2026-10-12T00:00:00Z"}
    seen = []
    def fake(config, payload, max_tokens=650, *, single=False):
        seen.append((payload, single))
        return {"reason": "test"}, {"cost": .001}
    monkeypatch.setattr(module, "complete", fake)
    experiment = QwenExperiment(1, tmp_path, ExperimentConfig(Path("unused")),
        asyncio.Semaphore(1), {"1": original})
    raw, _ = experiment.send({"targets": [{"id": "1"}],
        "message_pool": [{"id": "future", "text": "Must not be sent"}]}, 812)
    assert seen[0][1] is True
    assert seen[0][0]["prior_updates"] == original["prior_updates"]
    assert "message_pool" not in seen[0][0]
    assert raw["results"][0]["id"] == "1"
    assert "inventory_policy" not in original  # No mutation of frozen inputs.
    assert experiment.model == QWEN

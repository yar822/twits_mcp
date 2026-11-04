import hashlib
import json

import pytest

from twits_mcp.major_cached_review import review
from twits_mcp.storage import parse_utc, utc_iso
from twits_mcp.sync import parse_datetime


def inputs(tmp_path):
    row = {
        "id": "-1001263412188:1", "instrument": "NQ1!", "major": True,
        "classification_status": "major", "pending": False,
        "publication_time": "2026-10-17T00:48:18Z", "text": "Proposed $60B debt package",
        "model": "original-model", "prompt_version": "nq-major-v4", "prompt_hash": "original-hash",
        "classification_context_cutoff": "2026-10-17T01:00:00Z",
        "classification_available_at": "2026-10-20T15:00:00Z", "reason": "Original model reason",
        "permalink": "https://t.me/marketfeed/1", "event_id": "original-event",
        "novelty": "new", "direction": "not_assessed", "actionable": None,
    }
    source = tmp_path / "source.jsonl"
    source.write_text(json.dumps(row) + "\n", encoding="utf8")
    spec = {
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "policy_version": "nq-major-v5", "review_available_at": "2026-10-20T20:00:00+03:00",
        "reviews": [{"id": row["id"], "before": "major", "action": "hold",
                     "reason": "No funding baseline or concrete consequence supplied"}],
    }
    annotations = tmp_path / "annotations.json"
    annotations.write_text(json.dumps(spec), encoding="utf8")
    return source, annotations, row, spec


def test_cached_review_preserves_provenance_and_records_later_review(tmp_path):
    source, annotations, original, _ = inputs(tmp_path)
    source_bytes = source.read_bytes()
    out = tmp_path / "review"
    result = review(source, annotations, out)
    row = json.loads((out / "decisions.jsonl").read_text(encoding="utf8"))
    assert result["before"] == {"major": 1} and result["after"] == {"pending": 1}
    assert result["new_api_calls"] == result["telegram_requests"] == 0
    assert row["major"] is None and row["pending_fields"] == ["consequence"]
    assert row["review_previous_judgment"] == original
    assert row["classification_available_at"] == "2026-10-20T17:00:00Z"
    for key in ("model", "prompt_version", "prompt_hash", "classification_context_cutoff",
                "publication_time", "event_id", "direction", "actionable"):
        assert row[key] == original[key]
    assert source.read_bytes() == source_bytes
    assert not (out / "major.jsonl").read_text()
    assert json.loads((out / "pending.jsonl").read_text())["id"] == original["id"]
    with pytest.raises(FileExistsError):
        review(source, annotations, out)


@pytest.mark.parametrize("problem", ["hash", "foreign", "duplicate", "oil", "before", "promotion"])
def test_review_rejects_wrong_source_and_unsafe_annotations(tmp_path, problem):
    source, annotations, row, spec = inputs(tmp_path)
    if problem == "hash":
        spec["source_sha256"] = "wrong"
    elif problem == "foreign":
        spec["reviews"][0]["id"] = "missing"
    elif problem == "duplicate":
        spec["reviews"] *= 2
    elif problem == "oil":
        row["instrument"] = "BRN1!"
        source.write_text(json.dumps(row) + "\n", encoding="utf8")
        spec["source_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    elif problem == "before":
        spec["reviews"][0]["before"] = "minor"
    else:
        spec["reviews"][0]["action"] = "major"
    annotations.write_text(json.dumps(spec), encoding="utf8")
    with pytest.raises(ValueError):
        review(source, annotations, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_utc_offset_conversion_crosses_date_boundary_once():
    # A Telegram/source +03:00 timestamp and its cached UTC value are one instant.
    offset = "2026-10-17T01:25:50+03:00"
    expected = "2026-10-16T22:25:50Z"
    assert utc_iso(parse_utc(offset)) == expected
    assert utc_iso(parse_utc(expected)) == expected
    assert utc_iso(parse_datetime(offset)) == expected
    assert utc_iso(parse_datetime("2026-10-16T22:25:50")) == expected

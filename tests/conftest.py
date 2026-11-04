"""Offline tests must never change a real credential's shared runtime state."""
import pytest
from llm_backend import rate_limit


@pytest.fixture(autouse=True)
def isolated_llm_runtime(tmp_path,monkeypatch):
    monkeypatch.setattr(rate_limit,'RUNTIME_DIRECTORY',tmp_path/'llm_runtime')

"""Opt-in models and compact read representations; delivery disabled."""
import copy
import json
from pathlib import Path
import socket
import subprocess
import pytest
from twits_mcp import workflow_selection as old, workflow_selection_v2 as selection
from twits_mcp import external_background_view_v1 as views
from worldview_judge import unattended_v29 as runner


@pytest.fixture(autouse=True)
def delivery_disabled(monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('Network/model/process delivery disabled')
    monkeypatch.setattr(socket.socket,'connect',forbidden);monkeypatch.setattr(subprocess,'run',forbidden)


def test_glm_is_opt_in_and_old_profile_preserves_its_frozen_resources():
    original=old.selected('windgate-gold-v1');new=selection.selected('windgate-gold-glm-v1')
    assert 'windgate-gold-glm-v1' not in old.CONFIGURATIONS
    a=original['instruments']['gold']['workflows'];b=new['instruments']['gold']['workflows']
    assert a['worldview_judging']['defaults']['model']=='gpt-6.1-terra'
    assert b['worldview_judging']['defaults']['model']=='GLM-5.3'
    for key in ('batch_size','concurrency','max_connect_attempts'):
        assert b['worldview_judging']['defaults'][key]==a['worldview_judging']['defaults'][key]
    assert b['asset_background']==a['asset_background']


def test_reference_reader_only_allows_the_explicit_hashed_background(tmp_path):
    path=tmp_path/'accepted.json';path.write_text('{}')
    entry=dict(snapshot='reference',path='accepted.json',sha256=runner.sha(path))
    resolved=dict(resources=dict(external_bound_background=entry,other=entry))
    assert runner.resource(tmp_path,resolved,'external_bound_background',project=tmp_path)==path
    with pytest.raises(ValueError,match='copied'):runner.resource(tmp_path,resolved,'other',project=tmp_path)
    path.write_text('{"changed":true}')
    with pytest.raises(ValueError,match='hash mismatch'):runner.resource(tmp_path,resolved,'external_bound_background',project=tmp_path)


def test_compact_wire_fixture_is_bounded_and_keeps_canonical_identity():
    from jsonschema import Draft202012Validator
    from twits_mcp import external_jobs as jobs
    fixture=jobs.read(jobs.PROJECT/'tests/fixtures/external_jobs_v1/compact_background_view.json')
    Draft202012Validator(jobs.read(jobs.SCHEMA)).validate(fixture)
    result=fixture['result'];body=result['descriptor']
    assert len(json.dumps(fixture).encode())<65536
    assert result['candidate_count']==result['accepted_count']==1471
    assert jobs.identity(body)==result['view_sha256']
    assert result['source_artifact']['sha256']!=result['view_sha256']
    assert 'messages' not in body['message_filter']

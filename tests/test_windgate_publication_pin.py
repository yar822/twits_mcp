"""Immutable publication resource relocation; no message/model delivery."""
import copy
import json
import pytest
from test_external_jobs import project, no_delivery
from twits_mcp import workflow_selection_v2 as selection, workflow_settings as settings


def install(project):
    original=settings.read(project/settings.ACTIVE)
    frozen=project/'config/workflow_configurations/resources/frozen/worldview_publication.json'
    frozen.parent.mkdir(parents=True)
    frozen.write_text('{"version":"worldview-publication-v3","frozen":true}')
    cfg=copy.deepcopy(original)
    cfg['resources']['worldview_publication']=dict(path=frozen.relative_to(project).as_posix(),sha256=settings.digest(frozen.read_bytes()),snapshot='copy')
    for w in cfg['instruments']['demo']['workflows'].values():w['resources'].append('worldview_publication')
    path=project/selection.CONFIGURATIONS['windgate-gold-glm-v1']
    settings.atomic_write(path,settings.encoded(cfg))
    live=project/'config/worldview_publication.json';live.write_text('{"new_publication":1}')
    return cfg,path,live,frozen


def test_selected_configuration_is_independent_of_live_publication_map(project):
    cfg,path,live,frozen=install(project)
    before=(project/settings.ACTIVE).read_bytes()
    first=selection.selected('windgate-gold-glm-v1',project=project)
    live.write_text('{"new_publication":2}')
    second=selection.selected('windgate-gold-glm-v1',project=project)
    assert first==second==cfg
    assert settings.configuration_digest(first)==settings.configuration_digest(second)
    assert (project/settings.ACTIVE).read_bytes()==before


def test_corrupt_frozen_publication_still_fails_closed(project):
    _,_,_,frozen=install(project)
    frozen.write_text('{"changed":true}')
    with pytest.raises(ValueError,match='Resource hash mismatch: worldview_publication'):
        selection.selected('windgate-gold-glm-v1',project=project)


def test_snapshot_copies_exact_frozen_bytes_and_resume_ignores_later_publications(project):
    cfg,path,live,frozen=install(project)
    run=project/'research/isolated'
    scope=dict(start_utc='2026-01-01T00:00:00Z',end_exclusive_utc='2026-01-02T00:00:00Z')
    first=selection.snapshot(run,'worldview_judging','demo',configuration=path,project=project,scope=scope)
    assert first['configuration_sha256']==settings.configuration_digest(cfg)
    copied=run/'settings/files'/cfg['resources']['worldview_publication']['path']
    assert copied.read_bytes()==frozen.read_bytes()
    live.write_text('{"third_publication":3}')
    assert settings.verify_snapshot(run,project=project)==first

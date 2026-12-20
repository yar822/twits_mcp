import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from twits_mcp import weekly_wind_background_v1 as bg, weekly_wind_preparation as weekly
from twits_mcp.weekly_wind_sources import EvidencePending, clock
from worldview_create import background_publication as published


BEGIN = '2026-09-01T00:00:00Z'
FRONTIER = '2026-12-03T00:00:00Z'
WEEK1 = '2026-12-06T21:00:00Z'
WEEK2 = '2026-12-13T21:00:00Z'
NOW = '2026-12-20T21:00:00Z'
PROJECT = Path(__file__).resolve().parents[1]
AUTH = dict(inference=True, authorized_by='fixture', authorized_at_utc=NOW)


def publish_empty_fixture(project, instrument, channel, channel_id):
    root = project / channel
    root.mkdir()
    decisions = root / 'decisions.jsonl'
    decisions.write_bytes(b'')
    scope = dict(start_utc=BEGIN, end_exclusive_utc=FRONTIER, cutoff_exclusive_utc=FRONTIER)
    summary = root / 'summary.json'
    bg.jobs.write(summary, dict(scope=scope, pending=0, candidate_count=0, counts={},
        rendered_prompt_sha256='a'*64, files={'decisions.jsonl': bg.jobs.sha(decisions)}))
    ref = root / 'base.json'
    bg.jobs.write(ref, dict(schema=published.ASSET_SCHEMA, status='complete', revision='v4-fixture', scope=scope,
        instrument=instrument, channel=channel, channel_id=channel_id, published_at_utc=FRONTIER,
        message_filter={'loader_version': 'fixture', 'policy_hash': 'a'*64},
        summary=bg.reference(summary, project), decisions=bg.reference(decisions, project)))
    return bg.reference(ref, project)


@pytest.mark.parametrize('series,asset,instrument,channel,channel_id', (
    ('btc-worldv71-v1', 'btc', 'BTCUSD', 'marketfeed', -1001263412188),
    ('mx-judge14-v1', 'mx', 'MX1!', 'marketfeed', -1001263412188),
    ('mx-judge14-v1', 'mx', 'MX1!', 'markettwits', -1001203560567),
    ('usdrub-sol-hm-v1', 'si', 'USDRUB', 'markettwits', -1001203560567),
    ('usdrub-sol-hm-v1', 'si', 'USDRUB', 'marketfeed', -1001263412188),
))
def test_extend_reuses_certified_frontier_across_weeks(tmp_path, monkeypatch, series, asset, instrument, channel, channel_id):
    parent = publish_empty_fixture(tmp_path, instrument, channel, channel_id)
    registry = tmp_path / 'registry'
    entries = [registry / week[:10] for week in (WEEK1, WEEK2)]
    for entry in entries:
        entry.mkdir(parents=True)
    missing = True
    models, coverage = [], []

    def ensure(entry, name, start, end, allow):
        coverage.append((name, start, end))
        if missing:
            raise EvidencePending('original source range incomplete')

    def fake_prepare(service, part, asset, channel, policy, start, end, previous, summary):
        assert not missing
        scope = dict(start_utc=start.isoformat(), end_exclusive_utc=end.isoformat(), staged_protocol=None)
        weekly.sealed_write(part/'scope.json', scope)
        return scope

    def fake_child(root, stage, kind, plan, callback, authorization, resume_id, **kwargs):
        if authorization is None:
            return None
        models.append((clock(plan['start_utc']), clock(plan['end_exclusive_utc'])))
        run = root / stage / 'run'
        run.mkdir()
        (run/'protocol.json').write_text('{}', encoding='utf-8')
        return run

    def verified_inputs(run, project, previous, summary, end):
        text = f'{asset} classified evidence {len(models)}'
        return {}, [dict(source_id=f'{channel}:{len(models)}', text=text, publication_time=models[-1][0].isoformat())]

    def read_delta(ref, *, project):
        _, items = verified_inputs(None, None, None, None, None)
        item = items[0]
        return dict(available_at_utc=NOW), {}, [dict(item, decision='include',
            reason='driver_evidence | usd_rub | announced | Concrete FX operation' if asset == 'si' else 'Market driver',
            selection_available_at_utc=NOW, source_text_sha256=hashlib.sha256(item['text'].encode()).hexdigest())]

    original = bg.reference
    def reference(path, project):
        if path.name == 'accepted_background.json':
            return dict(path=path.relative_to(project).as_posix(), sha256='d'*64)
        return original(path, project)

    monkeypatch.setattr(bg, 'reference', reference)
    monkeypatch.setattr(bg, 'prepared_part', fake_prepare)
    monkeypatch.setattr(bg, 'verify_candidate_inputs', verified_inputs)
    monkeypatch.setattr(bg.background_inputs, 'read_snapshot', read_delta)
    service = SimpleNamespace(project=tmp_path, registry=registry, ensure_coverage=ensure, child=fake_child,
                              now=lambda: clock(NOW))

    def advance(i, auth):
        return bg.extend(service, entries[i], series, asset, channel, parent, {'configuration': {}},
                         clock((WEEK1, WEEK2)[i]), True, auth, None)

    with pytest.raises(EvidencePending, match='original source'):
        advance(0, AUTH)
    assert models == []
    missing = False
    assert advance(0, None) is None
    one = advance(0, AUTH)
    assert advance(0, AUTH) == one
    two = advance(1, AUTH)
    assert models == [(clock(FRONTIER), clock(WEEK1)), (clock(WEEK1), clock(WEEK2))]
    desc, summary, rows = bg.snapshot(two, project=tmp_path)
    assert desc['parent'] == one and desc['published_at_utc'] is None and desc['available_at_utc'] == clock(NOW).isoformat()
    assert summary['candidate_count'] == 2
    assert [r['source_id'] for r in rows] == [f'{channel}:1', f'{channel}:2']
    if asset == 'si':
        assert all(r['evidence_type'] == 'driver_evidence' and r['evidence_status'] == 'announced' for r in rows)
    view, evidence = bg.packet_background({channel: two}, tmp_path, clock(BEGIN), clock(WEEK1), clock(NOW))
    assert len(view) == 1 and evidence['publications'][channel]['manifest_sha256'] == two['sha256']
    assert advance(0, AUTH) == one


@pytest.mark.parametrize('reason', ('An untyped reason', 'explained_move | usd_rub | expected | Forecast'))
def test_usdrub_cannot_accept_an_unreviewed_evidence_label(reason):
    with pytest.raises(bg.SourceReviewPending, match='source review'):
        bg.typed_decision(dict(source_id='markettwits:18', decision='include', reason=reason))


@pytest.mark.parametrize('series,source,candidates', (
    ('btc-worldv71-v1', 'marketfeed', 68),
    ('mx-judge14-v1', 'marketfeed', 0),
    ('mx-judge14-v1', 'markettwits', 3),
    ('usdrub-sol-hm-v1', 'markettwits', 2),
))
def test_staged_december_14_classifiers_remain_hash_bound(series, source, candidates):
    from twits_mcp.weekly_wind_preparation import POLICY
    from twits_mcp.workflow_settings import validate

    policy = bg.jobs.read(PROJECT / bg.POLICY)[series][source]
    asset = bg.jobs.read(PROJECT / POLICY)[series]['policy']['asset']
    configuration = bg.classifier_config(PROJECT, asset, policy['configuration'])
    validate(configuration, project=PROJECT)
    protocol_path = PROJECT / policy['staged_protocol']['path']
    assert bg.jobs.sha(protocol_path) == policy['staged_protocol']['sha256']
    protocol = bg.frozen_protocol(protocol_path.parent)
    assert protocol['total_sources'] == candidates and clock(protocol['end_exclusive_utc']) == clock(WEEK1)

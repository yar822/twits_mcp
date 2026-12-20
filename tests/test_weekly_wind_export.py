import json
from pathlib import Path
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

from twits_mcp.weekly_wind_export import ASSETS, export, prepare
from twits_mcp.weekly_wind_sources import EvidencePending, WeeklySources, clock, digest, select_dataset, select_worldview


CUTOFF = '2026-12-13T21:00:00Z'
AT = clock('2026-12-13T21:20:00Z')


def request(series):
    asset, _, _, version, recent = ASSETS[series]
    policy = dict(asset=asset, worldview_family='frozen-family', recent=recent, background_version=version)
    return dict(schema='windgate-weekly-export-request-v1', series=series, week='2026-12-14',
                asset='usdrub' if asset == 'si' else asset, cutoff_utc=CUTOFF,
                local_cutoff='2026-12-14T00:00:00+03:00', recipe_sha256='a' * 64,
                policy=policy, source_policy_sha256=digest(policy))


class SavedSources:
    def __init__(self):
        self.calls = []

    def worldview(self, policy, cutoff, bound=None):
        self.calls.append(('worldview', bound))
        return dict(worldview_sha256='b' * 64, worldview_id='frozen-june20',
                    available_at_utc='2026-12-07T18:00:00Z', evidence_end_exclusive_utc='2026-11-07T00:00:00Z'), {
                        'result': {'topics': [{'id': 'gold-test', 'keyword_rules': ['private']}]}}

    def recent_judged(self, policy, start, end, at):
        self.calls.append(('recent', start, end))
        grade = 'medium' if policy['recent'] == 'high-and-medium' else 'high'
        messages = [dict(source_id=111, text='A saved original', channel='marketfeed', direction='negative',
                         strength=grade, judge_version='fixture', dataset_id='fixture', kind='driver_information',
                         reason='Saved classification', status='judged', topics=[], segment_id='fixture-segment',
                         publication_time='2026-12-12T08:30:00Z', worldview_id='frozen-june20',
                         worldview_version='frozen-family', worldview_sha256='b' * 64,
                         worldview_cutoff_exclusive_utc='2026-11-07T00:00:00Z')]
        return messages, dict(complete=True, sha256='c' * 64, dataset_id='fixture', selected_count=1,
            available_at_utc='2026-12-13T21:10:00Z', configuration_version='fixture',
            source_status_counts={'judged': 1}), dict(application='fixture', messages_sha256='e' * 64,
                model='fixture', reasoning='low', segments=[dict(segment_id='fixture-segment',
                    publication_start_utc='2026-11-07T00:00:00Z', publication_end_exclusive_utc=CUTOFF,
                    worldview_id='frozen-june20', worldview_version='frozen-family', worldview_sha256='b' * 64,
                    worldview_cutoff_exclusive_utc='2026-11-07T00:00:00Z')])

    def background(self, instrument, channel, version, start, end, at):
        self.calls.append(('background', instrument, channel, version, start, end))
        rows = [dict(id='100:7', raw_text='Historical original', channel='marketfeed', ts='2026-10-19T10:00:00Z',
                     reason='Saved background', evidence_type='driver_evidence')]
        if instrument == 'GC1!':
            rows.append(dict(id='100:9', raw_text='Recent original', channel='marketfeed', ts='2026-12-12T08:30:00Z'))
        return rows, dict(complete=True, sha256='d' * 64, available_at_utc='2026-12-12T21:00:00Z')

    def verify_gold_background(self, rows, start, cutoff):
        self.calls.append(('verify_originals', len(rows)))
        return {'policy_hash': 'fixture'}

    def gold_originals(self, start, cutoff, at, worldview):
        self.calls.append(('keywords', start, cutoff))
        return [dict(source_id='marketfeed:9', text='Recent original', publication_time='2026-12-12T08:30:00Z'),
                dict(source_id='marketfeed:10', text='Only a keyword match', publication_time='2026-12-12T09:00:00Z')], {
                    'complete': True, 'sha256': 'c' * 64, 'available_at_utc': at.isoformat()}


@pytest.mark.parametrize('series', tuple(ASSETS))
def test_six_packet_projections_have_exact_scopes_and_instrument_binding(series):
    sources = SavedSources()
    packet = prepare(request(series), sources, at=AT)
    assert packet['cutoff_utc'] == CUTOFF
    assert packet['worldview'] == {'topics': [{'id': 'gold-test'}]}
    assert packet['background'][0]['wire']['text'] == 'Historical original'
    assert packet['proofs']['worldview']['worldview_id'] == 'frozen-june20'
    history = next(call for call in sources.calls if call[0] == 'background')
    if series in ('brent-sol-v1', 'nasdaq-sol-v1', 'usdrub-sol-hm-v1'):
        assert history[-2:] == (clock('2026-08-07T00:00:00Z'), clock('2026-11-07T00:00:00Z'))
    else:
        end = CUTOFF if series == 'gold-v23' else '2026-12-06T21:00:00Z'
        assert history[-2:] == (clock('2026-09-13T21:00:00Z'), clock(end))
    if series == 'gold-v23':
        assert [r['source_id'] for r in packet['recent']] == [9, 10]
        assert packet['proofs']['background']['selection_eligibility']['policy_hash'] == 'fixture'
        assert 'judge' not in packet['recent'][0]['wire']
    else:
        assert len(packet['recent']) == 1 and packet['recent'][0]['wire']['judge']['reason'] == 'Saved classification'
    if series == 'usdrub-sol-hm-v1':
        assert ('worldview', 'frozen-june20') in sources.calls
        assert packet['asset'] == 'usdrub' and packet['recent'][0]['wire']['judge']['strength'] == 'medium'


def test_packet_file_is_atomic_idempotent_and_frozen(tmp_path):
    intent, sources = request('btc-v8'), SavedSources()
    first = export(intent, sources, tmp_path, at=AT)
    assert first['status'] == 'exported' and first['new_model_calls'] == first['telegram_fetches'] == 0
    path = tmp_path / 'btc-v8/2026-12-14.json'
    original = path.read_bytes()
    assert digest(json.loads(original)['packet']) == first['packet_sha256']
    assert export(intent, object(), tmp_path, at=AT) == first
    with pytest.raises(ValueError, match='different or corrupted'):
        export(dict(intent, recipe_sha256='0' * 64), sources, tmp_path, at=AT)
    assert path.read_bytes() == original


def test_future_cutoff_and_gap_fail_before_writing(tmp_path):
    with pytest.raises(EvidencePending, match='cutoff has not passed'):
        export(request('btc-v8'), object(), tmp_path, at=clock('2026-12-13T20:59:59Z'))
    assert list(tmp_path.iterdir()) == []
    source = {'configuration_version': 'right'}
    gap = {'publication_start_utc': '2026-12-12T00:00:00Z', 'publication_end_exclusive_utc': CUTOFF}
    start = clock('2026-12-06T21:00:00Z')
    with pytest.raises(EvidencePending, match='full seven-day window'):
        select_dataset([dict(dataset_id='partial', configuration_version='right', eligible_segments=[gap])],
                       source, start, clock(CUTOFF))


def test_worldview_chooses_verified_pre_cutoff_publication_only():
    base = dict(construction_version='family', evidence_end_exclusive_utc='2026-11-07T00:00:00Z',
                available_at_utc='2026-12-10T00:00:00Z', is_preferred_snapshot=True, worldview_id='base')
    late = dict(base, worldview_id='later-publication', available_at_utc=CUTOFF,
                evidence_end_exclusive_utc='2026-12-11T00:00:00Z')
    assert select_worldview([base, late], 'family', clock(CUTOFF)) == base
    with pytest.raises(EvidencePending, match='without one explicit preference'):
        select_worldview([base, dict(base, worldview_id='ambiguous')], 'family', clock(CUTOFF))


def test_moex_uses_the_dated_series_anchor_and_retains_older_headline_grading():
    class TransitionSources(SavedSources):
        def recent_judged(self, policy, start, end, at):
            rows, proof, dataset = super().recent_judged(policy, start, end, at)
            older = dict(dataset['segments'][0], publication_end_exclusive_utc='2026-12-13T00:00:00Z')
            latest = dict(older, segment_id='new-segment', worldview_id='selected-not-catalog-default',
                          worldview_sha256='f' * 64, worldview_cutoff_exclusive_utc='2026-12-13T00:00:00Z',
                          publication_start_utc='2026-12-13T00:00:00Z', publication_end_exclusive_utc=CUTOFF)
            return rows, proof, dict(dataset, segments=[older, latest])

        def worldview(self, policy, cutoff, bound=None):
            row, raw = super().worldview(policy, cutoff, bound=bound)
            assert bound == 'selected-not-catalog-default'
            return dict(row, worldview_id=bound, worldview_sha256='f' * 64,
                        evidence_end_exclusive_utc='2026-12-13T00:00:00Z',
                        available_at_utc='2026-12-13T18:00:00Z'), raw

    packet = prepare(request('mx-bgh-v2'), TransitionSources(), at=AT)
    assert packet['proofs']['worldview']['worldview_id'] == 'selected-not-catalog-default'
    assert packet['recent'][0]['wire']['judge']['worldview_segment'] == 'fixture-segment'
    assert list(packet['wire_metadata']['grading_worldviews']) == ['fixture-segment']
    assert packet['wire_metadata']['grading_worldviews']['fixture-segment']['worldview_id'] == 'frozen-june20'


def test_rolling_background_subtracts_calendar_months_in_istanbul():
    intent = dict(request('btc-v8'), week='2026-11-02', local_cutoff='2026-11-02T00:00:00+03:00',
                  cutoff_utc='2026-11-01T21:00:00Z')
    sources = SavedSources()
    original = sources.recent_judged
    original_world = sources.worldview
    def historical(policy, start, end, at):
        rows, proof, dataset = original(policy, start, end, at)
        rows[0]['publication_time'] = '2026-10-29T08:30:00Z'
        return rows, proof, dataset
    def historical_world(policy, cutoff, bound=None):
        world, raw = original_world(policy, cutoff, bound)
        return dict(world, evidence_end_exclusive_utc='2026-09-01T00:00:00Z',
                    available_at_utc='2026-10-01T00:00:00Z'), raw
    sources.recent_judged = historical
    sources.worldview = historical_world
    packet = prepare(intent, sources, at=clock('2026-11-01T21:30:00Z'))
    assert packet['wire_metadata']['clocks']['history_start_utc'] == '2026-08-01T21:00:00+00:00'


def test_gold_keyword_export_uses_verified_matcher_and_requires_archive_coverage(tmp_path, monkeypatch):
    database = tmp_path / 'sources.sqlite3'
    start = '2026-12-06T21:00:00Z'
    with closing(sqlite3.connect(database)) as db, db:
        db.execute('CREATE TABLE sync_coverage_ranges(channel_id,covered_from,covered_to)')
        db.execute('INSERT INTO sync_coverage_ranges VALUES (?,?,?)', (42, start, CUTOFF))
    inputs = [{'source_id': 'marketfeed:12', 'text': 'Fed chair sees room to ease'},
              {'source_id': 'marketfeed:13', 'text': 'Other unrelated headline'}]
    from twits_mcp import message_reader_v4
    monkeypatch.setattr(message_reader_v4, 'load_messages',
                        lambda _db, **kwargs: dict(messages=inputs, excluded=[], provenance={'reader_version': 'fixture'}))
    settings = SimpleNamespace(project_root=Path(__file__).resolve().parents[1],
        for_channel=lambda _: SimpleNamespace(database_path=database, channel_id=42))
    source = WeeklySources(settings)
    worldview = {'topics': [{'id': 'rates', 'keyword_rules': [[['Fed chair']]]}]}
    matches, proof = source.gold_originals(clock(start), clock(CUTOFF), AT, worldview)
    assert matches == inputs[:1] and proof['eligible_originals'] == 2
    with closing(sqlite3.connect(database)) as db, db:
        db.execute('UPDATE sync_coverage_ranges SET covered_to=?', ('2026-12-12T00:00:00Z',))
    with pytest.raises(EvidencePending, match='Gold keyword window'):
        source.gold_originals(clock(start), clock(CUTOFF), AT, worldview)

import json

from twits_mcp import gold_story_collection, judge_story_collection
from twits_mcp.gold_story_assignment import COLLECTION_DIRECTORY
from twits_mcp.judge_story_context import canonical_json
from twits_mcp.judged_messages import digest


def test_assignment_keeps_only_exact_expected_ids_and_tags():
    rows = [{'source_id': 1, 'story_tags': ['trade']},
            {'source_id': 2, 'story_tags': ['trade']},
            {'source_id': 2, 'story_tags': ['trade']},
            {'source_id': 3, 'story_tags': ['invented']},
            {'source_id': 4, 'story_tags': []}]
    assert gold_story_collection.assignments(
        {'results': rows}, {i: ('trade',) for i in range(1, 5)}) == {1: ['trade'], 4: []}


def test_collection_excludes_future_and_separates_archive_hits(tmp_path, monkeypatch):
    def row(sid, day, strength):
        return dict(source_id=sid, publication_time=f'2025-10-{day}T12:00:00Z',
                    text='China trade war talks resume over rare earth restrictions', strength=strength, direction='mixed',
                    status='judged', segment_id='s',
                    classification_available_at_utc='2026-11-16T00:00:00Z')

    manifest = dict(published_at_utc='2026-11-16T00:00:00Z', segments=[
        dict(segment_id='s', worldview_cutoff_exclusive_utc='2025-10-01T00:00:00Z')])
    (tmp_path/'manifest.json').write_text(json.dumps(manifest))
    rows = [row(10, '14', 'high'), row(9, '13', 'medium'), row(11, '15', 'medium')]
    entry = dict(manifest_path='manifest.json', manifest_sha256='bound')
    monkeypatch.setattr(judge_story_collection, 'source_rows', lambda *args: (entry, rows))

    archive = [dict(source_id=f'marketfeed:{i}', publication_time=r['publication_time'],
                    text=r['text'], permalink=f'https://t.me/marketfeed/{i}')
               for i, r in [(9, rows[1]), (8, rows[1]), (12, rows[2])]]
    archive.append(dict(archive[1], source_id='marketfeed:7', publication_time='2025-09-14T12:00:00Z'))
    calls = []

    def read_archive(*args, **kwargs):
        calls.append(kwargs)
        return {'messages': archive}

    monkeypatch.setattr(judge_story_collection, 'load_messages', read_archive)

    data = dict(version=gold_story_collection.VERSION, dataset_id='dataset', manifest_sha256='bound',
                available_at='2026-11-16T00:00:00Z',
                source_profile=dict(archive_path='archive.db', channel_id=-1, source='marketfeed'),
                stories=[dict(tag='trade', description='US China trade war',
                              discovered_at='2025-10-13T12:00:00Z',
                              keyword_groups=[['china'], ['trade war']])],
                assignments=[dict(source_id=r['source_id'], story_tags=['trade']) for r in rows])
    path = tmp_path/COLLECTION_DIRECTORY/'bound.json'
    path.parent.mkdir(parents=True)
    path.write_bytes(canonical_json(dict(data, sha256=digest(canonical_json(data)))))

    kwargs = dict(dataset_id='dataset', source_ids=[10], project=tmp_path)
    result = judge_story_collection.query(**kwargs)
    story = result['contexts'][0]['stories'][0]
    assert [r['source_id'] for r in story['judged_reports']] == [9]
    assert [(r['source_id'], r['status']) for r in story['archive_candidates']] == [(8, 'keyword_candidate')]
    assert result['lookback_days'] == 21
    assert calls[-1]['start'] == '2025-09-23T12:00:00+00:00'
    extended = judge_story_collection.query(**kwargs, lookback_days=31)['contexts'][0]['stories'][0]
    assert [r['source_id'] for r in extended['archive_candidates']] == [8]
    assert [r['source_id'] for r in extended['archive_background_candidates']] == [7]
    assert extended['judged_reports'] == story['judged_reports']
    assert calls[-1]['start'] == '2025-09-13T12:00:00+00:00'
    strict = judge_story_collection.query(**kwargs, availability_mode='strict_available')
    assert strict['contexts'][0]['status'] == 'not_available_as_of'



def test_anchor_rules_screen_broad_keyword_hits():
    from datetime import datetime, timedelta, timezone
    from twits_mcp import gold_story_relevance as relevance

    publication = datetime(2026, 2, 18, 19, 50, tzinfo=timezone.utc)
    cases = [
        ('gold_record_rally_and_investor_flows',
         'BofA: long gold named the most crowded trade',
         'BofA October survey: gold tops crowded trades',
         'BofA: crypto most crowded; gold allocation unchanged'),
        ('gold_record_rally_and_investor_flows',
         'BofA October survey: gold tops crowded trades',
         'BofA survey: most crowded trades were long Magnificent Seven (42%) and long Gold (25%)',
         'BofA survey: most crowded trade was long tech. Gold allocation was 2.4%.'),
        ('trump_fed_chair_succession_and_powell_pressure',
         'Trump is nominating Kevin Warsh to head the Federal Reserve',
         'Trump administration preparing Warsh Fed nomination',
         'Trump considered nominating Hassett. The race includes Waller, Rieder and Warsh.'),
        ('fed_rate_cuts_and_shutdown',
         'Fed minutes show debate over hikes and cuts',
         'FOMC minutes: inflation could stay above target',
         'Fed Powell sees Q4 growth recovering after the shutdown'),
        ('us_china_trade_war',
         'China could face tariffs of 155% on Nov 1',
         'Tariffs on China will be about 155% on November 1st',
         'Tariffs of 100% on Chinese goods start November 1'),
        ('us_labor_market_and_inflation_data',
         'US labor January nonfarm payrolls +130K',
         'US unemployment rate 4.3% versus 4.4% expected',
         'Fed governor says balance sheet reduction may end soon'),
        ('us_labor_market_and_inflation_data',
         'US CPI for January comes in below expectations',
         'U.S. core CPI rises 0.2% in January',
         'China CPI for January comes in below expectations'),
    ]
    for tag, headline, wanted, unwanted in cases:
        anchor = relevance.normalized(headline)
        route = relevance.identify(tag, anchor)
        assert route[0] != 'anchor_overlap'
        candidates = [(publication - timedelta(minutes=2), i, {'source_id': i},
                       relevance.normalized(text)) for i, text in enumerate([wanted, unwanted])]
        result = judge_story_collection.ranked(candidates, publication - route[2],
                  publication, publication, route, anchor, set(), archive=True)
        assert result == [{'source_id': 0}], tag

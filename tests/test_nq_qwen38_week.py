from twits_mcp import nq_qwen_pipeline as pipeline
from twits_mcp.nq_qwen38_week import RetrievalIndex, assemble, stage, Pacer, batch_context_bounds
from twits_mcp.topic_router_benchmark import save


def record(ident, time, text):
    return {'id': f'-1001263412188:{ident}', 'publication_time': time, 'text': text,
            'permalink': f'https://t.me/marketfeed/{ident}'}


def selected(decision):
    return {'result': {'decision': decision, 'topics': 'F' if decision == 'K' else 'N', 'reason': 'test'},
            'available_at_utc': '2026-10-21T00:00:00Z',
            'validation_available_at_utc': '2026-10-21T00:00:01Z', 'error': None}


def test_index_preserves_tested_country_release_and_alias_ranking():
    history = [
        record(1, '2026-10-15T12:30:00Z', 'SWISS PPI MOM SEP 1.3%'),
        record(2, '2026-10-15T12:31:00Z', 'US PPI YOY SEP 6.3%'),
        record(3, '2026-10-15T12:31:30Z', 'US PPI MOM AUG 1.3%'),
        record(4, '2026-10-15T12:31:40Z', 'CoreWeave distressed bonds'),
        record(5, '2026-10-15T12:31:50Z', 'France default insurance record'),
    ]
    targets = [record(8, '2026-10-15T12:32:00Z', 'US PPI MOM SEP 1.3%'),
               record(9, '2026-10-15T12:33:00Z', '$CRWV default insurance record')]
    index = RetrievalIndex(history)
    for target in targets:
        assert index.retrieve(target) == pipeline.retrieve(target, history)


def test_preperiod_exact_repeat_does_not_restart_news_clock():
    before = record(1, '2026-10-11T23:00:00Z', 'CoreWeave credit fact')
    first = record(2, '2026-10-12T01:00:00Z', before['text'])
    repeat = record(3, '2026-10-12T02:00:00Z', before['text'])
    new = record(4, '2026-10-12T03:00:00Z', 'CoreWeave credit changes')
    inputs = {'raw': [first, repeat, new], 'history': [before, first, repeat, new],
              'selection_targets': [first, new],
              'weekly_representative': {first['id']: first['id'], repeat['id']: first['id'], new['id']: new['id']},
              'exact_earlier': {first['id']: before['id'], repeat['id']: before['id']},
              'worldview': {'state_as_of_utc': '2026-10-12T00:00:00Z'}}
    novelty = {1: {'result': {'novelty': 'N', 'candidate_alias': None, 'reason': 'new', 'proof': None},
                   'available_at_utc': 'now', 'validation_available_at_utc': 'now'}}
    rows, kept, preperiod = assemble(inputs, {0: selected('K'), 1: selected('K')}, novelty, {})
    assert len(rows) == 3 and [r['id'] for r in kept] == [new['id']]
    assert [r['id'] for r in preperiod] == [before['id']]
    assert rows[1]['qwen_taken'] is False and rows[0]['repeat_root_id'] == before['id']


def test_repeat_keeps_earlier_fact_even_if_earlier_routing_was_skip():
    first = record(2, '2026-10-12T01:00:00Z', 'CoreWeave credit fact')
    repeat = record(3, '2026-10-12T02:00:00Z', 'Reported CoreWeave credit fact')
    inputs = {'raw': [first, repeat], 'history': [first, repeat], 'selection_targets': [first, repeat],
              'weekly_representative': {first['id']: first['id'], repeat['id']: repeat['id']},
              'exact_earlier': {}, 'worldview': {'state_as_of_utc': '2026-10-12T00:00:00Z'}}
    novelty = {1: {'result': {'novelty': 'R', 'candidate_alias': 0, 'reason': 'same', 'proof': {}},
                   'available_at_utc': 'now', 'validation_available_at_utc': 'now'}}
    rows, kept, _ = assemble(inputs, {0: selected('D'), 1: selected('K')}, novelty, {1: {0: first['id']}})
    assert rows[0]['route'] == 'skip'  # Preserve original model verdict.
    assert len(kept) == 1 and kept[0]['id'] == first['id']
    assert kept[0]['relevance_inferred_from_validated_repeat']


def test_larger_batches_reuse_valid_rows_and_resume_without_api(monkeypatch, tmp_path):
    calls = []
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def call(self, model, payload, phase='primary'):
            calls.append([r['id'] for r in payload['messages']])
            return {'raw': {'r': [{'id': r['id'], 'topics': ['rates'], 'action': 'keep',
                                  'reason': 'National inflation print'} for r in payload['messages']]},
                    'available_at_utc': '2026-10-21T00:00:00Z'}
    monkeypatch.setattr('twits_mcp.nq_qwen38_week.PacedClient', FakeClient)
    targets = [{'id': i, 'text': 'US CPI actual'} for i in range(5)]
    seed = [{'id': 0, **selected('K')}]
    kwargs = dict(batch_size=2, workers=1, seed_rows=seed)
    first = stage(tmp_path/'selection', None, 'prompt', targets, pipeline.validate_selection, Pacer(), **kwargs)
    second = stage(tmp_path/'selection', None, 'prompt', targets, pipeline.validate_selection, Pacer(), **kwargs)
    assert calls == [[1, 2], [3, 4]]
    assert first == second and set(first) == set(range(5))
    assert first[0] == seed[0]


def test_context_metadata_includes_later_visible_peers(tmp_path):
    folder = tmp_path/'selection'/'requests'
    folder.mkdir(parents=True)
    save(folder/'response.json', {'available_at_utc': '2026-10-21T00:00:00Z',
         'payload': {'messages': [{'id': 0, 'publication_time': '2026-10-12T01:00:00Z'},
                                  {'id': 1, 'publication_time': '2026-10-12T02:00:00Z'}]}})
    assert batch_context_bounds(tmp_path) == {0: '2026-10-12T02:00:00Z', 1: '2026-10-12T02:00:00Z'}

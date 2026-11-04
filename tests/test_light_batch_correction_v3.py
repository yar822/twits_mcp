from threading import Lock
from worldview_judge.light_batch_correction_v3 import batches, correct_remaining


def inputs(count):
    return {f'marketfeed:{i}': {'source_id': f'marketfeed:{i}', 'text': f'Original {i}'} for i in range(count)}


def test_batch20_uses_only_original_id_text():
    sources = inputs(45)
    result = batches(list(sources), sources)
    assert list(map(len, result)) == [20, 20, 5]
    assert all(set(s) == {'source_id', 'text'} for batch in result for s in batch)
    assert [s['source_id'] for batch in result for s in batch] == list(range(45))


def test_byte_limit_preserves_full_text():
    sources = inputs(3)
    for source in sources.values(): source['text'] = 'x' * 30000
    assert [len(batch) for batch in batches(list(sources), sources)] == [1, 1, 1]


def test_partial_batch_retries_only_failed_ids_after_round_barrier():
    sources = inputs(45); events = []; lock = Lock()
    def call(batch, number, counts):
        ids = [f"marketfeed:{s['source_id']}" for s in batch]
        with lock: events.append((number, ids))
        errors = {'marketfeed:0': 'bad direction'} if number == 1 and 'marketfeed:0' in ids else {}
        return dict(accepted=[sid for sid in ids if sid not in errors], errors=errors, held={})
    result = correct_remaining(dict.fromkeys(sources, 'bad JSON'), {}, sources, call, lambda *args: None)
    assert not result['retry_exhausted']
    assert [ids for number, ids in events if number == 2] == [['marketfeed:0']]
    assert sum(len(ids) for number, ids in events if number == 1) == 45
    assert result['attempts']['marketfeed:0'] == 2


def test_cumulative_budget_includes_prior_isolated_attempts():
    sources = inputs(1); calls = []
    def call(batch, number, counts):
        calls.append(counts['marketfeed:0']+1)
        return dict(accepted=[], errors={'marketfeed:0': 'bad JSON'}, held={})
    result = correct_remaining({'marketfeed:0': 'bad'}, {'marketfeed:0': 2}, sources, call, lambda *args: None)
    assert calls == [3] and result['attempts']['marketfeed:0'] == 3


def test_held_batch_never_retried_or_unlocks_seed():
    sources = inputs(21); calls = []
    def call(batch, number, counts):
        ids = [f"marketfeed:{s['source_id']}" for s in batch]; calls.append(ids)
        return dict(accepted=[], errors={}, held=dict.fromkeys(ids, {'scope': 'request_rejected'}))
    result = correct_remaining(dict.fromkeys(sources, 'bad'), {}, sources, call, lambda *args: None)
    assert len(calls) == 2 and len(result['held']) == 21 and not result['retry_exhausted']


def test_cooperative_stop_starts_no_request():
    def fail(*args): raise AssertionError('Must not send')
    result = correct_remaining({'marketfeed:0': 'bad'}, {}, inputs(1), fail, lambda *args: None, should_stop=lambda: True)
    assert result['stopped'] and not result['attempts']

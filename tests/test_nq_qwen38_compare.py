from twits_mcp import nq_qwen_pipeline as pipeline


def test_requested_model_is_used_for_primary_and_repair(monkeypatch, tmp_path):
    called = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def call(self, model, payload, phase='primary'):
            called.append((model, phase))
            raw = {'r': []} if phase == 'primary' else {
                'r': [{'id': 0, 'topics': ['ai_credit'], 'action': 'keep', 'reason': 'Credit repricing'}]}
            return {'raw': raw, 'available_at_utc': '2026-10-21T00:00:00Z'}

    monkeypatch.setattr(pipeline, 'Client', FakeClient)
    result = pipeline.call_stage(tmp_path/'selection', None, pipeline.SELECT_PROMPT,
        [{'messages': [{'id': 0, 'text': 'CoreWeave bonds recover'}]}],
        pipeline.validate_selection, model='qwen/qwen3.8-flash')
    assert called == [('qwen/qwen3.8-flash', 'primary'), ('qwen/qwen3.8-flash', 'repair')]
    assert result[0]['result']['decision'] == 'K'


def test_result_provenance_uses_requested_model():
    source = {'id': '-1001263412188:1', 'publication_time': '2026-10-12T00:00:00Z', 'text': 'CoreWeave bonds recover'}
    selected = {'result': {'decision': 'K', 'topics': 'F', 'reason': 'Credit improvement'},
                'available_at_utc': '2026-10-21T00:00:00Z'}
    out = pipeline.finalize(source, selected, model='qwen/qwen3.8-27b')
    assert out['model'] == 'qwen/qwen3.8-27b'
    assert out['route'] == 'keep' and not out['suppressed']


def test_rate_limit_recovery_is_bounded_and_not_used_for_other_errors(monkeypatch, tmp_path):
    from twits_mcp import nq_qwen38_compare as compare
    calls, sleeps = [], []
    def fake_call(self, model, payload, phase='primary'):
        calls.append(phase)
        return {'error': 'transport_failed_status_429'}
    monkeypatch.setattr(compare.Client, 'call', fake_call)
    monkeypatch.setattr(compare.time, 'sleep', sleeps.append)
    client = object.__new__(compare.RateLimitRecoveryClient)
    client.root, client.prompt = tmp_path, 'JSON'
    client.call('qwen/qwen3.8-flash', {})
    assert len(calls) == 3 and sleeps == [20, 40]
    calls.clear(); sleeps.clear()
    monkeypatch.setattr(compare.Client, 'call', lambda *args, **kwargs: {'error': 'transport_failed_status_400'})
    assert client.call('qwen/qwen3.8-flash', {})['error'].endswith('400')
    assert not sleeps

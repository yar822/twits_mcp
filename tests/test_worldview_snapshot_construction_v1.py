"""Offline checks for the snapshot harness; no real transport or usage writes."""
import copy
from pathlib import Path
from types import SimpleNamespace

import pytest

from research.llm_benchmarks import worldview_snapshot_construction_v1 as runner
from research.llm_benchmarks import gold_light_worldview_v2_5_4_20251020 as schema


def test_cutoff_and_minimal_payload():
    rows = [{'source_id': f'marketfeed:{i}', 'publication_time': date, 'text': 'Complete evidence',
             'decision': 'include', 'private_metadata': 'never sent'} for i, date in enumerate([
                 '2025-04-19T23:59:59Z', runner.START, '2025-10-19T23:59:59Z', runner.CUTOFF])]
    chosen = runner.window(rows)
    assert [r['source_id'] for r in chosen] == ['marketfeed:1', 'marketfeed:2']
    assert runner.payload(chosen) == {'include': [
        {'source_id': 1, 'text': 'Complete evidence'}, {'source_id': 2, 'text': 'Complete evidence'}], 'uncertain': []}
    with pytest.raises(ValueError, match='unique'):
        runner.payload(chosen + chosen[:1])


@pytest.fixture
def run(tmp_path, monkeypatch):
    original = runner.load(runner.PROJECT / 'config/active_workflows.json')
    effective = original['instruments']['gold']['workflows']['worldview_creation']['defaults']
    runner.save(tmp_path / 'protocol.json', {'version': runner.VERSION, 'effective_settings': effective,
        'project': str(runner.PROJECT), 'context_window_from_installed_metadata': 1_000_000,
        'shared_rate_runtime_directory': str(runner.PROJECT / 'llm_backend/runtime'),
        'transport': {'max_connect_attempts': 3}})
    worldview = copy.deepcopy(schema.load(schema.BASE / 'accepted.json'))
    worldview['topics'] = worldview['topics'][:1]
    topic = worldview['topics'][0]
    topic.update(subtopics=['Conditional transmission'], evidence_limits='Sparse source evidence.', observed_strength=[])
    ids = topic['evidence_ids']
    schema.validate(worldview, set(ids))
    runner.save(tmp_path / 'inputs/evidence_payload.json', {'include': [{'source_id': i, 'text': 'Original'} for i in ids], 'uncertain': []})
    runner.save(tmp_path / 'inputs/archive_review_pool.json', [{'source_id': 999, 'text': 'Original retrieval example'}])
    runner.save(tmp_path / 'inputs/confirmation_provenance.json', [])
    runner.save(tmp_path / 'inputs/lexical_diagnostic_suite.json',
                runner.load(runner.PROJECT / 'config/worldview_construction/gold_lexical_regression_v3.json'))
    (tmp_path / 'inputs/system_prompt.txt').write_text('Frozen minimal evidence prefix', encoding='utf8')
    (tmp_path / 'inputs/refinement_prompt.txt').write_text('Frozen refinement', encoding='utf8')
    monkeypatch.setattr(runner, 'verify', lambda path: {})
    monkeypatch.setattr(runner, '__file__', str(tmp_path / 'runtime/research/llm_benchmarks/worldview_snapshot_construction_v1.py'))
    from twits_mcp import workflow_settings
    monkeypatch.setattr(workflow_settings, 'mark_run_used', lambda *a, **kw: pytest.fail('Mock must not update real use'))
    # process redirects the copied backend's gate; restore the original module state after the test.
    from llm_backend import rate_limit
    monkeypatch.setattr(rate_limit, 'RUNTIME_DIRECTORY', rate_limit.RUNTIME_DIRECTORY)
    return tmp_path, worldview


def fake_transport(run, worldview, stage, seen):
    def execute(config, messages, **kwargs):
        from research.llm_benchmarks.worldview_budget_execution_v1 import build_body
        from llm_backend import rate_limit
        body = build_body(config, messages)
        assert body['max_tokens'] == 65536
        assert body['reasoning_effort'] == 'max'
        assert kwargs['transport'].max_connect_attempts == 3
        assert rate_limit.RUNTIME_DIRECTORY == runner.PROJECT / 'llm_backend/runtime'
        seen.append(messages)
        raw = worldview if stage == 'construct' else {'worldview': worldview, 'changes': []}
        return SimpleNamespace(request_id='offline_mock', record={'attempt': {'raw': raw}})
    return execute


def test_construct_and_refine_are_frozen_and_resume_is_explicit(run):
    root, worldview = run
    seen = []
    execute = fake_transport(root, worldview, 'construct', seen)
    result = runner.process(root, 'construct', None, execute_fn=execute, record_use=False)
    assert result['schema_valid']
    with pytest.raises(ValueError, match='explicit resume'):
        runner.process(root, 'construct', None, execute_fn=execute, record_use=False)
    assert len(seen) == 1
    runner.save(root / 'outputs/source_review.json', {'draft_sha256': runner.sha(root / 'outputs/draft.json'),
        'source_payload_sha256': runner.sha(root / 'inputs/evidence_payload.json'),
        'draft_checks_sha256': runner.sha(root / 'outputs/draft_checks.json'), 'findings': ['Offline synthetic review']})
    runner.save(root / 'outputs/real_headline_review.json', {
        'draft_sha256': runner.sha(root / 'outputs/draft.json'),
        'archive_scan_sha256': runner.sha(root / 'outputs/draft_archive_scan.json'),
        'causal_evidence_expanded': False, 'examples': [{'source_id': 999, 'text': 'Original retrieval example',
        'matched_topics': [], 'finding': 'Reviewed retrieval nonmatch', 'private_metadata': 'LOCAL ONLY'}]})
    # Ensure the test example's route reflects the frozen matcher.
    real = runner.load(root / 'outputs/real_headline_review.json')
    from research.llm_benchmarks.worldview_inflections_v1 import matches
    real['examples'][0]['matched_topics'] = [t['id'] for t in worldview['topics'] if matches(real['examples'][0]['text'], t['keyword_rules'])]
    runner.save(root / 'outputs/real_headline_review.json', real)
    result = runner.process(root, 'refine', None,
                            execute_fn=fake_transport(root, worldview, 'refine', seen), record_use=False)
    assert result['schema_valid']
    assert seen[0][0] == seen[1][0]
    import json
    user = json.loads(seen[1][1]['content'])
    assert set(user['real_headline_examples'][0]) == {'source_id', 'text', 'matched_topics', 'finding'}
    assert 'LOCAL ONLY' not in seen[1][1]['content']
    # Changed review text is rejected before the executor, even in explicit resume mode.
    real['examples'][0]['text'] = 'Rewritten evidence'
    runner.save(root / 'outputs/real_headline_review.json', real)
    with pytest.raises(ValueError, match='exact, pre-cutoff'):
        runner.process(root, 'refine', None, resume=True,
                        execute_fn=lambda *a, **k: pytest.fail('Must fail before execution'), record_use=False)


def test_frozen_input_tamper_fails_before_snapshot_or_backend(tmp_path):
    runner.save(tmp_path / 'protocol.json', {'version': runner.VERSION})
    runner.save(tmp_path / 'preparation_manifest.json', {'files': {'protocol.json': runner.sha(tmp_path / 'protocol.json')}})
    runner.save(tmp_path / 'protocol.json', {'version': 'changed'})
    with pytest.raises(ValueError, match='Frozen preparation changed'):
        runner.verify(tmp_path)

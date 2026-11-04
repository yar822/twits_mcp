import copy
import json
from types import SimpleNamespace

import pytest

from research.llm_benchmarks import gold_light_worldview_v2_4_1_20251020 as run


def sample():
    w = copy.deepcopy(run.load(run.BASE / 'accepted.json'))
    w['topics'] = w['topics'][:1]
    t = w['topics'][0]
    t.update(subtopics=['Related developments'],
             high_importance_when='Consequential change to the mechanism.',
             medium_importance_when='Meaningful but limited change.',
             low_importance_when='Routine continuation or price-only observation.',
             importance_evidence={'summary': 'Mechanism observed; importance conditions inferred.',
                                  'evidence_ids': [t['evidence_ids'][0]]})
    return w, set(t['evidence_ids'])


def test_new_schema_accepts_without_mutating():
    w, ids = sample()
    before = copy.deepcopy(w)
    assert run.validate(w, ids) is w
    assert w == before


@pytest.mark.parametrize('field', run.IMPORTANCE_FIELDS)
def test_each_band_required(field):
    w, ids = sample()
    del w['topics'][0][field]
    with pytest.raises(ValueError):
        run.validate(w, ids)


@pytest.mark.parametrize('refs', [[99999999], [True], ['123'], [1, 1], [1, 2, 3, 4]])
def test_invalid_evidence_references_rejected(refs):
    w, ids = sample()
    w['topics'][0]['importance_evidence']['evidence_ids'] = refs
    with pytest.raises(ValueError):
        run.validate(w, ids | {1, 2, 3, 4})


def test_empty_guidance_evidence_can_be_reviewed_as_insufficient():
    w, ids = sample()
    w['topics'][0]['importance_evidence'] = {
        'summary': 'Insufficient direct evidence; conditions are inferred.', 'evidence_ids': []}
    assert run.validate(w, ids)


@pytest.mark.parametrize('change', ['old_schema', 'extra_basis', 'numeric_topic_id',
                                   'duplicate_topic', 'nested_subtopic', 'unknown_topic_evidence'])
def test_schema_and_identity_boundaries(change):
    w, ids = sample()
    t = w['topics'][0]
    if change == 'old_schema':
        t['potentially_strong_when'] = 'Old schema must not be silently accepted.'
    elif change == 'extra_basis':
        t['importance_evidence']['strong_basis'] = 'observed'
    elif change == 'numeric_topic_id':
        t['id'] = 1
    elif change == 'duplicate_topic':
        w['topics'].append(copy.deepcopy(t))
    elif change == 'nested_subtopic':
        t['subtopics'] = [{'name': 'Nested card'}]
    else:
        t['evidence_ids'] = [99999999]
    with pytest.raises(ValueError):
        run.validate(w, ids)


def test_report_exposes_medium_and_evidence_limits():
    w, _ = sample()
    report = run.render_report(w)
    for label in ('**High importance:**', '**Medium importance:**', '**Low importance:**',
                  '**Evidence / limitations:**'):
        assert label in report
    assert 'source supplies event facts' in report
    assert w['topics'][0]['medium_importance_when'] in report
    assert 'Potentially strong' not in report


def test_prepare_freezes_same_sources_and_minimal_payload(tmp_path, monkeypatch):
    monkeypatch.setattr(run, 'ROOT', tmp_path / 'prepared')
    monkeypatch.setattr(run, 'context_config', lambda: {'context_window': 1_000_000})
    run.prepare()
    protocol, values = run.verified()
    payload = run.load(run.ROOT / 'evidence_payload.json')
    assert protocol['sources'] == 266
    assert protocol['counts'] == {'include': 205, 'uncertain': 61}
    assert payload == run.old.payload(values)
    assert all(set(row) == {'source_id', 'text'} and type(row['source_id']) is int
               for collection in payload.values() for row in collection)
    system = (run.ROOT / 'system_prompt.txt').read_text(encoding='utf-8')
    assert 'Future headlines need not name the asset' in system
    assert protocol['no_parent_worldview_sent']
    assert protocol['later_headlines_not_sent']
    assert run.sha(run.ROOT / 'frozen_runner.py') == run.sha(run.__file__)


def test_refinement_uses_same_prefix_and_schema(tmp_path, monkeypatch):
    w, ids = sample()
    monkeypatch.setattr(run, 'ROOT', tmp_path)
    values = [{'source_id': f'marketfeed:{i}'} for i in ids]
    protocol = {'version': 'light-worldview-v2.4.1', 'evidence_payload_sha256': 'frozen',
                'context_preflight': {'context_window': 1_000_000}}
    monkeypatch.setattr(run, 'verified', lambda: (protocol, values))
    run.save(tmp_path / 'protocol.json', protocol)
    run.save(tmp_path / 'draft.json', w)
    run.save(tmp_path / 'source_review.json', {
        'draft_sha256': run.sha(tmp_path / 'draft.json'),
        'source_payload_sha256': 'frozen', 'findings': ['Only pre-cutoff findings.']})
    (tmp_path / 'system_prompt.txt').write_text('Identical stable evidence prefix', encoding='utf-8')
    (tmp_path / 'refinement_prompt.txt').write_text('Refine with conditional mechanisms', encoding='utf-8')
    observed = []

    def fake_execute(config, messages, **kwargs):
        observed.append(messages)
        assert config.reasoning_effort == 'max'
        assert config.max_output_tokens == 32768
        return SimpleNamespace(record={'attempt': {'raw': {'worldview': w, 'changes': []}}},
                               request_id='mocked-no-network')

    monkeypatch.setattr(run, 'execute', fake_execute)
    monkeypatch.setattr(run, 'preview', lambda w, name: {})
    run.run('refine')
    assert observed[0][0]['content'] == 'Identical stable evidence prefix'
    assert json.loads(observed[0][1]['content'])['draft'] == w
    assert run.load(tmp_path / 'refined.json') == w


def test_refinement_rejects_review_for_another_payload(tmp_path, monkeypatch):
    monkeypatch.setattr(run, 'ROOT', tmp_path)
    monkeypatch.setattr(run, 'verified', lambda: ({'evidence_payload_sha256': 'current'}, []))
    run.save(tmp_path / 'draft.json', {})
    run.save(tmp_path / 'source_review.json', {
        'draft_sha256': run.sha(tmp_path / 'draft.json'), 'source_payload_sha256': 'other'})
    monkeypatch.setattr(run, 'execute', lambda *a, **k: pytest.fail('Must reject before a request'))
    with pytest.raises(AssertionError):
        run.run('refine')

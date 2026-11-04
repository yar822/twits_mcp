import copy
import json
from types import SimpleNamespace

import pytest

from research.llm_benchmarks import gold_light_worldview_v2_5_4_20251020 as run


def sample():
    w = copy.deepcopy(run.load(run.BASE / 'accepted.json'))
    w['topics'] = w['topics'][:1]
    t = w['topics'][0]
    t.update(subtopics=['Conditional transmission'], evidence_limits='Sparse attributed evidence, not calibrated returns.')
    t['observed_strength']=[{'event':'Synthetic catalyst','reported_response':'Gold futures rose over3%;window unspecified','limits':'Synthetic fixture,not causal evidence','evidence_ids':[t['evidence_ids'][0]]}]
    return w, set(t['evidence_ids'])


def test_mechanism_schema_without_mutation():
    w, ids = sample()
    before = copy.deepcopy(w)
    assert run.validate(w, ids) is w
    assert w == before


@pytest.mark.parametrize('bad', ['high_importance_when', 'medium_importance_when',
                                'low_importance_when', 'importance_evidence', 'strength_evidence'])
def test_legacy_grading_fields_rejected(bad):
    w, ids = sample()
    w['topics'][0][bad] = 'Legacy grading or evidence field'
    with pytest.raises(ValueError):
        run.validate(w, ids)


@pytest.mark.parametrize('change', ['missing_limits', 'empty_limits', 'numeric_topic',
                                   'unknown_evidence', 'bool_evidence', 'duplicate_topic', 'nested_subtopic'])
def test_schema_identity_boundaries(change):
    w, ids = sample()
    t = w['topics'][0]
    if change == 'missing_limits':
        del t['evidence_limits']
    elif change == 'empty_limits':
        t['evidence_limits'] = ''
    elif change == 'numeric_topic':
        t['id'] = 1
    elif change == 'unknown_evidence':
        t['evidence_ids'] = [999999999]
    elif change == 'bool_evidence':
        t['evidence_ids'] = [True]
    elif change == 'duplicate_topic':
        w['topics'].append(copy.deepcopy(t))
    else:
        t['subtopics'] = [{'name': 'nested'}]
    with pytest.raises(ValueError):
        run.validate(w, ids)


def test_soft_word_target_does_not_destroy_necessary_mechanism():
    w, ids = sample()
    w['topics'][0]['mechanism'] = 'Conditional causal detail ' * 100
    assert run.validate(w, ids)


def test_projection_excludes_grading_keywords_ids_and_audit_metadata():
    w, _ = sample()
    ref = run.reference_payload(w)
    assert set(ref['topics'][0]) == set(run.REFERENCE_FIELDS)
    for key in ('id', 'keyword_rules', 'evidence_ids', 'high_importance_when'):
        assert key not in ref['topics'][0]
    report = run.render_report(w)
    assert w['topics'][0]['mechanism'] in report
    assert '**Evidence limits:**' in report
    assert '**High importance:**' not in report


def test_prepare_same_window_and_minimal_source_input(tmp_path, monkeypatch):
    monkeypatch.setattr(run, 'ROOT', tmp_path / 'prepared')
    monkeypatch.setattr(run, 'context_config', lambda: {'context_window': 1_000_000})
    monkeypatch.setattr(run.real,'archive',lambda path:[])
    run.prepare()
    p, values = run.verified()
    payload = run.load(run.ROOT / 'evidence_payload.json')
    assert payload == run.old.payload(values)
    assert p['counts'] == {'include': 205, 'uncertain': 61}
    assert p['sources'] == 266
    assert p['schema'] == 'light-worldview-v2.5.4'
    assert p['no_parent_worldview_sent'] and p['later_headlines_not_sent']
    assert all(set(row) == {'source_id', 'text'} and type(row['source_id']) is int
               for group in payload.values() for row in group)
    assert '{{asset_name}}' not in (run.ROOT / 'system_prompt.txt').read_text(encoding='utf-8')


def test_refinement_preserves_prefix_and_max_settings(tmp_path, monkeypatch):
    w, ids = sample()
    monkeypatch.setattr(run, 'ROOT', tmp_path)
    protocol = {'version': 'light-worldview-v2.5.4', 'evidence_payload_sha256': 'frozen',
                'context_preflight': {'context_window': 1_000_000}}
    monkeypatch.setattr(run, 'verified', lambda: (protocol, [{'source_id': f'marketfeed:{i}'} for i in ids]))
    run.save(tmp_path / 'protocol.json', protocol)
    run.save(tmp_path / 'draft.json', w)
    suite=run.load(run.PROMPTS/'gold_lexical_regression_v3.json')
    run.save(tmp_path/'lexical_diagnostic_suite.json',suite)
    report=run.checks.evaluate(w,ids,suite,run.validate)
    report.update(worldview_sha256=run.sha(tmp_path/'draft.json'),suite_sha256=run.sha(tmp_path/'lexical_diagnostic_suite.json'))
    run.save(tmp_path/'draft_checks.json',report)
    run.save(tmp_path / 'source_review.json', {'draft_sha256': run.sha(tmp_path / 'draft.json'),
        'source_payload_sha256': 'frozen','draft_checks_sha256':run.sha(tmp_path/'draft_checks.json'),
        'findings': ['Source-bounded review.']})
    (tmp_path / 'system_prompt.txt').write_text('Stable historical prefix', encoding='utf-8')
    run.save(tmp_path/'draft_preview_limits.json',{'partial':False,'skipped_rules':[]})
    (tmp_path / 'refinement_prompt.txt').write_text('Preserve the causal chain', encoding='utf-8')

    run.save(tmp_path/'draft_archive_scan.json',{})
    run.save(tmp_path/'confirmation_provenance.json',[])
    run.save(tmp_path/'real_headline_review.json',{'draft_sha256':run.sha(tmp_path/'draft.json'),'archive_scan_sha256':run.sha(tmp_path/'draft_archive_scan.json'),'causal_evidence_expanded':False,'examples':[{'source_id':123,'text':'Example','matched_topics':[],'finding':'Reviewed nonmatch','publication_time':'local only'}]})
    monkeypatch.setattr(run.real,'archive',lambda path:[{'source_id':123,'text':'Example'}])

    def fake_execute(config, messages, **kwargs):
        assert config.reasoning_effort == 'max' and config.max_output_tokens == 65536
        assert messages[0]['content'] == 'Stable historical prefix'
        assert json.loads(messages[1]['content'])['draft'] == w
        body=json.loads(messages[1]['content'])
        assert 'offline_check_findings' in body
        assert set(body['real_headline_examples'][0])=={'source_id','text','matched_topics','finding'}
        for case in suite['panels']['confirmation']:
            assert case['text'] not in messages[1]['content']
        return SimpleNamespace(record={'attempt': {'raw': {'worldview': w, 'changes': []}}}, request_id='mock-only')

    monkeypatch.setattr(run, 'execute', fake_execute)
    monkeypatch.setattr(run, 'preview', lambda w, name: {})
    run.run('refine')
    assert run.load(tmp_path / 'refined.json') == w


def test_refinement_rejects_other_source_review_before_call(tmp_path, monkeypatch):
    monkeypatch.setattr(run, 'ROOT', tmp_path)
    monkeypatch.setattr(run, 'verified', lambda: ({'evidence_payload_sha256': 'correct'}, []))
    run.save(tmp_path / 'draft.json', {})
    run.save(tmp_path/'draft_checks.json',{})
    run.save(tmp_path / 'source_review.json', {'draft_sha256': run.sha(tmp_path / 'draft.json'),
                                             'source_payload_sha256': 'other'})
    monkeypatch.setattr(run, 'execute', lambda *a, **k: pytest.fail('No request should be made'))
    with pytest.raises(AssertionError):
        run.run('refine')


def test_complete_bad_nesting_preserved_for_planned_refinement(tmp_path, monkeypatch):
    w, ids = sample()
    w['topics'][0]['keyword_rules'] = [['Fed', 'rate cut']]
    monkeypatch.setattr(run, 'ROOT', tmp_path)
    protocol = {'version': 'light-worldview-v2.5.4', 'evidence_payload_sha256': 'frozen',
                'context_preflight': {'context_window': 1_000_000}}
    monkeypatch.setattr(run, 'verified', lambda: (protocol, [{'source_id': f'marketfeed:{i}'} for i in ids]))
    run.save(tmp_path / 'protocol.json', protocol)
    run.save(tmp_path / 'lexical_diagnostic_suite.json', run.load(run.PROMPTS/'gold_lexical_regression_v3.json'))
    (tmp_path / 'system_prompt.txt').write_text('Stable prefix', encoding='utf-8')
    calls=[]

    def fake_execute(*args, **kwargs):
        calls.append(1)
        return SimpleNamespace(record={'attempt': {'raw': w}}, request_id='mock-only')

    monkeypatch.setattr(run, 'execute', fake_execute)
    monkeypatch.setattr(run, 'preview', lambda *a: {'partial':True})
    run.run('construct')
    assert calls == [1]
    assert run.load(tmp_path/'draft.json') == w
    assert run.sha(tmp_path/'draft.json') == run.sha(tmp_path/'construct_raw.json')
    report=run.load(tmp_path/'draft_checks.json')
    assert not report['schema_valid']
    assert report['panels']['refinement']['not_run'] == 24
    assert not (tmp_path/'accepted.json').exists()

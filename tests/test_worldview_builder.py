import copy
import json
import io
from pathlib import Path
import sqlite3

import pytest

from twits_mcp import worldview_builder as w


PROFILE = Path('config/worldview_construction/mx.json')


def row(ident, text, when='2026-10-01T12:00:00Z'):
    return {'id': 'markettwits:' + str(ident), 'publication_time': when, 'text': text,
            'channel': 'markettwits', 'headline_id': str(ident), 'permalink': 'link'}


def valid_raw(packet):
    ident = packet['evidence'][0]['id']
    return {'asset': 'MX1!', 'cutoff_exclusive_utc': packet['cutoff_exclusive_utc'], 'summary': 'Opening hypothesis',
            'drivers': [{'id': 'rates', 'name': 'Rates', 'mechanism': 'Discount rate', 'prominence': 'active',
                         'state': 'contested', 'linkage': 'reported_attribution', 'why_now': 'Dated report',
                         'evidence_ids': [ident], 'high_positive_patterns': [{'text': 'Material new easing', 'basis': 'hypothesis', 'evidence_ids': [ident]}],
                         'high_negative_patterns': [], 'market_reaction_patterns': [], 'keywords': ['CBR'],
                         'insufficient_for_high': ['Routine remarks'], 'uncertainty': 'Reported attribution, not verified causality'}],
            'regime_changes': [], 'uncertainties': []}


def fixture_root(tmp_path, max_evidence=None):
    db = tmp_path / 'messages.sqlite3'
    with sqlite3.connect(db) as c:
        c.execute('create table messages(message_id,message_datetime,message,channel_id)')
        c.executemany('insert into messages values(?,?,?,?)', [
            (1, '2026-04-11T23:59:59Z', 'IMOEX rises after rate cut', -1001203560567),
            (2, '2026-04-12T00:00:00Z', 'IMOEX rises after CBR cuts rate', -1001203560567),
            (3, '2026-10-11T23:59:59Z', 'Russia imposes new oil sanctions', -1001263412188),
            (4, '2026-10-12T00:00:00Z', 'IMOEX rises after new peace talks', -1001203560567),
            (5, '2026-10-10T00:00:00Z', 'IMOEX rises after sanctions', 999),
        ])
    root = tmp_path / 'output'
    profile_path = PROFILE
    if max_evidence is not None:
        folder = tmp_path / 'profile'
        folder.mkdir()
        profile = w.load(PROFILE)
        profile['max_evidence'] = max_evidence
        profile_path = folder / 'mx.json'
        w.save(profile_path, profile)
        for name in ('generic.txt', 'asset_mx.txt'):
            (folder / name).write_text((PROFILE.parent / name).read_text(encoding='utf8'), encoding='utf8')
    w.prepare(root, profile_path, db, '2026-10-12T03:00:00+03:00')
    return root


def test_preparation_is_read_only_utc_and_strictly_before_cutoff(tmp_path):
    root = fixture_root(tmp_path)
    packet = w.verified_packet(root)
    assert packet['cutoff_exclusive_utc'] == '2026-10-12T00:00:00Z'
    assert {r['id'] for r in packet['evidence']} == {'markettwits:2', 'marketfeed:3'}
    with sqlite3.connect(tmp_path / 'messages.sqlite3') as c:
        assert c.execute('select count(*) from messages').fetchone()[0] == 5


def test_copies_do_not_merge_changed_numbers_negations_or_later_incidents():
    rows = [row(1, 'IMOEX rises 2% after rate cut'), row(2, 'IMOEX rises 2% after rate cut https://example.com'),
            row(3, 'IMOEX rises 3% after rate cut'), row(4, 'IMOEX does not rise 2% after rate cut'),
            row(5, 'IMOEX rises 2% after rate cut', '2026-10-02T12:00:00Z')]
    result, _ = w.candidates(rows, w.load(PROFILE))
    assert result[1]['duplicate_of'] == result[0]['id']
    assert all(r['selection_status'] == 'eligible' for r in [result[0], *result[2:]])


def test_recap_calendar_and_satire_remain_audited_but_not_model_evidence():
    rows = [row(1, 'Market News Digest: Russia sanctions and IMOEX'),
            row(2, 'КАЛЕНДАРЬ НА СЕГОДНЯ: IMOEX и ставка ЦБ'),
            row(3, 'IMOEX rises after Канье cancels concert')]
    result, _ = w.candidates(rows, w.load(PROFILE))
    assert all(r['selection_status'] != 'eligible' for r in result)
    assert w.select(result, w.load(PROFILE)) == []


def test_excerpt_is_verbatim_and_prefers_russian_economic_passage():
    text = 'Unrelated global summary.\n\n' + 'Some unrelated words. ' * 40 + '\n\nRussia raises rate as inflation rises and IMOEX falls.'
    span = w.excerpts(text, w.load(PROFILE))
    assert span['text'] == text[span['start']:span['end']]
    assert 'Russia raises' in span['text']
    assert span['excerpted']


def test_broadcaster_rts_and_exchange_company_are_not_direct_index_matches():
    p = w.regex(w.load(PROFILE)['index_pattern'])
    assert not p.search('SNB chairman speaks to RTS broadcaster')
    assert not p.search('MOEX launches crypto futures')
    assert p.search('Индекс Мосбиржи падает')


def test_packet_tampering_rejected_before_model_call(tmp_path):
    root = fixture_root(tmp_path)
    packet = w.load(root / 'evidence_packet.json')
    packet['evidence'][0]['text'] += ' invented detail'
    w.save(root / 'evidence_packet.json', packet)
    with pytest.raises(ValueError, match='changed'):
        w.verified_packet(root)


def test_unknown_or_future_references_fail_and_missing_basis_needs_local_review(tmp_path):
    packet = w.verified_packet(fixture_root(tmp_path))
    raw = valid_raw(packet)
    bad = copy.deepcopy(raw)
    bad['drivers'][0]['evidence_ids'] = ['unknown:999']
    with pytest.raises(ValueError, match='evidence IDs'):
        w.validate(bad, packet)
    future = copy.deepcopy(packet)
    future['evidence'][0]['utc'] = packet['cutoff_exclusive_utc']
    with pytest.raises(ValueError, match='outside'):
        w.validate(raw, future)
    del raw['drivers'][0]['high_positive_patterns'][0]['basis']
    result, warnings = w.validate(raw, packet)
    assert warnings and result['drivers'][0]['high_positive_patterns'][0]['basis'] == 'unspecified_requires_review'


def test_started_request_is_not_resent_and_global_revision_limit_is_enforced(tmp_path, monkeypatch):
    root = fixture_root(tmp_path)
    started = {'state': 'started', 'usage': {'cost': .1, 'cost_basis': 'unknown_charge_reserve'}}
    w.save(root / 'attempt_01.json', started)
    monkeypatch.setattr(w.urllib.request, 'urlopen', lambda *a, **k: pytest.fail('Unexpected network call'))
    assert w.request(root, Path('unused-key')) == started
    w.save(root / 'attempt_02.json', started)
    w.save(root / 'attempt_03.json', started)
    with pytest.raises(ValueError, match='exhausted'):
        w.request(root, Path('unused-key'), Path('unused-feedback'))


def test_accept_requires_semantic_review_bound_to_latest_attempt(tmp_path):
    root = fixture_root(tmp_path)
    packet = w.verified_packet(root)
    attempt = {'validated_result': valid_raw(packet), 'body': {'model': 'test-model'},
               'usage': {'cost': .01, 'cost_basis': 'reported'}}
    w.save(root / 'attempt_01.json', attempt)
    review = {'source_attempt_hash': 'stale', 'decision': 'accept', 'checks': {'source_review': True}, 'blocking_issues': []}
    w.save(root / 'review.json', review)
    with pytest.raises(ValueError, match='bind'):
        w.accept(root, root / 'review.json')
    review['source_attempt_hash'] = w.digest(attempt)
    review['checks'] = dict.fromkeys(w.REVIEW_CHECKS, True)
    w.save(root / 'review.json', review)
    result = w.accept(root, root / 'review.json')
    assert result['status'] == 'accepted'
    assert result['model_requests'] == 1
    assert not result['headline_classification_run']
    assert (root / 'topic_cards.json').exists()


def test_request_disables_thinking_and_refines_with_audited_supplement(tmp_path, monkeypatch):
    root = fixture_root(tmp_path, max_evidence=1)
    initial_packet = w.verified_packet(root)
    assert len(initial_packet['evidence']) == 1
    key_file = tmp_path / 'mock-key'
    key_file.write_text('mock-private-key', encoding='utf8')
    calls = []

    def response(req, **kwargs):
        body = json.loads(req.data)
        calls.append(body)
        packet = json.loads(body['messages'][1]['content'])['evidence_packet']
        raw = valid_raw(packet)
        ident = packet['evidence'][-1]['id']
        raw['drivers'][0]['evidence_ids'] = [ident]
        raw['drivers'][0]['high_positive_patterns'][0]['evidence_ids'] = [ident]
        return io.StringIO(json.dumps({'provider': 'Baidu', 'usage': {'cost': .01},
            'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(raw)}}]}))

    monkeypatch.setattr(w.urllib.request, 'urlopen', response)
    first = w.request(root, key_file)
    assert first['state'] == 'draft_needs_source_review'
    assert calls[0]['reasoning'] == {'enabled': False}
    assert calls[0]['provider']['allow_fallbacks'] is False
    audit = [json.loads(line) for line in (root / 'candidate_audit.jsonl').read_text(encoding='utf8').splitlines()]
    supplement = next(r for r in audit if r['id'] == 'marketfeed:3')
    feedback = {'source_attempt_hash': w.digest(first), 'issues': ['Need the omitted policy example'],
                'additional_evidence': [{'id': supplement['id'], 'source_hash': w.digest(supplement), 'reason': 'Coverage audit'}]}
    w.save(root / 'feedback.json', feedback)
    second = w.request(root, key_file, root / 'feedback.json')
    assert len(second['supplementary_sources']) == 1
    assert w.verified_packet(root) == initial_packet
    assert w.request(root, key_file) == second
    assert len(calls) == 2
    review = {'source_attempt_hash': w.digest(second), 'decision': 'accept',
              'checks': dict.fromkeys(w.REVIEW_CHECKS, True), 'blocking_issues': []}
    w.save(root / 'review.json', review)
    summary = w.accept(root, root / 'review.json')
    assert summary['final_evidence_records'] == 2
    assert 'marketfeed:3' in w.load(root / 'worldview.json')['evidence']
    assert len(calls) == 2  # Acceptance is entirely offline.


def test_changed_candidate_audit_blocks_supplementation(tmp_path):
    root = fixture_root(tmp_path)
    path = root / 'candidate_audit.jsonl'
    original = json.loads(path.read_text(encoding='utf8').splitlines()[0])
    feedback = {'additional_evidence': [{'id': original['id'], 'source_hash': w.digest(original), 'reason': 'Coverage'}]}
    path.write_text(path.read_text(encoding='utf8') + '\n', encoding='utf8')
    with pytest.raises(ValueError, match='audit changed'):
        w.review_packet(root, feedback)


def test_source_review_correction_preserves_model_reply_and_requires_grounding(tmp_path):
    root = fixture_root(tmp_path)
    packet = w.verified_packet(root)
    raw = valid_raw(packet)
    original = copy.deepcopy(raw)
    correction = {'path': ['drivers', 0, 'uncertainty'], 'before_hash': w.digest(raw['drivers'][0]['uncertainty']),
                  'replacement': 'A forecast is not an observed decision.', 'evidence_ids': [packet['evidence'][0]['id']],
                  'reason': 'The source is conditional.'}
    reviewed = w.source_review_corrections(raw, [correction], packet)
    assert raw == original
    assert reviewed['drivers'][0]['uncertainty'] != raw['drivers'][0]['uncertainty']
    bad = {**correction, 'evidence_ids': ['invented:999']}
    with pytest.raises(ValueError, match='supplied evidence'):
        w.source_review_corrections(raw, [bad], packet)
    with pytest.raises(ValueError, match='exact original'):
        w.source_review_corrections(raw, [{**correction, 'before_hash': 'stale'}], packet)


def test_source_review_cannot_change_identity_dates_or_evidence_references(tmp_path):
    packet = w.verified_packet(fixture_root(tmp_path))
    raw = valid_raw(packet)
    for path in (['asset'], ['cutoff_exclusive_utc'], ['drivers', 0, 'id'], ['drivers', 0, 'evidence_ids']):
        with pytest.raises(ValueError, match='allowed text path'):
            w.source_review_corrections(raw, [{'path': path, 'reason': 'test', 'evidence_ids': [packet['evidence'][0]['id']],
                                                'replacement': 'changed', 'before_hash': 'unused'}], packet)


def test_si_reference_scope_and_recent_reserve():
    profile = w.load(Path('config/worldview_construction/si.json'))
    direct = w.regex(profile['index_pattern'])
    assert direct.search('SI1! rises after FX purchases')
    assert direct.search('Рубль укрепляется из-за продаж валюты')
    assert not direct.search('Дивиденд составит 4.6 рубля на акцию')
    rows = [row(1, '#RUB Цифровой рубль: ЦБ расширяет доступ'),
            row(2, 'USD/RUB rises after FX purchases', '2026-04-15T12:00:00Z'),
            row(3, 'USD/RUB rises after FX purchases 2', '2026-10-08T12:00:00Z')]
    result, _ = w.candidates(rows, profile)
    assert result[0]['selection_status'] == 'explicit_non_target_context'
    assert result[1]['role'] == 'asset_reference'
    profile.update(index_quota=1, context_quota=0, exploration_quota=0, recent_reference_quota=1)
    selected = w.select(result, profile)
    assert [r['id'] for r in selected] == ['markettwits:3']


def test_review_can_correct_source_bound_exclusion_without_changing_source_ids(tmp_path):
    packet = w.verified_packet(fixture_root(tmp_path))
    raw = valid_raw(packet)
    previous = raw['drivers'][0]['insufficient_for_high'][0]
    correction = {'path': ['drivers', 0, 'insufficient_for_high', 0],
                  'before_hash': w.digest(previous),
                  'replacement': 'Routine remarks without a concrete material policy surprise',
                  'evidence_ids': [packet['evidence'][0]['id']],
                  'reason': 'An announced rate decision can matter before implementation.'}
    result = w.source_review_corrections(raw, [correction], packet)
    assert result['drivers'][0]['insufficient_for_high'][0] == correction['replacement']
    assert raw['drivers'][0]['insufficient_for_high'][0] == previous
    assert result['drivers'][0]['evidence_ids'] == raw['drivers'][0]['evidence_ids']


def test_btc_profile_uses_only_marketfeed_and_distinguishes_crypto_context():
    profile = w.load(Path('config/worldview_construction/btc.json'))
    assert profile['channels'] == {'-1001263412188': 'marketfeed'}
    target = w.regex(profile['index_pattern'])
    assert target.search('Bitcoin rises after ETF inflows')
    assert target.search('$BTC falls after Fed hike')
    assert not target.search('BitcoinCash gains and mining shares rise')
    rows = [row(1, 'CRYPTO UPDATE: #BITCOIN 80000 +0.5%'),
            row(2, 'Bitcoin rises after ETF inflows'),
            row(3, 'Crypto stablecoin withdrawal freeze announced')]
    result, _ = w.candidates(rows, profile)
    assert result[0]['selection_status'] == 'publication_or_advertisement'
    assert result[1]['role'] == 'asset_reference'
    assert result[2]['role'] == 'crypto_macro_context'


def test_preparation_profile_excludes_other_cached_channels(tmp_path):
    db = tmp_path / 'cache.sqlite3'
    with sqlite3.connect(db) as c:
        c.execute('create table messages(message_id,message_datetime,message,channel_id)')
        c.executemany('insert into messages values(?,?,?,?)', [
            (1, '2026-10-01T12:00:00Z', 'Bitcoin rises after ETF inflows', -1001263412188),
            (2, '2026-10-01T12:00:01Z', 'Bitcoin rises after ETF inflows', -1001203560567)])
    root = tmp_path / 'btc'
    summary = w.prepare(root, Path('config/worldview_construction/btc.json'), db, '2026-10-12T00:00:00Z')
    assert summary['cached_period_rows'] == 1
    assert summary['selected_channels'] == {'marketfeed': 1}
    assert [e['id'] for e in w.verified_packet(root)['evidence']] == ['marketfeed:1']


def test_gold_profile_marketfeed_only_and_non_gold_context_excluded():
    profile = w.load(Path('config/worldview_construction/gold.json'))
    assert profile['asset'] == 'GD'
    assert profile['channels'] == {'-1001263412188': 'marketfeed'}
    target = w.regex(profile['index_pattern'])
    assert target.search('XAUUSD rises after yields fall')
    assert not target.search('Goldman Sachs raises oil forecast')
    rows = [row(1, 'Gold rises after Treasury yields fall'),
            row(2, 'AI agents pay using a virtual gold card'),
            row(3, 'WEEKEND MARKETS UPDATE: #GOLD 4200 +0.5%'),
            row(4, 'China gold reserves rise in fine troy ounces')]
    result, _ = w.candidates(rows, profile)
    assert result[0]['selection_status'] == 'eligible'
    assert result[1]['selection_status'] == 'explicit_non_target_context'
    assert result[2]['selection_status'] == 'publication_or_advertisement'
    assert result[3]['selection_status'] == 'eligible'

import sqlite3

from research.llm_benchmarks import gold_light_v2_4_1_assessment as audit
from research.llm_benchmarks import gold_light_worldview_v2_4_1_20251020 as run


def test_baseline_quality_has_no_three_band_claim():
    result = audit.quality(run.load(audit.BASELINE / 'accepted.json'))
    assert result['topic_count'] == 5
    assert not any(t['three_importance_bands'] for t in result['topics'])


def test_full_flow_counts_each_topic_once_and_enforces_window(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(audit, 'ROOT', tmp_path / 'output')
    audit.ROOT.mkdir()
    (tmp_path / 'data').mkdir()
    con = sqlite3.connect(tmp_path / 'data/market_twits.sqlite3')
    con.execute('CREATE TABLE messages(message_id INTEGER, message_datetime TEXT, message TEXT, channel_id INTEGER)')
    con.executemany('INSERT INTO messages VALUES(?,?,?,?)', [
        (1, '2025-05-01T00:00:00Z', 'Fed changes rates', -1001263412188),
        (2, '2025-05-02T00:00:00Z', 'Sports update', -1001263412188),
        (3, '2025-10-20T00:00:00Z', 'Fed changes rates', -1001263412188),
        (4, '2025-05-01T00:00:00Z', 'Fed changes rates', 1)])
    con.commit()
    con.close()
    w = {'topics': [{'id': 'monetary', 'keyword_rules': [[['Fed'], ['rates']], [['changes'], ['rates']]]}]}
    run.save(audit.ROOT / 'draft.json', w)
    result = audit.full_flow(w, 'draft')
    assert result['raw_messages'] == 2
    assert result['matched_unique'] == 1
    assert result['per_topic'] == {'monetary': 1}
    assert result['new_llm_calls'] == 0

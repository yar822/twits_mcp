import json

from twits_mcp.gold_story_metadata import FIELDS, validate
from twits_mcp.gold_story_search import recipe, recover_metadata


def test_known_recipe_can_recover_paraphrase_without_loosening_policy_scope():
    name, groups = recipe({}, 'Trump officially ends all trade negotiations with Canada')
    assert name == 'canada_trade_talks'
    assert groups == [
        ['canada', 'canadian'], ['trade talks', 'trade negotiations'],
        ['end', 'ending', 'ends', 'ended', 'terminates', 'terminate', 'terminated', 'called off']]


def test_local_recovery_keeps_only_exact_source_evidence(tmp_path):
    source = dict(source_id=1, text='Bank of America reports Gold is the most crowded trade')
    record = dict.fromkeys(FIELDS)
    record.update(source_id=1, event_type='survey', claim_status='reported',
                  actor='BANK OF AMERICA', asset='Gold', measure='most crowded trade',
                  period='September', quote='Gold is the most crowded trade')
    path = tmp_path / 'attempts/1/requests/example/result.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(dict(attempt=dict(
        http_status=200, completion_confirmed=True, raw={'results': [record]}))), encoding='utf8')
    valid = {}
    audit = recover_metadata(tmp_path, valid, [source])
    assert validate({'results': list(valid.values())}, [source]) == valid
    assert valid[1]['actor'] == 'Bank of America'
    assert valid[1]['period'] is None and audit[1]['dropped_unsupported_fields'] == ['period']

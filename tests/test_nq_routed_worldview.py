from twits_mcp.nq_routed_worldview import tape_only, compatible
from twits_mcp.nq_worldview_pilot import MODEL


def test_pure_tape_rule_does_not_remove_causal_or_multiline_news():
    assert tape_only('NASDAQ 100 FALLS 1% TO SESSION LOW ...')
    assert tape_only('*NASDAQ 100 INDEX EXTENDS DECLINE TO 2% ...')
    assert not tape_only('NASDAQ FALLS 1% AFTER CPI SURPRISE ...')
    assert not tape_only('NASDAQ 100 FALLS 1%\nCOREWEAVE CDS HITS RECORD')
    assert not tape_only('OIL PIPELINE CLOSED')


def test_only_current_valid_judgments_are_compatible():
    row={'model':MODEL,'prompt_version':'nq-worldview-pilot-v2','strength':'high'}
    assert compatible(row)
    assert not compatible(row,False)
    assert not compatible({**row,'strength':'pending'})
    assert not compatible({**row,'prompt_version':'nq-worldview-pilot-v1'})
    assert not compatible({**row,'model':'some-other-model'})

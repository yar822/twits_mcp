import json
from pathlib import Path

import pytest

from twits_mcp import workflow_settings as settings
from worldview_create import background_two_source_v1 as pipeline
from worldview_create import evidence_selection as selection
from worldview_create.evidence_candidates_universal_v11 import stratum
from worldview_create.evidence_selection_universal_v1 import render

ROOT=Path(__file__).resolve().parents[1]
CONFIG=ROOT/'config/workflow_configurations/mx_background_response_only_v2.json'


@pytest.mark.parametrize('text,expected',[
    ('IMOEX accelerated gains after the ministry statement','named_index'),
    ('Российские акции растут из-за сообщения о встрече','russian_equities'),
    ('#акции #россия рынок РФ снизился на новости','equity_tagged_market_context'),
    ('Russia central bank cuts rates by 200 basis points','outside_retrieval'),
    ('Putin discusses sanctions, oil and Ukraine','outside_retrieval'),
    ('Иностранные криптобиржи выходят на рынок РФ','outside_retrieval'),
    ('MOEX reports company earnings','outside_retrieval'),
    ('Мосбиржа приостановила торги без сообщения об индексе','outside_retrieval'),
    ('IMOEX +2%','named_index'), # No economic gate before model judgment.
])
def test_direct_only_candidate_contract(text,expected):
    for source in ['markettwits','marketfeed']:
        profile=settings.read(ROOT/f'config/worldview_construction/mx_background_candidates_v2_{source}.json')
        assert stratum(text,profile)==expected


def test_source_projection_keeps_policies_and_one_prompt():
    config=settings.read(CONFIG);before=json.dumps(config,sort_keys=True)
    projected={source:pipeline.child_configuration(config,source) for source in ['marketfeed','markettwits']}
    assert projected['markettwits']['resources']['message_loader']['path']=='src/twits_mcp/message_loader_v2.py'
    assert projected['marketfeed']['resources']['message_loader']['path']=='src/twits_mcp/message_loader.py'
    for cfg in projected.values():
        assert set(cfg['instruments'])=={'mx'}
        assert cfg['instruments']['mx']['workflows']['asset_background']['defaults']['model']=='GLM-5.3'
        assert cfg['instruments']['mx']['workflows']['asset_background']['defaults']['reasoning']=='low'
    assert projected['marketfeed']['resources']['background_selection_prompt']==projected['markettwits']['resources']['background_selection_prompt']
    assert json.dumps(config,sort_keys=True)==before
    asset=settings.read(ROOT/'config/worldview_construction/mx_background_asset_v2_response_only.json')
    template=(ROOT/'config/worldview_construction/background_explained_response_v1.txt').read_text(encoding='utf8')
    text=render(template,asset,'MX1!')
    assert 'exactly one admission rule' in text
    assert 'observed_response:' in text and 'material_development' not in text
    assert 'Sources with no actual target response are excluded' in text
    assert 'forecast-led' in text and 'another source' in text


@pytest.mark.parametrize('held',[False,True])
def test_combination_preserves_same_numeric_id_across_sources_and_resumes(tmp_path,monkeypatch,held):
    protocol={'project':str(ROOT),'prompt_version':'mx-background-explained-response-v2','total_sources':2,
        'partitions':[{'source':s,'path':s} for s in ['markettwits','marketfeed']]}
    monkeypatch.setattr(pipeline,'verify',lambda run:protocol)
    monkeypatch.setattr(pipeline.settings,'mark_run_used',lambda *a,**k:None)
    calls=[]
    def fake_child(part,*,resume=False):
        calls.append((part.name,resume));part.mkdir(exist_ok=True)
        row=dict(source_id=part.name+':123',text='full original',decision='include',reason='observed_response: actual move on reported catalyst')
        pending=held and part.name=='markettwits'
        selection.write_rows(part/'decisions.jsonl',[] if pending else [row])
        selection.write_rows(part/'pending.jsonl',[{'source_id':row['source_id'],'processing_status':'unknown_delivery'}] if pending else [])
        return dict(accepted=0 if pending else 1,pending=1 if pending else 0)
    monkeypatch.setattr(pipeline.child,'process',fake_child)
    result=pipeline.process(tmp_path)
    assert len(calls)==2 and result['candidate_count']==2
    assert result['pending']==int(held)
    assert len(selection.rows(tmp_path/'decisions.jsonl'))==2-int(held)
    assert pipeline.process(tmp_path,resume=True)==result
    assert len(calls)==2
    with pytest.raises(ValueError,match='explicit run/resume'):
        pipeline.process(tmp_path)


def test_tampered_protocol_fails_before_processing(tmp_path):
    (tmp_path/'protocol.json').write_text('{}')
    (tmp_path/'protocol.sha256').write_text('wrong')
    with pytest.raises(ValueError,match='protocol changed'):
        pipeline.verify(tmp_path)

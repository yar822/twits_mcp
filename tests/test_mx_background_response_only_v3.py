from pathlib import Path
import json
import pytest
from twits_mcp import workflow_settings as settings
from worldview_create import background_two_source_v2 as runner
from worldview_create.evidence_candidates_universal_v11 import stratum
from worldview_create.evidence_selection_universal_v1 import render

ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('text,qualifies',[
 ('#акции #россия Санкции и повышение НДС усилили давление на российский рынок',True),
 ('#акции российский рынок поднялся после сообщения',True),
 ('#крипто российский рынок развивается',False),
 ('Путин обсуждает нефть, санкции и пошлины',False),
 ('Иностранные автокомпании возвращаются на российский рынок',False),
 ('IMOEX +2%',True),
])
def test_contextual_routing_stays_equity_specific(text,qualifies):
 for source in ['markettwits','marketfeed']:
  p=settings.read(ROOT/f'config/worldview_construction/mx_background_candidates_v3_{source}.json')
  assert (stratum(text,p)!='outside_retrieval') is qualifies


def test_new_prompt_and_projections_keep_contract_and_policy():
 c=settings.read(ROOT/'config/workflow_configurations/mx_background_response_only_v3_test.json')
 original=json.dumps(c,sort_keys=True)
 for source,loader in [('markettwits','message_loader_v2.py'),('marketfeed','message_loader.py')]:
  projected=runner.child_configuration(c,source,'mx')
  assert set(projected['instruments'])=={'mx'}
  assert projected['resources']['message_loader']['path'].endswith('/'+loader)
  assert projected['instruments']['mx']['workflows']['asset_background']['defaults']==c['instruments']['mx']['workflows']['asset_background']['defaults']
 assert json.dumps(c,sort_keys=True)==original
 a=settings.read(ROOT/'config/worldview_construction/mx_background_asset_v3_response_only.json')
 t=(ROOT/'config/worldview_construction/background_explained_response_v2.txt').read_text(encoding='utf8')
 rendered=render(t,a,'MX1!')
 assert all(x.lower() in rendered.lower() for x in ['1. RESPONSE','2. CATALYST','3. LINK','Buying/selling activity','Do not invent','neighboring messages','after/после','forecast-led'])
 assert 'material_development' not in rendered
 assert 'exactly id, reason, decision' in rendered
 with pytest.raises(KeyError):runner.child_configuration(c,'marketfeed','missing_asset')

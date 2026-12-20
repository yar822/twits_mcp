import hashlib
import json
from pathlib import Path

import pytest

from worldview_create.evidence_candidates_universal_v1 import sample, stratum
from worldview_create.evidence_selection_universal_v1 import render
from worldview_create.evidence_selection import headline_payload

ROOT=Path(__file__).resolve().parents[1]


def test_context_candidate_does_not_require_index_name_or_reaction():
    profile=json.loads((ROOT/'config/worldview_construction/mx_background_candidates_v1_pilot.json').read_bytes())
    assert stratum('Bank of Russia cuts its key rate by 200 basis points',profile)=='russia_context'
    assert stratum('Russia introduces new capital controls',profile)=='russia_context'
    assert stratum('IMOEX falls after the announcement',profile)=='direct_asset'
    assert stratum('OPEC cuts oil production',profile)=='cross_market'
    assert stratum('Apple unveils a phone',profile)=='outside_retrieval'


def test_sampling_is_deterministic_disjoint_and_keeps_frozen_text():
    rows=[dict(source_id=f'marketfeed:{i}',text=f'original {i}',source_text_sha256=hashlib.sha256(str(i).encode()).hexdigest(),
        candidate_route='direct' if i<5 else 'outside_retrieval',publication_time='2026-01-01T00:00:00Z') for i in range(10)]
    profile={'diagnostic_sample':{'seed':'fixed','targets':{'direct':3,'outside_retrieval':1},'total':4}}
    result=sample(rows,profile)
    assert result==sample(list(reversed(rows)),profile)
    assert len({r['source_id'] for r in result})==4
    assert sum(r['candidate_route']=='outside_retrieval' for r in result)==1
    assert all(r in rows for r in result)
    assert sample(rows,{})==rows[:5]
    payload=headline_payload(result)['sources']
    assert all(set(r)=={'source_id','text'} and type(r['source_id']) is int for r in payload)


def test_profile_identity_is_explicit_and_no_gold_fallback():
    asset=json.loads((ROOT/'config/worldview_construction/mx_background_asset_v1.json').read_bytes())
    template=(ROOT/'config/worldview_construction/universal_background_select_v1.txt').read_text(encoding='utf8')
    text=render(template,asset,'MX1!')
    assert 'IMOEX' in text and 'CBR' in text and 'Gold' not in text
    assert '{{asset_profile}}' not in text
    with pytest.raises(ValueError,match='matching'):
        render(template,asset,'GC1!')


def test_universal_runner_retains_seed_and_recovery_with_shared_transport():
    from worldview_create.background_recovery_v1 import process_rounds
    batches=[]
    def attempt(phase,number,index,batch):
        batches.append((phase,number,[r['source_id'] for r in batch]))
        return {'valid':[dict(source_id=r['source_id'],decision='include',reason='fact') for r in batch], 'pending':[], 'held':[]}
    rows=[{'source_id':f'marketfeed:{i}'} for i in range(1,42)]
    accepted,pending,held,budgets=process_rounds(rows,20,3,10,attempt)
    assert len(accepted)==41 and not pending and not held
    assert batches[0][2]==[r['source_id'] for r in rows[:20]]
    from llm_backend import relay_stage_transport_background_v1 as stage, relay_transport
    assert stage.make_executor is relay_transport.make_executor

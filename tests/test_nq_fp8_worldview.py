from twits_mcp import nq_fp8_worldview as flow


def verdict(**kwargs):
    return dict(id='0',topic='ai_returns',strength='high',direction='unclear',relation='mixed',role='fact',
                novelty='new',claim_status='unconfirmed',reason='Consequential but direction unresolved',
                evidence='AI funding is withdrawn',prior_ids=[],**kwargs)


def target():
    return {'id':'0','publication_time':'2026-10-12T01:00:00Z','text':'AI funding is withdrawn',
            'earlier':[{'id':'p0','publication_time':'2026-10-12T00:00:00Z','text':'AI funding is available'}]}


def test_high_materiality_can_have_unclear_direction():
    good, errors = flow.validate_judge({'results':[verdict()]},[target()])
    assert not errors and good['0']['direction']=='unclear'


def test_peer_id_cannot_be_used_as_prior_and_opinion_cannot_be_high():
    row=verdict();row.update(novelty='update',prior_ids=['1'])
    good,errors=flow.validate_judge({'results':[row]},[target()])
    assert not good and errors['0']=='Invalid prior reference'
    row=verdict();row['role']='opinion'
    assert not flow.validate_judge({'results':[row]},[target()])[0]


def test_failed_dedup_keeps_target_and_repeat_inserts_earlier_representative():
    prior={'id':'-1:1','publication_time':'2026-10-12T00:00:00Z','text':'AI funding is withdrawn'}
    current={'id':'-1:2','publication_time':'2026-10-12T01:00:00Z','text':'Reported AI funding is withdrawn'}
    inputs={'selected':[current],'history':[prior,current],'exact_earlier':{}}
    failed={0:{'result':None,'error':'Non-verbatim proof','validation_available_at_utc':'now',
               'context_cutoff_utc':current['publication_time'],'available_at_utc':None}}
    rows,kept,_=flow.dedup_export(inputs,failed,{0:{0:prior['id']}})
    assert rows[0]['dedup_review_required'] and len(kept)==1 and not rows[0]['suppressed']
    failed[0]['result']={'novelty':'R','candidate_alias':0,'reason':'same fact','proof':{}}
    rows,kept,_=flow.dedup_export(inputs,failed,{0:{0:prior['id']}})
    assert rows[0]['suppressed'] and kept[0]['id']==prior['id']
    assert kept[0]['relevance_inferred_from_validated_repeat']


def test_rolling_evidence_excludes_future_and_preserves_conflicting_updates():
    def event(i,time,relation):
        return {'id':f'-1:{i}','publication_time':time,'strength':'high','topic':'ai_returns',
                'role':'fact','novelty':'update','direction':'mixed','relation':relation,'reason':'funding','claim_status':'claimed'}
    rows=[event(1,'2026-10-12T00:00:00Z','supports'),event(2,'2026-10-12T01:00:00Z','challenges'),
          event(3,'2026-10-12T03:00:00Z','supports')]
    state,aliases=flow.rolling_state(rows,'2026-10-12T02:00:00Z')
    assert {r['relation'] for r in state}=={'supports','challenges'}
    assert set(aliases.values())=={'-1:1','-1:2'}

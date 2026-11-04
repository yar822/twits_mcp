from twits_mcp.nq_worldview_pilot import validate, hourly, BROAD, Client, sha, PROMPT, MODEL, schema, save, words


def sample():
    target={'id':'1','publication_time':'2026-10-12T01:00:00Z','text':'NEW PIPELINE CLOSED','earlier':[]}
    row={'id':'1','topic':'energy_geopolitics','strength':'high','direction':'negative','relation':'supports','role':'fact','novelty':'new','claim_status':'unconfirmed','reason':'Supply risk','evidence':'PIPELINE CLOSED','prior_ids':[]}
    return target,row


def test_energy_headline_does_not_need_nasdaq():
    assert BROAD.search('Pipeline closed after attack')
    target,row=sample()
    assert validate({'results':[row]},[target])[0]['1']['direction']=='negative'


def test_high_scenario_and_fabricated_evidence_are_rejected():
    target,row=sample();row['role']='scenario'
    assert validate({'results':[row]},[target])[1]
    row['role']='fact';row['evidence']='PIPELINE OPENED'
    assert validate({'results':[row]},[target])[1]


def test_empty_hour_and_pending_are_different():
    target,row=sample();row.update(target,strength='pending')
    hours=hourly([row],{'exact_repeats':[],'filtered_out':[]})
    assert len(hours)==168
    assert hours[0]['status']=='no_high_impact_detected'
    assert hours[1]['status']=='pending_review'


def test_foreign_or_future_prior_cannot_support_novelty():
    target,row=sample();row.update(novelty='update',prior_ids=['2'])
    assert validate({'results':[row]},[target])[1]
    target['earlier']=[{'id':'2','publication_time':'2026-10-13T00:00:00Z'}]
    assert validate({'results':[row]},[target])[1]


def test_saved_request_is_reused_without_key_or_network(tmp_path):
    (tmp_path/'requests').mkdir()
    payload={'targets':[]}
    key=sha({'prompt':PROMPT,'model':MODEL,'schema':schema(),'payload':payload})
    saved={'raw':{'results':[]},'usage':{'cost':.001},'reserved_upper_usd':.02}
    save(tmp_path/'requests'/f'{key}.json',saved)
    client=Client(tmp_path,None)
    assert client.call(payload)==saved
    assert client.calls==1 and client.cost==.001


def test_regional_survey_cannot_borrow_materiality_from_other_release():
    target,row=sample();target['text']='NY FED MANUFACTURING ACTUAL 25.5';row['evidence']='25.5'
    assert validate({'results':[row]},[target])[1]['1']=='Regional survey alone is not high'


def test_release_acronyms_survive_earlier_lookup():
    assert {'cpi','ppi','fed'} <= words('CPI PPI FED')


def test_supplied_earlier_worldview_reference_is_valid_but_future_is_not():
    target,row=sample();row.update(novelty='update',prior_ids=['2'])
    state=[{'id':'2','publication_time':'2026-10-11T00:00:00Z'}]
    assert not validate({'results':[row]},[target],state)[1]
    state[0]['publication_time']='2026-10-13T00:00:00Z'
    assert validate({'results':[row]},[target],state)[1]['1']=='Future reference'


def test_transport_failure_remains_pending_and_never_exposes_private_error(tmp_path,monkeypatch):
    import twits_mcp.nq_worldview_pilot as pilot
    (tmp_path/'requests').mkdir();key=tmp_path/'key.txt';key.write_text('dummy-test-key')
    def failed(*args,**kwargs):raise TimeoutError('private transport detail')
    monkeypatch.setattr(pilot.urllib.request,'urlopen',failed)
    target,_=sample()
    client=Client(tmp_path,key);response=client.call({'targets':[target]})
    assert response['raw'] is None
    assert response['usage']['cost_basis']=='unknown_charge_reserve'
    assert validate(response['raw'],[target])[1]
    assert 'private transport detail' not in str(response)

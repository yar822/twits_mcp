from twits_mcp import nq_deepseek_topic as topic


def test_request_is_pinned_to_requested_fp8_endpoint_without_fallback():
    body = topic.request_body({'messages': []}, 3000)
    assert body['model'] == 'deepseek/deepseek-v4.1-flash-1017'
    assert body['provider']['only'] == ['inference-net/fp8']
    assert body['provider']['allow_fallbacks'] is False
    assert body['provider']['require_parameters'] is True
    assert body['provider']['quantizations'] == ['fp8']
    assert body['reasoning']['enabled'] is False


def test_batch_repairs_only_invalid_rows_and_replays_without_calls(tmp_path, monkeypatch):
    calls = []
    def fake(folder, key_file, payload, phase, max_tokens):
        calls.append((phase, [r['id'] for r in payload['messages']]))
        rows = [{'id': r['id'], 'topics': ['rates'], 'action': 'keep', 'reason': 'Inflation release'}
                for r in payload['messages'] if phase == 'repair' or r['id'] == 0]
        return {'raw': {'r': rows}, 'available_at_utc': '2026-10-21T00:00:00Z'}
    monkeypatch.setattr(topic, 'call_retry', fake)
    payload = {'messages': [{'id': i, 'text': 'US CPI', 'publication_time': f'2026-10-12T0{i}:00:00Z'} for i in range(2)]}
    job = (str(tmp_path/'batch'), 'unused-key', payload, 3000)
    first = topic.job_run(job)
    again = topic.job_run(job)
    assert first == again
    assert calls == [('primary', [0, 1]), ('repair', [1])]
    assert all(r['result']['decision'] == 'K' for r in first['rows'])
    assert first['rows'][0]['batch_context_cutoff_utc'] == '2026-10-12T01:00:00Z'


def test_opt_in_transport_backoff_keeps_inference_payload_and_prompt(tmp_path,monkeypatch):
    calls=[];sleeps=[]
    monkeypatch.setattr(topic.time,'sleep',sleeps.append)
    monkeypatch.setattr(topic,'_STREAM_LAST_START',0)
    def fake(folder,key,payload,phase,tokens,*,prompt):
        calls.append((payload,phase,prompt))
        return {'raw':None,'http_status':429} if len(calls)<3 else {'raw':{'r':[]}}
    monkeypatch.setattr(topic,'call',fake)
    payload={'messages':[]}
    result=topic.resilient_call_retry(tmp_path,'unused-key',payload,'primary',4000,
        prompt='Frozen prompt',policy={'minimum_stream_interval_seconds':0,'maximum_attempts':4})
    assert result['raw']=={'r':[]}
    assert all(p is payload and text=='Frozen prompt' for p,_,text in calls)
    assert [phase for _,phase,_ in calls]==['primary','primary_backoff_1','primary_backoff_2']
    assert len(sleeps)==2 and sleeps[1]>sleeps[0]


def test_transport_checkpoint_recovery_preserves_completed_decisions(tmp_path,monkeypatch):
    from twits_mcp.topic_router_benchmark import save
    (tmp_path/'requests').mkdir()
    save(tmp_path/'requests/failed.json',{'raw':None,'http_status':429,'available_at_utc':'2026-10-21T01:00:00Z'})
    done={'id':0,'result':{'decision':'K'},'error':None,'available_at_utc':'original'}
    failed={'id':1,'result':None,'error':'Missing row'}
    previous={'input_hash':'unchanged','rows':[done.copy(),failed]}
    seen=[]
    def fake(folder,key,payload,*a,**kw):
        seen.extend(payload['messages'])
        return {'raw':{'r':[{'id':1,'topics':['rates'],'action':'keep','reason':'Inflation surprise'}]},
            'available_at_utc':'2026-10-21T02:00:00Z'}
    monkeypatch.setattr(topic,'resilient_call_retry',fake)
    payload={'messages':[{'id':0},{'id':1}]}
    out=topic.recover_transport_batch(tmp_path,'unused-key',payload,4000,'Frozen',previous,{},
        topic.pipeline.validate_selection,'messages')
    assert seen==[{'id':1}] and out['rows'][0]==done
    assert out['rows'][1]['result']['decision']=='K' and out['input_hash']=='unchanged'
    assert (tmp_path/'batch_before_transport_recovery.json').exists()

"""Exercise the automatic partial-stream hold/recovery decision without a model."""
import json

from llm_backend.files import digest, save
from worldview_judge import light_contract_v291, unattended_v22
from worldview_judge.partial_stream_recovery_v1 import sha


def test_runner_recovers_complete_rows_but_holds_incomplete_and_rejected(tmp_path):
    prefix = tmp_path/'prefix.txt'
    prefix.write_text('frozen prefix')
    protocol = dict(weekly_context=dict(source_weeks={'1':'week','2':'week'},
                                       weeks={'week':{'prefix':'prefix.txt'}}))
    save(tmp_path/'protocol.json',protocol)
    sources = [{'source_id':1,'text':'Original headline one.'},{'source_id':2,'text':'Original headline two.'}]
    source_map = {source['source_id']:source for source in sources}
    judgment = dict(source_id=1,text='Changed echo',topics=['Gold topic'],reason='Substantial reported change.',
                    direction='negative',kind='driver_information',strength='high')

    def record_for(token, status, text, *, tampered=False):
        folder=tmp_path/'requests'/token/'execution/requests/model'
        attempt=folder/'attempt'
        attempt.mkdir(parents=True)
        spec=dict(body=dict(messages=[{'role':'system','content':'frozen prefix'},
                                      {'role':'user','content':json.dumps({'sources':sources})}]),
                  provenance=dict(request_token=token,protocol_sha256=sha(tmp_path/'protocol.json')))
        envelope=dict(request_id=digest(spec),request=spec)
        save(folder/'request.json',envelope)
        rec={**envelope,'available_at_utc':'2026-11-12T00:00:00Z',
             'attempt':dict(backend='python_api',http_status=status,timed_out=status==200,
                            code='1301' if status==400 else None)}
        save(folder/'result.json',dict(rec,record_hash=digest(rec)))
        (attempt/'response_text.txt').write_text(text,encoding='utf8')
        event=dict(type='content_block_delta',delta=dict(type='text_delta',text=text if not tampered else 'other'))
        (attempt/'response.sse').write_text('data: '+json.dumps(event)+'\n',encoding='utf8')
        request=dict(token=token,sources='[1,2]')
        return unattended_v22.completed_outcome(tmp_path,request,source_map,{'Gold topic'},light_contract_v291)

    partial='{"results":['+json.dumps(judgment)+',{"source_id":2,"text":"unfinished'
    recovered=record_for('partial',200,partial)
    assert recovered['valid'][0]['judgment']['text']==sources[0]['text']
    assert recovered['valid'][0]['text_echo_recovery']['model_text']=='Changed echo'
    assert recovered['partial_recovery']['validated_ids']==[1]
    assert recovered['held'][2]['scope']=='uncertain_delivery'
    assert recovered['errors']=={} and not recovered['native_completion']

    duplicate=partial.replace('"source_id":2','"source_id":1')
    assert not record_for('duplicate',200,duplicate)['valid']
    tampered=record_for('tampered',200,partial,tampered=True)
    assert not tampered['valid'] and tampered['partial_recovery_error']=='ValueError'
    rejected=record_for('rejected',400,partial)
    assert not rejected['valid'] and {row['scope'] for row in rejected['held'].values()}=={'request_rejected'}

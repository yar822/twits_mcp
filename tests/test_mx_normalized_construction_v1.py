import hashlib
import pytest
from worldview_create import construction_v25 as runner
from worldview_create.universal_inputs_v5 import identify
from worldview_create.normalized_retrieval_v2 import scan, feedback
from worldview_create.normalized_retrieval_v2 import compile_rules
from twits_mcp.message_matching_v1 import hits
from twits_mcp.search_normalization_v3 import manifest, normalize_text


def record(text, source_id=1):
    return {'source_id':source_id,'text':text,'source_text_sha256':hashlib.sha256(text.encode()).hexdigest(),
            'normalized_text':normalize_text(text),'normalizer_id':manifest()['normalizer_id']}


def test_colliding_source_ids_preserve_originals_and_minimal_bilingual_payload():
    a=record('ЦБ РФ снизил ставки');b=record('CBR cuts rates')
    chosen, archive, mapping=identify([(10,[a]),(20,[b])],[(10,[dict(a,decision='include')]),(20,[dict(b,decision='uncertain')])])
    for row in chosen:row['model_channel_id']={10:0,20:1}[row['origin_channel_id']]
    payload=runner.payload(chosen)
    flat=payload['include']+payload['uncertain']
    assert len({r['source_id'] for r in flat})==2
    assert all(set(r)=={'source_id','channel_id','text'}for r in flat)
    assert [r['text']for r in flat]==[a['text'],b['text']]
    assert all('normalized_text'in r for r in archive)
    assert len(mapping)==2


def test_scans_and_real_feedback_do_not_normalize_messages(monkeypatch):
    topics=[{'id':'rates','name':'Russian policy','keyword_rules':[[['ЦБ РФ','CBR'],['ставка','ставки','rate','rates']]]}]
    rows=[record('ЦБ РФ снизил ставки'),record('CBR cuts rates',2)]
    compiled=compile_rules(topics)
    # Compilation still normalizes literal keywords. Only these literals may
    # be supplied to the normalizer after stored input has been prepared.
    import twits_mcp.search_normalization_v3 as norm
    original=norm.normalize_text
    def keywords_only(text, **kwargs):
        assert text in ('ЦБ РФ','CBR','ставка','ставки','rate','rates')
        return original(text, **kwargs)
    monkeypatch.setattr(norm,'normalize_text',keywords_only)
    assert scan(rows,topics)['matched']==2
    review={'causal_evidence_expanded':False,'examples':[dict(rows[0],matched_topics=['rates'],finding='Review only') ]}
    result=feedback(review,{'topics':topics},None)
    assert set(result[0])=={'source_id','text','matched_topics','finding'}
    assert hits(rows[0],compiled)==['rates']


def test_mixed_normalizer_fails_closed():
    compiled=compile_rules([{'id':'x','keyword_rules':[[['ставка']]]}])
    with pytest.raises(ValueError):hits(dict(record('ставки'),normalizer_id='different'),compiled)


def test_source_runtime_closure_includes_dispatch_and_filters():
    paths=runner.dependencies(runner.PROJECT,['src/twits_mcp/message_reader.py'])
    assert 'src/twits_mcp/message_loader_v2.py'in paths
    assert 'src/twits_mcp/markettwits_filter_pipeline_v1.py'in paths
    assert 'src/twits_mcp/filter_duplicate_settings.py'in paths

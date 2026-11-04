"""Pure seven-field v2.9 contract; policy exclusions are completed non-driver rows."""
import re
from worldview_create.digest_filter_v3 import digest_exclusion_reason

VERSION='light-seven-field-contract-v2.9.1-digest-v3'
FIELDS=['source_id','text','topics','reason','direction','kind','strength']
KINDS={'driver_information','price_only','unrelated','uncertain','excluded'}
DIRECTIONS={'positive','negative','mixed','unclear'}
STRENGTHS={'high','medium','low','pending'}


def partition(raw,sources,names):
    expected={int(s['source_id'].split(':')[-1]):s for s in sources}
    if len(expected)!=len(sources):raise ValueError('Input IDs must be unique')
    if not isinstance(raw,dict) or set(raw)!={'results'} or not isinstance(raw['results'],list):
        return [],{s['source_id']:'Invalid results wrapper' for s in sources},[]
    out=raw['results'];good=[];errors={}
    extra=[r for r in out if not isinstance(r,dict) or type(r.get('source_id')) is not int or r['source_id'] not in expected]
    for n,s in expected.items():
        try:
            matches=[r for r in out if isinstance(r,dict) and type(r.get('source_id')) is int and r['source_id']==n]
            if len(matches)!=1:raise ValueError('Missing/duplicate source ID')
            r=matches[0]
            if set(r)!=set(FIELDS):raise ValueError('Missing/extra output fields')
            if not isinstance(r['text'],str):raise ValueError('Invalid text type')
            recovery=None
            if r['text']!=s['text']:
                norm=lambda x:re.sub(r'\s+',' ',x).strip()
                if norm(r['text'])!=norm(s['text']):raise ValueError('Source text changed beyond whitespace')
                recovery={'kind':'full_text_whitespace_only','model_text':r['text'],
                    'note':'All non-whitespace characters unchanged;canonical text restored by exact numeric ID.'}
            topics=r['topics']
            if not isinstance(topics,list) or any(not isinstance(t,str) or t not in names for t in topics) or len(topics)!=len(set(topics)):
                raise ValueError('Invalid topic names')
            if r['kind'] in {'unrelated','excluded'} and topics:
                raise ValueError('Unrelated/excluded requires empty topics')
            if not isinstance(r['reason'],str) or not r['reason'].strip():raise ValueError('Missing reason')
            if not isinstance(r['direction'],str) or r['direction'] not in DIRECTIONS:raise ValueError('Invalid direction')
            if not isinstance(r['kind'],str) or r['kind'] not in KINDS:raise ValueError('Invalid kind')
            if digest_exclusion_reason(s['text']) and r['kind']!='excluded':
                raise ValueError('Digest requires excluded kind;not a driver judgment')
            if r['strength'] is not None and (not isinstance(r['strength'],str) or r['strength'] not in STRENGTHS):
                raise ValueError('Invalid strength')
            if r['kind'] in {'price_only','unrelated','excluded'}:
                if r['strength'] is not None or r['direction']!='unclear':
                    raise ValueError('Non-driver requires null strength and unclear direction')
            elif r['kind']=='uncertain':
                if r['strength']!='pending':raise ValueError('Uncertain kind requires pending strength')
            elif r['strength'] is None:raise ValueError('Driver information needs a grade')
            canonical={k:r[k] for k in FIELDS};canonical['text']=s['text']
            good.append({'judgment':canonical,'text_echo_recovery':recovery,
                'field_order_warning':list(r)!=FIELDS,'original_field_order':list(r)})
        except (ValueError,TypeError,KeyError) as error:
            errors[s['source_id']]=str(error)
    return good,errors,extra

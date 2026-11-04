"""Pure seven-field contract v2.7; no runner, inference, migration or IO."""
import re

VERSION='light-seven-field-contract-v2.7.0'
FIELDS=['source_id','text','topics','reason','direction','kind','strength']
KINDS={'driver_information','price_only','unrelated','uncertain'}
DIRECTIONS={'positive','negative','mixed','unclear'}
STRENGTHS={'high','medium','low','pending'}

def partition(raw,sources,names):
    """Separate source/schema failures from accepted labels; never guess IDs/topics."""
    expected={int(s['source_id'].split(':')[-1]):s for s in sources}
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
                    'note':'All non-whitespace characters unchanged;canonical text restored from this exact numeric source ID.'}
            ts=r['topics']
            if not isinstance(ts,list) or any(not isinstance(t,str) or t not in names for t in ts) or len(ts)!=len(set(ts)):
                raise ValueError('Invalid topic names')
            if r['kind']=='unrelated' and ts:raise ValueError('Unrelated requires empty topics')
            if not isinstance(r['reason'],str) or not r['reason'].strip():raise ValueError('Missing reason')
            if not isinstance(r['direction'],str) or r['direction'] not in DIRECTIONS:raise ValueError('Invalid direction')
            if not isinstance(r['kind'],str) or r['kind'] not in KINDS:raise ValueError('Invalid kind')
            if r['strength'] is not None and (not isinstance(r['strength'],str) or r['strength'] not in STRENGTHS):raise ValueError('Invalid strength')
            if r['kind'] in {'price_only','unrelated'}:
                if r['strength'] is not None or r['direction']!='unclear':raise ValueError('Non-driver requires null strength and unclear direction')
            elif r['kind']=='uncertain':
                if r['strength']!='pending':raise ValueError('Uncertain kind requires pending strength')
            elif r['strength'] is None:raise ValueError('Driver information needs a grade')
            canonical={k:r[k] for k in FIELDS};canonical['text']=s['text']
            good.append({'judgment':canonical,'text_echo_recovery':recovery,
                         'field_order_warning':list(r)!=FIELDS,'original_field_order':list(r)})
        except (ValueError,TypeError,KeyError) as e:errors[s['source_id']]=str(e)
    return good,errors,extra

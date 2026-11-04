"""Pure light-worldview-v2.5.4 observed-strength contract; no runner or IO.

Validation behavior extracted unchanged from historical v2.5.4/v2.5.3/base
validators. Prompt versions and instruments are independent of this schema.
"""
import copy
VERSION = 'light-worldview-contract-v1.0'
SCHEMA = 'light-worldview-v2.5.4'
EXTRA_FIELDS = ('subtopics', 'evidence_limits')
REFERENCE_FIELDS = ('name','scope','subtopics','mechanism','positive_change','negative_change',
                    'business_as_usual','ambiguity','evidence_limits','observed_strength')

def _base(w, ids):
    if not isinstance(w,dict) or set(w)!={'summary','topics','coverage_gaps'}:
        raise ValueError('Worldview schema mismatch')
    if not isinstance(w['summary'],str) or not w['summary'].strip() or not isinstance(w['coverage_gaps'],list):
        raise ValueError('Invalid summary/gaps')
    if not isinstance(w['topics'],list) or not w['topics']:
        raise ValueError('Missing topics')
    used=[]
    for t in w['topics']:
        expected={'id','name','scope','mechanism','positive_change','negative_change','business_as_usual','ambiguity','keyword_rules','evidence_ids'}
        if set(t)!=expected:
            raise ValueError('Topic schema mismatch')
        for name in ('id','name','scope','mechanism','business_as_usual','ambiguity'):
            if not isinstance(t[name],str) or not t[name].strip():
                raise ValueError('Missing topic text')
        used.append(t['id'])
        for key in ('positive_change','negative_change'):
            c=t[key]
            if not isinstance(c,dict) or set(c)!={'scenario','effect','basis'} or c['basis'] not in ('supported','inferred'):
                raise ValueError('Invalid scenario')
            if any(not isinstance(c[k],str) or not c[k].strip() for k in ('scenario','effect')):
                raise ValueError('Empty scenario')
        refs=t['evidence_ids']
        if not isinstance(refs,list) or not 1<=len(refs)<=3 or len(refs)!=len(set(refs)) or any(type(i) is not int or i not in ids for i in refs):
            raise ValueError('Invalid source references')
        rules=t['keyword_rules']
        if not isinstance(rules,list) or not rules:
            raise ValueError('Missing rules')
        for rule in rules:
            if not isinstance(rule,list) or not rule:
                raise ValueError('Invalid AND groups')
            for group in rule:
                if not isinstance(group,list) or not group or any(not isinstance(s,str) or not s.strip() for s in group):
                    raise ValueError('Invalid OR phrases')
    if len(used)!=len(set(used)):
        raise ValueError('Duplicate topic ID')
    return w

def _extended(w,ids):
    if not isinstance(w,dict) or set(w)!={'summary','topics','coverage_gaps'}:
        raise ValueError('Worldview schema')
    if not isinstance(w['topics'],list) or not w['topics']:
        raise ValueError('Missing topic families')
    legacy=copy.deepcopy(w)
    for t,c in zip(w['topics'],legacy['topics']):
        if not isinstance(t,dict):raise ValueError('Topic must be an object')
        for key in EXTRA_FIELDS:
            if key not in t:raise ValueError('Missing mechanism field '+key)
            del c[key]
        if not isinstance(t['subtopics'],list) or any(not isinstance(x,str) or not x.strip() for x in t['subtopics']):
            raise ValueError('Subtopics must be short strings')
        if not isinstance(t['evidence_limits'],str) or not t['evidence_limits'].strip():
            raise ValueError('Evidence limits must be a nonempty string')
    _base(legacy,ids)
    if any(not isinstance(g,str) or not g.strip() for g in w['coverage_gaps']):raise ValueError('Invalid coverage gap')
    return w

def validate(w,ids):
    if not isinstance(w,dict) or not isinstance(w.get('topics'),list):raise ValueError('Worldview schema')
    legacy=copy.deepcopy(w)
    for topic,prior in zip(w['topics'],legacy['topics']):
        if not isinstance(topic,dict) or 'observed_strength' not in topic:raise ValueError('Missing observed_strength')
        observations=topic['observed_strength'];del prior['observed_strength']
        if not isinstance(observations,list):raise ValueError('Observation list required')
        for observation in observations:
            if not isinstance(observation,dict) or set(observation)!={'event','reported_response','limits','evidence_ids'}:
                raise ValueError('Observation fields')
            if any(not isinstance(observation[k],str) or not observation[k].strip() for k in ['event','reported_response','limits']):
                raise ValueError('Nonempty observation prose required')
            evidence=observation['evidence_ids']
            if not isinstance(evidence,list) or not evidence or any(type(i) is not int or i not in ids for i in evidence) or len(evidence)!=len(set(evidence)):
                raise ValueError('Invalid observation evidence IDs')
    _extended(legacy,ids)
    return w

def reference_payload(w):
    topics=[]
    for topic in w['topics']:
        out={k:copy.deepcopy(topic[k]) for k in REFERENCE_FIELDS if k!='observed_strength'}
        out['observed_strength']=[{k:x[k] for k in ('event','reported_response','limits')} for x in topic['observed_strength']]
        topics.append(out)
    return {'summary':w['summary'],'topics':topics,'coverage_gaps':w['coverage_gaps']}

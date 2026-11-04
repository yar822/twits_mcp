"""Source-derived Gold hints and checks; no labels inferred from future prices."""
import re
import copy

from .btc_worldview_pilot import improve_earlier_candidates, release_family
from .btc_worldview_refine import release_facts
from .worldview_harness import order

VERSION='gold-source-guards-v1'
REPRESENTATION_VERSION='gold-format-v1'


def repair_representation(stage,raw,payload):
    """Normalize only provable types/whitespace; keep original response intact."""
    fixed=copy.deepcopy(raw);changes={}
    if not isinstance(fixed,dict) or not isinstance(fixed.get('r'),list):return fixed,changes
    targets={t['i']:t for t in payload['targets']}
    for row in fixed['r']:
        if not isinstance(row,dict):continue
        target=targets.get(row.get('i'))
        if target is None:continue
        allowed={p['i'] for p in target.get('earlier',[])};notes=[]
        def numeric(value):
            if isinstance(value,str) and re.fullmatch(r'0|[1-9]\d*',value) and int(value) in allowed:
                notes.append('Numeric string own alias converted to integer');return int(value)
            return value
        if stage=='judge' and isinstance(row.get('p'),list):row['p']=[numeric(p) for p in row['p']]
        if stage=='dedup' and 'p' in row:row['p']=numeric(row['p'])
        if stage=='judge' and row.get('s')=='H' and isinstance(row.get('e'),str) and row['e'].strip():
            pattern=r'\s+'.join(re.escape(word) for word in row['e'].split())
            found=re.search(pattern,target['text'])
            if found:
                exact=found.group()
                if len(exact)>140:
                    exact=exact[:140].rstrip()
                    if ' ' in exact[90:]:exact=exact[:exact.rfind(' ')].rstrip()
                if exact!=row['e']:
                    row['e']=exact;notes.append('Evidence mapped to exact continuous source span, at most 140 characters')
        if notes:changes[row['i']]=notes
    return fixed,changes


def facts(text):
    # Some feeds put the actual before the dimension, unlike the compact wire.
    text=re.sub(r'([+-]?\d+(?:\.\d+)?%?)\s*YEAR[- ]OVER[- ]YEAR',r'YOY: \1',text,flags=re.I)
    text=re.sub(r'([+-]?\d+(?:\.\d+)?%?)\s*MONTH[- ]OVER[- ]MONTH',r'MOM: \1',text,flags=re.I)
    return release_facts(text)


def category(text):
    upper=text.upper();title=upper.split('\n')[0]
    remainder=(('IEA' in upper or 'INTERNATIONAL ENERGY AGENCY' in upper)
        and re.search(r'COMPLET\w*.{0,85}(?:RELEASE|TOTAL)|OUTSTANDING.{0,40}(?:BBL|BARREL)',upper)
        and not re.search(r'ACCELERAT|FAST[ -]?TRACK|EARLIER THAN|RAIS\w*.{0,30}(?:PACE|RATE)|NEW PROGRAM',upper))
    forecast=(re.search(r'CITI(?:GROUP)?|WALL STREET|GOLDMAN|ANALYST|TD SECURITIES',title)
        and re.search(r'EXPECT|FORECAST|PREDICT|PROJECT|ESTIMATE',title)
        and not re.search(r'BOUGHT|PURCHASED|ALLOCATED|EXECUTED|OFFICIALLY APPROVED',upper))
    return 'existing_release_remainder' if remainder else 'analyst_forecast_context' if forecast else None


def annotate(records):
    improve_earlier_candidates(records,include_purchases=False)
    index={};available={}
    for row in sorted(records,key=order):
        current=facts(row['text']);family=release_family(row['text'])
        key=(row['publication_time'][:10],family)
        priors=index.get(key,[]) if family else []
        if current and priors:
            best=max(priors,key=lambda p:(sum(current.get(k)==v for k,v in facts(p['text']).items()),len(facts(p['text']))))
            candidates=[best['id'],priors[0]['id'],priors[-1]['id']]+row.get('earlier_ids',[])
            row['earlier_ids']=list(dict.fromkeys(candidates))[:3]
        hint={}
        if current:
            comparisons={p: facts(available[p]['text']) for p in row.get('earlier_ids',[]) if p in available}
            comparisons={k:v for k,v in comparisons.items() if v}
            best=max(comparisons,key=lambda p:sum(current.get(k)==v for k,v in comparisons[p].items()),default=None)
            hint={'release_facts':current,'earlier_release_facts':comparisons,
                  'new_or_changed_fields':[k for k,v in current.items() if best is None or comparisons[best].get(k)!=v]}
        kind=category(row['text'])
        if kind:hint['source_kind']=kind
        row.pop('source_hints',None)
        if hint:row['source_hints']=hint
        if current and family:index.setdefault(key,[]).append(row)
        available[row['id']]=row


def validate(stage,valid,payload):
    """Return errors, never rewrite an accepted materiality/direction decision."""
    errors={}
    topics=[t['id'] for t in payload['worldview']['topics']]
    for target in payload['targets']:
        alias=target['i'];result=valid.get(alias)
        if result is None:continue
        priors={p['i']:p for p in target.get('earlier',[])}
        current=facts(target['text'])
        if stage in ('dedup','judge') and result.get('novelty')=='repeat' and current:
            refs=[result.get('prior_alias')] if stage=='dedup' else result.get('prior_aliases',[])
            comparisons=[facts(priors[p]['text']) for p in refs if p in priors]
            if not any(all(prior.get(k)==v for k,v in current.items()) for prior in comparisons):
                errors[alias]='New/changed release components lack repeat proof in one cited own prior; use update/new/uncertain.'
        if stage!='judge':continue
        kind=category(target['text'])
        if result['strength']=='high' and kind=='existing_release_remainder':
            errors[alias]='Completing an existing release balance/adding program total is not a new high commitment; no changed pace/terms supplied.'
        if result['strength']=='high' and result['impact_kind']=='fundamental' and kind=='analyst_forecast_context':
            errors[alias]='Standalone analyst forecast revision is context, not high new policy/actual-data news.'
        if result['relation']=='challenges' and result['topic'] in ('iran_conflict_inflation_rates','dollar_and_yields'):
            refs=result.get('prior_aliases',[])
            evidence=[target['text']]+[priors[p]['text'] for p in refs if p in priors]
            gold_reaction=any(re.search(r'\b(?:GOLD|BULLION|XAU)\b',s,re.I) and
                              re.search(r'\b(?:ROSE|RISES?|RALL\w*|GAIN\w*|FELL|FALL\w*|DROP\w*|DECLIN\w*|SLIP\w*)\b',s,re.I)
                              for s in evidence)
            if not gold_reaction:
                errors[alias]='Challenges needs supplied contrary Gold transmission evidence, not a negative sign; assess supports/unchanged/uncertain.'
    return errors

"""Deterministic public-schema adapter; vocabulary comes from an asset pack."""
import copy
from .simple_constructor_v1_1 import validate_simple
from .light_contract_v3 import validate

VERSION='simple-worldview-projection-v1'


def project(compact,pack,bindings,ids):
    validate_simple(compact,ids)
    topic_ids={t['id']for t in compact['topics']};roles={t['id']for t in pack['topics']}
    if set(bindings)!=roles or any(not isinstance(v,list)or not v or not set(v)<=topic_ids for v in bindings.values()):
        raise ValueError('Every asset-pack role needs an explicit existing-card binding')
    rules={tid:[]for tid in topic_ids}
    for role in pack['topics']:
        for tid in bindings[role['id']]:
            for rule in role['keyword_rules']:
                if rule not in rules[tid]:rules[tid].append(copy.deepcopy(rule))
    if any(not r for r in rules.values()):raise ValueError('Unmapped economic card needs explicit vocabulary review')
    result={'summary':compact['summary'],'coverage_gaps':copy.deepcopy(compact['coverage_gaps']),'topics':[]}
    for t in compact['topics']:
        limits='Source-reported benchmarks/windows and attribution limits apply; examples are not isolated causal sensitivities.'
        mechanism=(t['mechanism']+' Supporting path: '+t['supporting_path']+' Opposing path: '+t['opposing_path']+' Reversal: '+t['reversal']+' Reaction strength: '+t['reaction_strength'])
        result['topics'].append({'id':t['id'],'name':t['name'],'scope':'Russian equity index exposure; benchmark and window distinctions are retained in the mechanism.',
            'subtopics':copy.deepcopy(t['subtopics']),'mechanism':mechanism,
            'positive_change':{'scenario':t['supporting_path'],'effect':'Potential equity support, conditional on the stated mechanism.','basis':'inferred'},
            'negative_change':{'scenario':t['opposing_path'],'effect':'Potential equity pressure, conditional on the stated mechanism.','basis':'inferred'},
            'business_as_usual':'Without a material change in the stated conditions, no additional directional signal is inferred.',
            'ambiguity':'Channels and episodes can overlap; response and attribution limits remain in the mechanism.',
            'evidence_limits':limits,'observed_strength':[{'event':'Reaction-strength summary','reported_response':t['reaction_strength'],'limits':limits,'evidence_ids':copy.deepcopy(t['evidence_ids'])}],
            'evidence_ids':copy.deepcopy(t['evidence_ids']),'keyword_rules':rules[t['id']]})
    validate(result,ids)
    return result

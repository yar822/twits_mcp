"""Light worldview v2.5.8; rule-local include/exclude/unless, unchanged mechanisms."""
import copy
from worldview_create import light_contract_v1 as prior
from research.llm_benchmarks.worldview_retrieval_v2 import rule

VERSION='light-worldview-contract-v2.0-scoped-exclusions'
SCHEMA='light-worldview-v2.5.8'
REFERENCE_FIELDS=prior.REFERENCE_FIELDS


def validate(worldview,ids):
    legacy=copy.deepcopy(worldview)
    if not isinstance(worldview,dict)or not isinstance(worldview.get('topics'),list):raise ValueError('Worldview/topic structure')
    for topic,old in zip(worldview['topics'],legacy['topics']):
        if not isinstance(topic,dict):raise ValueError('Topic must be an object')
        rules=topic.get('keyword_rules')
        if not isinstance(rules,list)or not rules:raise ValueError('Missing keyword rules')
        for value in rules:rule(value)
        old['keyword_rules']=[r['include']if isinstance(r,dict)else r for r in rules]
    prior.validate(legacy,ids)
    return worldview


def reference_payload(worldview):return prior.reference_payload(worldview)

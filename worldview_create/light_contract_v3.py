"""Same public topic fields; versioned private typed-keyword extension."""
import copy
from . import light_contract_v1 as prior
from twits_mcp.message_matching_v2 import validate_rules

VERSION='light-worldview-contract-v3-typed-retrieval'
SCHEMA='light-worldview-v2.5.4-typed-retrieval-v1'
REFERENCE_FIELDS=prior.REFERENCE_FIELDS

def validate(worldview,ids):
    legacy=copy.deepcopy(worldview)
    if not isinstance(worldview,dict)or not isinstance(worldview.get('topics'),list):
        raise ValueError('Worldview/topic structure')
    for topic,old in zip(worldview['topics'],legacy['topics']):
        if not isinstance(topic,dict):raise ValueError('Topic must be an object')
        validate_rules(topic.get('keyword_rules'))
        old['keyword_rules']=[[['validated-private-retrieval']]]
    prior.validate(legacy,ids)
    return worldview

def reference_payload(worldview):return prior.reference_payload(worldview)

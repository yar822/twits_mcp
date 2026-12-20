"""Strict typed rules, with legacy literal-JSON recovery kept separate."""
import copy
from twits_mcp.message_matching_v2 import validate_rules
from .retrieval_normalization_v4 import normalize as previous
VERSION='worldview-lexical-json-normalization-v5-typed'

def _typed(value):
    if isinstance(value,dict):return bool(set(value)&{'kind','pattern','field'})or any(_typed(x)for x in value.values())
    if isinstance(value,list):return any(_typed(x)for x in value)
    return False

def normalize(rules):
    try:
        validate_rules(rules)
        return copy.deepcopy(rules),{'version':VERSION,'repairs':[],'new_terms':False,'economic_topics_changed':False}
    except ValueError:
        if _typed(rules):raise
    recovered,log=previous(rules)
    validate_rules(recovered)
    return recovered,{**log,'version':VERSION}

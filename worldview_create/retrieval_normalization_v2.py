"""Extend v1 with explicit OR objects inside AND groups; preserve v1 unchanged."""
import copy
from .retrieval_normalization_v1 import normalize as previous, groups
VERSION='worldview-lexical-json-normalization-v2'

def normalize(rules):
    if not isinstance(rules,list) or not rules:raise ValueError('Nonempty rules required')
    result=[];log=[]
    for index,value in enumerate(rules):
        try:
            recovered,_=previous([value])
        except ValueError:
            if not isinstance(value,dict) or set(value)!={'or'} or not isinstance(value['or'],list) or not value['or']:
                raise ValueError('Unsupported lexical structure') from None
            recovered=[]
            for alternative in value['or']:
                if not isinstance(alternative,dict) or set(alternative)!={'and'} or not isinstance(alternative['and'],list):
                    raise ValueError('Explicit AND groups required')
                converted=[]
                for group in alternative['and']:
                    if not isinstance(group,dict) or set(group)!={'or'}:
                        raise ValueError('Explicit literal OR group required')
                    converted.append(copy.deepcopy(group['or']))
                if not groups(converted):raise ValueError('Nonempty literal groups required')
                recovered.append(converted)
        if recovered!=[value]:log.append({'rule_index':index,'original':copy.deepcopy(value),'recovered':recovered})
        result.extend(recovered)
    return result,{'version':VERSION,'repairs':log,'new_terms':False,'economic_topics_changed':False}

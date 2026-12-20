"""Local lexical review of explicit OR/AND JSON variants; no economic decisions."""
import copy
VERSION='worldview-lexical-json-normalization-v1'

def groups(value):
    return isinstance(value,list) and bool(value) and all(isinstance(g,list) and bool(g) and
      all(isinstance(s,str) and bool(s.strip()) for s in g) for g in value)

def normalize(rules):
    if not isinstance(rules,list) or not rules:raise ValueError('Nonempty rules required')
    result=[];log=[]
    for index,value in enumerate(rules):
        recovered=None
        if groups(value):recovered=[copy.deepcopy(value)]
        elif isinstance(value,list) and value and all(isinstance(s,str) and s.strip() for s in value):
            recovered=[[copy.deepcopy(value)]]
        elif isinstance(value,dict):
            if set(value)<= {'rule_id','description','and_groups'} and groups(value.get('and_groups')):
                recovered=[copy.deepcopy(value['and_groups'])]
            elif set(value)<= {'event_class','or'} and isinstance(value.get('or'),list) and value['or'] and all(
              isinstance(x,dict) and set(x)=={'and'} and groups(x['and']) for x in value['or']):
                recovered=[copy.deepcopy(x['and']) for x in value['or']]
            elif set(value)=={'and'} and groups(value['and']):recovered=[copy.deepcopy(value['and'])]
            elif set(value)<= {'include','exclude','unless'} and groups(value.get('include')) and not value.get('exclude') and not value.get('unless'):
                recovered=[copy.deepcopy(value['include'])]
        if recovered is None:raise ValueError('Ambiguous or unsupported lexical structure; source review required')
        if recovered!=[value]:log.append({'rule_index':index,'original':copy.deepcopy(value),'recovered':recovered})
        result.extend(recovered)
    return result,{'version':VERSION,'repairs':log,'new_terms':False,'economic_topics_changed':False}

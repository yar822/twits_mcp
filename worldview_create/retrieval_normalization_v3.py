"""Extend v2 for lists of explicit AND alternatives; preserve prior versions."""
import copy
from .retrieval_normalization_v2 import normalize as previous
VERSION = 'worldview-lexical-json-normalization-v3'


def normalize(rules):
    if not isinstance(rules, list) or not rules:
        raise ValueError('Nonempty rules required')
    result, log = [], []
    for index, value in enumerate(rules):
        try:
            recovered, _ = previous([value])
        except ValueError:
            if not isinstance(value, list) or not value or not all(
                isinstance(x, dict) and set(x) == {'and'} for x in value
            ):
                raise ValueError('Unsupported lexical structure') from None
            recovered, _ = previous([{'or': value}])
        if recovered != [value]:
            log.append({'rule_index': index, 'original': copy.deepcopy(value), 'recovered': recovered})
        result.extend(recovered)
    return result, {'version': VERSION, 'repairs': log, 'new_terms': False, 'economic_topics_changed': False}

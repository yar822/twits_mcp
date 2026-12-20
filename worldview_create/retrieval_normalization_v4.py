"""Extend v3 for explicit flat literal OR/AND objects; no new terms or decisions."""
import copy
from .retrieval_normalization_v3 import normalize as previous
VERSION = 'worldview-lexical-json-normalization-v4'


def normalize(rules):
    if not isinstance(rules, list) or not rules:
        raise ValueError('Nonempty rules required')
    result, log = [], []
    for index, value in enumerate(rules):
        try:
            recovered, _ = previous([value])
        except ValueError:
            if not isinstance(value, dict) or set(value) not in ({'or'}, {'and'}):
                raise ValueError('Unsupported lexical structure') from None
            operator = next(iter(value))
            literals = value[operator]
            if not isinstance(literals, list) or not literals or not all(
                isinstance(s, str) and s.strip() for s in literals
            ):
                raise ValueError('Nonempty literal list required')
            recovered = [[copy.deepcopy(literals)]] if operator == 'or' else [[[s] for s in literals]]
        if recovered != [value]:
            log.append({'rule_index': index, 'original': copy.deepcopy(value), 'recovered': recovered})
        result.extend(recovered)
    return result, {'version': VERSION, 'repairs': log, 'new_terms': False, 'economic_topics_changed': False}

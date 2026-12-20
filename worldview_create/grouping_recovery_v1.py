"""Lossless-in-audit normalization of observed private grouping JSON variants."""
import copy

VERSION = 'worldview-grouping-local-recovery-v1'


def normalize(audit):
    value = copy.deepcopy(audit)
    repairs = []
    # Keep a complete string as one label; do not infer a semantic split.
    for candidate in value.get('candidates', []):
        if isinstance(candidate.get('trigger_types'), str):
            previous = candidate['trigger_types']
            candidate['trigger_types'] = [previous]
            repairs.append({'kind': 'trigger_string_to_singleton_list',
                'candidate_id': candidate.get('candidate_id'), 'original': previous})
    # Notes about omitted candidates reference no returned card. Preserve those
    # notes outside the strict card-overlap field, never discard their evidence.
    if isinstance(value.get('shared_episodes'), list):
        retained = []
        for episode in value['shared_episodes']:
            if isinstance(episode, dict) and episode.get('topic_ids') == []:
                repairs.append({'kind': 'noncard_overlap_note', 'original': copy.deepcopy(episode)})
            else:
                retained.append(episode)
        value['shared_episodes'] = retained
    return value, {'version': VERSION, 'repairs': repairs, 'worldview_changed': False,
                   'candidate_dispositions_changed': False, 'new_model_calls': 0}

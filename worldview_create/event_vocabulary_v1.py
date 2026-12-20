"""Private, evidence-triggered retrieval recommendations; never topic admission.

Consumes only frozen selected Background and a draft. No database/API calls.
Normalization here is preparation of local recommendation probes, not retrieval
of live messages. Final retrieval still requires stored reader representations.
"""
import copy
import hashlib
import json

from twits_mcp import message_matching_v2 as matcher
from twits_mcp.search_normalization import normalize_text

VERSION = 'worldview-event-vocabulary-recommendations-v1'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':')).encode()).hexdigest()


def validate(catalogue):
    if (catalogue.get('schema_version') != 'shared-event-vocabulary-catalogue-v1'
            or catalogue.get('matcher_version') != matcher.VERSION
            or catalogue.get('normalizer_policy') != 'conservative-v3'):
        raise ValueError('Unsupported event vocabulary contract')
    entries = catalogue.get('entries')
    if not isinstance(entries, list) or not entries:
        raise ValueError('Nonempty event catalogue required')
    seen = set()
    for entry in entries:
        if not isinstance(entry['id'], str) or not entry['id'] or entry['id'] in seen:
            raise ValueError('Unique event class IDs required')
        seen.add(entry['id'])
        if not isinstance(entry['label'], str) or not entry['label']:
            raise ValueError('Event label required')
        matcher.validate_rules(entry['keyword_rules'])
        for field in ('positive_examples', 'negative_examples'):
            if not entry.get(field) or any(not isinstance(s, str) or not s for s in entry[field]):
                raise ValueError('Positive and negative controls required')
    return copy.deepcopy(entries)


def _record(text, normalizer_id):
    return {'text': text, 'normalized_text': normalize_text(text, normalizer_id=normalizer_id),
            'normalizer_id': normalizer_id}


def controls(catalogue, *, normalizer_id):
    entries = validate(catalogue)
    rows = []
    for entry in entries:
        compiled = matcher.compile_rules([entry], normalizer_id=normalizer_id)
        for field, expected in [('positive_examples', True), ('negative_examples', False)]:
            for text in entry[field]:
                hit = bool(matcher.hits(_record(text, normalizer_id), compiled))
                rows.append({'event_class': entry['id'], 'text': text,
                             'expected': expected, 'matched': hit, 'passed': hit == expected})
    return rows


def recommend(catalogue, evidence_payload, draft, *, normalizer_id):
    """Independent Background scan plus draft hints; never send audit rows to LLM."""
    entries = validate(catalogue)
    compiled = matcher.compile_rules(entries, normalizer_id=normalizer_id)
    evidence = {entry['id']: [] for entry in entries}
    seen = set()
    for decision in ('include', 'uncertain'):
        for row in evidence_payload[decision]:
            sid = row['source_id']
            if type(sid) is not int or sid in seen or not isinstance(row['text'], str):
                raise ValueError('Unique numeric Background evidence IDs and original text required')
            seen.add(sid)
            for event in matcher.hits(_record(row['text'], normalizer_id), compiled):
                evidence[event].append(sid)
    hints = {entry['id']: [] for entry in entries}
    topics = draft.get('result', draft).get('topics', [])
    for topic in topics:
        # Do not let existing keywords or internal review metadata select packs.
        text = '\n'.join(topic.get(k, '') for k in ('name', 'mechanism'))
        for event in matcher.hits(_record(text, normalizer_id), compiled):
            hints[event].append(topic['id'])
    packs = []
    for entry in entries:
        key = entry['id']
        if evidence[key] or hints[key]:
            packs.append({**copy.deepcopy(entry), 'background_evidence_ids': evidence[key],
                          'draft_topic_hints': hints[key],
                          'selection_basis': 'background_and_or_draft_lexical_match_only'})
    return {'version': VERSION, 'catalogue_version': catalogue['version'],
            'catalogue_sha256': digest(catalogue), 'normalizer_id': normalizer_id,
            'evidence_payload_sha256': digest(evidence_payload), 'draft_sha256': digest(draft),
            'catalogue_index': [{'id': e['id'], 'label': e['label']} for e in entries],
            'recommended_packs': packs,
            'instructions': 'Recommendations and synthetic examples are retrieval aids, not evidence. '
                'Decide asset relevance from original Background. Consider supported omissions independently '
                'of draft topics; retain the economic admission gate. Apply, adapt or reject packs; '
                'flag missing classes. Do not copy another asset reaction strength or create a topic '
                'because a class matches. Final rules require actual matcher checks. '
                'Unselected classes in the index are not presumed irrelevant.'}


def model_context(recommendations):
    """Metadata allowlist: file hashes, normalizer IDs and local paths stay local."""
    return {k: copy.deepcopy(recommendations[k]) for k in
            ('catalogue_index', 'recommended_packs', 'instructions')}

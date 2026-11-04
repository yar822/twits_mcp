"""Explicit conditional opposite-pattern links; finite offline artifact revision."""
import argparse
import copy
import json
from pathlib import Path
import shutil

from .worldview_builder import load, now, save
from .topic_router_benchmark import digest


def validate_links(story, mechanics, evidence):
    patterns = {}
    for field, direction in [('high_positive_patterns', 'positive'), ('high_negative_patterns', 'negative')]:
        for p in story[field]:
            if not p.get('pattern_id') or p['pattern_id'] in patterns or p['direction'] != direction:
                raise ValueError('Invalid/duplicate pattern ID or direction')
            if p['mechanic_id'] not in mechanics or p['mechanic_id'] not in story['mechanic_ids']:
                raise ValueError('Unknown story mechanic')
            if not p['evidence_ids'] or not set(p['evidence_ids']).issubset(evidence):
                raise ValueError('Unknown pattern evidence')
            patterns[p['pattern_id']] = p
    covered, pair_ids = set(), set()
    for pair in story['opposite_pattern_links']:
        if not pair.get('pair_id') or pair['pair_id'] in pair_ids:
            raise ValueError('Invalid/duplicate pair ID')
        pair_ids.add(pair['pair_id'])
        try:
            pos, neg = patterns[pair['positive_pattern_id']], patterns[pair['negative_pattern_id']]
        except KeyError as exc:
            raise ValueError('Dangling opposite-pattern link') from exc
        if pos['direction'] != 'positive' or neg['direction'] != 'negative':
            raise ValueError('Pair must link opposing signs')
        if not pos['mechanic_id'] == neg['mechanic_id'] == pair['mechanic_id']:
            raise ValueError('Opposite inference must stay within the same mechanic')
        if pos['opposite_pattern_id'] != neg['pattern_id'] or neg['opposite_pattern_id'] != pos['pattern_id']:
            raise ValueError('Pattern links must be reciprocal')
        if pair['magnitude_symmetry'] != 'not_assumed' or pair['expected_return_percent'] is not None:
            raise ValueError('Opposite price magnitude cannot be assumed')
        if not pair['conditions'] or not pair['invalid_when']:
            raise ValueError('Conditions and invalidation criteria required')
        for direction in ('positive_to_negative', 'negative_to_positive'):
            confidence = pair['confidence'][direction]
            if confidence['level'] not in ('low', 'medium') or not confidence['reason']:
                raise ValueError('Opposite confidence must be explicit and conservative')
        covered.update((pos['pattern_id'], neg['pattern_id']))
    if covered != set(patterns):
        raise ValueError('Every pattern needs an opposite link')
    for p in patterns.values():
        inferred = p.get('inferred_from_pattern_id')
        if p['basis'] == 'inferred_opposite':
            if inferred != p['opposite_pattern_id'] or patterns[inferred]['basis'] == 'inferred_opposite':
                raise ValueError('Inferred opposite needs a non-circular source pattern')
        elif inferred is not None:
            raise ValueError('Observed/hypothesis pattern must not be falsely labelled derived')
    return True


def apply_revision(root, spec_path):
    original = load(root / 'worldview.json')
    spec = load(spec_path)
    if original.get('opposite_pattern_enrichment'):
        raise ValueError('Opposite links already added')
    if original['schema_version'] != 'story-worldview-v2' or digest(original) != spec['source_worldview_hash']:
        raise ValueError('Spec does not bind to this exact story worldview')
    if set(spec['stories']) != {s['id'] for s in original['result']['stories']}:
        raise ValueError('Every story must be covered')
    document = copy.deepcopy(original)
    mechanics = {m['id'] for m in document['result']['mechanics']}
    ids = set()
    for story in document['result']['stories']:
        story.update(copy.deepcopy(spec['stories'][story['id']]))
        validate_links(story, mechanics, set(document['evidence']))
        for field in ('high_positive_patterns', 'high_negative_patterns'):
            for p in story[field]:
                if p['pattern_id'] in ids:
                    raise ValueError('Pattern IDs must be globally unique')
                ids.add(p['pattern_id'])
    stamp = now()
    document['available_at_utc'] = stamp
    document['result']['opposite_inference_policy'] = spec['policy']
    document['opposite_pattern_enrichment'] = {'version': spec['version'], 'available_at_utc': stamp,
        'previous_available_at_utc': original['available_at_utc'], 'previous_worldview_hash': digest(original),
        'spec_hash': digest(spec), 'new_model_calls': 0, 'new_cost_usd': 0}
    cards = load(root / 'topic_cards.json')
    if cards['worldview_hash'] != digest(original):
        raise ValueError('Topic-card parent binding mismatch')
    for topic in cards['topics']:
        story = next(s for s in document['result']['stories'] if s['id'] == topic['id'])
        topic['opposite_pattern_links'] = copy.deepcopy(story['opposite_pattern_links'])
    cards['worldview_hash'] = digest(document)
    cards['opposite_inference_policy'] = spec['policy']
    pairs = sum(len(s['opposite_pattern_links']) for s in document['result']['stories'])
    metadata = {'stories': len(document['result']['stories']), 'pattern_pairs': pairs, 'patterns': len(ids),
        'new_model_calls': 0, 'new_cost_usd': 0, 'magnitude_symmetry': 'not_assumed',
        'previous_worldview_hash': digest(original), 'worldview_hash': digest(document)}
    summary = load(root / 'summary.json')
    summary.update(worldview_hash=digest(document), topic_cards_hash=digest(cards), opposite_patterns=metadata)
    lines = ['\n## Conditional opposite-pattern links', '',
        'Direction reversals concern one specified mechanism. They are not automatic reversals of a story\'s net price effect or equal-sized returns. Existing observed examples and confidence are preserved.']
    for story in document['result']['stories']:
        patterns = {p['pattern_id']: p for f in ('high_positive_patterns', 'high_negative_patterns') for p in story[f]}
        lines += ['', '### ' + story['name']]
        for pair in story['opposite_pattern_links']:
            lines += ['', '**' + pair['pair_id'] + '** — mechanic: ' + pair['mechanic_id']]
            for key in ('positive_pattern_id', 'negative_pattern_id'):
                p = patterns[pair[key]]
                lines += ['', '- ' + p['pattern_id'] + ' (' + p['basis'] + '): ' + p['text'],
                          '  - Opposite: ' + p['opposite_pattern_id'] + '; inferred from: ' + str(p.get('inferred_from_pattern_id'))]
            lines += ['', 'Conditions: ' + '; '.join(pair['conditions']), '', 'Invalid/uncertain when: ' + '; '.join(pair['invalid_when']),
                      '', 'Directional confidence: ' + json.dumps(pair['confidence']), '', 'Magnitude symmetry: not assumed. Expected return: not estimated.']
    lines += ['', '### Inference policy', '', *spec['policy']]
    report = (root / 'report.md').read_text(encoding='utf8') + '\n'.join(lines) + '\n'
    backup = root / 'history' / ('before_opposites_' + digest(original)[:12])
    backup.mkdir(parents=True, exist_ok=False)
    for name in ('worldview.json', 'topic_cards.json', 'summary.json', 'report.md'):
        shutil.copy2(root / name, backup / name)
    save(root / 'worldview.json', document)
    save(root / 'topic_cards.json', cards)
    save(root / 'summary.json', summary)
    save(root / 'opposite_pattern_spec.json', spec)
    (root / 'report.md').write_text(report, encoding='utf8')
    save(root / 'opposite_pattern_review.json', {**metadata, 'backup_directory': str(backup.resolve()),
         'reviewed_at_utc': stamp, 'retrieval_rules_changed': False, 'historical_examples_changed': False,
         'source_cutoff_changed': False, 'MCP_published': False})
    return metadata


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--worldview-dir', type=Path, required=True)
    p.add_argument('--spec', type=Path, required=True)
    args = p.parse_args()
    print(json.dumps(apply_revision(args.worldview_dir, args.spec), indent=2))


if __name__ == '__main__':
    main()

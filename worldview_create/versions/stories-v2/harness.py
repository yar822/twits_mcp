"""File-only story-worldview revisions and explicit Boolean retrieval previews."""
import argparse
import copy
import json
from pathlib import Path
import re

from .topic_router_benchmark import digest, save
from .worldview_builder import load, now


def normalize(text):
    return re.sub(r'\s+', ' ', re.sub(r'[‐‑–—-]', ' ', text)).casefold().strip()


def occurrences(text, terms):
    result = []
    for term in terms:
        phrase = normalize(term)
        for match in re.finditer(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)', text):
            result.append((match.start(), match.end(), term))
    return result


def matching_rules(text, story, groups):
    """OR clauses; AND groups per clause; OR literal phrases per group.

    A complete match must fit within one bounded word window. This reduces
    accidental combinations across digest sections without claiming semantics.
    """
    text = normalize(text)
    hits = []
    for rule in story['retrieval']['any_of']:
        found = {g: occurrences(text, groups[g]) for g in rule['all_of']}
        if not all(found.values()):
            continue
        cap = rule.get('max_span_words', 40)
        witness = None
        for start in sorted({s for matches in found.values() for s, _, _ in matches}):
            choices = {}
            for group, matches in found.items():
                choices[group] = next((m for m in sorted(matches) if m[0] >= start), None)
            if not all(choices.values()):
                continue
            end = max(m[1] for m in choices.values())
            if len(text[start:end].split()) <= cap:
                witness = {g: m[2] for g, m in choices.items()}
                break
        if witness:
            hits.append({'rule_id': rule['id'], 'route': rule['route'], 'matched_terms': witness})
    return hits


def validate_spec(spec, source):
    if spec['asset'] != source['result']['asset']:
        raise ValueError('Asset mismatch')
    if len({s['id'] for s in spec['stories']}) != len(spec['stories']):
        raise ValueError('Duplicate story IDs')
    old = {d['id'] for d in source['result']['drivers']}
    known = set(source['evidence'])
    mechanics = {m['id'] for m in spec['mechanics']}
    for story in spec['stories']:
        if not set(story['derived_from']).issubset(old):
            raise ValueError('Unknown parent driver')
        if not story['evidence_ids'] or not set(story['evidence_ids']).issubset(known):
            raise ValueError('Unknown reviewed evidence')
        if not set(story['mechanic_ids']).issubset(mechanics):
            raise ValueError('Unknown mechanic')
        if not story['retrieval']['any_of']:
            raise ValueError('Story needs retrieval clauses')
        for rule in story['retrieval']['any_of']:
            if len(rule['all_of']) < 2 or len(set(rule['all_of'])) != len(rule['all_of']):
                raise ValueError('At least two distinct AND groups required')
            if not set(rule['all_of']).issubset(spec['term_groups']):
                raise ValueError('Unknown matching group')
            if rule['route'] not in ('direct_asset', 'macro_bridge') or not 5 <= rule.get('max_span_words', 40) <= 60:
                raise ValueError('Invalid retrieval route/window')
        for field in ('high_positive_patterns', 'high_negative_patterns', 'reaction_examples'):
            for pattern in story[field]:
                if not pattern['evidence_ids'] or not set(pattern['evidence_ids']).issubset(known):
                    raise ValueError('Unknown pattern evidence')
    for group in spec['term_groups'].values():
        if not group or any(not isinstance(t, str) or not t.strip() for t in group):
            raise ValueError('Empty matching terms')
    return True


def build(source_root, spec_path, output):
    original = load(source_root / 'worldview.json')
    spec = load(spec_path)
    validate_spec(spec, original)
    if output.exists():
        raise ValueError('Use a new revision directory; do not overwrite artifacts')
    document = {'schema_version': 'story-worldview-v2', 'artifact_version': spec['artifact_version'],
                'available_at_utc': now(), 'source_cutoff_exclusive_utc': original['source_cutoff_exclusive_utc'],
                'construction_method': 'source-grounded editorial restructuring; no new LLM inference',
                'provenance': {'parent_path': str((source_root / 'worldview.json').resolve()),
                               'parent_worldview_hash': digest(original), 'spec_hash': digest(spec),
                               'original_model': original['model'], 'new_model_calls': 0,
                               'original_available_at_utc': original['available_at_utc']},
                'result': {k: copy.deepcopy(spec[k]) for k in ('asset', 'direction_definition', 'summary',
                           'mechanics', 'stories', 'story_links', 'event_policy', 'selection_policy')},
                'historical_context': copy.deepcopy(original['result']['regime_changes']),
                'evidence': copy.deepcopy(original['evidence']),
                'limitations': original['limitations'] + [
                    'New schema needs an explicit consumer adapter; legacy flat keyword readers cannot implement these rules.',
                    'Boolean matches only propose candidates, not semantic relevance, novelty, impact or direction.',
                    'A no-match is not an irrelevant judgment; new drivers and paraphrases need semantic review.']}
    cards = {'schema_version': 'story-topic-cards-v2', 'asset': spec['asset'],
             'worldview_hash': digest(document), 'cutoff_exclusive_utc': document['source_cutoff_exclusive_utc'],
             'term_groups': spec['term_groups'],
             'matching_semantics': 'OR any_of clauses; AND all_of groups; OR literal terms within each group; case insensitive phrase/word boundaries; hyphens normalized; bounded word window.',
             'topics': [{k: s[k] for k in ('id', 'name', 'hypothesis', 'mechanic_ids', 'retrieval', 'semantic_checks')}
                        for s in spec['stories']], 'selection_policy': spec['selection_policy']}
    sources = load(source_root / 'selected_sources.json')
    latest = load(sorted(source_root.glob('attempt_*.json'))[-1])
    sources += latest.get('supplementary_sources', [])
    previews = []
    for source in sources:
        matches = [{'story_id': s['id'], 'rules': found} for s in spec['stories']
                   if (found := matching_rules(source['text'], s, spec['term_groups']))]
        previews.append({'headline_id': source['id'], 'publication_time_utc': source['publication_time'],
                         'matches': matches, 'status': 'candidate_pending_semantic_review' if matches else 'unmatched_requires_sampling_review',
                         'event_id': None, 'impact': 'pending'})
    output.mkdir(parents=True)
    save(output / 'worldview.json', document)
    save(output / 'topic_cards.json', cards)
    save(output / 'revision_spec.json', spec)
    save(output / 'retrieval_preview.json', previews)
    summary = {'input_evidence_records': len(previews), 'matched_records': sum(bool(p['matches']) for p in previews),
               'unmatched_records': sum(not p['matches'] for p in previews),
               'multi_story_records': sum(len(p['matches']) > 1 for p in previews),
               'stories': len(spec['stories']), 'new_model_calls': 0, 'new_cost_usd': 0,
               'headline_classification_run': False, 'MCP_published': False,
               'worldview_hash': digest(document), 'topic_cards_hash': digest(cards)}
    save(output / 'summary.json', summary)
    lines = ['# Gold/GD worldview — story revision v2', '', spec['summary'], '',
             spec['direction_definition'], '', 'Evidence cutoff: ' + document['source_cutoff_exclusive_utc'] + ' exclusive, UTC. Existing reviewed Market Feed evidence only.', '',
             'Story associations can overlap; one event is counted once. Matching is candidate retrieval, not classification.', '']
    for s in spec['stories']:
        lines += ['## ' + s['name'], '', s['hypothesis'], '', 'Mechanics: ' + ', '.join(s['mechanic_ids']), '', 'Scope: ' + s['boundary'], '']
        for field, label in [('high_positive_patterns', 'High positive'), ('high_negative_patterns', 'High negative')]:
            for pattern in s[field]:
                lines += [label + ': ' + pattern['text'] + ' (' + pattern['basis'] + ')', '']
        lines += ['AND/OR retrieval alternatives:']
        for rule in s['retrieval']['any_of']:
            expr = ' AND '.join('(' + ' OR '.join(spec['term_groups'][g]) + ')' for g in rule['all_of'])
            lines += ['- ' + rule['id'] + ' [' + rule['route'] + ']: ' + expr]
        lines += ['', 'Semantic checks: ' + '; '.join(s['semantic_checks']), '', 'Sources: ' + ', '.join(
            '[' + i + '](' + original['evidence'][i]['permalink'] + ')' for i in s['evidence_ids']), '']
    lines += ['## Event and selection rules', '', *spec['event_policy'], '', *spec['selection_policy'], '',
              '## Preview scope', '', json.dumps(summary, ensure_ascii=False), '',
              'Preview counts describe retrieval only in the 101 previously supplied evidence records; this is not a full-history evaluation or classification run. No model requests, Telegram fetches, other-asset recalculation or MCP process changes.']
    (output / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--spec', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.spec, args.output), indent=2))


if __name__ == '__main__':
    main()

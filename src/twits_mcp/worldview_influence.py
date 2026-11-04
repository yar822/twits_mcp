"""Enrich reviewed story artifacts from frozen cached headlines; no model/network calls."""
import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import shutil

from .worldview_builder import load, now, save
from .topic_router_benchmark import digest


def validate_example(example, sources, start, cutoff):
    ids = [example['headline_id'], *example.get('context_headline_ids', [])]
    for ident in ids:
        if ident not in sources:
            raise ValueError('Unknown cached headline: ' + ident)
        row = sources[ident]
        if row['channel'] != 'marketfeed' or not start <= row['publication_time'] < cutoff:
            raise ValueError('Wrong channel or out-of-window evidence')
    if example['direction'] not in ('positive', 'negative', 'steady', 'not_reported'):
        raise ValueError('Invalid reaction direction')
    if example['attribution'] not in ('explicit_reported_link', 'joint_reported_link',
                                      'contextual_pair', 'reported_support_without_magnitude',
                                      'flow_context_no_price_reaction'):
        raise ValueError('Invalid attribution class')
    move = example.get('reported_move')
    if move:
        if move['unit'] != 'percent' or not move['period'] or not move['source_phrase']:
            raise ValueError('Reaction needs its unit, period and verbatim numerical source phrase')
        if move['source_phrase'] not in sources[example['headline_id']]['text']:
            raise ValueError('Reported magnitude is not supported by verbatim source')
        value = move['value']
        if type(value) not in (int, float) or not math.isfinite(value) or not re.search(
                r'(?<![\d.])' + re.escape(format(abs(value), 'g')) + r'\s*%', move['source_phrase']):
            raise ValueError('Numerical value differs from source phrase')
        if example['direction'] not in ('positive', 'negative') or (move['value'] > 0) != (example['direction'] == 'positive'):
            raise ValueError('Inconsistent reported sign')
    if not example.get('limitation') or not example.get('lesson'):
        raise ValueError('Example needs lesson and limitation')


def enrich(root, cache_root, spec_path):
    before = load(root / 'worldview.json')
    if before.get('influence_enrichment'):
        raise ValueError('Already enriched; use an explicit new enrichment revision')
    if before['schema_version'] != 'story-worldview-v2':
        raise ValueError('Expected story worldview v2')
    spec = load(spec_path)
    if set(spec['stories']) != {s['id'] for s in before['result']['stories']}:
        raise ValueError('Influence guidance must cover exactly every story')
    summary_path = cache_root / 'preparation_summary.json'
    audit = cache_root / 'candidate_audit.jsonl'
    checksum = hashlib.sha256(audit.read_bytes()).hexdigest()
    if checksum != load(summary_path)['candidate_audit_sha256']:
        raise ValueError('Cached audit checksum changed')
    sources = {r['id']: r for r in map(json.loads, audit.read_text(encoding='utf8').splitlines())}
    start = load(cache_root / 'recipe.json')['start_utc']
    cutoff = before['source_cutoff_exclusive_utc']
    if cutoff != load(cache_root / 'recipe.json')['cutoff_exclusive_utc']:
        raise ValueError('Cache window differs from worldview')
    doc = copy.deepcopy(before)
    used = set()
    observations = {}
    for story in doc['result']['stories']:
        addition = spec['stories'][story['id']]
        for key in ('historical_reactions', 'counterexamples'):
            if not addition.get(key):
                raise ValueError('Every story requires reactions/context and counterexamples')
            result = []
            for example in addition[key]:
                validate_example(example, sources, start, cutoff)
                identity = example['observation_id']
                signature = (example['headline_id'], example['reported_move'], example['direction'])
                if identity in observations and observations[identity] != signature:
                    raise ValueError('Shared observation is inconsistent across stories')
                observations[identity] = signature
                row = sources[example['headline_id']]
                record = {**copy.deepcopy(example), 'publication_time_utc': row['publication_time'],
                          'permalink': row['permalink'], 'headline_text': row['text'],
                          'event_time_utc': None, 'canonical_event_id': None,
                          'event_time_note': 'Use the stated historical period; publication is not necessarily event onset or return-window start.'}
                result.append(record)
                used.update([example['headline_id'], *example.get('context_headline_ids', [])])
            story[key] = result
        guide = addition['influence_guidance']
        if guide['expected_return_percent'] is not None:
            raise ValueError('Sparse headline examples cannot calibrate expected returns')
        confidence = guide['confidence']
        if any(confidence[k] not in ('low', 'medium', 'high', 'not_estimated')
               for k in ('mechanism', 'relative_power', 'isolated_magnitude')) or not confidence['reason']:
            raise ValueError('Confidence must distinguish mechanism/power/isolated magnitude')
        story['influence_guidance'] = copy.deepcopy(guide)
    for ident in used:
        doc['evidence'][ident] = copy.deepcopy(sources[ident])
    stamp = now()
    doc['available_at_utc'] = stamp
    doc['influence_enrichment'] = {'version': spec['version'], 'available_at_utc': stamp,
        'previous_worldview_hash': digest(before), 'spec_hash': digest(spec), 'cache_audit_sha256': checksum,
        'cache_path': str(audit.resolve()), 'new_model_calls': 0, 'new_cost_usd': 0,
        'unique_observations': len(observations), 'referenced_cached_headlines': len(used)}
    doc['result']['influence_guidance_policy'] = copy.deepcopy(spec['policy'])
    cards = load(root / 'topic_cards.json')
    if cards['worldview_hash'] != digest(before):
        raise ValueError('Existing cards are not bound to the current worldview')
    for topic in cards['topics']:
        story = next(s for s in doc['result']['stories'] if s['id'] == topic['id'])
        guide = story['influence_guidance']
        topic['influence_hint'] = {k: guide[k] for k in ('potential_power', 'guideline', 'confidence')}
        topic['influence_hint']['expected_return_percent'] = None
        topic['influence_hint']['evidence_in_full_worldview'] = story['id']
    cards['worldview_hash'] = digest(doc)
    summary = load(root / 'summary.json')
    summary.update(worldview_hash=digest(doc), topic_cards_hash=digest(cards), influence_enrichment=doc['influence_enrichment'],
                   stories_with_guidance=len(spec['stories']))
    lines = ['\n## Historical influence guidance', '',
             'Reported headline reactions below are examples, not calibrated future returns. All publication times are UTC. Shared observation IDs identify reused evidence, not independent shocks.']
    for story in doc['result']['stories']:
        guide = story['influence_guidance']
        lines += ['', '### ' + story['name'], '', '**Potential influence:** ' + guide['potential_power'], '', guide['guideline'], '',
                  '**Confidence:** ' + json.dumps(guide['confidence'], ensure_ascii=False), '',
                  '**High-power conditions:** ' + '; '.join(guide['high_power_conditions']), '',
                  '**Reduce power when:** ' + '; '.join(guide['reduce_power_when'])]
        for key, label in [('historical_reactions', 'Historical reactions/context'), ('counterexamples', 'Counterexamples and limits')]:
            lines += ['', '**' + label + '**', '']
            for ex in story[key]:
                move = ex['reported_move']
                magnitude = json.dumps(move, ensure_ascii=False) if move else 'No numerical gold reaction supplied'
                lines += ['- [' + ex['headline_id'] + '](' + ex['permalink'] + ') — ' + ex['publication_time_utc'] + ': ' + ex['headline_text'].replace('\n', ' '),
                          '  - Reported move: ' + magnitude + '; attribution: ' + ex['attribution'] + '; shared observation: ' + ex['observation_id'],
                          '  - Lesson: ' + ex['lesson'] + ' Limitation: ' + ex['limitation']]
    lines += ['', '### Interpretation rules', '', *spec['policy'], '',
              'No headline classification, full-history processing, new LLM requests, Telegram fetches, other-asset recalculation, MCP publication or process management.']
    report = (root / 'report.md').read_text(encoding='utf8') + '\n'.join(lines) + '\n'
    backups = root / 'history' / ('before_influence_' + digest(before)[:12])
    backups.mkdir(parents=True, exist_ok=False)
    for name in ('worldview.json', 'topic_cards.json', 'summary.json', 'report.md', 'revision_review.json'):
        if (root / name).exists():
            shutil.copy2(root / name, backups / name)
    save(root / 'worldview.json', doc)
    save(root / 'topic_cards.json', cards)
    save(root / 'summary.json', summary)
    save(root / 'influence_spec.json', spec)
    (root / 'report.md').write_text(report, encoding='utf8')
    save(root / 'influence_review.json', {'version': spec['version'], 'reviewed_at_utc': stamp,
        'cache_checksum_verified': True, 'old_worldview_hash': digest(before), 'new_worldview_hash': digest(doc),
        'backup_directory': str(backups.resolve()), 'all_story_ids_covered': True,
        'source_cutoff_preserved': True, 'retrieval_rules_changed': False, 'retrieval_preview_changed': False,
        'historical_reaction_slots': sum(len(s['historical_reactions']) for s in doc['result']['stories']),
        'counterexample_slots': sum(len(s['counterexamples']) for s in doc['result']['stories']),
        'new_model_calls': 0, 'new_cost_usd': 0})
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--worldview-dir', required=True, type=Path)
    p.add_argument('--cache-dir', required=True, type=Path)
    p.add_argument('--spec', required=True, type=Path)
    a = p.parse_args()
    print(json.dumps(enrich(a.worldview_dir, a.cache_dir, a.spec), indent=2))


if __name__ == '__main__':
    main()

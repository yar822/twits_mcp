"""One failed-only semantic review of paired group-pilot disagreements, then offline report."""
import argparse
import copy
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
from pathlib import Path

from . import gold_context_pilot as previous
from . import gold_group_pilot as pilot
from . import worldview_harness as h
from .gold_role_pilot import guards
from .gold_story_judge import read_jsonl

REVIEW_CRITERIA = '''Semantic-review revision 1. Review only these paired-strength disagreements, independently; no earlier model answers or preferred labels are supplied. Use the source_comparison facts when present, and verify their exact citations. Distinguish current scheduled operation terms from an already-announced program; a claim of tripling must identify the actual prior official denominator and cannot substitute for the packet's cited most recent official terms. A preview's expected size is not an official commitment, but an in-range scheduled operation does not establish an unexpected new program. Do not infer a structural program change from a large operation alone. If no consequential new program/market-access consequence beyond an anticipated operation is established, do not call it a new High structural expansion. Conversely, offsetting growth news may change net Gold direction or confidence, but must not erase the materiality of a genuinely large actual national inflation surprise. Judge ordinary yield-level observations under the existing calibration, without inventing a cause or a special significance from a round number. Explain the actual increment in the short why. Preserve uncertainty; do not target counts or infer significance from a later return.'''


def rows_by_id(path):
    return {r['id']: r for r in read_jsonl(path)}


def evidence_record(target, ident):
    packet = target['event_packet']
    return next(r for r in [*packet['members'], *packet['baseline']] if r['id'] == ident)


def comparison_claim(target, ident, quote, meaning):
    record = evidence_record(target, ident)
    if quote not in record['text']:
        raise ValueError('Comparison fact must use an exact cached source quote')
    return {'source_id': ident, 'at': record['at'], 'quote': quote, 'comparison_fact': meaning}


def prepare(root):
    guards(root)
    destination = root / 'semantic_review'
    if destination.exists():
        raise ValueError('Only one semantic review round; do not overwrite it')
    for arm in ('refined_forward', 'refined_reverse'):
        if list((root / arm / 'batches').glob('*/review.json')):
            raise ValueError('Main already consumed a failed-only review; no additional semantic review allowed')
    inputs = h.load(root / 'inputs.json')
    forward = rows_by_id(root / 'refined_forward/judgments.jsonl')
    reverse = rows_by_id(root / 'refined_reverse/judgments.jsonl')
    failed = {ident for ident in forward if forward[ident]['strength'] != reverse[ident]['strength']}
    targets = [copy.deepcopy(t) for t in inputs['payload']['targets'] if inputs['source_ids'][str(t['i'])] in failed]
    for target in targets:
        if target.get('event_packet', {}).get('event_group_id') == 'gold-event:treasury-buyback-operation-20260909':
            target['source_comparison'] = [
                comparison_claim(target, 'marketfeed:1021276', 'TO AT LEAST DOUBLE BUYBACKS OF 10- TO 30-YEAR DEBT FROM SEPTEMBER 9',
                                 'Program expansion and broad maturity coverage were already reported on August 19; not first announced in September packet.'),
                comparison_claim(target, 'marketfeed:1033980', 'WALL STREET EXPECTS $5-$6 BILLION OPERATION',
                                 'Pre-event analyst forecast range; expectation, not an official prior capacity cap.'),
                comparison_claim(target, 'marketfeed:1034542', 'US PREVIOUSLY SAID BUYBACK TO BE AT LEAST $4B PER OPERATION',
                                 'Current official report cites prior official minimum of $4bn; not a $2bn baseline and not a maximum.'),
                comparison_claim(target, 'marketfeed:1034548', 'UP TO $6 BLN IN 10 TO 20 YR LIQUIDITY BUYBACK OPERATION ON SEPTEMBER 10TH',
                                 'Official amount for one dated operation; its maturity segment lies inside the previously reported program coverage.'),
                comparison_claim(target, 'marketfeed:1034565', 'BUYBACK ANNOUNCEMENT BUILDS ON PRIOR ENHANCEMENTS',
                                 'Contemporaneous report describes continuation of prior enhancements, not a separately evidenced new program regime.'),
            ]
    ids = {t['i']: inputs['source_ids'][str(t['i'])] for t in targets}
    priors = {i: {int(k) if str(k).isdigit() else k: v for k, v in inputs['prior_ids'][str(i)].items()} for i in ids}
    data = pilot.arm_data(inputs, 'refined_forward')
    data['criteria']['judge'] += '\n' + REVIEW_CRITERIA
    payload = {**inputs['payload'], 'targets': targets}
    pilot.validate_inputs({'payload': payload})
    h.save(destination / 'inputs.json', {'data': data, 'payload': payload, 'source_ids': ids, 'prior_ids': priors})
    h.save(destination / 'manifest.json', {'failed_ids': sorted(failed), 'failed_basis': 'paired strength disagreement',
        'input_hash': h.digest(h.load(destination / 'inputs.json')),
        'prompt_revision': 'v2.4-semantic-review-1', 'max_review_rounds': 1,
        'stability_plan': 'Same failed targets, two orderings, no original labels in requests; completed stable main targets are never rejudged'})
    (destination / 'prompt.txt').write_text(h.protocol_for(data).prompt('judge', 'GC1!', data['criteria']['judge']), encoding='utf8')


def run(root, key):
    guards(root); review = root / 'semantic_review'; inputs = h.load(review / 'inputs.json')
    if h.digest(inputs) != h.load(review / 'manifest.json')['input_hash']:
        raise ValueError('Review input changed')
    data = inputs['data']; wire = h.protocol_for(data)
    if wire.prompt('judge', 'GC1!', data['criteria']['judge']) != (review / 'prompt.txt').read_text(encoding='utf8'):
        raise ValueError('Frozen review prompt changed')
    pilot.validate_inputs(inputs)
    policy = h.Policy(workers=2, providers=(h.Provider('inference-net/fp8', 'InferenceNet', 2, 'fp8'),), max_cost_usd=.25)
    tasks = []
    ids = {int(i): ident for i, ident in inputs['source_ids'].items()}
    priors = {int(i): {int(k) if str(k).isdigit() else k: v for k, v in d.items()} for i, d in inputs['prior_ids'].items()}
    for arm in ('refined_forward', 'refined_reverse'):
        targets = list(inputs['payload']['targets'])
        if arm.endswith('reverse'): targets.reverse()
        tasks.append((arm, h.Task('disputed-only-' + arm, 'judge', 'review', {**inputs['payload'], 'targets': targets}, ids, priors)))
    with ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context('spawn')) as pool:
        for arm, task in tasks:
            dispatcher = h.Dispatcher(review / arm, data, policy, key)
            outcome = dispatcher.run([task], pool)[0]  # No repair or further model review after this.
            rows = [{'id': ident, **(outcome['valid'].get(str(i)) or {'strength': 'pending'}),
                     'processing_status': 'completed' if str(i) in outcome['valid'] else 'processing_failed',
                     'processing_error': outcome['errors'].get(str(i)), 'protocol_version': wire.VERSION,
                     'prompt_revision': 'v2.4-semantic-review-1',
                     'prompt_hash': h.digest(wire.prompt('judge', 'GC1!', data['criteria']['judge'])),
                     'model': policy.model, 'classified_at_utc': outcome['available_at_utc']}
                    for i, ident in ids.items()]
            h.rows(review / arm / 'judgments.jsonl', rows)
            print(arm, dict(Counter(r['strength'] for r in rows)), flush=True)
    guards(root)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--execute', action='store_true'); parser.add_argument('--key-file', type=Path)
    args = parser.parse_args()
    if args.execute:
        if not args.key_file or not args.key_file.is_file(): raise ValueError('Private key file required')
        run(args.output, args.key_file)
    else:
        prepare(args.output)

"""Finite 20-unit event-group comparison; no adapter, collection or publication."""
import argparse
import copy
from pathlib import Path

from . import gold_context_pilot as previous
from . import worldview_harness as h
from . import worldview_story_grouped as grouped
from .gold_role_pilot import guards, file_hash
from .gold_story_judge import read_jsonl

PREVIOUS = Path('research/headline_judging/gold/gold_roles_v23_context24_20261022')
PROFILE = Path('config/worldview_judging/gold_story_v2_4.json')
GROUPS = (
    {'id': 'gold-event:fed-chair-speech-20260828',
     'sample_ids': ('1026988', '1026966', '1026969'),
     'members': ('1026966', '1026969', '1026970', '1026971', '1026978', '1026979', '1026980',
                 '1026984', '1026985', '1026986', '1026987', '1026988'),
     'baseline': ('1026918', '1026937', '1026962')},
    {'id': 'gold-event:treasury-program-expansion-20260819',
     'sample_ids': ('1021276', '1021144'),
     'members': ('1021144', '1021155', '1021276'), 'baseline': ()},
    {'id': 'gold-event:treasury-buyback-operation-20260909',
     'sample_ids': ('1034589', '1034542'),
     'members': ('1034542', '1034548', '1034557', '1034558', '1034563', '1034565', '1034589'),
     'baseline': ('1021276', '1033782', '1033980')},
)


def packet_target(spec, sources, i):
    members = sorted([sources[n] for n in spec['members']], key=lambda r: (r['at'], r['id']))
    baseline = sorted([sources[n] for n in spec['baseline']], key=lambda r: (r['at'], r['id']))
    target = {'i': i, 'at': members[-1]['at'], 'source_id': spec['id'],
              'text': '\n\n'.join(r['text'] for r in members), 'earlier': [],
              'cached_source_context': baseline,
              'dedup_assessment': {'novelty': 'new', 'prior_alias': None},
              'event_packet': {'event_group_id': spec['id'], 'members': members, 'baseline': baseline}}
    grouped.enrich_target(target)
    return target


def validate_inputs(inputs):
    previous.validate_context(inputs['payload'])
    for target in inputs['payload']['targets']:
        grouped.validate_packet(target)


def arm_data(inputs, arm):
    data = copy.deepcopy(inputs['data'])
    if arm == 'context_control':
        profile = h.load(Path('config/worldview_judging/gold_story_v2_3.json'))
        data.update(criteria=profile['criteria'], wire_protocol=profile['wire_protocol'])
    return data


def prepare(root):
    if root.exists():
        raise ValueError('Use a fresh experiment directory')
    guards(PREVIOUS)
    old = h.load(PREVIOUS / 'inputs.json'); old_ids = {int(i): s for i, s in old['source_ids'].items()}
    audit = {r['id']: r for r in read_jsonl(PREVIOUS / 'sample_audit.jsonl')}
    sources = previous.load_sources(Path('data/market_twits.sqlite3'),
                                    {n for spec in GROUPS for key in ('members', 'baseline') for n in spec[key]})
    groups_for_id = {'marketfeed:' + n: spec for spec in GROUPS for n in spec['sample_ids']}
    targets, ids, priors, audits, emitted = [], {}, {}, [], set()
    for old_target in old['payload']['targets']:
        ident = old_ids[old_target['i']]; spec = groups_for_id.get(ident); i = len(targets)
        if spec:
            if spec['id'] in emitted:
                continue
            emitted.add(spec['id']); ident = spec['id']; target = packet_target(spec, sources, i)
            priors[i] = {}
            audits.append({'id': ident, 'category': 'grouped_event', 'publication_time': target['at'],
                           'earliest_publication_time': target['event_packet']['members'][0]['at'],
                           'sample_source_ids': ['marketfeed:' + n for n in spec['sample_ids']],
                           'members': target['event_packet']['members'], 'baseline': target['event_packet']['baseline']})
        else:
            target = copy.deepcopy(old_target); target['i'] = i
            priors[i] = old['prior_ids'][str(old_target['i'])]
            audits.append(audit[ident])
        targets.append(target); ids[i] = ident
    if len(targets) != 20:
        raise ValueError('Expected frozen 24-source sample collapsed to 20 units')
    profile = h.load(PROFILE); data = copy.deepcopy(old['data'])
    data.update(criteria=profile['criteria'], wire_protocol=profile['wire_protocol'])
    inputs = {'data': data, 'payload': {**old['payload'], 'targets': targets}, 'source_ids': ids, 'prior_ids': priors}
    validate_inputs(inputs)
    protected = h.load(PREVIOUS / 'protected_files.json')
    for p in (Path('src/twits_mcp/worldview_story_roles_context.py'),
              Path('config/worldview_judging/gold_story_v2_3.json'), PREVIOUS / 'inputs.json', PREVIOUS / 'summary.json'):
        protected[str(p.resolve())] = file_hash(p)
    h.save(root / 'protected_files.json', protected)
    h.save(root / 'inputs.json', inputs); h.rows(root / 'sample_audit.jsonl', audits)
    for arm in previous.ARMS:
        d = arm_data(inputs, arm)
        (root / (arm + '_prompt.txt')).write_text(h.protocol_for(d).prompt('judge', 'GC1!', d['criteria']['judge']), encoding='utf8')
    h.save(root / 'manifest.json', {
        'input_hash': h.digest(inputs), 'model': h.DEFAULT_MODEL, 'provider': 'inference-net/fp8',
        'batch_size': 20, 'sample_source_headlines': 24, 'judge_units': 20,
        'groups': list(GROUPS), 'arms': list(previous.ARMS),
        'stability_plan': 'Two v2.4 passes with identical 20 units and context, forward/reverse order; one batch each. No outcome-directed retuning.',
        'control': 'v2.3 with identical event packets; prior per-headline results are a different unit and cannot be directly compared as counts',
        'scope': 'Judge only, source-reviewed grouping; no model selection/dedup replay or full-history run',
        'availability': 'Group cutoff is latest member publication; earliest source time is not earliest High availability',
        'novelty_basis': 'Group novelty source reviewed; singleton novelty unchanged. Group materiality does not classify every member High.',
        'retrospective_framework': True, 'adapter_run': False, 'publication_changed': False,
        'default_changed': False, 'attempts': 'One main plus at most one failed-only review; bounded transport retries',
    })
    guards(root)


def run(root, key):
    validate_inputs(h.load(root / 'inputs.json'))
    previous.run(root, key, data_for_arm=arm_data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True); parser.add_argument('--execute', action='store_true')
    parser.add_argument('--key-file', type=Path); args = parser.parse_args()
    if args.execute:
        if not args.key_file or not args.key_file.is_file():
            raise ValueError('Private key file required')
        run(args.output, args.key_file)
    else:
        prepare(args.output)

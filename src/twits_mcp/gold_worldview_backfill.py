"""Finite cached Market Feed Gold backfill, preserving the corrected pilot."""
import argparse
import json
from collections import Counter
from pathlib import Path

from .btc_worldview_backfill import finalize_metadata
from .btc_worldview_refine import compact
from .gold_cached_repair import repair
from .gold_worldview_rules import annotate, VERSION
from .mx_worldview_backfill import prepare as prepare_cached, report as report_cached, verified, file_hash
from .mx_worldview_pilot import read_rows
from .worldview_harness import load, save, digest
from .storage import parse_utc


def prepare(database, pilot, output, start='2026-08-03T00:00:00Z', end=None, *, progress=False):
    inputs,_=verified(pilot,'GC1!')
    if (inputs['channel']!='marketfeed' or not inputs.get('judge_uses_dedup_context')
            or inputs.get('gold_source_guards')!=VERSION
            or inputs['provenance']['asset_profile_version']!='gold-usd-marketfeed-worldview-judge-v2'
            or any(r['channel']!='marketfeed' for w in inputs['weeks'] for r in w['messages']+w['history'])):
        raise ValueError('Use the completed Market Feed-only Gold v2 pilot')
    artifacts=load(pilot/'pilot_artifacts.json')
    for name,value in artifacts.items():
        if file_hash(pilot/name)!=value:raise ValueError('Corrected Gold pilot artifact changed: '+name)
    prepare_cached(database,pilot,output,start,end,instrument='GC1!',progress=progress,
                   channels={-1001263412188:'marketfeed'},candidate_refiner=annotate)
    data=load(output/'backfill_inputs.json')
    data['gold_source_guards']=VERSION
    save(output/'backfill_inputs.json',data)
    manifest=finalize_metadata(output)
    manifest['preserved_pilot_files'].update(artifacts)
    manifest['preserved_pilot_files']['pilot_artifacts.json']=file_hash(pilot/'pilot_artifacts.json')
    save(output/'backfill_manifest.json',manifest)
    return manifest


def report(root):
    manifest=load(root/'backfill_manifest.json');pilot=Path(manifest['pilot_root'])
    # Validate preserved decisions before consulting them, and never rewrite the pilot.
    for name,value in manifest['preserved_pilot_files'].items():
        if file_hash(pilot/name)!=value:raise ValueError('Preserved Gold pilot changed: '+name)
    verified(root/'new_weeks','GC1!')
    fresh=read_rows(root/'new_weeks/judgments.jsonl')
    fresh,repairs=repair(root/'new_weeks',fresh)
    corrected={r['id']:r for r in fresh}
    corrected.update({r['id']:r for r in read_rows(pilot/'refined/judgments.jsonl')})
    def finalize(records):
        # Only validated local release duplicates may be absent from refined pilot.
        absent=[r for r in records if r['id'] not in corrected]
        if absent:raise ValueError('Missing corrected Gold judgment')
        return compact([corrected[r['id']] for r in records])
    save(root/'backfill_audit.json',{'scope':'Local representation-only recovery of failed cached responses; unchanged corrected pilot reused. No additional model calls. Not an exhaustive materiality audit.',
        'cached_representation_repairs_new':len(repairs),'findings':[]})
    return report_cached(root,instrument='GC1!',label='Gold / USD (GD)',
        framework_label='Market Feed Gold worldview / v2 pipeline',compactor=finalize)


def verify_results(root):
    """Check final counts, sources, hashes and verbatim corrected pilot reuse."""
    manifest=load(root/'backfill_manifest.json');pilot=Path(manifest['pilot_root'])
    summary=load(root/'combined/summary.json');marker=load(root/'backfill_complete.json')
    if digest(summary)!=marker['summary_hash']:raise ValueError('Final summary changed')
    for name,value in marker['files'].items():
        if file_hash(root/name)!=value:raise ValueError('Final artifact changed: '+name)
    for name,value in manifest['preserved_pilot_files'].items():
        if file_hash(pilot/name)!=value:raise ValueError('Pilot changed: '+name)
    for name,value in load(root/'source_guards.json').items():
        if file_hash(Path(name))!=value:raise ValueError('Protected source changed: '+name)
    data=load(root/'backfill_inputs.json')
    pilot_data=load(pilot/'inputs.json')
    sources={r['id']:r for w in data['weeks']+pilot_data['weeks'] for r in w['messages']}
    decisions=read_rows(root/'combined/judgments.jsonl');by_id={r['id']:r for r in decisions}
    for row in decisions:
        source=sources[row['id']]
        if (row['channel']!='marketfeed' or row['text']!=source['text']
                or parse_utc(row['publication_time'])!=parse_utc(source['publication_time'])):
            raise ValueError('Final source changed')
    for row in read_rows(pilot/'refined/judgments.jsonl'):
        if by_id.get(row['id'])!=row:raise ValueError('Corrected pilot judgment changed')
    counts=Counter(r['strength'] for r in decisions)
    assert len(by_id)==len(decisions)==summary['counts']['retained']
    assert all(counts[k]==summary['counts'][k] for k in ('high','medium','low','pending'))
    assert read_rows(root/'combined/high.jsonl')==[r for r in decisions if r['strength']=='high']
    assert read_rows(root/'combined/pending.jsonl')==[r for r in decisions if r['pending']]
    result={'status':'passed','marketfeed_only':True,'source_ids_text_times_preserved':True,
        'corrected_pilot_reused_verbatim':True,'worldview_and_other_exports_unchanged':True,
        'final_checksums_verified':True,'judgment_counts':dict(counts),'extra_LLM_calls':0}
    save(root/'verification.json',result)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--pilot',type=Path,default=Path('research/headline_judging/gold/gold_worldview_oct12_18_harness_v2'))
    parser.add_argument('--database',type=Path,default=Path('data/market_twits.sqlite3'))
    parser.add_argument('--start',default='2026-08-03T00:00:00Z')
    parser.add_argument('--end-exclusive')
    parser.add_argument('--report',action='store_true')
    args=parser.parse_args()
    result=report(args.root) if args.report else prepare(args.database,args.pilot,args.root,args.start,args.end_exclusive,progress=True)
    print(json.dumps(result,indent=2))

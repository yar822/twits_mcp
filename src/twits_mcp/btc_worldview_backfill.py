"""Finite Market Feed-only BTC backfill with the frozen v2 pilot pipeline."""
import argparse
import json
from pathlib import Path

from .btc_worldview_pilot import improve_earlier_candidates
from .btc_worldview_refine import compact
from .mx_worldview_backfill import prepare as prepare_cached, report as report_cached, verified
from .worldview_harness import load, save, digest


def finalize_metadata(output):
    data=load(output/'backfill_inputs.json')
    data['provenance'].pop('database_read_for_rerun',None)
    data['provenance']['database_read_for_backfill']=True
    save(output/'backfill_inputs.json',data)
    manifest=load(output/'backfill_manifest.json')
    manifest['input_hash']=digest(data)
    save(output/'backfill_manifest.json',manifest)
    return manifest


def prepare(database, pilot, output, start='2026-08-03T00:00:00Z', end=None, *, progress=False):
    inputs,_=verified(pilot,'BTCUSD')
    if (inputs['channel']!='marketfeed' or not inputs.get('judge_uses_dedup_context')
            or inputs['provenance']['asset_profile_version']!='btc-marketfeed-worldview-judge-v2'
            or any(r['channel']!='marketfeed' for w in inputs['weeks'] for r in w['messages']+w['history'])):
        raise ValueError('Use the completed Market Feed-only BTC v2 pilot')
    prepare_cached(database,pilot,output,start,end,instrument='BTCUSD',progress=progress,
                   channels={-1001263412188:'marketfeed'},candidate_refiner=improve_earlier_candidates)
    return finalize_metadata(output)


def report(root):
    return report_cached(root,instrument='BTCUSD',label='BTC / USD',
                         framework_label='Market Feed BTC worldview / v2 pipeline',compactor=compact)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--pilot',type=Path,default=Path('research/headline_judging/btc/btc_worldview_oct12_18_harness_v2'))
    parser.add_argument('--database',type=Path,default=Path('data/market_twits.sqlite3'))
    parser.add_argument('--start',default='2026-08-03T00:00:00Z')
    parser.add_argument('--end-exclusive')
    parser.add_argument('--report',action='store_true')
    args=parser.parse_args()
    result=report(args.root) if args.report else prepare(args.database,args.pilot,args.root,args.start,args.end_exclusive,progress=True)
    print(json.dumps(result,indent=2))

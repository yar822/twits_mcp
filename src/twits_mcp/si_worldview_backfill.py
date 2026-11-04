"""Finite SI/USD-RUB cached backfill reusing the completed pilot unchanged."""
import argparse
import json
from pathlib import Path

from .mx_worldview_backfill import prepare as prepare_cached, report as report_cached


def prepare(database,pilot,output,start='2026-08-03T00:00:00Z',end=None,*,progress=False):
    return prepare_cached(database,pilot,output,start,end,instrument='USDRUB',progress=progress)


def report(root):
    return report_cached(root,instrument='USDRUB',label='SI / USD-RUB',framework_label='compact-v4')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--pilot',type=Path,default=Path('research/headline_judging/si/si_worldview_oct12_18_harness_v1'))
    parser.add_argument('--database',type=Path,default=Path('data/market_twits.sqlite3'))
    parser.add_argument('--start',default='2026-08-03T00:00:00Z')
    parser.add_argument('--end-exclusive')
    parser.add_argument('--report',action='store_true')
    args=parser.parse_args()
    result=report(args.root) if args.report else prepare(args.database,args.pilot,args.root,args.start,args.end_exclusive,progress=True)
    print(json.dumps(result,indent=2))

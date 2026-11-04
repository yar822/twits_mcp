"""Prepare/report the cached SI/USD-RUB pilot; inference uses worldview_harness."""
import argparse
import json
from pathlib import Path

from .mx_worldview_pilot import prepare as prepare_cached, report as report_cached
from .worldview_harness import load, save


def prepare(worldview_dir,profile_path,database,start,end):
    data=prepare_cached(worldview_dir,profile_path,database,start,end,instrument='USDRUB')
    data['provenance'].update(target_exposure='SI futures underlying USD/RUB, RUB per USD',
        positive_direction='USD/RUB up; ruble weaker',negative_direction='USD/RUB down; ruble stronger',
        channels_authorized='Both cached channels explicitly requested for this pilot')
    return data


def report(root):
    result=report_cached(root,label='SI / USD-RUB',framework_label='Reviewed compact-v4 worldview')
    provenance=load(root/'inputs.json')['provenance']
    result.update(instrument='USDRUB',positive_direction=provenance['positive_direction'],
        negative_direction=provenance['negative_direction'],source_worldview_hash=provenance['worldview_hash'])
    save(root/'pilot_report.json',result)
    path=root/'report.md';text=path.read_text(encoding='utf8')
    heading='**Direction convention:** positive = USD/RUB up / ruble weaker; negative = USD/RUB down / ruble stronger. Futures basis and CNYRUB are not identical exposures.\n\n'
    first,rest=text.split('\n\n',1)
    path.write_text(first+'\n\n'+heading+rest,encoding='utf8')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worldview',type=Path,default=Path('research/worldview_construction/si/si_worldview_opening_20261012_compact_v4'))
    parser.add_argument('--profile',type=Path,default=Path('config/worldview_judging/si.json'))
    parser.add_argument('--database',type=Path,default=Path('data/market_twits.sqlite3'))
    parser.add_argument('--start',default='2026-10-12T00:00:00Z')
    parser.add_argument('--end-exclusive',default='2026-10-19T00:00:00Z')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--report',action='store_true')
    args=parser.parse_args()
    if args.report:
        print(json.dumps(report(args.output),indent=2))
    else:
        if args.output.exists():raise ValueError('Refusing to overwrite prepared SI inputs')
        data=prepare(args.worldview,args.profile,args.database,args.start,args.end_exclusive)
        save(args.output,data)
        print(json.dumps(data['provenance'],indent=2))

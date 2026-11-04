"""Prepare/report a Market Feed-only BTC pilot using the reviewed frozen framework."""
import argparse
import json
import re
from pathlib import Path

from .mx_worldview_pilot import prepare as prepare_cached, report as report_cached
from .worldview_harness import load, save
from .worldview_harness import order


def release_family(text):
    """Conservative same-day US release candidates; never a suppression rule."""
    text = text.upper().replace('U.S.', 'US').replace('U.S', 'US')
    if not re.search(r'\bUS\b|UNITED STATES', text):
        return None
    if re.search(r'\bPPI\b|PRODUCER PRICES', text):
        return 'US_PPI'
    if re.search(r'\bCPI\b|CONSUMER PRICES|US INFLATION (?:RISES|SURGES)', text):
        return 'US_CPI'
    return None


def purchase(text):
    text = text.upper()
    owner = next((x for x in ('STRIVE', 'STRATEGY') if x in text), None)
    match = re.search(r'(?:ACQUIRES?|BOUGHT|BUYS?|PURCHASED)\s+([\d,]+(?:\.\d+)?)\s+(?:BTC|BITCOIN)\b', text)
    return (owner, match.group(1).replace(',', '')) if owner and match else None


def improve_earlier_candidates(records, *, include_purchases=True):
    """Prioritize own release and buyer history within the existing 3-record cap."""
    releases = {}; purchases = {}; available = {}
    for row in sorted(records, key=order):
        preferred = []
        family = release_family(row['text'])
        key = (row['publication_time'][:10], family)
        prior_release = releases.get(key, []) if family else []
        if prior_release:
            # A broad earlier release can establish multiple later components;
            # the latest version can supply a matching exact component/print.
            numbers = set(re.findall(r'\d+(?:\.\d+)?', row['text']))
            best = max(prior_release, key=lambda p: (
                len(numbers & set(re.findall(r'\d+(?:\.\d+)?', p['text']))), len(p['text'])))
            preferred = [best['id'], prior_release[0]['id'], prior_release[-1]['id']]
        bought = purchase(row['text']) if include_purchases else None
        if bought:
            prior_buys = purchases.get(bought[0], [])
            same = [p for p in prior_buys if purchase(p['text'])[1] == bought[1]]
            preferred = ([same[0]['id']] if same else []) + [p['id'] for p in prior_buys[-2:][::-1]] + preferred
        candidates = list(dict.fromkeys(preferred + row.get('earlier_ids', [])))
        row['earlier_ids'] = [i for i in candidates if i in available and order(available[i]) < order(row)][:3]
        if family:
            releases.setdefault(key, []).append(row)
        if bought:
            purchases.setdefault(bought[0], []).append(row)
        available[row['id']] = row


def prepare(worldview_dir, profile_path, database, start, end):
    profile = load(profile_path)
    if profile['channels'] != {'-1001263412188': 'marketfeed'}:
        raise ValueError('BTC pilot requires Market Feed only')
    data = prepare_cached(worldview_dir, profile_path, database, start, end,
                          instrument='BTCUSD', framework_asset='BTC')
    data['provenance'].update(framework_asset='BTC', target_exposure='Bitcoin in USD',
        positive_direction='BTC/USD up', negative_direction='BTC/USD down',
        channels_authorized='Market Feed only')
    for week in data['weeks']:
        improve_earlier_candidates(week['history'] + week['messages'])
    data['judge_uses_dedup_context'] = True
    return data


def report(root):
    result = report_cached(root, label='BTC / USD', framework_label='Reviewed Market Feed BTC worldview')
    if load(root/'inputs.json').get('judge_uses_dedup_context'):
        from .btc_worldview_refine import refine
        from collections import Counter
        kept, suppressed = refine(root)
        result['refined_counts'] = dict(Counter(r['strength'] for r in kept))
        result['refined_retained'] = len(kept)
        result['verified_release_repeats_compacted'] = len(suppressed)
        save(root/'pilot_report.json', result)
        with (root/'report.md').open('a', encoding='utf8') as handle:
            handle.write('\n## Conservative local release compaction\n\n'
                         f'{len(suppressed)} identical structured high release repeats compacted; '
                         f'{len(kept)} final records. Original model outputs above remain unchanged. '
                         'See refined/release_duplicates.json for every numeric proof and canonical ID. '
                         'No additional inference. Distinct components, forecasts, prior values, '
                         'reference months and reactions are not automatically merged.\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worldview', type=Path, default=Path('research/worldview_construction/btc/btc_worldview_opening_20261012_marketfeed_v1'))
    parser.add_argument('--profile', type=Path, default=Path('config/worldview_judging/btc.json'))
    parser.add_argument('--database', type=Path, default=Path('data/market_twits.sqlite3'))
    parser.add_argument('--start', default='2026-10-12T00:00:00Z')
    parser.add_argument('--end-exclusive', default='2026-10-19T00:00:00Z')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--report', action='store_true')
    args = parser.parse_args()
    if args.report:
        print(json.dumps(report(args.output), indent=2))
    else:
        if args.output.exists():
            raise ValueError('Refusing to overwrite prepared BTC inputs')
        data = prepare(args.worldview, args.profile, args.database, args.start, args.end_exclusive)
        save(args.output, data)
        print(json.dumps(data['provenance'], indent=2))

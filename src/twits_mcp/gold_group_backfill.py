"""Cached August-onward grouped Gold judge. Reuse October pilot; never publish."""
import argparse
import copy
from collections import Counter
from datetime import timedelta
from pathlib import Path
import re
import sqlite3

from . import worldview_harness as h
from .gold_group_pilot import GROUPS, packet_target
from .gold_group_week import run, validate
from .gold_role_pilot import guards, file_hash
from .gold_story_judge import read_jsonl
from .storage import parse_utc

OLD = Path('research/headline_judging/gold/gold_story_v2_aug03_latest_fp8_20261022')
WEEK = Path('research/headline_judging/gold/gold_grouped_oct12_18_fp8_20261022')
START = '2026-08-03T00:00:00Z'
SKIP_START, SKIP_END = '2026-10-12T00:00:00Z', '2026-10-19T00:00:00Z'


def skipped(at):
    return h.utc(SKIP_START) <= h.utc(at) < h.utc(SKIP_END)


def family(text):
    """Conservative source-format grouping only; not a suppression or importance rule."""
    up = text.upper().replace('’', "'").replace('U.S.', 'US')
    first = up.split('\n')[0]
    fed = re.match(r"^\W*FED(?:'S| CHAIR)\s+(?:KEVIN\s+)?([A-Z]+)\b", up)
    if fed and len(set(re.findall(r"FED'S ([A-Z]+)", up))) <= 1:
        if re.search(r'INFLAT|RATES?\b|TIGHTEN|RESTRICT|MONETARY|POLICY|ECONOM|GROWTH|LABO[U]?R|EMPLOY|PRICES|YIELD|FOMC', up):
            return 'fed-' + fed[1].lower()
        return None
    if re.match(r'^\W*US (?:TREASURY|TSY)\b', up) and 'BUYBACK' in up:
        return 'treasury-buyback'
    if not re.search(r'\bUS\b|UNITED STATES', first): return None
    if re.search(r'\bGOLD\b|BULLION|\bODDS\b|\bYIELDS?\b|\bAFTER\b|\bAHEAD\b|PREVIEW|PREP\b|FORECASTS?\b.*(?:RISE|FALL)|DIGEST', first):
        return None
    if not re.search(r'\d', up) or not re.search(r'EST\b|EST\.|EXP\b|EXPECT|FORECAST|ACTUAL|PREV', up): return None
    patterns = [('us-cpi', r'\bCPI\b|CONSUMER PRICES|US INFLATION (?:RISES|SURGES)'),
                ('us-ppi', r'\bPPI\b|PRODUCER PRICES'), ('us-retail-sales', r'RETAIL SALES'),
                ('us-employment', r'NONFARM|NON-FARM|JOBS REPORT|PAYROLLS|UNEMPLOYMENT RATE|AVERAGE HOURLY EARNINGS'),
                ('us-pce', r'\bPCE\b|PERSONAL CONSUMPTION'),
                ('us-industrial-production', r'INDUSTRIAL PRODUCTION|CAPACITY UTILIZATION'),
                ('us-trade-prices', r'IMPORT PRICE|EXPORT PRICE')]
    found = [name for name, pattern in patterns if re.search(pattern, up)]
    return found[0] if len(found) == 1 else None  # Mixed releases remain intact singletons.


def clusters(records):
    groups, latest = [], {}
    for r in sorted(records, key=lambda r: (r['at'], r['id'])):
        kind = family(r['text'])
        if not kind or skipped(r['at']): continue
        key = (r['at'][:10], kind); prior = latest.get(key)
        if prior and parse_utc(r['at']) - parse_utc(prior[-1]['at']) <= timedelta(minutes=45) and parse_utc(r['at']) - parse_utc(prior[0]['at']) <= timedelta(hours=2):
            prior.append(r)
        else:
            prior = [r]; groups.append((kind, prior)); latest[key] = prior
    return groups


def prepare(root):
    if root.exists(): raise ValueError('Use a fresh backfill directory')
    guards(WEEK)
    old = read_jsonl(OLD / 'combined/judgments.jsonl')
    with sqlite3.connect(Path('data/market_twits.sqlite3').resolve().as_uri() + '?mode=ro', uri=True) as conn:
        conn.execute('PRAGMA query_only=ON')
        coverage = conn.execute('SELECT covered_from,covered_to FROM sync_coverage_ranges WHERE channel_id=?', (-1001263412188,)).fetchall()
        end = max(h.utc(b) for _, b in coverage)
        from .oil_major_archive import coverage_gaps
        if coverage_gaps(parse_utc(START), parse_utc(end), [(parse_utc(a),parse_utc(b)) for a,b in coverage]):
            raise ValueError('Cache coverage gap; no Telegram fetch permitted')
        end = h.utc((parse_utc(end) + timedelta(microseconds=1)).isoformat())
        raw = conn.execute('SELECT message_id,message_datetime,message FROM messages WHERE channel_id=? AND message_datetime>=? AND message_datetime<? ORDER BY message_datetime,message_id',
                           (-1001263412188, h.utc((parse_utc(START)-timedelta(days=7)).isoformat()), end)).fetchall()
    sources = {str(n): {'id': 'marketfeed:' + str(n), 'at': h.utc(at), 'text': text} for n, at, text in raw}
    cached_end = max(r['publication_time'] for r in old)
    if any(h.utc(r['at']) > h.utc(cached_end) for r in sources.values() if not skipped(r['at']) and h.utc(r['at']) >= h.utc(START)):
        # Cached relevance stages must cover the requested tail; do not silently omit new raw days.
        old_end = h.load(OLD / 'backfill_manifest.json')['end_exclusive_utc']
        if h.utc(end) > h.utc(old_end): raise ValueError('Cached selection/dedup need extension for new cache tail')
    selected = [r for r in old if not skipped(r['publication_time']) and h.utc(START) <= h.utc(r['publication_time']) < h.utc(end)]
    selected_ids = {r['source_headline_id'] for r in selected}
    targets, ids, priors, audit, covered, plans = [], {}, {}, [], set(), []
    for spec in GROUPS:
        plans.append((spec['id'], list(spec['members']), list(spec['baseline']), 'source-reviewed known pilot episode'))
    manual_days = {('2026-08-28','fed-warsh'), ('2026-08-19','treasury-buyback'), ('2026-09-09','treasury-buyback')}
    history_by_kind = {}
    for source in sources.values():
        kind = family(source['text'])
        if kind: history_by_kind.setdefault(kind, []).append(source)
    for kind, members in clusters(list(sources.values())):
        if members[0]['at'][:10] < START[:10] or (members[0]['at'][:10],kind) in manual_days: continue
        # Policy/raw auction recovery is narrow. Macro packets require a retained anchor.
        if not any(r['id'] in selected_ids for r in members) and not kind.startswith('fed-'): continue
        if len(members) < 2: continue
        first = members[0]
        baseline = []
        if kind.startswith('fed-') or kind == 'treasury-buyback':
            previous = [r for r in history_by_kind.get(kind, []) if r['at'] < first['at']
                        and parse_utc(r['at']) >= parse_utc(first['at'])-timedelta(days=7)]
            baseline = [r['id'].split(':')[1] for r in sorted(previous,key=lambda r:r['at'])[-3:]]
        parent = 'gold-event:' + kind + '-' + first['at'][:10].replace('-','') + '-' + first['at'][11:19].replace(':','')
        plans.append((parent, [r['id'].split(':')[1] for r in members], baseline, 'bounded source-format candidate; not global canonical identity'))
    comparison = h.load(Path('research/headline_judging/gold/gold_roles_v24_group20_20261022/semantic_review/inputs.json'))
    known_checks = {t.get('source_id'): t.get('source_comparison') for t in comparison['payload']['targets'] if t.get('source_comparison')}
    for parent, members, baseline, basis in plans:
        if set(members) & covered: raise ValueError('Overlapping source packets')
        prior = None
        for offset in range(0, len(members), 12):
            chunk = members[offset:offset+12]; i = len(targets)
            gid = parent if offset == 0 else parent + ':update-' + str(offset//12)
            base = baseline if offset == 0 else [n for n in members[max(0,offset-3):offset]
                                               if sources[n]['at'] < sources[chunk[0]]['at']]
            target = packet_target({'id':gid,'members':chunk,'baseline':base}, sources, i)
            target['event_packet']['parent_event_id'] = parent
            priors[i] = {}
            if prior and h.utc(prior['at']) < h.utc(target['at']):
                target['earlier'] = [{'i':0,'at':prior['at'],'text':prior['text']}]
                target['dedup_assessment'] = {'novelty':'update','prior_alias':0}; priors[i]={0:prior['source_id']}
            elif prior:
                target['dedup_assessment'] = {'novelty':'uncertain','prior_alias':None}
            if gid in known_checks: target['source_comparison'] = known_checks[gid]
            targets.append(target); ids[i]=gid; prior=target
            audit.append({'id':gid,'unit':'event_group','parent_event_id':parent,'membership_basis':basis,
                          'member_ids':['marketfeed:'+n for n in chunk], 'baseline_ids':['marketfeed:'+n for n in base],
                          'cutoff_utc':target['at'],'freshness_pending':False})
        covered.update(members)
    outcomes = {}
    for row in selected:
        ident = row['source_headline_id']
        if ident.split(':')[1] in covered: continue
        taskkey = (row['source_task_id'], row['processing_phase'])
        if taskkey not in outcomes:
            outcomes[taskkey] = h.load(OLD/'new_weeks/run/batches'/taskkey[0]/(taskkey[1]+'.json'))
        task = outcomes[taskkey]['task']; alias = next(k for k,v in task['source_ids'].items() if v==ident)
        target = copy.deepcopy(next(t for t in task['payload']['targets'] if t['i']==int(alias)))
        i=len(targets);target.update(i=i,source_id=ident)
        target['earlier_driver_context']=copy.deepcopy(task['payload'].get('earlier_evidence_updates',[]))
        targets.append(target);ids[i]=ident;priors[i]=task['prior_ids'][alias]
        audit.append({'id':ident,'unit':'headline','cutoff_utc':target['at'],'freshness_pending':False,
                      'old_effective_classification':row['effective_classification']})
    represented={r['id'] for t in targets for r in t.get('event_packet',{}).get('members',[])}|set(ids.values())
    for s in sources.values():
        from .worldview_story_grouped import is_treasury_auction, enrich_target
        if skipped(s['at']) or h.utc(s['at'])<h.utc(START) or s['id'] in represented or not is_treasury_auction(s['text']): continue
        i=len(targets);t={'i':i,'source_id':s['id'],'at':s['at'],'text':s['text'],'earlier':[],
                           'dedup_assessment':{'novelty':'new','prior_alias':None}}
        enrich_target(t);targets.append(t);ids[i]=s['id'];priors[i]={}
        audit.append({'id':s['id'],'unit':'headline','added_auction_probe':True,'freshness_pending':False})
    represented={r['id'] for t in targets for r in t.get('event_packet',{}).get('members',[])}|set(ids.values())
    if selected_ids-represented: raise ValueError('Old retained source omitted')
    data=copy.deepcopy(h.load(WEEK/'inputs.json')['data'])
    inputs={'data':data,'payload':{'worldview':h.load(WEEK/'inputs.json')['payload']['worldview'],'targets':targets},'source_ids':ids,'prior_ids':priors}
    validate(inputs,start=START,end=end)
    protected=h.load(WEEK/'protected_files.json')
    for p in [OLD/'combined/judgments.jsonl',OLD/'combined/upstream_pending.jsonl',WEEK/'inputs.json',WEEK/'report.md',
              *list((WEEK/'source_reviewed').glob('*'))]:
        if p.is_file():protected[str(p.resolve())]=file_hash(p)
    h.save(root/'protected_files.json',protected);h.save(root/'inputs.json',inputs)
    h.rows(root/'unit_audit.jsonl',audit);h.rows(root/'before.jsonl',selected)
    h.rows(root/'reused_october.jsonl',read_jsonl(WEEK/'source_reviewed/judgments.jsonl'))
    h.rows(root/'upstream_pending.jsonl',read_jsonl(OLD/'combined/upstream_pending.jsonl'))
    from .worldview_story_grouped import prompt, VERSION
    (root/'judge_prompt.txt').write_text(prompt('judge','GC1!',data['criteria']['judge']),encoding='utf8')
    h.save(root/'manifest.json',{'start_utc':START,'end_exclusive_utc':end,'latest_cached_headline_utc':max(s['at'] for s in sources.values()),
        'cached_raw_period':sum(h.utc(s['at'])>=h.utc(START) for s in sources.values()),
        'old_retained_new_periods':len(selected),'judge_units':len(targets),'group_packets':sum('event_packet' in t for t in targets),
        'candidate_parent_groups':len(plans),'source_ids_added':len(represented-selected_ids-set(ids.values()))+sum(a.get('added_auction_probe',False) for a in audit),
        'input_hash':h.digest(inputs),'prompt_hash':h.digest(prompt('judge','GC1!',data['criteria']['judge'])),'protocol_version':VERSION,
        'model':h.DEFAULT_MODEL,'provider':'inference-net/fp8','workers':4,'batch_size':20,
        'reused_october_units':293,'skip_inference_period':[SKIP_START,SKIP_END],
        'max_semantic_attempts':2,'upstream_pending_preserved':True,'adapter_run':False,'published':False,
        'worldview_recalibrated':False,'selection_dedup_reused':True})
    guards(root)
    print({k:v for k,v in h.load(root/'manifest.json').items() if k not in ('input_hash','prompt_hash')},flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--execute',action='store_true');p.add_argument('--key-file',type=Path);a=p.parse_args()
    if a.execute:
        if not a.key_file or not a.key_file.is_file():raise ValueError('Private key file required')
        run(a.output,a.key_file)
    else:prepare(a.output)

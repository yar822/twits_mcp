"""Prepare/filter incoming Gold story-v2 headlines and use the bounded offline runner."""
import argparse
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re

from . import worldview_harness as harness
from .worldview_builder import load as artifact_load
from .topic_router_benchmark import digest as artifact_hash
from .worldview_stories import matching_rules
from .worldview_opposites import validate_links

DEFAULT_PROFILE = Path('config/worldview_judging/gold_story_v2_1.json')


def load_framework(root):
    document, cards = artifact_load(root / 'worldview.json'), artifact_load(root / 'topic_cards.json')
    if (document['schema_version'] != 'story-worldview-v2' or cards['schema_version'] != 'story-topic-cards-v2'
            or document['result']['asset'] != 'GD' or cards['asset'] != 'GD'
            or cards['worldview_hash'] != artifact_hash(document)
            or not document.get('influence_enrichment') or not document.get('opposite_pattern_enrichment')):
        raise ValueError('Use the enriched Gold story-v2 worldview and matching cards')
    topics = []
    mechanics = {m['id'] for m in document['result']['mechanics']}
    for story in document['result']['stories']:
        validate_links(story, mechanics, set(document['evidence']))
        card = next(t for t in cards['topics'] if t['id'] == story['id'])
        if card['hypothesis'] != story['hypothesis'] or card['retrieval'] != story['retrieval'] or card['opposite_pattern_links'] != story['opposite_pattern_links']:
            raise ValueError('Story cards differ from the reviewed worldview')
        topic = {k: copy.deepcopy(story[k]) for k in ('id', 'name', 'hypothesis', 'boundary', 'mechanic_ids',
                 'semantic_checks', 'influence_guidance', 'opposite_pattern_links')}
        for field in ('high_positive_patterns', 'high_negative_patterns'):
            topic[field] = [{k:v for k,v in p.items() if k != 'evidence_ids'} for p in story[field]]
        # Small historical examples; source IDs cannot be mistaken for current evidence aliases.
        topic['historical_context'] = [{
            'role': role, 'published_at_utc': e['publication_time_utc'], 'reported_move': e['reported_move'],
            'lesson': e['lesson'], 'limitation': e['limitation'], 'shared_observation': e['observation_id']}
            for role, field in [('example', 'historical_reactions'), ('counterexample_or_limit', 'counterexamples')]
            for e in story[field][:2]]
        topics.append(topic)
    cutoff = document['source_cutoff_exclusive_utc']
    worldview = {'instrument':'GC1!', 'framework_asset':'GD', 'state_as_of_utc':cutoff,
        'constructed_at_utc':document['available_at_utc'], 'summary':document['result']['summary'],
        'topics':topics, 'mechanics':document['result']['mechanics'],
        'event_policy':document['result']['event_policy'],
        'opposite_inference_policy':document['result']['opposite_inference_policy'],
        'historical_influence_policy':document['result']['influence_guidance_policy']}
    selection = {'instrument':'GC1!', 'state_as_of_utc':cutoff,
        'topics':[{k:t[k] for k in ('id','name','hypothesis','mechanic_ids','semantic_checks')} for t in cards['topics']]}
    return worldview, selection, cards, {'worldview_hash':artifact_hash(document),
        'topic_cards_hash':artifact_hash(cards), 'artifact_available_at_utc':document['available_at_utc']}


def normalize_record(record):
    ident = record['id']
    if not isinstance(ident, str) or not re.fullmatch(r'marketfeed:\d+', ident) or record.get('channel','marketfeed') != 'marketfeed':
        raise ValueError('Only Market Feed IDs/channel are accepted')
    if not isinstance(record.get('text'),str) or not record['text'].strip():
        raise ValueError('Headline text required')
    return {'id':ident,'channel':'marketfeed','channel_id':-1001263412188,
            'publication_time':harness.utc(record['publication_time']),'text':record['text'],
            'permalink':'https://t.me/marketfeed/' + ident.split(':')[1]}


def bridge_matches(text):
    """Bounded macro bridges; immutable worldview meanings are not recalibrated."""
    text = re.sub(r'\bU\.S\.(?=\W|$)', 'US', text, flags=re.I)
    text = re.sub(r'\s+', ' ', text)
    rules = [
        ('iran_war_hormuz', 'concrete_conflict',
         r'\b(?:Iran\w*|IRGC|Hormuz|Houthi\w*|Saudi|Aramco|Red Sea|Middle East|Mideast)\b',
         r'\b(?:hit|hits|struck|sank|sinks?|attacks?|strikes?|war|conflict|readiness|booms?|missiles?|projectiles?|explosions?|fire|fires|evacuat\w*|closed|closure|blockade|reopen\w*|ceasefire|peace|dialogue|negotiat\w*|disrupt\w*|shortage\w*|target\w*)\b'),
        ('iran_war_hormuz', 'energy_inflation_bridge',
         r'\b(?:oil|crude|Brent|WTI|diesel|energy|IEA|OPEC|petroleum|barrels?|BBL)\b',
         r'\b(?:surge\w*|jump\w*|plunge\w*|shortage\w*|disrupt\w*|emergency|releases?|exchanges?|accelerat\w*|reserve\w*|record|unprecedented|sanctions?)\b'),
        ('iran_war_hormuz', 'physical_energy_incident',
         r'\b(?:tankers?|refiner\w*|oil port|export terminal|oil pipeline)\b',
         r'\b(?:hit|struck|strik\w*|sank|sinks?|fires?|attack\w*|disrupt\w*|closed|reopen\w*)\b'),
        ('us_rates_treasury_yields', 'us_macro_release',
         r'\b(?:US|United States|Federal Reserve|Fed)\b',
         r'\b(?:CPI|PCE|PPI|inflation|payroll\w*|jobs data|retail sales|employment|unemployment|GDP|import price|export price)\b'),
        ('us_rates_treasury_yields', 'fed_policy_repricing',
         r'\b(?:Fed|FOMC|Federal Reserve|Warsh|US|Treasury)\b',
         r'\b(?:rate hikes?|rate cuts?|interest.rate|hike odds|hike bets|hiking cycle|hike expectations|raising.*rates|cutting.*rates|buybacks?|quantitative tightening|quantitative easing)\b'),
        ('us_rates_treasury_yields', 'treasury_yield_move',
         r'\b(?:Treasury|Treasuries|US|United States|real yields?)\b',
         r'\b(?:yields?|10YR|10.year|5.year|7.year)\b.{0,65}\b(?:fall\w*|fell|rise\w*|rose|surge\w*|jump\w*|drop\w*|basis points?|BPS)\b'),
        ('fiscal_currency_confidence', 'us_fiscal_development',
         r'\b(?:US|United States|Treasury)\b',
         r'\b(?:fiscal.*deficit|budget deficit|interest on debt|debt.*interest|debt ceiling|sovereign default|rating downgrade|failed auction)\b'),
        ('us_dollar', 'broad_dollar_reaction',
         r'\b(?:US dollar|dollar index|DXY)\b',
         r'\b(?:high\w*|low\w*|surge\w*|jump\w*|plunge\w*|rall\w*|fall\w*|fell|rose|rise\w*|weaken\w*|strengthen\w*)\b'),
    ]
    result = []
    for story, ident, anchor, development in rules:
        # Enforce both concepts within a bounded local span, not across digest sections.
        aa = list(re.finditer(anchor, text, re.I))
        bb = list(re.finditer(development, text, re.I))
        pair = next(((a, b) for a in aa for b in bb
                     if len(text[min(a.start(), b.start()):max(a.end(), b.end())].split()) <= 45), None)
        if pair:
            result.append({'story_id': story, 'rule_id': ident,
                           'matched_terms': [pair[0].group(), pair[1].group()]})
    return result


def route(record, cards, sample_modulus, *, bridges=False):
    matches = [{'story_id':t['id'],'rules':hits} for t in cards['topics']
               if (hits := matching_rules(record['text'],t,cards['term_groups']))]
    text = record['text']
    bridge_hits = bridge_matches(text) if bridges else []
    if matches:
        status = 'boolean_candidate'
    elif bridge_hits:
        status = 'bounded_macro_bridge'
    elif re.search(r'\b(?:gold|bullion|XAUUSD|XAU)\b',text,re.I):
        status = 'unmatched_gold_semantic_review'
    elif re.search(r'\b(?:US|U\.S\.|United States)\b.{0,80}\b(?:CPI|PCE|PPI|inflation|payrolls?|jobs data)\b',text,re.I|re.S) or re.search(r'\b(?:systemic crisis|bank run|sovereign default|liquidity crisis|capital controls)\b',text,re.I):
        status = 'new_driver_macro_review'
    elif int(hashlib.sha256(record['id'].encode()).hexdigest(),16) % sample_modulus == 0:
        status = 'unmatched_audit_sample'
    else:
        status = 'not_sent_by_prefilter'
    return {'id':record['id'],'publication_time_utc':record['publication_time'],'text':text,
            'route':status,'matched_stories':matches,'bridge_matches':bridge_hits,'semantic_relevance':'pending',
            'impact':'pending','canonical_event_id':None}


def prepare(records, profile_path=DEFAULT_PROFILE, *, worldview_root=None, start=None, end=None, history=(), retrospective=False,
            timing_mode='retrospective', cutoff_test_override=False):
    profile = harness.load(profile_path)
    root = Path(worldview_root or profile['worldview_directory'])
    worldview, selection, cards, provenance = load_framework(root)
    targets = [normalize_record(r) for r in records]
    prior = [normalize_record(r) for r in history]
    if not targets or len({r['id'] for r in targets}) != len(targets):
        raise ValueError('Unique incoming headlines required')
    targets.sort(key=harness.order)
    left = harness.utc(start or targets[0]['publication_time'])
    right = harness.utc(end or (datetime.fromisoformat(targets[-1]['publication_time'])+timedelta(seconds=1)).isoformat())
    from .worldview_timing import check_cutoff
    # Historical retrospective=True is an explicit legacy test override, not a
    # clean retrospective backtest. Keep those old experiments visibly flagged.
    timing = check_cutoff(worldview['state_as_of_utc'], left,
                          available_at=worldview['constructed_at_utc'], mode=timing_mode,
                          test_override=cutoff_test_override or retrospective)
    if not left < right:
        raise ValueError('Incoming period must be nonempty')
    if any(not left <= r['publication_time'] < right for r in targets) or any(r['publication_time'] >= left for r in prior):
        raise ValueError('Targets/history outside their allowed time windows')
    modulus = profile['unmatched_audit_sample_modulus']
    if type(modulus) is not int or modulus < 1:
        raise ValueError('Invalid audit sample policy')
    routes = [route(r,cards,modulus,bridges=profile.get('retrieval_bridge_version') == 'gold-routing-v2.1') for r in targets]
    allowed = {r['id'] for r in routes if r['route'] != 'not_sent_by_prefilter'}
    chosen = [r for r in targets if r['id'] in allowed]
    by_id = {r['id']:r for r in routes}
    for record in chosen:
        routing = by_id[record['id']]
        record['story_route_hints'] = {'route':routing['route'],
            'candidate_story_ids':list(dict.fromkeys(m['story_id'] for m in [*routing['matched_stories'], *routing['bridge_matches']])),
            'semantic_decision':'pending'}
    # Existing source-only guards preserve distinct CPI/PCE components and earlier facts.
    from .gold_worldview_rules import annotate
    annotate([*prior,*chosen])
    weeks=[]
    cursor=datetime.fromisoformat(left); finish=datetime.fromisoformat(right)
    while cursor < finish:
        stop=min(cursor+timedelta(days=7),finish)
        a,b=harness.utc(cursor.isoformat()),harness.utc(stop.isoformat())
        current=[r for r in chosen if a <= r['publication_time'] < b]
        earlier=[r for r in [*prior,*chosen] if a <= r['publication_time'] < b or r['publication_time'] < a]
        if current:
            available={r['id'] for r in earlier}
            for r in current:
                if 'earlier_ids' in r:r['earlier_ids']=[i for i in r['earlier_ids'] if i in available]
            weeks.append({'id':cursor.strftime('%Y%m%dT%H%M%S'),'start_utc':a,'end_exclusive_utc':b,
                          'messages':current,'history':[r for r in earlier if r['publication_time']<a]})
        cursor=stop
    provenance.update(worldview_file=str((root/'worldview.json').resolve()),raw_headlines=len(targets),
        sent_to_semantic_selection=len(chosen),prefilter_excluded=len(targets)-len(chosen),
        cache_only=True,new_model_calls_during_preparation=0,retrospective_construction=True,
        worldview_application='retrospective_fixed' if retrospective else 'reconstructed_opening',
        strict_historical_isolation=False,
        retrieval_bridge_version=profile.get('retrieval_bridge_version'),
        prefilter_limits='Unmatched items can be missed; all are audited, direct-gold and macro/new-driver escape routes retained. Not a full-recall guarantee.')
    provenance['worldview_timing'] = timing
    provenance['strict_historical_isolation'] = timing['strict_historical_isolation']
    if (root/'manifest.json').exists():
        from .worldview_store import get_worldview, PROJECT
        manifest = harness.load(root/'manifest.json')
        if manifest.get('worldview_id'):
            _, verified = get_worldview(manifest['worldview_id'], project=PROJECT)
            if verified['worldview_sha256'] != hashlib.sha256((root/'worldview.json').read_bytes()).hexdigest():
                raise ValueError('Worldview differs from its managed artifact')
            provenance['worldview_id'] = verified['worldview_id']
            provenance['worldview_sha256'] = verified['worldview_sha256']
    data={'wire_protocol':profile.get('wire_protocol','story-v2'),'instrument':'GC1!','channel':'marketfeed','worldview':worldview,
          'selection_worldview':selection,'criteria':profile['criteria'],'weeks':weeks,
          'gold_source_guards':True,'judge_uses_dedup_context':True,'provenance':provenance}
    return data,routes


def read_jsonl(path):
    return [json.loads(s) for s in path.read_text(encoding='utf8').splitlines() if s.strip()]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--headlines',type=Path,required=True)
    p.add_argument('--history',type=Path)
    p.add_argument('--profile',type=Path,default=DEFAULT_PROFILE)
    p.add_argument('--worldview',type=Path)
    p.add_argument('--start');p.add_argument('--end-exclusive')
    p.add_argument('--timing-mode',choices=('retrospective','as_available'),default='retrospective')
    p.add_argument('--cutoff-test-override',action='store_true',help='Explicitly mark an overlapping-evidence test; never a clean backtest')
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    if args.output.exists():raise ValueError('Choose a new preparation directory')
    data,routes=prepare(read_jsonl(args.headlines),args.profile,worldview_root=args.worldview,
                       start=args.start,end=args.end_exclusive,history=read_jsonl(args.history) if args.history else (),
                       timing_mode=args.timing_mode,cutoff_test_override=args.cutoff_test_override)
    harness.save(args.output/'inputs.json',data)
    harness.rows(args.output/'prefilter.jsonl',routes)
    for stage in ('selection','dedup','judge'):
        (args.output/(stage+'_prompt.txt')).write_text(harness.protocol_for(data).prompt(stage,data['instrument'],data['criteria'][stage]),encoding='utf8')
    summary={**data['provenance'],'status':'ready_for_plan' if data['weeks'] else 'no_candidates',
             'LLM_calls':0,'MCP_modified':False}
    harness.save(args.output/'preparation_summary.json',summary)
    print(json.dumps(summary,indent=2))


if __name__=='__main__':main()

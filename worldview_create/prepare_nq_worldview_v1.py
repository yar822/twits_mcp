"""Bind the shared published-Background construction runner to Nasdaq-100."""
import copy
import json
from pathlib import Path

from twits_mcp import workflow_settings as settings
from .background_publication import NQ_SCOPE, publication_entry, read_index, read_snapshot
from .event_vocabulary_v1 import controls
from .prepare_oil_pilot_v1 import PROJECT, read, reference, write

ROOT = Path('config/worldview_construction/nq_v1')
VERSION = 'nq-worldview-v1-marketfeed'
INSTRUMENT, SOURCE, CHANNEL = NQ_SCOPE


def build():
    active = settings.load_active()
    candidate = copy.deepcopy(active)
    resources = candidate['resources']
    workflow = copy.deepcopy(active['instruments']['btc']['workflows']['worldview_creation'])
    updated_oil = active['instruments']['oil']['workflows']['worldview_creation']
    if workflow['defaults'] != updated_oil['defaults']:
        raise ValueError('Review construction policy divergence before inheriting settings')
    roles = workflow['asset_settings']['construction_bindings']

    def bind(name, path, value):
        write(path, value)
        resources[name] = reference(path)
        return name

    def resource(role):
        return Path(resources[roles[role]]['path'])

    source = {'source': SOURCE, 'channel_id': CHANNEL, 'archive_path': 'data/market_twits.sqlite3'}
    bind('nq_marketfeed_source', ROOT/'source.json', source)
    publication = publication_entry(read_index()[0], NQ_SCOPE)['snapshot']
    manifest, summary, rows = read_snapshot(publication)
    if (manifest['instrument'], manifest['channel'], manifest['channel_id']) != NQ_SCOPE:
        raise ValueError('Nasdaq-100 Background identity mismatch')
    resources['nq_worldview_background_v4'] = dict(publication, snapshot='reference')

    paths = {}
    paths['profile'] = ROOT/'binding.json'
    write(paths['profile'], dict(version='nq-worldview-binding-v1', asset_key='ndx',
        instrument=INSTRUMENT, asset_name='Nasdaq-100 Index and NQ futures',
        sources=[dict(source, message_source_resource='nq_marketfeed_source',
                      background_resource='nq_worldview_background_v4')]))
    paths['economic_profile'] = ROOT/'economics.json'
    write(paths['economic_profile'], dict(profile_version='nq-mechanism-profile-v1',
        asset_key='ndx', instrument=INSTRUMENT, target='Nasdaq-100 futures (NQ1!)',
        headline_languages=['en','ru'],
        direction_definition='Positive is upward Nasdaq-100 futures price pressure. Negative is downward pressure.',
        admissible_response_scope=['Actual attributed NQ futures or named NDX cash observations, retaining the native benchmark.'],
        benchmark_boundaries=['Separate Nasdaq Composite and ambiguous Nasdaq reports, ETF proxies, broad equity returns, sectors and constituent moves from NQ/NDX.',
                              'Separate actual market returns from forecasts, positions, earnings surprises and company guidance.'],
        nonbinding_transmission_considerations=[
            'Rates, real yields and risk appetite may compete with expected growth and earnings.',
            'Large constituent earnings or guidance can transmit through index weighting or peer expectations; require an explicit index bridge.',
            'Trade, export controls and regulatory changes can change market access, costs or earnings expectations. Keep proposals and implemented rules separate.',
            'Concentration, breadth, positioning, volatility and rebalancing can amplify or offset a move.'],
        evidence_rule='These considerations are hypotheses only. Discover mechanisms from the frozen original messages.'))

    aliases = ['Nasdaq-100','Nasdaq 100','NDX','NQ futures','E-mini Nasdaq-100','NQ1!','Nasdaq-100 futures','индекс Nasdaq 100']
    direct = [[aliases]]
    bind('nq_direct_retrieval', ROOT/'direct_retrieval.json', {
        'version':'nq-direct-retrieval-v1','asset':'ndx',
        'direct_asset_retrieval':{'version':'nq-direct-mention-v1','asset':'ndx',
            'scope':'Private candidate admission for explicit Nasdaq-100 references. Determine relevance and instrument from the original.',
            'keyword_rules':direct}})
    catalogue = read(resource('event_vocabulary'))
    catalogue.update(version='nq-event-vocabulary-v1-with-shared-v2', status='nq_construction_offline')
    catalogue['entries'].extend([
        dict(id='nq_explicit_index', label='Explicit Nasdaq-100 benchmark', keyword_rules=direct,
             positive_examples=['NASDAQ-100 FUTURES RISE','NDX FALLS','NQ1! EXTENDS GAINS','NASDAQ 100 СНИЖАЕТСЯ'],
             negative_examples=['NASDAQ COMPOSITE FALLS','NASDAQ-LISTED COMPANY SUSPENDED','QQQ OPTIONS TURNOVER RISES']),
        dict(id='nq_constituent_transmission', label='Index response to constituent news',
             keyword_rules=[[aliases,['earnings','guidance','results','revenue outlook','отчет','прогноз выручки']]],
             positive_examples=['NQ FUTURES FALL AFTER NVIDIA CUTS REVENUE GUIDANCE','NASDAQ-100 RALLIES ON MEGACAP EARNINGS'],
             negative_examples=['NVIDIA SHARES RISE AFTER EARNINGS','NASDAQ COMPOSITE FALLS ON TECH RESULTS']),
        dict(id='nq_index_rebalance', label='Nasdaq-100 composition and weighting',
             keyword_rules=[[aliases,['rebalance','rebalancing','reweighting','index inclusion','index deletion','ребалансировка']]],
             positive_examples=['NASDAQ-100 ANNOUNCES SPECIAL REBALANCING'],
             negative_examples=['NASDAQ EXCHANGE LISTS NEW STOCK','PORTFOLIO REBALANCING BOOSTS TREASURY DEMAND'])
    ])
    checks = controls(catalogue, normalizer_id=workflow['asset_settings']['normalizer_id'])
    if any(not c['passed'] for c in checks):
        raise ValueError([c for c in checks if not c['passed']])
    paths['event_vocabulary'] = ROOT/'catalogue.json'
    write(paths['event_vocabulary'], catalogue)

    def case(key, text, expected):
        return dict(case_id=key, event_class=key, text=text, expected_match=expected)

    paths['diagnostics'] = ROOT/'diagnostics.json'
    write(paths['diagnostics'], dict(version='nq-lexical-v1', panels={
        'refinement':[case('explicit_nq_rates','NQ FUTURES FALL AS TREASURY YIELDS JUMP AFTER CPI',True),
                      case('exchange_only','NASDAQ EXCHANGE UPDATES LISTING FEES FOR SMALL COMPANIES',False)],
        'confirmation':[case('explicit_nq_guidance','NASDAQ-100 FUTURES SLIDE AFTER MEGACAP GUIDANCE CUTS',True),
                        case('constituent_only','LOCAL SOFTWARE STOCK JUMPS ON NEW OFFICE LEASE',False)]}))

    bundle = read(resource('bundle'))
    bundle.update(version=VERSION, parent=workflow['version'],
                  grouping_design_reference=updated_oil['version'], status='nq_construction_offline')
    guidance = (PROJECT/'config/worldview_construction/nq_worldview_guidance_v1.txt').read_text(encoding='utf-8-sig')
    for stage in ('construction', 'refinement'):
        role = stage+'_prompt'
        paths[role] = ROOT/(stage+'.txt')
        write(paths[role], (PROJECT/resource(role)).read_text(encoding='utf-8').rstrip()+'\n\n'+guidance)
        bundle['prompts'][stage] = dict(path=paths[role].name, sha256=reference(paths[role])['sha256'])
    bundle['diagnostic_suite']['sha256'] = reference(paths['diagnostics'])['sha256']
    bundle['event_vocabulary'].update(version=catalogue['version'],path='catalogue.json',
                                     sha256=reference(paths['event_vocabulary'])['sha256'])
    paths['bundle'] = ROOT/'bundle.json'
    write(paths['bundle'], bundle)

    replacements = {}
    for role, path in paths.items():
        name = f'nq_worldview_{role}'
        resources[name] = reference(path)
        replacements[roles[role]] = name
        roles[role] = name
    replacements.update(btc_message_source='nq_marketfeed_source',
                        btc_worldview_background_v4='nq_worldview_background_v4',
                        btc_universal_direct_retrieval='nq_direct_retrieval')
    workflow['resources'] = sorted({replacements.get(r,r) for r in workflow['resources']})
    workflow['asset_settings'].update(instrument=INSTRUMENT, retrieval_companion_resource='nq_direct_retrieval')
    workflow.update(version=VERSION,validation_status='nasdaq100_offline_prepared',
                    contracts=[dict(resource=roles['bundle'], keys=['version'], equals=VERSION)],
                    notes='Nasdaq-100 only. Frozen published MarketFeed v4 and shared two-stage construction.')
    unconfigured = {
        'version':'unconfigured', 'validation_status':'unconfigured_no_runner',
        'resources':[], 'defaults':{}, 'contracts':[],
        'asset_settings':{'instrument':INSTRUMENT, 'source':SOURCE},
    }
    candidate['instruments']['ndx'] = dict(revision=1, last_updated_at_utc=active['last_updated_at_utc'],
        last_used_at_utc=None, last_use=None, workflows={'worldview_creation':workflow, 'asset_background':copy.deepcopy(unconfigured),
                   'worldview_judging':copy.deepcopy(unconfigured)})
    settings.validate(candidate)
    for asset in active['instruments']:
        if asset != 'ndx' and settings.instrument_content(active,asset) != settings.instrument_content(candidate,asset):
            raise ValueError(f'Candidate changes {asset}')
    path=Path('research/worldview_construction/nq/nq_marketfeed_20261208_v1/settings_candidate.json')
    write(path,candidate)
    print(json.dumps(dict(candidate=str(path), configuration_sha256=settings.configuration_digest(active),
                          background=manifest['revision'], counts=summary['counts'], rows=len(rows),
                          catalogue_controls=len(checks))))


if __name__ == '__main__':
    build()

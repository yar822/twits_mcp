"""Materialize the versioned Oil pilot inputs and candidate settings offline."""

import copy
import json
from pathlib import Path

from twits_mcp import workflow_settings as settings
from . import event_vocabulary_v1 as vocabulary
from .oil_local_background_v1 import read_snapshot


PROJECT = Path(__file__).resolve().parents[1]
ROOT = Path('research/worldview_construction/oil/oil_brent_worldview_pilots_20261207_v1')
BACKGROUND = Path('research/background_selection/oil/marketfeed_response_v2_20230101_20261207')
VERSION = 'oil-brent-worldview-v1-marketfeed'


def read(path):
    return json.loads((PROJECT / path).read_bytes())


def write(path, value):
    target = PROJECT / path
    target.parent.mkdir(parents=True, exist_ok=True)
    data = value.encode('utf-8') if isinstance(value, str) else settings.encoded(value)
    if target.exists() and target.read_bytes() != data:
        raise ValueError(f'Preserve existing pilot artifact {path}')
    if not target.exists():
        target.write_bytes(data)


def reference(path, mode='copy'):
    return {'path': path.as_posix(), 'sha256': settings.digest((PROJECT / path).read_bytes()), 'snapshot': mode}


def derive_runner():
    folder = Path('worldview_create')
    copies = {
        'construction_v29.py': 'construction_oil_v1.py',
        'universal_inputs_v9.py': 'oil_pilot_inputs_v1.py',
        'construction_bootstrap_v29.py': 'construction_oil_bootstrap_v1.py',
        'review_acceptance_v9.py': 'review_acceptance_oil_v1.py',
    }
    for parent, candidate in copies.items():
        code = (PROJECT / folder / parent).read_text(encoding='utf-8')
        for old, new in copies.items():
            code = code.replace(old.removesuffix('.py'), new.removesuffix('.py'))
        code = code.replace('worldview-construction-runner-v2.8-single-source-vocabulary', 'oil-worldview-runner-v1-marketfeed')
        code = code.replace('universal-worldview-review-acceptance-v9-event-vocabulary', 'oil-worldview-review-acceptance-v1')
        if parent == 'universal_inputs_v9.py':
            code = code.replace('from worldview_create.background_publication import read_snapshot',
                                'from worldview_create.oil_local_background_v1 import read_snapshot')
            code = code.replace('manifest,summary,rows=read_snapshot(entry,project=project)',
                "manifest, summary, rows, pending = read_snapshot(entry, project=project)\n"
                "        r.save(inputs/'unresolved_coverage_audit.json', r.window(pending, beginning, end))")
        write(folder / candidate, code)


def make_catalogue(parent):
    parent.update(version='oil-event-vocabulary-v1-with-shared-v2', status='oil_pilot_candidate')
    specs = [
        ('oil_producer_policy', 'OPEC+ producer policy', ['OPEC', 'OPEC+'], ['OUTPUT', 'PRODUCTION', 'QUOTA', 'CUT', 'CUTS'], 'OPEC+ EXTENDS OUTPUT CUTS', 'AIRLINE CUTS FLIGHTS'),
        ('oil_inventories', 'Crude inventory surprises', ['EIA', 'API', 'CUSHING'], ['CRUDE INVENTORIES', 'CRUDE STOCKS', 'CUSHING STOCKS'], 'EIA US CRUDE INVENTORIES BUILD', 'SOFTWARE API STOCK FALLS'),
        ('oil_emergency_stocks', 'Emergency petroleum stock releases', ['STRATEGIC PETROLEUM RESERVE', 'SPR', 'IEA', 'G7'], ['STOCK RELEASE', 'CRUDE STOCKS', 'RELEASE', 'REFILL'], 'IEA APPROVES CRUDE STOCKS RELEASE', 'G7 RELEASES JOINT EDUCATION STATEMENT'),
        ('oil_shipping', 'Crude shipping disruption and restoration', ['HORMUZ', 'RED SEA', 'OIL TANKER'], ['REOPEN', 'REOPENS', 'BLOCKADE', 'PASSAGE', 'ATTACK', 'ATTACKS'], 'HORMUZ REOPENS FOR COMMERCIAL PASSAGE', 'LOCAL AIRPORT REOPENS'),
        ('oil_export_access', 'Crude export restrictions and relief', ['CRUDE EXPORTS', 'OIL EXPORTS', 'RUSSIAN OIL', 'IRANIAN OIL'], ['SANCTIONS', 'WAIVER', 'RESTRICTIONS', 'LICENSE', 'BAN'], 'US GRANTS WAIVER FOR IRANIAN OIL EXPORTS', 'TECH EXPORT LICENSE ISSUED'),
        ('oil_refining', 'Refinery and crude intake changes', ['REFINERY', 'REFINERIES', 'REFINING'], ['OUTAGE', 'RESTART', 'RUNS', 'CRUDE INTAKE', 'SHUTDOWN'], 'REFINERY OUTAGE CUTS CRUDE INTAKE', 'POWER OUTAGE SHUTS DOWN SCHOOL'),
    ]
    for key, label, actors, actions, positive, negative in specs:
        if key == 'oil_emergency_stocks':
            rules = [[actors, ['CRUDE STOCKS', 'STOCK RELEASE', 'EMERGENCY OIL STOCKS']],
                     [['SPR', 'STRATEGIC PETROLEUM RESERVE'], ['RELEASE', 'REFILL']]]
        else:
            rules = [[actors, actions]]
        parent['entries'].append(dict(id=key, label=label, keyword_rules=rules,
            positive_examples=[positive], negative_examples=[negative],
            design_origin='Oil retrieval recommendation only. Examples are synthetic.'))
    return parent


def main():
    derive_runner()
    active = settings.load_active(project=PROJECT)
    parent = active['instruments']['btc']['workflows']['worldview_creation']
    roles = parent['asset_settings']['construction_bindings']
    asset = copy.deepcopy(read(Path('config/workflow_configurations/oil_background_marketfeed_response_v2.json')))
    oil = asset['instruments']['oil']
    resources = copy.deepcopy(active['resources'])
    aliases = {}
    for name, binding in asset['resources'].items():
        scoped = name
        if name in resources and resources[name] != binding:
            scoped = 'oil_background_frozen_' + name
            aliases[name] = scoped
        resources[scoped] = binding

    def replace_resources(value):
        if isinstance(value, dict):
            return {key: replace_resources(item) for key, item in value.items()}
        if isinstance(value, list):
            return [replace_resources(item) for item in value]
        return aliases.get(value, value) if isinstance(value, str) else value

    oil = replace_resources(oil)
    config = ROOT / 'bindings'
    summary = read(BACKGROUND / 'summary.json')
    descriptor = dict(revision='oil-marketfeed-local-validated-20261207-r1', instrument='BRN1!',
        channel='marketfeed', channel_id=-1001263412188, scope=summary['scope'],
        status='local_completed_with_unresolved', summary=reference(BACKGROUND / 'summary.json'),
        decisions=reference(BACKGROUND / 'decisions.jsonl'), pending=reference(BACKGROUND / 'pending.jsonl'))
    write(config / 'background.json', descriptor)
    _, _, decisions, pending = read_snapshot(reference(config / 'background.json'), project=PROJECT)
    write(config / 'profile.json', dict(version='oil-worldview-binding-v1', asset_key='oil',
        instrument='BRN1!', asset_name='Crude oil with Brent as primary benchmark', sources=[{
            **read(Path(resources['oil_marketfeed_source']['path'])),
            'message_source_resource':'oil_marketfeed_source', 'background_resource':'oil_worldview_local_background'}]))
    write(config / 'economics.json', dict(profile_version='oil-mechanism-profile-v1', asset_key='oil',
        instrument='BRN1!', target='Outright Brent crude prices', headline_languages=['en', 'ru'],
        direction_definition='Positive is upward Brent price pressure. Negative is downward Brent price pressure.',
        benchmark_boundaries=[
            'Keep benchmark, contract, reporting window and units. WTI and unspecified crude can support interpretation, but never count their returns as Brent. Keep refined products, spreads, freight, gas, LNG, equities and physical quantities separate.',
            'Distinguish OPEC+ quota or pledge from output, compliant cuts and exports. Distinguish inventory releases from surprises relative to expectations, and emergency stock authorizations from deliveries. Do not double count national contributions in a reported collective total.',
            'Separate geopolitical risk premium from documented lost barrels. Announced passage and verified throughput are distinct. Route diversion, substitution or reopening can counteract disruption. A refinery outage may tighten products while reducing crude demand.',
            'Separate macro demand or FX transmission from supply and check whether it offsets the primary move. Preserve announcements, proposals, implementation and reversals. These are reasoning examples rather than mandatory topics.',
            'Explain trigger, intermediate effect, opposing path and reversal in the mechanism. Summarize reaction strength with representative signed moves, benchmark and reported window where known. Distinguish overlapping reports from distinct episodes. Missing size is unmeasured; only an explicit flat or small response supports muted. Do not assign dependent paths the parent return.',
            'Do not force a topic count. Consider packing related stories together if no independently useful sign, trigger, or reversal distinction is lost. Preserve relevant physical developments without reported price as qualified dependencies where supported or as coverage gaps. Source-review evidence must come from the supplied originals.',
        ]))
    catalogue = make_catalogue(read(Path(resources[roles['event_vocabulary']]['path'])))
    checks = vocabulary.controls(catalogue, normalizer_id=parent['asset_settings']['normalizer_id'])
    failures = [row for row in checks if not row['passed']]
    if failures:
        raise ValueError(f'Oil catalogue controls failed: {failures}')
    write(config / 'catalogue.json', catalogue)
    def control(key, text, expected):
        return dict(case_id=key, text=text, event_class=key, expected_match=expected)
    write(config / 'diagnostics.json', dict(version='oil-lexical-pilot-v1', panels={
        'refinement':[control('vegetable_oil', 'PALM OIL FUTURES RISE ON LOWER HARVEST ESTIMATES', False),
                      control('generic_bank', 'BANK CUTS MORTGAGE RATES', False)],
        'confirmation':[control('stock_only', 'OIL PRODUCER SHARES RISE AFTER CEO APPOINTMENT', False),
                        control('gas_only', 'LNG EXPORT TERMINAL REOPENS', False)]}))
    write(config / 'direct_retrieval.json', dict(version='oil-direct-retrieval-v1', asset='oil',
        direct_asset_retrieval=dict(version='oil-direct-mention-v1', asset='oil',
            scope='Candidate admission only. Preserve benchmark ambiguity and distinguish non-crude uses.',
            keyword_rules=[[['Brent crude','Brent oil','Brent futures','Brent','WTI','crude oil','crude futures',
               'oil prices','oil futures','West Texas Intermediate','BRN1!','BR1!','CL1!','USOIL','UKOIL',
               'нефть','нефти','нефть марки Brent','цены на нефть']]])))
    bundle = read(Path(resources[roles['bundle']]['path']))
    bundle.update(version=VERSION, status='oil_pilot_offline_prepared', parent=parent['version'])
    bundle['diagnostic_suite']['sha256'] = reference(config / 'diagnostics.json')['sha256']
    bundle['event_vocabulary'].update(version=catalogue['version'], path='catalogue.json',
        sha256=reference(config / 'catalogue.json')['sha256'])
    write(config / 'bundle.json', bundle)
    paths = dict(runner=Path('worldview_create/construction_oil_v1.py'), profile=config/'profile.json',
        economic_profile=config/'economics.json', bundle=config/'bundle.json', diagnostics=config/'diagnostics.json',
        event_vocabulary=config/'catalogue.json')
    oil_roles = {role: f'oil_pilot_{role}' for role in roles}
    for role, name in oil_roles.items():
        resources[name] = reference(paths[role]) if role in paths else resources[roles[role]]
    extras = {'oil_worldview_local_background':reference(config/'background.json','reference'),
        'oil_direct_retrieval':reference(config/'direct_retrieval.json'),
        'oil_pilot_inputs':reference(Path('worldview_create/oil_pilot_inputs_v1.py')),
        'oil_pilot_background_reader':reference(Path('worldview_create/oil_local_background_v1.py')),
        'oil_pilot_bootstrap':reference(Path('worldview_create/construction_oil_bootstrap_v1.py')),
        'oil_pilot_acceptance':reference(Path('worldview_create/review_acceptance_oil_v1.py'))}
    resources.update(extras)
    creation = copy.deepcopy(parent)
    creation.update(version=VERSION, validation_status='oil_pilot_offline_candidate',
        runner_resource=oil_roles['runner'], notes='Authorized two-date Oil pilot using validated local MarketFeed Background.',
        contracts=[dict(resource=oil_roles['bundle'],keys=['version'],equals=VERSION)])
    creation['resources'] = sorted(set([n for n in parent['resources'] if not n.startswith('btc_')]
        +list(oil_roles.values())+list(extras)+['oil_marketfeed_source']))
    creation['asset_settings'].update(instrument='BRN1!', construction_bindings=oil_roles,
                                      retrieval_companion_resource='oil_direct_retrieval')
    oil['workflows']['worldview_creation'] = creation
    result = copy.deepcopy(active)
    result['instruments']['oil'] = oil
    result['resources'] = resources
    settings.validate(result, project=PROJECT)
    for key in active['instruments']:
        if settings.instrument_content(active, key) != settings.instrument_content(result, key):
            raise ValueError(f'Oil candidate would change {key}')
    write(ROOT / 'settings_candidate_scoped.json', result)
    print(json.dumps(dict(candidate=str(ROOT/'settings_candidate_scoped.json'),
         catalogue_checks=len(checks), validated=len(decisions), pending=len(pending))))


if __name__ == '__main__':
    main()

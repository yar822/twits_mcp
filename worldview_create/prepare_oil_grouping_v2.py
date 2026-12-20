"""Prepare the Oil-only candidate with shared, versioned grouping guidance."""

import copy
from pathlib import Path

from twits_mcp import workflow_settings as settings
from .prepare_oil_pilot_v1 import PROJECT, read, reference, write


ROOT = Path('research/worldview_construction/oil/oil_brent_worldview_grouping_20261207_v2')
VERSION = 'oil-brent-worldview-v2-marketfeed'
PARENT = 'oil-brent-worldview-v1-marketfeed'


def build():
    active = settings.load_active(project=PROJECT)
    candidate = copy.deepcopy(active)
    workflow = candidate['instruments']['oil']['workflows']['worldview_creation']
    assert workflow['version'] == PARENT
    resources = candidate['resources']
    bindings = workflow['asset_settings']['construction_bindings']
    addendum = PROJECT/'config/worldview_construction/oil_worldview_grouping_v2.txt'
    replacements = {}

    def replace(role, path, value):
        write(path, value)
        old = bindings[role]
        name = f'oil_v2_{role}'
        resources[name] = reference(path)
        bindings[role] = name
        replacements[old] = name

    bundle = read(Path(resources[bindings['bundle']]['path']))
    bundle.update(version=VERSION, parent=PARENT, status='oil_grouping_rebuild_prepared')
    for stage in ('construction', 'refinement'):
        role = f'{stage}_prompt'
        old = PROJECT/resources[bindings[role]]['path']
        path = ROOT/'bindings'/f'{stage}_v2.txt'
        replace(role, path, old.read_text(encoding='utf-8').rstrip()+'\n\n'+addendum.read_text(encoding='utf-8'))
        bundle['prompts'][stage] = {'path':path.name,'sha256':resources[bindings[role]]['sha256']}
    profile = read(Path(resources[bindings['economic_profile']]['path']))
    profile['profile_version'] = 'oil-mechanism-profile-v2'
    profile['benchmark_boundaries'][0] = (
        'Use actual attributed moves in Brent, WTI or clearly identified outright crude as eligible oil reaction evidence. '
        'Keep benchmark, contract, reporting window and units. Do not relabel WTI or unspecified crude returns as Brent. '
        'Refined products, spreads, freight, gas, LNG, equities and physical quantities are not outright crude reactions.')
    replace('economic_profile',ROOT/'bindings/economics_v2.json',profile)
    replace('bundle',ROOT/'bindings/bundle_v2.json',bundle)
    workflow.update(version=VERSION, validation_status='oil_grouping_offline_prepared',
        notes='Same Brent target and MarketFeed source. Recurring mechanisms, developing stories and observed crude episodes have distinct roles.',
        contracts=[{'resource':bindings['bundle'],'keys':['version'],'equals':VERSION}])
    workflow['resources'] = [replacements.get(r,r) for r in workflow['resources']]
    settings.validate(candidate,project=PROJECT)
    for asset in active['instruments']:
        if asset != 'oil':
            assert settings.instrument_content(active,asset)==settings.instrument_content(candidate,asset)
    write(ROOT/'settings_candidate.json',candidate)
    print(settings.configuration_digest(active))


if __name__ == '__main__':
    build()

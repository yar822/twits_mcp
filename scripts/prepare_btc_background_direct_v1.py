"""Narrow the BTC pilot to explicit original-text aliases; reuse only exact results."""
import json
from pathlib import Path

from twits_mcp import workflow_settings as settings
from worldview_create import evidence_selection as selection

ROOT=settings.PROJECT
FOLDER=ROOT/'research/background_selection/btc/universal_v1_marketfeed_20261203'


def prepare():
    parent=FOLDER/'run'
    summary=settings.read(parent/'summary.json')
    if summary['pending']:
        raise ValueError('Parent must finish bounded recovery before an exact reuse continuation')
    profile=settings.read(ROOT/'config/worldview_construction/btc_background_candidates_v1_pilot.json')
    profile['version']='btc-marketfeed-direct-candidates-v1.1-pilot'
    profile['candidate_groups']=profile['candidate_groups'][:1]
    profile['diagnostic_sample']['targets']={'direct_btc':300}
    profile['diagnostic_sample']['purpose']='User clarification: original text must explicitly mention Bitcoin/BTC/XBT (including pairs and Russian variants). No proxy-only funds/issuers, no generic crypto or broad cross-market additions. Same seed preserves original240direct sampled sources.'
    path=ROOT/'config/worldview_construction/btc_background_direct_candidates_v1_1.json';path.write_bytes(settings.encoded(profile))
    config=settings.read(ROOT/'config/workflow_configurations/btc_background_universal_v1_pilot.json')
    config['revision']=2;config['last_updated_at_utc']=settings.now()
    config['instruments']['btc'].update(revision=2,last_updated_at_utc=settings.now())
    for name,file in [('btc_candidate_profile',path),
                      ('background_runner_universal_v1',ROOT/'worldview_create/background_job_universal_v12.py'),
                      ('background_reuse_v1',ROOT/'worldview_create/background_reuse_universal_v1.py')]:
        config['resources'][name]=dict(path=file.relative_to(ROOT).as_posix(),sha256=selection.sha(file),snapshot='copy')
    config['instruments']['btc']['workflows']['asset_background']['notes']='Supersedes mixed-candidate preparation. Explicit original-text BTC mentions only. Same rendered economic prompt/profile/model retained for exact reuse; fund/issuer reference vocabulary never bypasses the direct-text candidate gate.'
    reuse=dict(schema='universal-background-exact-judgment-reuse-v1',parents=[dict(
        run=parent.relative_to(ROOT).as_posix(),summary='summary.json',summary_sha256=selection.sha(parent/'summary.json'))])
    reuse_path=FOLDER/'direct_reuse_manifest.json';reuse_path.write_bytes(settings.encoded(reuse))
    config['resources']['btc_judgment_reuse_manifest']=dict(path=reuse_path.relative_to(ROOT).as_posix(),sha256=selection.sha(reuse_path),snapshot='copy')
    config['instruments']['btc']['workflows']['asset_background']['resources'].append('btc_judgment_reuse_manifest')
    config['instruments']['btc']['workflows']['asset_background']['asset_settings']['judgment_reuse_manifest_resource']='btc_judgment_reuse_manifest'
    settings.validate(config)
    target=ROOT/'config/workflow_configurations/btc_background_universal_v1_direct.json';target.write_bytes(settings.encoded(config))
    (FOLDER/'direct_scope_clarification.json').write_bytes(settings.encoded(dict(at_utc=settings.now(),
        parent='run',continuation='run_direct',reason='User requires original direct BTC mentions, not fund/issuer aliases as substitutes.',
        candidate_count=4257,final_sample=300,prompt='universal-background-selection-v1',profile='btc-background-asset-v1',
        profile_note='Economic BTC interpretation unchanged; its related-instrument vocabulary does not add candidates. Changes to rendered prompt invalidate reuse.',
        superseded_proxy_only_sources=60,expected_exact_reuse=240,expected_new_sources=60,published=False)))
    print(json.dumps(dict(configuration=str(target),sha256=settings.configuration_digest(config),reuse_manifest=str(FOLDER/'direct_reuse_manifest.json')),indent=2))


if __name__=='__main__':prepare()

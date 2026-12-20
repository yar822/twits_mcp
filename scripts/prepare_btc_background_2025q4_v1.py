"""Prepare all direct BTC candidates in the user-authorized Q4 2025 scope."""
from pathlib import Path
import json

from twits_mcp import workflow_settings as settings
from worldview_create import evidence_selection as selection

ROOT=settings.PROJECT
FOLDER=ROOT/'research/background_selection/btc/btc_v12_20251001_20260101_glm53low_20261203'


def prepare():
    active=settings.load_active()
    parent=ROOT/'research/background_selection/btc/btc_profile_v3_test_20261203/run_r2'
    summary=settings.read(parent/'summary.json')
    if summary['pending'] or summary['model']!='GLM-5.3' or summary['reasoning']!='low':
        raise ValueError('Require completed compatible BTCv1.2 parent')
    FOLDER.mkdir(parents=True,exist_ok=False)
    profile=settings.read(ROOT/'config/worldview_construction/btc_background_direct_candidates_v1_3.json')
    profile['version']='btc-marketfeed-direct-candidates-v1.4-full'
    profile.pop('diagnostic_sample')
    p=ROOT/'config/worldview_construction/btc_background_direct_candidates_v1_4_full.json';p.write_bytes(settings.encoded(profile))
    reuse=dict(schema='universal-background-exact-judgment-reuse-v1.1-partial-parent',parents=[dict(
        run=parent.relative_to(ROOT).as_posix(),summary='summary.json',summary_sha256=selection.sha(parent/'summary.json'))])
    r=FOLDER/'reuse_manifest.json';r.write_bytes(settings.encoded(reuse))
    config=settings.read(ROOT/'config/workflow_configurations/btc_background_profile_v3_matched_test.json')
    config['revision']=10;config['last_updated_at_utc']=settings.now();config['instruments']['btc'].update(revision=10,last_updated_at_utc=settings.now())
    config['resources'].pop('btc_pilot_originals',None)
    for name,file in [('btc_candidate_profile',p),('btc_judgment_reuse_manifest',r)]:
        config['resources'][name]=dict(path=file.relative_to(ROOT).as_posix(),sha256=selection.sha(file),snapshot='copy')
    w=config['instruments']['btc']['workflows']['asset_background'];w['resources']=list(config['resources'])
    w['asset_settings']['judgment_reuse_manifest_resource']='btc_judgment_reuse_manifest'
    w['notes']='Authorized full Q4 2025 BTC Background selection, not sampled. MarketFeed shared eligibility then singular Bitcoin/BTC/XBT/pairs/Russian direct aliases only. Exact BTCv1.2/profilev3/model/layout judgment reuse from completed matched test; classify missing candidates only. Separate unpublished result; no active/default promotion.'
    settings.validate(config)
    c=ROOT/'config/workflow_configurations/btc_background_profile_v3_2025q4.json';c.write_bytes(settings.encoded(config))
    (FOLDER/'design_protocol.json').write_bytes(settings.encoded(dict(created_at_utc=settings.now(),
        user_scope='1 October–31 December 2025 inclusive UTC',start_utc='2025-10-01T00:00:00Z',end_exclusive_utc='2026-01-01T00:00:00Z',
        source='marketfeed',instrument='BTCUSD',prompt='btc-background-selection-v1.2-draft',asset_profile='btc-background-asset-v3',
        candidate_profile=profile['version'],sample=False,backend='zcode_cli',model='GLM-5.3',reasoning='low',batch_size=20,
        reuse='Only exact compatible completed judgments inside new frozen candidate inventory; preserve original availability/request IDs.',
        primary_quality_scope='Preserve actual BTCmove+sourceexplanation including forecast-led reports; known remaining SGX/access boundary recorded, no manual relabeling.',
        active_configuration_sha256=settings.configuration_digest(active),
        publication_hashes={p.relative_to(ROOT).as_posix():selection.sha(p) for p in (ROOT/'config').glob('*publication.json')},
        new_model_calls=0,published=False)))
    print(json.dumps(dict(configuration=str(c),sha256=settings.configuration_digest(config),run=str(FOLDER/'run')),indent=2))


if __name__=='__main__':prepare()

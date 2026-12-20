"""Freeze a matched original-source comparison of the tightened BTC asset profile."""
import json
from pathlib import Path
import re

from twits_mcp import workflow_settings as settings
from worldview_create import evidence_selection as selection

ROOT=settings.PROJECT
FOLDER=ROOT/'research/background_selection/btc/btc_profile_v3_test_20261203'


def prepare():
    active=settings.load_active()
    parent=ROOT/'research/background_selection/btc/btc_profile_v2_test_20261203/run'
    original=settings.read(parent/'selection/inputs.json')['sources']
    profile=settings.read(ROOT/'config/worldview_construction/btc_background_direct_candidates_v1_3.json')
    pattern=re.compile(profile['candidate_groups'][0]['pattern'],re.I)
    selected=[r for r in original if pattern.search(r['text'])]
    assert len(selected)==297
    FOLDER.mkdir(parents=True,exist_ok=False)
    sources=FOLDER/'originals.json';sources.write_bytes(settings.encoded(selected))
    ids={r['source_id'] for r in selected}
    baseline=[r for r in selection.rows(parent/'decisions.jsonl') if r['source_id'] in ids]
    assert len(baseline)==297
    selection.write_rows(FOLDER/'baseline_decisions.jsonl',baseline)
    profile['version']='btc-direct-v1.3-matched297-v3test'
    profile['selected_records_resource']='btc_pilot_originals'
    profile['diagnostic_sample'].update(total=297,targets={'direct_btc':297},purpose='Same297originals from the previous300pilot that pass the user-selected singular-only gate. Three plural-only rows excluded from both sides. No top-up, old judgments not sent to model, no inference reuse under changed prompt.')
    p=ROOT/'config/worldview_construction/btc_background_tightened_matched297_v2.json';p.write_bytes(settings.encoded(profile))
    config=settings.read(ROOT/'config/workflow_configurations/btc_background_universal_v1_btc_profile_v3.json')
    config['revision']=9;config['last_updated_at_utc']=settings.now();config['instruments']['btc'].update(revision=9,last_updated_at_utc=settings.now())
    def bind(name,file):
        config['resources'][name]=dict(path=file.relative_to(ROOT).as_posix(),sha256=selection.sha(file),snapshot='copy')
    for name,file in [('btc_candidate_profile',p),('btc_pilot_originals',sources),
                      ('background_candidate_harness',ROOT/'worldview_create/evidence_candidates_universal_v11.py'),
                      ('background_runner_universal_v1',ROOT/'worldview_create/background_job_universal_v14.py'),
                      ('background_reuse_v1',ROOT/'worldview_create/background_reuse_universal_v11.py'),
                      ('background_stage_transport',ROOT/'llm_backend/relay_stage_transport_background_v2.py'),
                      ('terminal_sse_client',ROOT/'llm_backend/sse_terminal_response_v1.py'),
                      ('terminal_reconcile_code',ROOT/'worldview_create/background_terminal_reconcile_v1.py')]:bind(name,file)
    w=config['instruments']['btc']['workflows']['asset_background'];w['resources']=list(config['resources'])
    w['notes']='Authorized matched-source model test of exact tightened draft: universalcorev1+BTCprofilev3.297originals after latestsingular-only gate, no judgmentreuse, no oldlabels in model input, existingAPI/Relaysettings. Not a default/publication promotion.'
    settings.validate(config)
    path=ROOT/'config/workflow_configurations/btc_background_profile_v3_matched_test.json';path.write_bytes(settings.encoded(config))
    (FOLDER/'design_protocol.json').write_bytes(settings.encoded(dict(created_at_utc=settings.now(),
        baseline_parent=parent.relative_to(ROOT).as_posix(),baseline_prompt='btc-background-selection-v1.1-draft + btc-background-asset-v2',
        candidate_prompt='btc-background-selection-v1.2-draft',candidate_profile='btc-background-asset-v3',
        scope=dict(start_utc='2025-01-01T00:00:00Z',end_exclusive_utc='2026-12-01T00:00:00Z'),
        same_originals=297,removed_plural_only=3,baseline_sha256=selection.sha(FOLDER/'baseline_decisions.jsonl'),
        model='GLM-5.3',reasoning='low',backend='zcode_cli',batch_size=20,prior_judgments_reused=0,
        evaluation='Primary user-confirmed positive671181: actualBTCmove+inflows+bill explanation insideforecastreport. Compareall297 withpreviousdraft, clearresponsecontrols, vague-macro/forecast-adjacency/valuation negatives, listing and liquidation cases not desired positive admissions. No named-case instructions in modelprompt; developmentcomparison, notOOD.',
        active_configuration_sha256=settings.configuration_digest(active),
        publication_hashes={p.relative_to(ROOT).as_posix():selection.sha(p) for p in (ROOT/'config').glob('*publication.json')},
        new_model_calls=0,published=False)))
    print(json.dumps(dict(configuration=str(path),sha256=settings.configuration_digest(config),run=str(FOLDER/'run')),indent=2))


if __name__=='__main__':prepare()

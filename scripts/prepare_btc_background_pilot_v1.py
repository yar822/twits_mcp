"""Create an explicit BTC-only research configuration; prepare no inference here."""
import copy
import json
from pathlib import Path

from twits_mcp import workflow_settings as settings
from worldview_create import evidence_selection as selection

ROOT=settings.PROJECT
FOLDER=ROOT/'research/background_selection/btc/universal_v1_marketfeed_20261203'


def prepare():
    active=settings.load_active()
    # Explicit adoption of the preceding universal test's API parameters, not asset fallback.
    parent_path=ROOT/'config/workflow_configurations/mx_background_universal_v1_pilot_r2.json'
    parent=settings.read(parent_path)
    baseline=parent['instruments']['mx']['workflows']['asset_background']
    resources={k:copy.deepcopy(v) for k,v in parent['resources'].items() if not k.startswith('mx_')}
    def bind(name,path):
        resources[name]=dict(path=path,sha256=selection.sha(ROOT/path),snapshot='copy')
    profile=dict(version='btc-marketfeed-candidates-v1-pilot',asset='btc',instrument='BTCUSD',channel='marketfeed',channel_id=-1001263412188,
        candidate_groups=[
            dict(name='direct_btc',pattern=r'\b(?:bitcoin|BTC|XBT|BTCUSD|XBTUSD|BTCUSDT|XBTUSDT|BTCUSDC)\b|\b(?:BTC|XBT)\s*[/_-]\s*(?:USD|USDT|USDC)\b|битко[ий]н\w*'),
            dict(name='btc_products_issuers',pattern=r'\b(?:IBIT|FBTC|GBTC|ARKB|BITB|BTCO|BTCW|EZBC|MicroStrategy|MSTR)\b|\$(?:HODL|BRRR|MARA|RIOT|CLSK)\b|\b(?:Marathon Digital|Riot Platforms|CleanSpark)\b')],
        diagnostic_sample=dict(seed='btc-universal-marketfeed-v1-20261203',total=300,
            targets=dict(direct_btc=240,btc_products_issuers=60),
            purpose='Deterministic development sample from BTC names/pairs and explicitly named BTC products/issuers only. No generic crypto, Fed, oil, tariff or geopolitical route, and no unrelated controls. Not an out-of-sample or population inclusion-rate estimate.'))
    path=ROOT/'config/worldview_construction/btc_background_candidates_v1_pilot.json';path.write_bytes(settings.encoded(profile))
    source=ROOT/'config/message_sources/btc_marketfeed_v1.json'
    source.write_bytes(settings.encoded(dict(source='marketfeed',channel_id=-1001263412188,archive_path='data/market_twits.sqlite3')))
    bind('btc_candidate_profile',path.relative_to(ROOT).as_posix())
    bind('btc_message_source',source.relative_to(ROOT).as_posix())
    bind('background_mechanism_asset_settings','config/worldview_construction/btc_background_asset_v1.json')
    now=settings.now()
    workflow=dict(version='universal-background-selection-v1',validation_status='draft_prepared_not_executed',
        resources=list(resources),defaults=copy.deepcopy(baseline['defaults']),contracts=[],
        runner_resource='background_runner_universal_v1',
        asset_settings=dict(instrument='BTCUSD',source='marketfeed',message_source_resource='btc_message_source',candidate_profile_resource='btc_candidate_profile'),
        notes='BTC-only opt-in research. Same universal core and API parameters as the MX pilot; explicit BTC economic/retrieval profile. No global cross-market candidates or production promotion.')
    workflows={'asset_background':workflow}
    for name in ('worldview_creation','worldview_judging'):
        workflows[name]=dict(version='unconfigured',validation_status='unconfigured_no_runner',resources=[],defaults={},contracts=[],asset_settings=dict(instrument='BTCUSD',source='marketfeed'))
    config=dict(schema_version=settings.SCHEMA,revision=1,last_updated_at_utc=now,last_used_at_utc=None,last_use=None,
        resources=resources,instruments=dict(btc=dict(revision=1,last_updated_at_utc=now,last_used_at_utc=None,last_use=None,workflows=workflows)))
    settings.validate(config)
    target=ROOT/'config/workflow_configurations/btc_background_universal_v1_pilot.json';target.write_bytes(settings.encoded(config))
    FOLDER.mkdir(parents=True,exist_ok=False)
    (FOLDER/'design_protocol.json').write_bytes(settings.encoded(dict(created_at_utc=now,
        asset='btc',instrument='BTCUSD',source='marketfeed',prompt='universal-background-selection-v1',profile='btc-background-asset-v1',
        start_utc='2025-01-01T00:00:00Z',end_exclusive_utc='2026-12-01T00:00:00Z',sample=profile['diagnostic_sample'],
        model_input='numeric original ID and complete original text only',backend='zcode_cli',model='GLM-5.3',reasoning='low',
        api_settings_parent=dict(path=parent_path.relative_to(ROOT).as_posix(),sha256=selection.sha(parent_path)),
        active_configuration_sha256=settings.configuration_digest(active),
        publication_hashes={p.relative_to(ROOT).as_posix():selection.sha(p) for p in (ROOT/'config').glob('*publication.json')},
        evaluation='Review all includes/uncertain and a systematic excluded sample; report broad recall limits and borderline materiality. No matched previous BTC Background baseline.',
        reused_judgments=0,published=False)))
    print(json.dumps(dict(configuration=str(target),sha256=settings.configuration_digest(config),run=str(FOLDER/'run')),indent=2))


if __name__=='__main__':prepare()

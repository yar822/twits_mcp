"""Prepare a MarketFeed-only research configuration and 300-source test offline."""
import copy
import json
from pathlib import Path

from twits_mcp import workflow_settings as settings
from twits_mcp.workflow_selection import snapshot
from worldview_create import evidence_selection as selection

ROOT = settings.PROJECT
FOLDER = ROOT / 'research/background_selection/mx/universal_v1_marketfeed_20261203'
CONFIG = ROOT / 'config/workflow_configurations/mx_background_universal_v1_pilot.json'


def prepare():
    # Explicit research baseline for API settings; this is not an implicit asset fallback.
    active = settings.load_active()
    baseline = active['instruments']['gold']['workflows']['asset_background']
    FOLDER.mkdir(parents=True, exist_ok=True)
    profile = dict(version='mx-marketfeed-candidates-v1-pilot', asset='mx', instrument='MX1!',
        channel='marketfeed', channel_id=-1001263412188,
        candidate_groups=[
            dict(name='direct_asset', pattern=r'\bIMOEX\b|\bMOEX\b.{0,30}\bindex\b|\bMoscow Exchange\b.{0,30}\bindex\b|индекс.{0,25}Мосбирж|индекс.{0,25}Московск.{0,12}бирж|\bMX1!?'),
            dict(name='russia_context', pattern=r'\bRussia\w*|\bRussians?\b|\bMoscow\b|\bKremlin\b|\bPutin\b|\bUkraine\b|\bUkrainian\w*|\bCBR\b|\bBank of Russia\b|\brubl?es?\b|\broubl\w*|\bGazprom\b|\bSber\w*|\bLukoil\b|\bRosneft\b|\bNovatek\b|\bNornickel\b|\bNorilsk\b|\bVTB\b|\bMOEX\b|\bRTS\b|росси\w*|Москв\w*|Кремл\w*|Путин\w*|Украин\w*|рубл\w*|ЦБ\s*РФ|Банк\w*\s+Росси\w*|Газпром\w*|Сбер\w*|Лукойл\w*|Роснефт\w*|Новатэк\w*|Норникел\w*|ВТБ'),
            dict(name='cross_market', pattern=r'\b(?:oil|Brent|WTI|OPEC|Federal Reserve|Fed|ECB|sanctions?|tariffs?)\b|нефт\w*|ОПЕК|ФРС|санкци\w*|пошлин\w*')],
        diagnostic_sample=dict(seed='mx-background-universal-v1-20261203',total=300,
            targets=dict(direct_asset=100,russia_context=100,cross_market=60,outside_retrieval=40),
            purpose='Development diagnostic sample, not production topic quotas or a representative prevalence estimate. Sparse strata fill from remaining retrieval candidates.'))
    profile_path = ROOT / 'config/worldview_construction/mx_background_candidates_v1_pilot.json'
    profile_path.write_bytes(settings.encoded(profile))
    source_path = ROOT / 'config/message_sources/mx_marketfeed_v1.json'
    source_path.write_bytes(settings.encoded(dict(source='marketfeed',channel_id=-1001263412188,archive_path='data/market_twits.sqlite3')))
    resources = {}
    # Reuse selected infrastructure resources only; no Gold corpus, aliases or inference defaults.
    for name in baseline['resources']:
        if name.startswith('backend_') or name in ('settings_resolver','message_loader','message_loader_guide','background_selection_harness'):
            resources[name] = copy.deepcopy(active['resources'][name])
    def bind(name, path, version=None):
        entry = dict(path=path,sha256=selection.sha(ROOT/path),snapshot='copy')
        if version: entry['version']=version
        resources[name] = entry
    bind('background_candidate_harness','worldview_create/evidence_candidates_universal_v1.py')
    bind('background_selection_preparer','worldview_create/evidence_selection_universal_v1.py')
    bind('background_selection_prompt','config/worldview_construction/universal_background_select_v1.txt')
    bind('background_mechanism_asset_settings','config/worldview_construction/mx_background_asset_v1.json')
    bind('mx_candidate_profile',profile_path.relative_to(ROOT).as_posix())
    bind('mx_message_source',source_path.relative_to(ROOT).as_posix())
    bind('background_runner_universal_v1','worldview_create/background_job_universal_v1.py')
    bind('background_reuse_v1','worldview_create/background_reuse_v1.py')
    bind('background_recovery_v1','worldview_create/background_recovery_v1.py')
    bind('background_stage_transport','llm_backend/relay_stage_transport_background_v1.py')
    bind('workflow_selection','src/twits_mcp/workflow_selection.py')
    workflow = dict(version='universal-background-selection-v1',validation_status='draft_prepared_not_executed',
        resources=list(resources), defaults=copy.deepcopy(baseline['defaults']), contracts=[],
        asset_settings=dict(instrument='MX1!',source='marketfeed',message_source_resource='mx_message_source',candidate_profile_resource='mx_candidate_profile'),
        runner_resource='background_runner_universal_v1',
        notes='Research-only MX pilot. Explicitly adopt active Background API parameters and shared Relay policy, not Gold relevance or corpus. No publication.')
    workflows = {'asset_background':workflow}
    for name in ('worldview_creation','worldview_judging'):
        workflows[name] = dict(version='unconfigured', validation_status='unconfigured_no_runner', resources=[], defaults={}, contracts=[], asset_settings=dict(instrument='MX1!',source='marketfeed'))
    now = settings.now()
    config = dict(schema_version=settings.SCHEMA,revision=1,last_updated_at_utc=now,last_used_at_utc=None,last_use=None,
        resources=resources,instruments=dict(mx=dict(revision=1,last_updated_at_utc=now,last_used_at_utc=None,last_use=None,workflows=workflows)))
    settings.validate(config)
    CONFIG.parent.mkdir(exist_ok=True)
    CONFIG.write_bytes(settings.encoded(config))
    (FOLDER/'design_protocol.json').write_bytes(settings.encoded(dict(
        prompt='universal-background-selection-v1',profile='mx-background-asset-v1',source='marketfeed',
        scope=dict(start_utc='2025-01-01T00:00:00Z',end_exclusive_utc='2026-12-01T00:00:00Z'),
        sample=profile['diagnostic_sample'], api_parameters_explicit_baseline_revision=active['revision'],
        backend='zcode_cli',model='GLM-5.3',reasoning='low',published=False,
        decision_routes=['observed_response','material_development'],
        evaluation='Review all includes and uncertain, direct exclusions and an excluded/context sample; illustrative diagnostic, not unbiased precision/recall. No prior MX background baseline exists on the same corpus.',
        model_input='numeric original message ID and full original text only; provenance and sampling strata remain local.')))
    print(json.dumps(dict(configuration=str(CONFIG),sha256=settings.configuration_digest(config),run=str(FOLDER/'run')),indent=2))


if __name__ == '__main__':
    prepare()

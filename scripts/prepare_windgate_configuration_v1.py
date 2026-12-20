"""Build the opt-in recipe candidate; never promote settings or authorize inference."""
import copy
import hashlib
import json
from pathlib import Path
from twits_mcp import workflow_settings as settings

ROOT = settings.PROJECT
TARGET = ROOT / 'config/workflow_configurations/windgate_gold_v1.json'


def build(project=ROOT):
    project = Path(project)
    config = copy.deepcopy(settings.load_active(project=project))
    config['last_used_at_utc'] = None; config['last_use'] = None
    for instrument in config['instruments'].values():
        instrument['last_used_at_utc'] = None; instrument['last_use'] = None
    workflows = config['instruments']['gold']['workflows']
    def resource(name, path, version=None):
        value = dict(path=path, sha256=settings.digest((project / path).read_bytes()), snapshot='copy')
        if version:value['version'] = version
        config['resources'][name] = value
        return name
    support = [
        'src/twits_mcp/workflow_selection.py', 'src/twits_mcp/external_job_bindings.py',
        'worldview_create/background_job.py', 'worldview_create/background_inputs.py',
        'worldview_create/construction_bootstrap_v16.py', 'llm_backend/relay_backend_v7.py',
        'llm_backend/relay_backend_v6.py', 'llm_backend/relay_transport_v7.py',
        'llm_backend/construction_execution_v1.py', 'llm_backend/construction_stage_v1.py',
        'llm_backend/adapters/codex_construction_v1.py', 'llm_backend/adapters/codex_relay_v1.py',
        'llm_backend/adapters/codex_judge_relay_v1.py', 'llm_backend/execution_v5.py',
        'llm_backend/config/codex_luna_low.json', 'worldview_judge/unattended_config_v7.py',
        'worldview_judge/relay_engine_v8.py']
    names = [resource('windgate_support_' + hashlib.sha256(path.encode()).hexdigest()[:16], path) for path in support]
    for workflow in workflows.values():
        workflow['resources'] = list(dict.fromkeys(workflow['resources'] + names))
        workflow['validation_status'] = 'offline_fixture_verified_no_inference'
    bg = workflows['asset_background']
    bg['resources'] = list(dict.fromkeys(bg['resources'] + ['backend_relay_transport', 'backend_scheduler_profile']))
    bg['runner_resource'] = resource('windgate_background_runner', 'worldview_create/background_job.py', 'background-runner-v2.0-selected-frozen')
    bg['resources'].append(bg['runner_resource'])
    bg_cap = resource('windgate_background_capabilities', 'config/worldview_construction/background_runner_v2.json', 'background-runner-v2.0-selected-frozen')
    bg['resources'].append(bg_cap); bg['asset_settings']['runner_capabilities_resource'] = bg_cap
    create = workflows['worldview_creation']
    create['runner_resource'] = resource('windgate_construction_runner', 'worldview_create/construction_v16.py', 'worldview-construction-runner-v1.15-bound-inputs-sol')
    create['resources'].append(create['runner_resource'])
    create_cap = resource('windgate_construction_capabilities', 'config/worldview_construction/construction_runner_v16.json', 'worldview-construction-runner-v1.15-bound-inputs-sol')
    create['resources'].append(create_cap); create['asset_settings']['runner_capabilities_resource'] = create_cap
    create['asset_settings']['construction_bindings']['runner'] = create['runner_resource']
    create['defaults'].update(backend='codex_cli', model='gpt-6.1-sol', reasoning='medium',
        provider_slug='codex-cli', provider_response_name='OpenAI ChatGPT subscription', max_output_tokens=32768)
    judge = workflows['worldview_judging']
    judge['runner_resource'] = resource('windgate_judge_runner', 'worldview_judge/unattended_v28.py', 'light-unattended-runner-v2.17-bound-inputs')
    judge['resources'].append(judge['runner_resource'])
    manifest_path = 'config/worldview_judging/light_unattended_workflow_v40_bound_inputs.json'
    manifest = settings.read(project / 'config/worldview_judging/light_unattended_workflow_v39_codex_terra.json')
    manifest.update(parent=manifest['version'], version='light-unattended-workflow-v2.17-bound-inputs',
                    runner='light-unattended-runner-v2.17-bound-inputs', status='offline_fixture_verified_no_inference')
    (project / manifest_path).write_bytes(settings.encoded(manifest))
    name = resource('windgate_judge_capabilities', manifest_path, manifest['version'])
    judge['resources'].append(name)
    judge['asset_settings'].update(judge_capabilities_resource=name, sonnet_backup_enabled=False)
    judge['defaults'].update(backend='codex_cli', model='gpt-6.1-terra', reasoning='low',
        provider_slug='codex-cli', provider_response_name='OpenAI ChatGPT subscription')
    settings.validate(config, project=project)
    return config


if __name__ == '__main__':
    if TARGET.exists():
        raise SystemExit('Preserve the existing candidate; use a new version for revisions')
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_bytes(settings.encoded(build()))
    print(settings.configuration_digest(settings.read(TARGET)))

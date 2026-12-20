"""Freeze accepted local outputs as explicit inputs; never publish or promote."""
import copy
import json
from pathlib import Path
from . import workflow_settings as settings


def resolve(request, entry, registry, *, project=settings.PROJECT):
    from . import external_jobs as jobs
    from .workflow_selection_v2 import selected
    config = selected(request.get('configuration_id'), project=project)
    if settings.configuration_digest(config) != request['expected_configuration_sha256']:
        raise ValueError('Selected configuration identity mismatch')
    workflow = config['instruments'][request['instrument']]['workflows'][request['workflow']]
    if {n: config['resources'][n]['sha256'] for n in workflow['resources']} != request['input_bindings']['resources']:
        raise ValueError('Selected configuration resource mismatch')
    config = copy.deepcopy(config)
    workflow = config['instruments'][request['instrument']]['workflows'][request['workflow']]
    folder = entry / 'bindings'; folder.mkdir()
    def bind(name, path, mode='copy'):
        relative = Path(path).resolve().relative_to(Path(project).resolve()).as_posix()
        config['resources'][name] = dict(path=relative, sha256=jobs.sha(path), snapshot=mode)
        if name not in workflow['resources']:
            workflow['resources'].append(name)
        return name
    def upstream(role, expected_workflow, expected_kinds):
        pin = request['input_bindings'][role]
        view = jobs.inspect_job(pin['request_id'], registry=registry, project=project)['result']
        if (view['request_sha256'] != pin['request_sha256'] or not view['computation_complete']
                or view['instrument'] != request['instrument'] or view['workflow'] != expected_workflow):
            raise ValueError('Accepted upstream request identity/workflow/instrument mismatch: ' + role)
        expected_model = config['instruments'][request['instrument']]['workflows'][expected_workflow]['defaults']
        if view.get('execution_plan', {}).get('primary') != {k: expected_model[k] for k in ('backend','model','reasoning')}:
            raise ValueError('Upstream model differs from explicitly selected recipe: ' + role)
        outputs = {o['kind']: o for o in view['outputs']}
        if set(pin['outputs']) != set(expected_kinds):
            raise ValueError('Explicit complete upstream output pins required: ' + role)
        for kind in expected_kinds:
            if kind not in outputs or outputs[kind]['sha256'] != pin['outputs'][kind]:
                raise ValueError('Upstream output hash mismatch: ' + kind)
        return view, outputs
    if request['workflow'] != 'asset_background':
        view, outputs = upstream('background', 'asset_background', ('accepted_background',))
        # A local descriptor already seals all decision bytes, their selection
        # availability, SQL scope and exact candidate inventory.
        path = Path(outputs['accepted_background']['path'])
        resource = 'external_bound_background'
        bind(resource, path, 'reference' if request['workflow'] == 'worldview_creation' else 'copy')
        if request['workflow'] == 'worldview_creation':
            workflow['asset_settings']['construction_bindings']['evidence'] = resource
        else:
            workflow['asset_settings']['background_v4_resource'] = resource
    if request['workflow'] == 'worldview_judging':
        view, outputs = upstream('worldview', 'worldview_creation',
                                 ('accepted_worldview', 'accepted_reference', 'accepted_reference_manifest'))
        world_path = Path(outputs['accepted_worldview']['path'])
        reference_path = Path(outputs['accepted_reference']['path'])
        world, reference = jobs.read(world_path), jobs.read(reference_path)
        if (world['cutoff_exclusive_utc'] != request['evidence_cutoff_exclusive_utc']
                or jobs.utc(world['cutoff_exclusive_utc']) > jobs.utc(request['start_utc'])):
            raise ValueError('Bound worldview evidence cutoff mismatch/future evidence')
        from worldview_create.light_contract_v1 import reference_payload
        if reference_payload(world['result']) != reference:
            raise ValueError('Accepted reference does not match the exact worldview')
        world_name, ref_name, prefix_name, bundle_name = ('external_bound_worldview', 'external_bound_reference',
                                                       'external_bound_prefix', 'external_bound_judge_bundle')
        bind(world_name, world_path)
        bind(ref_name, reference_path)
        prompt = settings.local_path(project, config['resources'][workflow['asset_settings']['judge_prompt_resource']]['path']).read_text(encoding='utf8')
        prefix_path = folder / 'judge_prefix.txt'
        prefix_path.write_text(prompt.rstrip() + '\n\nFROZEN MECHANISM REFERENCE:\n' + json.dumps(reference, ensure_ascii=False) + '\n', encoding='utf8')
        bind(prefix_name, prefix_path)
        bundle = jobs.read(settings.local_path(project, config['resources'][workflow['asset_settings']['judge_bundle_resource']]['path']))
        bundle.setdefault('pending_worldview', {})['selected_reference_sha256'] = jobs.sha(reference_path)
        bundle_path = folder / 'judge_bundle.json'; jobs.write(bundle_path, bundle)
        bind(bundle_name, bundle_path)
        workflow['asset_settings'].update(unattended_bindings=dict(worldview=world_name, reference=ref_name, prefix=prefix_name),
            judge_bundle_resource=bundle_name, prepared_prefix_worldview_sha256=jobs.sha(world_path),
            prepared_prefix_cutoff_exclusive_utc=world['cutoff_exclusive_utc'])
        # Preserve every resource contract; retarget only the explicit judge
        # bundle checks to the hash-bound copy containing the new reference pin.
        old_bundle = selected(request.get('configuration_id'), project=project)['instruments'][request['instrument']]['workflows'][request['workflow']]['asset_settings']['judge_bundle_resource']
        for contract in workflow.get('contracts', []):
            if contract['resource'] == old_bundle:
                contract['resource'] = bundle_name
    settings.validate(config, project=project)
    path = entry / 'selected_configuration.json'; jobs.write(path, config)
    effective = copy.deepcopy(request)
    effective['expected_configuration_sha256'] = settings.configuration_digest(config)
    effective['input_bindings']['resources'] = {n: config['resources'][n]['sha256'] for n in workflow['resources']}
    jobs.write(entry / 'effective_request.json', effective)
    return path, effective

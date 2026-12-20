"""Read and freeze an accepted published worldview; no registration or inference."""
import copy
import json
from pathlib import Path
import shutil

from . import workflow_settings as settings, worldview_store as store

VERSION = 'published-worldview-job-binding-v1'


def verify(pin, instrument, cutoff, start, *, project=settings.PROJECT, asset_settings=None):
    """Verify preserved acceptance bytes, not today's SQL eligibility or defaults."""
    from . import external_jobs as jobs
    from worldview_create.light_contract_v1 import reference_payload, validate
    from worldview_create.construction_v15 import payload
    project = Path(project).resolve()
    world, manifest = store.get_worldview(pin['worldview_id'], project=project)
    base = store.root_for('create', project) / 'results' / pin['worldview_id']
    registry_hash = store.sha(base / 'manifest.json')
    expected = pin['worldview_sha256']
    if (manifest['asset'] != instrument or str(world.get('asset', '')).lower() != instrument
            or manifest['worldview_sha256'] != expected or store.sha(base / 'worldview.json') != expected):
        raise ValueError('Published worldview instrument/hash mismatch')
    asset = asset_settings
    if asset is None:
        asset = settings.load_active(project=project)['instruments'][instrument]['workflows']['worldview_judging']['asset_settings']
    if world.get('instrument') != asset['instrument']:
        raise ValueError('Published worldview instrument contract mismatch')
    construction = manifest['construction']
    model = {k: world.get(field) for k, field in
             [('backend', 'backend'), ('model', 'model'), ('reasoning', 'reasoning_effort')]}
    if (construction.get('method') != 'source_reviewed_accepted_artifact'
            or any(not isinstance(value, str) or not value for value in model.values())
            or model != {k: construction.get(k) for k in model}
            or world.get('schema_version') != 'light-worldview-v2.5.4'):
        raise ValueError('Published worldview acceptance/model/schema identity mismatch')
    version = store.construction_version_of(manifest, project=project)
    if version != world.get('prompt_version') or version != construction.get('prompt_version'):
        raise ValueError('Published construction prompt identity mismatch')
    if (world['cutoff_exclusive_utc'] != cutoff or manifest['evidence_end_exclusive_utc'] != cutoff
            or jobs.utc(cutoff) > jobs.utc(start)
            or manifest['evidence_start_utc'] != world['start_inclusive_utc']
            or jobs.utc(world['start_inclusive_utc']) >= jobs.utc(cutoff)):
        raise ValueError('Published worldview evidence cutoff/window mismatch or future evidence')
    available = world['available_at_utc']
    if jobs.utc(available) != jobs.utc(manifest['available_at_utc']):
        raise ValueError('Published worldview actual availability mismatch')
    publication_path = project / 'config/worldview_publication.json'
    publication_hash = store.sha(publication_path)
    publication = store.publication_config(project=project)
    witness = publication.get('snapshot_preferences', {}).get(instrument, {}).get(version, {}).get(cutoff)
    if (publication.get('version') != 'worldview-publication-v3' or not witness
            or witness.get('worldview_id') != pin['worldview_id'] or witness.get('worldview_sha256') != expected
            or witness.get('status') != 'reviewed_research_reference'):
        raise ValueError('Exact accepted published worldview reference required; no default/latest fallback')
    source = Path(manifest['source_path']).resolve()
    if not source.is_relative_to(project) or store.sha(source) != expected:
        raise ValueError('Original accepted worldview source unavailable/changed')
    folder = source.parent
    # This accepted-artifact layout has explicit adjacent reviews/reference and
    # the original construction inputs two levels above. Never manufacture a job.
    original_run = source.parents[2]
    if not original_run.is_relative_to(project):
        raise ValueError('Original accepted evidence layout escapes this checkout')
    review_path = folder / 'final_review.json'
    review = store.read(review_path)
    if (review.get('decision') not in ('accept', 'accept_reviewed_research_result')
            or review.get('blocking_issues') != []
            or store.sha(review_path) != construction['review_sha256']
            or store.sha(base / 'final_review.json') != construction['review_sha256']):
        raise ValueError('Original accepted source review seal mismatch')
    def sealed_choice(names, expected_hash):
        matches = [folder / name for name in names if (folder / name).is_file()
                   and store.sha(folder / name) == expected_hash]
        if not matches:
            raise ValueError('Original acceptance content/diagnostics seal missing')
        return matches[0]
    content = sealed_choice(('reviewed.json', 'refined.json'), review['accepted_sha256'])
    checks_path = sealed_choice(('checks.json', 'refined_checks.json'), review['diagnostics_sha256'])
    checks = store.read(checks_path)
    if (store.read(content) != world['result'] or checks.get('schema_valid') is not True
            or checks.get('worldview_sha256') != store.sha(content)
            or store.sha(base / checks_path.name) != review['diagnostics_sha256']):
        raise ValueError('Accepted worldview content/structural diagnostics mismatch')
    sources_path = original_run / 'inputs/local_sources.json'
    payload_path = original_run / 'inputs/evidence_payload.json'
    preparation_path = original_run / 'preparation_manifest.json'
    if store.sha(preparation_path) != (original_run / 'preparation_manifest.sha256').read_text().strip():
        raise ValueError('Original preparation manifest seal mismatch')
    preparation = store.read(preparation_path)
    for relative in ('protocol.json', 'inputs/local_sources.json', 'inputs/evidence_payload.json'):
        if store.sha(original_run / relative) != preparation['files'].get(relative):
            raise ValueError('Original construction evidence/protocol seal mismatch')
    protocol = store.read(original_run / 'protocol.json')
    if (protocol['effective_settings']['backend'] != model['backend']
            or protocol['effective_settings']['model'] != model['model']
            or protocol['effective_settings']['reasoning'] != model['reasoning']
            or protocol['cutoff_exclusive_utc'] != cutoff or protocol['start_inclusive_utc'] != world['start_inclusive_utc']
            or protocol['workflow_version'] != version or protocol['version'] != world['harness']):
        raise ValueError('Original model/protocol/evidence scope identity mismatch')
    if (store.sha(sources_path) != construction['evidence_sha256']
            or store.sha(base / 'local_sources.json') != construction['evidence_sha256']
            or store.sha(payload_path) != world['source_payload_sha256']):
        raise ValueError('Original source catalog/payload hash mismatch')
    sources = store.read(sources_path)
    ids = set()
    for row in sources:
        sid = int(str(row['source_id']).rsplit(':', 1)[-1])
        if (sid <= 0 or sid in ids or not str(row['source_id']).startswith(asset['source'] + ':')
                or not jobs.utc(world['start_inclusive_utc']) <= jobs.utc(row['publication_time']) < jobs.utc(cutoff)
                or settings.digest(row['text'].encode()) != row['source_text_sha256']):
            raise ValueError('Original accepted source identity/text/cutoff mismatch')
        ids.add(sid)
    if store.read(payload_path) != payload(sources):
        raise ValueError('Original evidence payload differs from accepted sources')
    validate(world['result'], ids)
    reference_path = folder / 'reference_payload.json'
    reference_manifest_path = folder / 'judge_reference_manifest.json'
    reference_manifest_hash = store.sha(reference_manifest_path)
    reference_manifest = store.read(reference_manifest_path)
    prompt_path = folder / 'judge_system_prompt.txt'
    from worldview_judge.unattended_v28 import MARKERS
    prefix = prompt_path.read_text(encoding='utf8')
    markers = [marker for marker in MARKERS if marker in prefix]
    if (store.read(reference_path) != reference_payload(world['result'])
            or reference_manifest['worldview_sha256'] != expected
            or reference_manifest['reference_sha256'] != store.sha(reference_path)
            or reference_manifest['system_prompt_sha256'] != store.sha(prompt_path)
            or reference_manifest['worldview_version'] != version
            or reference_manifest['judge_version'] != protocol['companion_judge']
            or reference_manifest['cutoff_exclusive_utc'] != cutoff
            or jobs.utc(reference_manifest['worldview_available_at_utc']) != jobs.utc(available)
            or len(markers) != 1 or prefix.count(markers[0]) != 1
            or json.loads(prefix.split(markers[0],1)[1]) != store.read(reference_path)):
        raise ValueError('Original canonical reference/reference manifest binding mismatch')
    files = dict(worldview=source, registry_manifest=base / 'manifest.json', review=review_path,
        accepted_content=content, diagnostics=checks_path, sources=sources_path, evidence_payload=payload_path,
        preparation=preparation_path, preparation_seal=original_run / 'preparation_manifest.sha256',
        protocol=original_run / 'protocol.json', reference=reference_path,
        reference_manifest=reference_manifest_path, original_prefix=prompt_path, publication=publication_path)
    metadata = dict(kind='published_worldview', binding_version=VERSION, worldview_id=pin['worldview_id'],
        worldview_sha256=expected, construction_version=version, source_model=model,
        evidence_start_utc=world['start_inclusive_utc'], cutoff_exclusive_utc=cutoff,
        available_at_utc=available, reference_sha256=store.sha(reference_path),
        reference_manifest_sha256=store.sha(reference_manifest_path), evidence_sources=len(sources),
        original_reference_judge_version=reference_manifest['judge_version'])
    fingerprints = {name:store.sha(path) for name,path in files.items()}
    known = dict(worldview=expected, registry_manifest=registry_hash, publication=publication_hash,
        review=construction['review_sha256'], accepted_content=review['accepted_sha256'],
        diagnostics=review['diagnostics_sha256'], sources=construction['evidence_sha256'],
        evidence_payload=world['source_payload_sha256'], protocol=preparation['files']['protocol.json'],
        preparation=(original_run / 'preparation_manifest.sha256').read_text().strip(),
        reference=reference_manifest['reference_sha256'], reference_manifest=reference_manifest_hash,
        original_prefix=reference_manifest['system_prompt_sha256'])
    if any(fingerprints[name] != expected for name,expected in known.items()):
        raise ValueError('Published acceptance evidence changed during verification')
    return metadata, files, fingerprints


def resolve(request, entry, registry, *, project=settings.PROJECT):
    """New published-pin path only; original construction-job resolver is untouched."""
    from . import external_jobs as jobs
    from .workflow_selection_v2 import selected
    config = selected(request['configuration_id'], project=project)
    workflow = config['instruments'][request['instrument']]['workflows']['worldview_judging']
    if (settings.configuration_digest(config) != request['expected_configuration_sha256']
            or {n: config['resources'][n]['sha256'] for n in workflow['resources']} != request['input_bindings']['resources']):
        raise ValueError('Selected configuration/resource identity mismatch')
    bg_pin = request['input_bindings']['background']
    bg = jobs.inspect_job(bg_pin['request_id'], registry=registry, project=project)['result']
    background = [o for o in bg['outputs'] if o['kind'] == 'accepted_background']
    expected_bg = config['instruments'][request['instrument']]['workflows']['asset_background']['defaults']
    if (not bg['computation_complete'] or bg['workflow'] != 'asset_background'
            or bg['instrument'] != request['instrument'] or bg['request_sha256'] != bg_pin['request_sha256']
            or bg['execution_plan']['primary'] != {k: expected_bg[k] for k in ('backend','model','reasoning')}
            or len(background) != 1 or bg_pin['outputs'] != {'accepted_background': background[0]['sha256']}):
        raise ValueError('Accepted Background job binding mismatch')
    metadata, sources, fingerprints = verify(request['input_bindings']['worldview'], request['instrument'],
        request['evidence_cutoff_exclusive_utc'], request['start_utc'], project=project,
        asset_settings=workflow['asset_settings'])
    config = copy.deepcopy(config)
    workflow = config['instruments'][request['instrument']]['workflows']['worldview_judging']
    folder = entry / 'bindings'; folder.mkdir()
    copies = {}
    def bind(name, path):
        config['resources'][name] = dict(path=path.resolve().relative_to(Path(project).resolve()).as_posix(),
                                       sha256=store.sha(path), snapshot='reference' if name=='external_bound_background' and request.get('configuration_id')=='windgate-gold-glm-v1' else 'copy')
        if name not in workflow['resources']:workflow['resources'].append(name)
    for name, source in sources.items():
        target = folder / (name + ('.txt' if name in ('preparation_seal','original_prefix') else '.json'))
        shutil.copyfile(source, target); copies[name] = target
        if store.sha(target) != fingerprints[name]:
            raise ValueError('Published acceptance evidence changed while freezing')
        bind('external_published_' + name, target)
    proof = dict(**metadata, files={name: dict(original_path=str(source), sha256=store.sha(copies[name]))
                                   for name, source in sources.items()})
    proof_path = folder / 'published_acceptance.json'; jobs.write(proof_path, proof)
    bind('external_published_acceptance', proof_path)
    reader = settings.local_path(project, 'src/twits_mcp/published_worldview_binding_v2.py')
    if store.sha(reader) != store.sha(__file__):raise ValueError('Published binding reader source mismatch')
    bind('external_published_reader', reader)
    bind('external_bound_background', Path(background[0]['path']))
    bind('external_bound_worldview', copies['worldview']); bind('external_bound_reference', copies['reference'])
    prompt_name = workflow['asset_settings']['judge_prompt_resource']
    prompt = settings.local_path(project, config['resources'][prompt_name]['path']).read_text(encoding='utf8')
    prefix_path = folder / 'judge_prefix.txt'
    prefix_path.write_text(prompt.rstrip() + '\n\nFROZEN MECHANISM REFERENCE:\n' +
                           json.dumps(store.read(copies['reference']), ensure_ascii=False) + '\n', encoding='utf8')
    bind('external_bound_prefix', prefix_path)
    old_bundle = workflow['asset_settings']['judge_bundle_resource']
    bundle = store.read(settings.local_path(project, config['resources'][old_bundle]['path']))
    bundle.setdefault('pending_worldview', {})['selected_reference_sha256'] = metadata['reference_sha256']
    bundle_path = folder / 'judge_bundle.json'; jobs.write(bundle_path, bundle)
    bind('external_bound_judge_bundle', bundle_path)
    workflow['asset_settings'].update(unattended_bindings=dict(worldview='external_bound_worldview',
        reference='external_bound_reference', prefix='external_bound_prefix'),
        judge_bundle_resource='external_bound_judge_bundle', background_v4_resource='external_bound_background',
        prepared_prefix_worldview_sha256=metadata['worldview_sha256'],
        prepared_prefix_cutoff_exclusive_utc=metadata['cutoff_exclusive_utc'], published_worldview_binding=metadata)
    for contract in workflow.get('contracts', []):
        if contract['resource'] == old_bundle:contract['resource'] = 'external_bound_judge_bundle'
    settings.validate(config, project=project)
    path = entry / 'selected_configuration.json'; jobs.write(path, config)
    effective = copy.deepcopy(request)
    effective['expected_configuration_sha256'] = settings.configuration_digest(config)
    effective['input_bindings']['resources'] = {n: config['resources'][n]['sha256'] for n in workflow['resources']}
    jobs.write(entry / 'effective_request.json', effective)
    return path, effective

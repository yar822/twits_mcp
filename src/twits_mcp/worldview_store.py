"""File-only version bundles and immutable worldview artifacts; no inference or sync."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile

from .worldview_timing import instant, utc, check_cutoff

PROJECT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def label(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}', value):
        raise ValueError('Use a simple asset/version/result label, without paths')
    return value


def root_for(kind, project=PROJECT):
    if kind not in ('create', 'judge'):
        raise ValueError('Use create or judge')
    return Path(project) / ('worldview_' + kind)


def timestamps(value):
    """Find actual source publication timestamps, including inherited historical examples."""
    found = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ('publication_time', 'publication_time_utc', 'published_at_utc', 'utc') and isinstance(item, str):
                found.append(utc(item))
            elif isinstance(item, (dict, list)):
                found.extend(timestamps(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(timestamps(item))
    return found


def freeze_version(kind, version, files, *, project=PROJECT, dependencies=()):
    """Snapshot prompts/config/harness together. Existing versions never change in place."""
    base = root_for(kind, project) / 'versions' / label(version)
    expected = {name: sha(source) for name, source in files.items()}
    for name in expected:
        if Path(name).is_absolute() or '..' in Path(name).parts:
            raise ValueError('Unsafe version file path')
    dependency_hashes = {str(Path(p).resolve()): sha(p) for p in dependencies}
    manifest = {'kind': kind, 'version': version, 'files': expected, 'dependencies': dependency_hashes}
    if base.exists():
        if read(base / 'version.json') != manifest:
            raise ValueError('Version already exists with different contents; create a new version')
        verify_version(kind, version, project=project)
        return base
    base.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base.parent) as temporary:
        stage = Path(temporary) / 'bundle'; stage.mkdir()
        for name, source in files.items():
            target = stage / name; target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        write(stage / 'version.json', manifest)
        stage.rename(base)
    return base


def verify_version(kind, version, *, project=PROJECT):
    base = root_for(kind, project) / 'versions' / label(version)
    manifest = read(base / 'version.json')
    for name, expected in manifest['files'].items():
        if sha(base / name) != expected:
            raise ValueError('Version bundle changed: ' + name)
    for name, expected in manifest['dependencies'].items():
        if sha(name) != expected:
            raise ValueError('Shared harness dependency changed; freeze a new version: ' + name)
    return base


def import_worldview(asset, version, source, *, project=PROJECT, companions=(), parent=None,
                     backend_metadata=None, available_at=None, evidence_start=None):
    """Copy a legacy or newly accepted artifact unchanged, binding exact files and parent."""
    asset, version, source = label(asset), label(version), Path(source).resolve()
    document = read(source)
    cutoff = document.get('source_cutoff_exclusive_utc') or document.get('state_as_of_utc') or document.get('cutoff_exclusive_utc')
    cutoff = cutoff or document.get('result', {}).get('cutoff_exclusive_utc')
    if not cutoff:
        raise ValueError('Worldview needs an explicit evidence cutoff')
    cutoff = utc(cutoff)
    recipe_paths = [Path(p) for p in companions if Path(p).name=='recipe.json']
    legacy_recipe = read(recipe_paths[0]) if recipe_paths else {}
    if evidence_start is None:
        evidence_start = legacy_recipe.get('start_utc') or document.get('start_inclusive_utc')
    evidence = document.get('evidence', {})
    records = list(evidence.values()) if isinstance(evidence, dict) else evidence
    dates = timestamps(document)
    for companion in companions:
        if Path(companion).name in ('selected_sources.json', 'evidence_packet.json'):
            dates.extend(timestamps(read(companion)))
    if any(instant(stamp) >= instant(cutoff) for stamp in dates):
        raise ValueError('Worldview contains evidence at/after its exclusive cutoff')
    if parent:
        parent_doc, parent_manifest = get_worldview(parent, project=project)
        if instant(parent_manifest['evidence_end_exclusive_utc']) > instant(cutoff):
            raise ValueError('Parent worldview contains later evidence')
    else:
        parent_manifest = None
    availability = available_at or document.get('available_at_utc') or document.get('constructed_at_utc')
    identity = sha(source)
    name = f'{version}_cutoff_{cutoff[:10]}_{identity[:12]}'
    target = root_for('create', project) / 'results' / asset / name
    worldview_id = f'{asset}/{name}'
    copied = {'worldview.json': source}
    for path in companions:
        path = Path(path).resolve()
        if path.name in copied or path.name in ('manifest.json', 'evidence.jsonl'):
            raise ValueError('Duplicate/reserved companion filename')
        copied[path.name] = path
    frozen = {name: sha(path) for name, path in copied.items()}
    if target.exists():
        _, previous = get_worldview(worldview_id, project=project)
        if previous['original_files'] != frozen or previous.get('parent_worldview_id') != parent:
            raise ValueError('Result already exists with different provenance')
        return previous
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
        stage = Path(temporary) / 'artifact'; stage.mkdir()
        for name, path in copied.items():
            shutil.copyfile(path, stage / name)
        (stage / 'evidence.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records), encoding='utf-8')
        manifest = {'worldview_id': worldview_id, 'asset': asset, 'creation_version': version,
                    'worldview_sha256': identity, 'evidence_end_exclusive_utc': cutoff,
                    'evidence_start_utc': utc(evidence_start) if evidence_start else document.get('result', {}).get('start_utc'),
                    'available_at_utc': utc(availability) if availability else None,
                    'imported_at_utc': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
                    'status': 'saved_not_activated', 'source_path': str(source),
                    'parent_worldview_id': parent,
                    'parent_worldview_sha256': parent_manifest['worldview_sha256'] if parent_manifest else None,
                    'construction': backend_metadata or {
                        'model': document.get('model') or document.get('provenance', {}).get('original_model'),
                        'backend': document.get('backend'),
                        'provider': document.get('provider'),
                        'reasoning': legacy_recipe.get('profile',{}).get('reasoning'),
                        'method': document.get('construction_method', 'legacy_import'),
                        'parameters': 'recipe.json' if legacy_recipe else 'See preserved original artifact; unrecorded values remain unknown'},
                    'evidence_timestamp_check': 'passed_recorded_sources' if dates else 'no_source_timestamps_recorded',
                    'recorded_source_timestamps': len(dates), 'original_files': frozen,
                    'files': {p.name: sha(p) for p in stage.iterdir()}}
        write(stage / 'manifest.json', manifest)
        stage.rename(target)
    return manifest


def get_worldview(worldview_id, *, project=PROJECT):
    parts = worldview_id.split('/')
    if len(parts) != 2:
        raise ValueError('Worldview ID must be asset/result')
    base = root_for('create', project) / 'results' / label(parts[0]) / label(parts[1])
    manifest = read(base / 'manifest.json')
    if manifest['worldview_id'] != worldview_id:
        raise ValueError('Worldview identity mismatch')
    for name, expected in manifest['files'].items():
        candidate = (base / name).resolve()
        if not candidate.is_relative_to(base.resolve()) or sha(candidate) != expected:
            raise ValueError('Saved worldview file changed: ' + name)
    return read(base / 'worldview.json'), manifest


def list_worldviews(asset=None, *, project=PROJECT):
    base = root_for('create', project) / 'results'
    pattern = f'{label(asset)}/*/manifest.json' if asset else '*/*/manifest.json'
    result = []
    for path in sorted(base.glob(pattern)):
        manifest = read(path)
        if not manifest.get('worldview_id'):
            continue  # In-progress construction is not a usable worldview.
        _, checked = get_worldview(manifest['worldview_id'], project=project)
        result.append(checked)
    return result


PUBLIC_LAYOUT = 'worldview-topics-effects-v1'
DATE_LOOKUP_VERSION = 'worldview-evidence-date-lookup-v5'


def without_keywords(value):
    """All public detail levels exclude private retrieval vocabulary recursively."""
    if isinstance(value, dict):
        return {k: without_keywords(v) for k, v in value.items()
                if 'keyword' not in k.lower() and 'retrieval' not in k.lower()
                and k not in ('pattern_aliases', 'match_terms', 'search_terms', 'trigger_words',
                              'matching_rules', 'match_rules', 'rules', 'causal_word_match')}
    if isinstance(value, list):
        return [without_keywords(v) for v in value]
    return value


def topic_effects(document):
    """Allowlisted semantic projection; no evidence, routing or grading instructions."""
    framework = document.get('result', document)
    cards = next((framework[k] for k in ('topics', 'stories', 'drivers', 'driver_cards')
                  if isinstance(framework.get(k), list)), [])
    topics = []
    for card in cards:
        effects = {}
        for target, keys in {
            'positive': ('positive_change', 'high_positive_patterns'),
            'negative': ('negative_change', 'high_negative_patterns'),
            'unchanged': ('business_as_usual',),
        }.items():
            for key in keys:
                if key in card:
                    effects[target] = card[key]
                    break
        if isinstance(card.get('patterns'), list):
            for direction in ('positive', 'negative'):
                effects.setdefault(direction, [p['text'] for p in card['patterns']
                                               if p.get('direction') == direction and 'text' in p])
        topic = {'topic': card.get('name', card.get('id')), 'expected_effects': effects}
        for key in ('mechanism', 'hypothesis', 'ambiguity', 'uncertainty', 'evidence_limits'):
            if key in card:
                topic[key] = card[key]
        topics.append(topic)
    return without_keywords({'topics': topics})


def construction_version_of(manifest, *, project=PROJECT):
    """Prompt identity is independent of a saved source-review revision name."""
    document, checked = get_worldview(manifest['worldview_id'], project=project)
    recorded = checked.get('construction', {}).get('prompt_version')
    embedded = document.get('prompt_version')
    if recorded and embedded and recorded != embedded:
        raise ValueError('Construction version binding mismatch')
    return label(recorded or embedded or checked['creation_version'])


def publication_config(*, project=PROJECT):
    path = Path(project) / 'config/worldview_publication.json'
    return read(path) if path.exists() else {}


def checked_selection(asset, entry, *, project=PROJECT):
    _, manifest = get_worldview(entry['worldview_id'], project=project)
    if manifest['asset'] != asset or manifest['worldview_sha256'] != entry['worldview_sha256']:
        raise ValueError('Worldview preference binding mismatch')
    return manifest


def resolve_default_construction_version(asset, *, project=PROJECT):
    key = label(asset.lower())
    config = publication_config(project=project)
    version = config.get('default_construction_versions', {}).get(key)
    if version is not None:
        return label(version)
    # Read old maps during migration, but never return an asset-only snapshot.
    legacy = config.get('current', {}).get(key)
    return construction_version_of(checked_selection(key, legacy, project=project), project=project) if legacy else None


def resolve_current_worldview(asset, *, project=PROJECT):
    raise ValueError('as_of is required with asset; a construction version is not a snapshot')


def cutoff_preference(config, asset, version, cutoff, *, project=PROJECT):
    entry = config.get('snapshot_preferences', {}).get(asset, {}).get(version, {}).get(cutoff)
    if entry is None and asset not in config.get('default_construction_versions', {}):
        entry = config.get('preferred_by_cutoff', {}).get(asset, {}).get(cutoff)
        if entry is None:
            current = config.get('current', {}).get(asset)
            if current and checked_selection(asset, current, project=project)['evidence_end_exclusive_utc'] == cutoff:
                entry = current
        if entry and construction_version_of(checked_selection(asset, entry, project=project), project=project) != version:
            return None
    if entry:
        m = checked_selection(asset, entry, project=project)
        if m['evidence_end_exclusive_utc'] != cutoff or construction_version_of(m, project=project) != version:
            raise ValueError('Worldview preference binding mismatch')
    return entry


def public_worldview_list(asset=None, *, project=PROJECT):
    rows = list_worldviews(asset, project=project)
    defaults = {key: version for key in {r['asset'] for r in rows}
                if (version := resolve_default_construction_version(key, project=project)) is not None}
    keys = ('worldview_id', 'asset', 'creation_version', 'evidence_start_utc', 'evidence_end_exclusive_utc',
            'available_at_utc', 'worldview_sha256', 'status', 'parent_worldview_id')
    public = []
    config = publication_config(project=project)
    for row in rows:
        version = construction_version_of(row, project=project)
        preferred = cutoff_preference(config, row['asset'], version, row['evidence_end_exclusive_utc'], project=project)
        public.append({**{k: row.get(k) for k in keys}, 'construction_version': version,
            'is_default_construction_version': defaults.get(row['asset']) == version,
            'is_default': defaults.get(row['asset']) == version,
            'is_preferred_snapshot': bool(preferred and preferred['worldview_id'] == row['worldview_id'])})
    return {'worldviews': public, 'defaults': defaults, 'default_kind': 'construction_version',
            'count': len(rows), 'new_model_calls': 0, 'telegram_fetches': 0, 'timezone': 'UTC'}


def worldview_at_date(asset, as_of, construction_version=None, *, worldview_id=None, project=PROJECT):
    """Choose a dated snapshot, optionally pinning an exact eligible result."""
    key = label(asset.lower())
    if not isinstance(as_of, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', as_of):
        raise ValueError('as_of must be an ISO date YYYY-MM-DD (UTC day)')
    try:
        boundary = datetime.strptime(as_of, '%Y-%m-%d').replace(tzinfo=timezone.utc)
    except ValueError as error:
        raise ValueError('as_of must be a valid ISO date YYYY-MM-DD') from error
    pinned = None
    if worldview_id is not None:
        _, pinned = get_worldview(worldview_id, project=project)
        if pinned['asset'] != key:
            raise ValueError('worldview_id does not match the requested asset')
        version = construction_version_of(pinned, project=project)
        if construction_version is not None and label(construction_version) != version:
            raise ValueError('worldview_id does not match the requested construction_version')
        if instant(pinned['evidence_end_exclusive_utc']) > boundary:
            raise ValueError('worldview_id evidence cutoff is after the requested as_of UTC day start')
    else:
        version = label(construction_version) if construction_version is not None else resolve_default_construction_version(key, project=project)
    selection = {'lookup_version': DATE_LOOKUP_VERSION, 'asset': key,
                 'requested_date': as_of, 'boundary_utc': utc(boundary.isoformat()),
                 'construction_version_filter': construction_version,
                 'selected_construction_version': version,
                 'construction_version_source': ('explicit' if construction_version is not None else
                                                 'worldview_id' if pinned is not None else 'configured_default'),
                 'mode': 'retrospective_evidence_cutoff',
                 'rule': 'Select construction version first, then latest exclusive evidence cutoff at or before requested UTC day start; actual availability is separate.'}
    if pinned is not None:
        available = pinned.get('available_at_utc')
        return pinned['worldview_id'], dict(selection, status='selected',
            requested_worldview_id=worldview_id,
            selected_worldview_id=pinned['worldview_id'],
            rule='Select the exact worldview_id, validating the asset, optional construction version and evidence cutoff at or before requested UTC day start; actual availability is separate.',
            available_by_requested_date=(instant(available) <= boundary) if available else None)
    if version is None:
        return None, dict(selection, status='no_default_construction_version')
    candidates = [m for m in list_worldviews(key, project=project)
                  if construction_version_of(m, project=project) == version
                  and instant(m['evidence_end_exclusive_utc']) <= boundary]
    if not candidates:
        return None, dict(selection, status='no_eligible_worldview')
    latest = max(instant(m['evidence_end_exclusive_utc']) for m in candidates)
    finalists = [m for m in candidates if instant(m['evidence_end_exclusive_utc']) == latest]
    if len(finalists) > 1:
        preferred = cutoff_preference(publication_config(project=project), key, version, utc(latest.isoformat()), project=project)
        if preferred:
            finalists = [m for m in finalists if m['worldview_id'] == preferred['worldview_id']]
            selection['tie_breaker'] = 'configured_snapshot_preference_within_construction_version'
    if len(finalists) != 1:
        return None, dict(selection, status='ambiguous_worldview',
                          candidates=[{k: m.get(k) for k in ('worldview_id', 'creation_version',
                                      'evidence_end_exclusive_utc', 'available_at_utc')} for m in finalists])
    chosen = finalists[0]
    available = chosen.get('available_at_utc')
    return chosen['worldview_id'], dict(selection, status='selected',
        selected_worldview_id=chosen['worldview_id'],
        available_by_requested_date=(instant(available) <= boundary) if available else None)


def public_worldview(worldview_id=None, detail='topics', *, asset=None, as_of=None,
                     construction_version=None, project=PROJECT):
    if detail not in ('topics', 'compact', 'evidence', 'full'):
        raise ValueError('Use topics, compact, evidence or full')
    if worldview_id is None and asset is None:
        raise ValueError('Provide asset with as_of, or an exact worldview_id')
    if as_of is not None and asset is None:
        raise ValueError('as_of requires asset, including when worldview_id is provided')
    if construction_version is not None and as_of is None:
        raise ValueError('construction_version requires asset and as_of')
    selection = None
    if asset is not None:
        if as_of is None:
            raise ValueError('as_of is required with asset; alternatively provide an exact worldview_id')
        else:
            worldview_id, selection = worldview_at_date(asset, as_of, construction_version,
                                                        worldview_id=worldview_id, project=project)
            if worldview_id is None:
                return {'manifest': None, 'worldview': None, 'selection': selection,
                        'public_layout': PUBLIC_LAYOUT, 'new_model_calls': 0, 'telegram_fetches': 0}
    document, manifest = get_worldview(worldview_id, project=project)
    summary = {k:manifest.get(k) for k in ('worldview_id','asset','creation_version',
               'worldview_sha256','evidence_start_utc','evidence_end_exclusive_utc',
               'available_at_utc','status','parent_worldview_id','construction','evidence_timestamp_check')}
    summary['construction_version'] = construction_version_of(manifest, project=project)
    body = document if detail=='full' else document.get('result',document)
    if detail=='compact':
        body = {k:v for k,v in body.items() if k not in ('evidence','provenance','source_review')}
    if detail=='evidence':
        framework = document.get('result',document)
        stories = next((framework[key] for key in ('stories','topics','drivers','driver_cards')
                        if isinstance(framework.get(key),list)),[])
        body = {'evidence': document.get('evidence',{}),
                'stories': stories}
    if detail == 'topics':
        body = topic_effects(document)
    response = {'manifest':summary,'worldview':body,'public_layout':PUBLIC_LAYOUT,
            'new_model_calls':0,'telegram_fetches':0,
            'note':'Saved artifact only. Evidence cutoff differs from actual availability. Effects are conditional; historical reactions are not forecasts. No implicit refresh or judge activation.'}
    if selection is not None:
        response['selection'] = selection
    return without_keywords(response)


def bind_judgment(worldview_id, start, end, *, mode='retrospective', test_override=False, project=PROJECT):
    """Exact artifact binding for a judge; no latest/default selection."""
    document, manifest = get_worldview(worldview_id, project=project)
    if instant(start) >= instant(end):
        raise ValueError('Empty/reversed judgment period')
    timing = check_cutoff(manifest['evidence_end_exclusive_utc'], start,
                          available_at=manifest['available_at_utc'], mode=mode, test_override=test_override)
    return {'worldview_id': worldview_id, 'worldview_sha256': manifest['worldview_sha256'],
            'start_utc': utc(start), 'end_exclusive_utc': utc(end), 'timing': timing}


def seal_run(kind, root, version, *, project=PROJECT):
    """Describe a managed run in place; do not duplicate its inputs or outputs."""
    root = Path(root).resolve()
    expected = (root_for(kind, project) / 'results').resolve()
    relative = root.relative_to(expected)
    if len(relative.parts) != 2:
        raise ValueError('Results must be results/asset/run_name')
    asset, name = map(label, relative.parts)
    if (root/'manifest.json').exists():
        previous = read(root/'manifest.json')
        if previous.get('worldview_id'):
            _, verified = get_worldview(previous['worldview_id'], project=project)
            return verified
    bundle = verify_version(kind, version, project=project)
    manifest = {'kind': kind, 'asset': asset, 'version': version,
                'version_bundle_sha256': sha(bundle/'version.json'),
                'files': {}, 'new_model_calls_by_storage': 0}
    if kind == 'create' and (root/'worldview.json').exists():
        document = read(root/'worldview.json')
        cutoff = document['source_cutoff_exclusive_utc']
        if any(instant(t) >= instant(cutoff) for t in timestamps(document)):
            raise ValueError('Worldview evidence overlaps its exclusive cutoff')
        evidence = document.get('evidence', {})
        records = list(evidence.values()) if isinstance(evidence, dict) else evidence
        (root/'evidence.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in records),encoding='utf-8')
        manifest.update(worldview_id=f'{asset}/{name}', creation_version=version,
                        worldview_sha256=sha(root/'worldview.json'), evidence_end_exclusive_utc=utc(cutoff),
                        available_at_utc=document.get('available_at_utc'), status='saved_not_activated',
                        original_files={'worldview.json': sha(root/'worldview.json')},
                        construction={'model': document.get('model'), 'provider': document.get('provider'),
                                      'recipe': 'recipe.json' if (root/'recipe.json').exists() else None,
                                      'parameters': read(root/'recipe.json')['profile'] if (root/'recipe.json').exists() else
                                          {'method':document.get('construction_method','cached_transform')}})
    else:
        manifest['status'] = 'prepared_or_processing'
        if (root/'inputs.json').exists():
            provenance = read(root/'inputs.json').get('provenance', {})
            manifest['worldview'] = {k:provenance.get(k) for k in
                ('worldview_id','worldview_sha256','worldview_file','worldview_timing')}
        if (root/'recipe.json').exists():
            manifest['resolved_config'] = read(root/'recipe.json')
        if (root/'summary.json').exists():
            manifest['status'] = read(root/'summary.json').get('status','completed_with_summary')
    manifest['files'] = {str(p.relative_to(root)).replace('\\','/'):sha(p)
                         for p in root.rglob('*') if p.is_file() and p.name != 'manifest.json'}
    write(root/'manifest.json',manifest)
    return manifest


def link_legacy_judgments(asset, run_name, source, worldview_id, *, project=PROJECT):
    """Index historical outputs at their current location, retaining file hashes."""
    source = Path(source).resolve()
    _, worldview = get_worldview(worldview_id, project=project)
    original = read(source/'manifest.json')
    start = original.get('period_start_utc') or original.get('start_utc')
    timing = check_cutoff(worldview['evidence_end_exclusive_utc'], start,
                          available_at=worldview['available_at_utc'], test_override=True)
    files = {name: {'path':str(source/name),'sha256':sha(source/name)} for name in
             ('manifest.json','summary.json','judgments.jsonl','pending.jsonl','upstream_pending.jsonl')
             if (source/name).exists()}
    manifest = {'kind':'judge','asset':label(asset),'run_name':label(run_name),
                'storage':'research_reference', 'legacy_source':str(source),
                'worldview_id':worldview_id,'worldview_sha256':worldview['worldview_sha256'],
                'judge_version':original.get('prompt_version') or original.get('protocol_version'),
                'resolved_config':original,'worldview_timing':timing,'source_files':files}
    target = root_for('judge',project)/'results'/asset/run_name
    if target.exists():
        if read(target/'manifest.json')!=manifest:
            raise ValueError('Legacy judge reference differs; use a new name')
    else:
        target.mkdir(parents=True)
        write(target/'manifest.json',manifest)
    return manifest

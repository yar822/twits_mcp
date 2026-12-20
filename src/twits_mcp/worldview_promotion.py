"""Register accepted light worldviews and select an audited MCP default. No inference."""
import argparse
from contextlib import contextmanager
import copy
import json
import os
from pathlib import Path
import uuid

from . import worldview_store as store
from . import workflow_settings as settings
from .worldview_timing import instant

VERSION = 'worldview-quick-promotion-v4-typed-private-contract'
PUBLICATION = Path('config/worldview_publication.json')
JOURNAL = Path('_journal/WORLDVIEW_PUBLICATION_CHANGELOG.jsonl')


def event(project, data):
    path = project / JOURNAL
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf8') as handle:
        handle.write(json.dumps(data, ensure_ascii=False, sort_keys=True) + '\n')
        handle.flush()
        os.fsync(handle.fileno())


@contextmanager
def publication_lock(project):
    lock = project / 'config/worldview_publication.lock'
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        lock.mkdir()
    except FileExistsError:
        raise ValueError('Publication is locked; reconcile the existing operation before retrying') from None
    try:
        yield
    finally:
        lock.rmdir()


def promote_default(asset, worldview_id, *, reason, expected_publication_sha256, project=store.PROJECT):
    """CAS pointer update, scoped settings pin promotion and explicit failure audit.

    File replacement is atomic per file. A failed pin update rolls the pointer
    back only while it is still owned here and active settings have not committed
    the new pin. Ambiguous partial commits remain journaled for reconciliation.
    """
    project, asset = Path(project).resolve(), store.label(asset.lower())
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('Promotion reason required')
    _, manifest = store.get_worldview(worldview_id, project=project)
    if manifest['asset'] != asset:
        raise ValueError('Worldview belongs to another instrument')
    with publication_lock(project):
        path = project / PUBLICATION
        previous_bytes = path.read_bytes()
        config = json.loads(previous_bytes)
        desired = {'worldview_id': worldview_id, 'worldview_sha256': manifest['worldview_sha256'],
                   'status': 'reviewed_research_reference'}
        version = store.construction_version_of(manifest, project=project)
        updated = copy.deepcopy(config)
        # Migrate only this instrument. Old snapshot preferences are explicitly
        # bound to their recorded prompt identity, never parsed from filenames.
        preferences = updated.setdefault('snapshot_preferences', {}).setdefault(asset, {})
        legacy = list(config.get('preferred_by_cutoff', {}).get(asset, {}).values())
        previous_current = config.get('current', {}).get(asset)
        if previous_current:
            legacy.append(previous_current)
        for entry in legacy:
            previous_manifest = store.checked_selection(asset, entry, project=project)
            previous_version = store.construction_version_of(previous_manifest, project=project)
            preferences.setdefault(previous_version, {}).setdefault(previous_manifest['evidence_end_exclusive_utc'], copy.deepcopy(entry))
        for field in ('current', 'preferred_by_cutoff'):
            updated.get(field, {}).pop(asset, None)
            if field in updated and not updated[field]:
                del updated[field]
        previous_version = store.resolve_default_construction_version(asset, project=project)
        updated.setdefault('default_construction_versions', {})[asset] = version
        preferences.setdefault(version, {})[manifest['evidence_end_exclusive_utc']] = copy.deepcopy(desired)
        updated['version'] = 'worldview-publication-v3'
        if updated == config:
            if (project / settings.ACTIVE).exists():
                settings.load_active(project=project)
            return {'status': 'already_default', 'worldview_id': worldview_id,
                    'construction_version': version, 'construction_default_changed': False}
        if settings.digest(previous_bytes) != expected_publication_sha256:
            raise ValueError('Default selection changed concurrently; no default was overwritten')
        new_bytes = settings.encoded(updated)
        new_hash = settings.digest(new_bytes)
        candidate = None
        affected = []
        pin_owner = asset
        active_path = project / settings.ACTIVE
        if active_path.exists():
            active = settings.load_active(project=project)
            expected_config = settings.configuration_digest(active)
            candidate = copy.deepcopy(active)
            affected = [name for name, resource in active['resources'].items()
                        if resource.get('path') == PUBLICATION.as_posix()]
            owners = set()
            for other, entry in active['instruments'].items():
                used = {name for workflow in entry['workflows'].values() for name in workflow['resources']}
                used.update(c['resource'] for workflow in entry['workflows'].values() for c in workflow.get('contracts', []))
                if used.intersection(affected):
                    owners.add(other)
            if len(owners) > 1:
                raise ValueError('Shared publication pin would affect another instrument; use a scoped resource first')
            if affected and not owners:
                raise ValueError('Publication pin requires an explicitly configured instrument')
            if owners:
                # The registry is global, but this resource's hash is owned by
                # one instrument. Refresh only that owner's integrity metadata;
                # the publication selection above remains scoped to `asset`.
                pin_owner = next(iter(owners))
            for name in affected:
                candidate['resources'][name]['sha256'] = new_hash
                if 'version' in candidate['resources'][name]:
                    candidate['resources'][name]['version'] = updated['version']
        operation = {'operation_id': str(uuid.uuid4()), 'at_utc': settings.now(), 'version': VERSION,
                     'asset': asset, 'reason': reason, 'previous': config.get('default_construction_versions', {}).get(asset),
                     'selected': desired, 'previous_publication_sha256': settings.digest(previous_bytes),
                     'previous_construction_version': previous_version, 'selected_construction_version': version,
                     'previous_snapshot_preferences': config.get('snapshot_preferences', {}).get(asset, {}),
                     'selected_cutoff_preferences': preferences,
                     'new_publication_sha256': new_hash, 'publication_pin_owner': pin_owner,
                     'new_model_calls': 0}
        event(project, {**operation, 'event': 'promotion_intent'})
        try:
            settings.atomic_write(path, new_bytes)
            if affected:
                settings.promote(candidate, instrument=pin_owner, reason=reason + ' (global registry integrity pin)',
                    expected_configuration_sha256=expected_config, project=project)
            result = store.cutoff_preference(store.publication_config(project=project), asset, version,
                manifest['evidence_end_exclusive_utc'], project=project)
            if result['worldview_id'] != worldview_id or store.resolve_default_construction_version(asset, project=project) != version:
                raise ValueError('Default readback mismatch')
        except BaseException:
            committed_pin = False
            if affected:
                current = settings.read(active_path)
                committed_pin = all(current['resources'].get(n, {}).get('sha256') == new_hash for n in affected)
            rolled_back = False
            if store.sha(path) == new_hash and not committed_pin:
                settings.atomic_write(path, previous_bytes)
                rolled_back = True
            event(project, {**operation, 'event': 'promotion_failed', 'pointer_rolled_back': rolled_back,
                            'requires_reconciliation': not rolled_back})
            raise
        event(project, {**operation, 'event': 'promotion_applied'})
        return {'status': 'promoted', 'worldview_id': worldview_id,
                'worldview_sha256': manifest['worldview_sha256'], 'construction_version': version,
                'construction_default_changed': previous_version != version}


def register_accepted(asset, source, *, review_file=None, evidence_file=None, keep_default=False,
                      reason='Accepted worldview completion', parent=None, project=store.PROJECT):
    project, source = Path(project).resolve(), Path(source).resolve()
    asset = store.label(asset.lower())
    publication_hash = store.sha(project / PUBLICATION) if not keep_default else None
    doc = store.read(source)
    if str(doc.get('asset', '')).lower() != asset:
        raise ValueError('Source asset must match the explicit target instrument')
    version = store.label(doc['version'])
    cutoff, start = instant(doc['cutoff_exclusive_utc']), instant(doc['start_inclusive_utc'])
    if start >= cutoff or not doc.get('available_at_utc'):
        raise ValueError('Evidence window and actual availability required')
    instant(doc['available_at_utc'])
    review_file = Path(review_file) if review_file else source.parent / 'final_review.json'
    review = store.read(review_file)
    if review.get('decision') not in ('accept', 'accept_reviewed_research_result') or review.get('blocking_issues') != []:
        raise ValueError('Accepted source review with no blocking issues required')
    content = next((p for p in (source.parent / 'reviewed.json', source.parent / 'refined.json')
                    if p.exists() and store.sha(p) == review.get('accepted_sha256')), None)
    if content is None or store.read(content) != doc.get('result'):
        raise ValueError('Review must bind the exact accepted worldview content')
    diagnostics = next((p for p in (source.parent / 'checks.json', source.parent / 'refined_checks.json')
                        if p.exists() and store.sha(p) == review.get('diagnostics_sha256')), None)
    if diagnostics is None or not store.read(diagnostics).get('schema_valid'):
        raise ValueError('Review must bind passed structural diagnostics')
    if store.read(diagnostics).get('worldview_sha256') != store.sha(content):
        raise ValueError('Diagnostics bind a different worldview')
    if evidence_file is None:
        evidence_file = source.parent / 'topic_evidence.json'
        if not evidence_file.exists():
            evidence_file = source.parent.parent / 'inputs/local_sources.json'
    evidence_file = Path(evidence_file)
    evidence = store.read(evidence_file)
    evidence = list(evidence.values()) if isinstance(evidence, dict) else evidence
    ids = set()
    for row in evidence:
        source_id = int(str(row['source_id']).split(':')[-1])
        if source_id in ids or not start <= instant(row['publication_time']) < cutoff:
            raise ValueError('Duplicate source or source outside evidence window')
        if row.get('source_text_sha256') != settings.digest(row['text'].encode('utf8')):
            raise ValueError('Evidence text seal mismatch')
        ids.add(source_id)
    # Schema identity is explicit; filenames/versions cannot upgrade legacy data.
    if doc.get('schema_version') == 'light-worldview-v2.5.4-typed-retrieval-v1':
        from worldview_create.light_contract_v3 import validate
    elif doc.get('schema_version') == 'light-worldview-v2.5.8':
        from worldview_create.light_contract_v2 import validate
    else:
        from worldview_create.light_contract_v1 import validate
    validate(doc['result'], ids)
    # Registration copies accepted bytes unchanged. Original availability/version
    # remain explicit rather than inferred from import time or a filename.
    manifest = store.import_worldview(asset, version, source, project=project, parent=parent,
        companions=[review_file, diagnostics, evidence_file],
        backend_metadata={'backend': doc.get('backend'), 'model': doc.get('model'),
            'reasoning': doc.get('reasoning_effort'), 'prompt_version': doc.get('prompt_version', version),
            'method': 'source_reviewed_accepted_artifact', 'review_sha256': store.sha(review_file),
            'evidence_sha256': store.sha(evidence_file), 'parameters': 'See original frozen run/provenance'})
    if store.get_worldview(manifest['worldview_id'], project=project)[0] != doc:
        raise ValueError('Source changed during registration; no default selected')
    for detail in ('topics', 'compact', 'evidence', 'full'):
        store.public_worldview(manifest['worldview_id'], detail, project=project)
    selection = {'status': 'registered_only', 'worldview_id': manifest['worldview_id']} if keep_default else promote_default(
        asset, manifest['worldview_id'], reason=reason, expected_publication_sha256=publication_hash, project=project)
    return {**selection, 'version': VERSION, 'default_changed': selection.get('construction_default_changed', False),
            'new_model_calls': 0, 'telegram_fetches': 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--asset', required=True)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--review-file', type=Path)
    parser.add_argument('--evidence-file', type=Path)
    parser.add_argument('--keep-default', action='store_true', help='Register for dated/exact-ID access without changing construction default or snapshot preferences')
    parser.add_argument('--reason', default='Accepted worldview completion')
    parser.add_argument('--parent')
    args = parser.parse_args()
    print(json.dumps(register_accepted(args.asset, args.source, review_file=args.review_file,
        evidence_file=args.evidence_file, keep_default=args.keep_default, reason=args.reason, parent=args.parent), indent=2))


if __name__ == '__main__':
    main()

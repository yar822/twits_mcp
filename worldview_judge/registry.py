"""Hash-only references to existing runs and reviews. Never moves or republishes data."""
from pathlib import Path

from twits_mcp import worldview_store as store
from twits_mcp.worldview_timing import check_cutoff
from worldview_judge.experiments import immutable


def references(paths):
    return {str(p.resolve()):store.sha(p) for p in sorted(set(map(Path,paths)))}


def verify_reference(path):
    record = store.read(path)
    for name,digest in record['references'].items():
        if store.sha(name) != digest:
            raise ValueError('Referenced artifact changed: '+name)
    return record


def register_run(asset, name, source, worldview_id, *, public_view=None, project=store.PROJECT):
    source = Path(source).resolve()
    _, worldview = store.get_worldview(worldview_id, project=project)
    original = store.read(source/'manifest.json')
    start = original.get('period_start_utc') or original['start_utc']
    files = [p for p in source.iterdir() if p.is_file() and p.suffix in ('.json','.jsonl','.txt','.md')]
    files += list((source/'run/batches').glob('*/*.json'))
    files += list((source/'run/requests').glob('*/*.json'))
    record = dict(kind='judge', asset=store.label(asset), run_name=store.label(name),
        storage='research_reference', source_root=str(source),
        worldview_id=worldview_id, worldview_sha256=worldview['worldview_sha256'],
        worldview_timing=check_cutoff(worldview['evidence_end_exclusive_utc'],start,
            available_at=worldview['available_at_utc'],test_override=True),
        judge_version=original.get('protocol_version') or original.get('prompt_version'),
        historical_code_revision='See original records; not retroactively assigned to new bundle',
        resolved_config=original, public_view=public_view, references=references(files),
        storage_model_calls=0, published_data_changed=False)
    target=Path(project)/'worldview_judge/results'/asset/name/'manifest.json'
    immutable(target,record)
    return verify_reference(target)


def register_review(asset, name, paths, related_runs, *, kind='comparison', project=store.PROJECT):
    record=dict(kind=kind,asset=store.label(asset),run_name=store.label(name),
        storage='reference_only',related_runs=related_runs,references=references(paths),
        storage_model_calls=0,published_data_changed=False)
    target=Path(project)/'worldview_judge/results'/asset/name/'manifest.json'
    immutable(target,record)
    return verify_reference(target)

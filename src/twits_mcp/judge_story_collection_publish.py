"""Publish a completed semantic story collection for MCP."""
import argparse
from datetime import datetime, timezone
from pathlib import Path

from .gold_story_assignment import COLLECTION_DIRECTORY, reviewed_discovery
from .gold_story_collection import VERSION, load, save
from .gold_story_metadata import source_rows
from .judge_story_context import canonical_json
from .judged_messages import PROJECT, digest
from worldview_judge.unattended_state_v2 import run_lock


def register(output, project=PROJECT):
    plan = load(output/'plan.json')
    discovery, reviewed_hash = reviewed_discovery(output)
    records = load(output/'assignments.json')
    entry, rows = source_rows(project, plan['dataset_id'])
    ids = {r['source_id'] for r in rows if r['status'] == 'judged'}
    tags = {s['tag'] for s in discovery['stories']}
    if (entry['manifest_sha256'] != plan['manifest_sha256'] or
            load(output/'assignment_plan.json')['discovery_sha256'] != reviewed_hash or
            discovery['unresolved'] or len(records) != len(ids) or
            {r['source_id'] for r in records} != ids or any(
                r['status'] not in {'assigned', 'no_match', 'no_topic_shortlist'}
                or bool(r['story_tags']) != (r['status'] == 'assigned')
                or not set(r['story_tags']).issubset(tags) for r in records)):
        raise ValueError('Story collection failed provenance or completion checks')
    settings = load(output/'settings/resolved_settings.json')
    profile = load(output/settings['resources'][settings['asset_settings']['message_source_resource']]['run_path'])
    path = project/COLLECTION_DIRECTORY/(plan['manifest_sha256'] + '.json')
    artifact = dict(version=VERSION, dataset_id=plan['dataset_id'], manifest_sha256=plan['manifest_sha256'],
                    stories=discovery['stories'], assignments=records, source_profile=profile)
    path.parent.mkdir(parents=True, exist_ok=True)
    with run_lock(path.parent):
        if path.exists():
            existing = load(path)
            seal = existing.pop('sha256')
            if digest(canonical_json(existing)) != seal:
                raise ValueError('Existing story collection integrity mismatch')
            existing.pop('available_at')
            if existing != artifact:
                raise ValueError('This Judge manifest already has a different story collection')
        else:
            artifact['available_at'] = datetime.now(timezone.utc).isoformat()
            save(path, dict(artifact, sha256=digest(canonical_json(artifact))))
    return path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    print(register(parser.parse_args().output))

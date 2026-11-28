"""Assign stories from the frozen Gold Judge topic shortlist."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading

from .gold_story_collection import ASSIGNMENT, assignments, load, model_rows, request, save
from .judged_messages import digest

COLLECTION_DIRECTORY = 'data/judge_story_collection'


def reviewed_discovery(output):
    path = output/'discovery_reviewed.json'
    data = load(path)
    if data['audit']['original_sha256'] != digest((output/'discovery.json').read_bytes()):
        raise ValueError('Reviewed stories do not match the original discovery')
    return data, digest(path.read_bytes())


def assign(output, plan, rows, protocol, scheduler, key):
    discovery, discovery_hash = reviewed_discovery(output)
    if not discovery['stories'] or discovery['unresolved']:
        raise ValueError('Complete discovery before assigning stories')
    frozen = output/'assignment_plan.json'
    identity = dict(discovery_sha256=discovery_hash,
                    runner_sha256=digest(Path(__file__).read_bytes()))
    if frozen.exists() and load(frozen) != identity:
        raise ValueError('Frozen assignment inputs changed')
    if not frozen.exists():
        save(frozen, identity)
    registry = {s['tag']: s for s in discovery['stories']}
    qualified = defaultdict(list)
    results = {}
    for row in rows:
        tags = tuple(tag for tag, story in registry.items()
                     if set(story['topics']).intersection(row['topics'])
                     or not row['topics'] and row['strength'] == 'high')
        if tags:
            qualified[tags].append(row)
        else:
            results[row['source_id']] = dict(story_tags=[], status='no_topic_shortlist')
    config = protocol['effective_settings']
    size = min(20, config['batch_size'])
    jobs = [(tags, group[offset:offset+size]) for tags, group in qualified.items()
            for offset in range(0, len(group), size)]
    stop = threading.Event()

    def classify(item):
        index, (tags, batch) = item
        descriptions = [{k: registry[tag][k] for k in ('tag', 'description')} for tag in tags]
        prompt = ASSIGNMENT + '\nStories: ' + json.dumps(descriptions, ensure_ascii=False)
        result = {}
        for retry in range(1 + config['max_correction_rounds']):
            if stop.is_set():
                break
            pending = [row for row in batch if row['source_id'] not in result]
            if not pending:
                break
            reply, status = request(output, f'assign-{index}-{retry}', prompt, model_rows(pending),
                                    protocol, scheduler, key)
            if status not in {'completed', 'invalid_output'}:
                result.update({row['source_id']: dict(story_tags=[], status=status) for row in pending})
                if status == 'backend_stopped':
                    stop.set()
                break
            accepted = assignments(reply, {row['source_id']: tags for row in pending})
            result.update({sid: dict(story_tags=assigned, status='assigned' if assigned else 'no_match')
                           for sid, assigned in accepted.items()})
        return result

    indexed = list(enumerate(jobs))
    if indexed:
        seed = classify(indexed[0])
        results.update(seed)
        if any(r['status'] in {'assigned', 'no_match'} for r in seed.values()):
            with ThreadPoolExecutor(max_workers=config['concurrency_cap']) as workers:
                for completed in workers.map(classify, indexed[1:]):
                    results.update(completed)
    records = [dict(source_id=row['source_id'], **results.get(row['source_id'],
                    dict(story_tags=[], status='unresolved'))) for row in rows]
    counts = defaultdict(int)
    for row in records:
        counts[row['status']] += 1
    summary = dict(counts)
    save(output/'assignments.json', records)
    save(output/'assignment_summary.json', summary)
    return summary


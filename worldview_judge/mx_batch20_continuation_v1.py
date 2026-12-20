"""Import a drained MX checkpoint into an explicitly authorized batch20 run.

Offline only. Preserve accepted judgments, holds, source eligibility and retry
budgets. The new job's frozen prompt/runner retain their own identity.
"""
import argparse
import importlib
import json
from pathlib import Path
import shutil
import time

from llm_backend.files import save, now
from .job import frozen_protocol
from .unattended_state_v2 import State, run_lock
from .scheduled_tasks_v2 import Tasks

VERSION = 'mx-batch20-continuation-v1'


def sha(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def migrate(parent, run):
    parent, run = Path(parent).resolve(), Path(run).resolve()
    with run_lock(parent), run_lock(run):
        before, after = frozen_protocol(parent), frozen_protocol(run)
        if (before['asset'] != 'mx' or after['asset'] != 'mx'
                or after['effective_settings']['batch_size'] != 20):
            raise ValueError('This migration requires the MX batch20 target')
        for key in ['worldview_sha256', 'cutoff_exclusive_utc', 'worldview_available_at_utc',
                    'start_utc', 'end_exclusive_utc', 'total_sources', 'normalizer_id',
                    'validator_version', 'validator_module', 'source_channels', 'message_filter']:
            if before[key] != after[key]:
                raise ValueError('Frozen input or semantic binding changed: '+key)
        for name in ['sources.jsonl', 'normalized_messages.json', 'compiled_rules.json']:
            if (parent/'inputs'/name).read_bytes() != (run/'inputs'/name).read_bytes():
                raise ValueError('Frozen source representation changed: '+name)
        if (parent/before['reference']).read_bytes() != (run/after['reference']).read_bytes():
            raise ValueError('Worldview reference changed')
        if set(before['weekly_context']['weeks']) != set(after['weekly_context']['weeks']):
            raise ValueError('Changed decision weeks')
        for week, entry in before['weekly_context']['weeks'].items():
            old = (parent/entry['prefix']).read_text('utf-8').split('CONTEXT WINDOWS\n', 1)[1]
            new = (run/after['weekly_context']['weeks'][week]['prefix']).read_text('utf-8').split('CONTEXT WINDOWS\n', 1)[1]
            if old != new:
                raise ValueError('Changed frozen historical Background: '+week)
        changed = {key for key, value in before['effective_settings'].items()
                   if value != after['effective_settings'].get(key)}
        if not changed <= {'batch_size', 'input_layout'}:
            raise ValueError('Unexpected effective parameter change: '+str(changed))
        summary = json.loads((parent/'summary.json').read_bytes())
        if summary['status'] != 'stopped_after_active' or not all(summary['audit'].values()):
            raise ValueError('Parent must be drained and audited')
        source, target = State(parent, readonly=True), State(run)
        try:
            if target.requests() or any(r['status'] != 'untouched' for r in target.all_sources()):
                raise ValueError('Target already processed or imported')
            if any(q['status'] not in ('done', 'not_submitted') for q in source.requests()):
                raise ValueError('Parent request delivery remains unresolved')
            tasks = [dict(r) for r in source.db.execute('SELECT * FROM workflow_tasks ORDER BY rowid')]
            if any(t['status'] in ('executing', 'local_recovery', 'queued') for t in tasks):
                raise ValueError('Parent API/workflow has not drained')
            parent_by_id = {r['id']: r for r in source.all_sources()}
            if [(r['id'], r['text'], r['metadata']) for r in target.all_sources()] != [
                    (r['id'], r['text'], r['metadata']) for r in parent_by_id.values()]:
                raise ValueError('Checkpoint source mapping differs')
            contract = importlib.import_module(after['validator_module'])
            names = {t['name'] for t in json.loads((run/after['reference']).read_bytes())['topics']}
            copied = []
            with target.db:
                for sid, row in parent_by_id.items():
                    if row['status'] not in ('accepted', 'technical', 'held', 'untouched', 'exhausted'):
                        raise ValueError('Non-drained source status')
                    if row['corrections'] > target.maximum:
                        raise ValueError('Correction budget exceeded')
                    provenance = dict(parent_run=str(parent), parent_protocol_sha256=sha(parent/'protocol.json'),
                        parent_judge_version=before['workflow_version'], parent_batch_size=before['effective_settings']['batch_size'],
                        parent_provenance=json.loads(row['provenance']) if row['provenance'] else None)
                    if row['status'] == 'accepted':
                        judgment = json.loads(row['judgment'])
                        good, errors, extras = contract.partition({'results': [judgment]},
                            [dict(source_id=str(sid), text=row['text'])], names)
                        if errors or extras or len(good) != 1 or good[0]['judgment'] != judgment:
                            raise ValueError('Invalid inherited judgment')
                        provenance['available_at_utc'] = (provenance['parent_provenance'] or {}).get('available_at_utc')
                    target.db.execute('UPDATE sources SET status=?,initial_done=?,corrections=?,last_pass=?,error=?,scope=?,judgment=?,provenance=? WHERE id=?',
                        (row['status'], row['initial_done'], row['corrections'], row['last_pass'], row['error'],
                         row['scope'], row['judgment'], json.dumps(provenance), sid))
                    copied.append(dict(source_id=sid, status=row['status'], corrections=row['corrections']))
                target.set('imported_correction_attempts', {str(r['id']): r['corrections'] for r in parent_by_id.values() if r['corrections']})
                target.set('imported_accepted', sum(r['status'] == 'accepted' for r in parent_by_id.values()))
                target.set('continuation_parent', str(parent))
                target.set('correction_pass', source.get('correction_pass', 1))
                for row in source.db.execute("SELECT key,value FROM meta WHERE key LIKE 'rate_rejections:%'"):
                    target.set(row['key'], json.loads(row['value']))
                previous_window = source.get('recovery_last_progress_at')
                renewed_window = time.time()
                target.set('recovery_last_progress_at', renewed_window)
            # Regroup only untouched IDs. Preserve the most restrictive eligibility
            # time and already-consumed transport attempts when a batch is combined.
            source_map = {r['id']: r for r in target.all_sources()}
            from .mx_unattended_v1_3 import batch_ids
            manager = Tasks(target, source_map, after['effective_settings'], batch_ids)
            eligibility = {sid: task for task in tasks for sid in json.loads(task['ids'])
                           if task['status'] not in ('done', 'held')}
            for task in manager.all():
                prior = [eligibility[i] for i in json.loads(task['ids']) if i in eligibility]
                if prior:
                    manager.update(task, eligible_at=max(t['eligible_at'] for t in prior),
                                   attempts=max(t['attempts'] for t in prior))
            proof = dict(version=VERSION, at_utc=now(), parent_run=str(parent),
                parent_protocol_sha256=sha(parent/'protocol.json'), parent_summary_sha256=sha(parent/'summary.json'),
                parent_judge_version=before['workflow_version'], current_judge_version=after['workflow_version'],
                inherited_counts=target.counts(), source_transitions=copied, parent_tasks=tasks,
                preserved_parent_requests=len(source.requests()), changed_parameters=sorted(changed),
                recovery_window=dict(previous=previous_window, renewed=renewed_window,
                    reason='User explicitly resumed after a drained manual stop with authorized batch20 continuation'),
                new_model_calls=0)
            save(run/'inputs/continuation_migration.json', proof)
            shutil.copyfile(__file__, run/'inputs/frozen_continuation.py')
            after['continuation_parent'] = str(parent)
            after['inherited_judgments'] = dict(count=proof['inherited_counts'].get('accepted', 0),
                parent_judge_version=before['workflow_version'], parent_protocol_sha256=proof['parent_protocol_sha256'])
            for name in ['continuation_migration.json', 'frozen_continuation.py']:
                after['frozen_files']['inputs/'+name] = sha(run/'inputs'/name)
            save(run/'protocol.json', after)
            (run/'protocol.sha256').write_text(sha(run/'protocol.json'))
            from .mx_unattended_v1_3 import report
            result = report(run, target, 'prepared_continuation')
            if not all(result['audit'].values()):
                raise ValueError('Continuation accounting failed')
            return dict(counts=target.counts(), initial_batches=len(manager.all()),
                        parent_judgments_preserved=proof['inherited_counts'].get('accepted', 0))
        finally:
            source.close()
            target.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent', type=Path, required=True)
    parser.add_argument('--run', type=Path, required=True)
    print(json.dumps(migrate(**vars(parser.parse_args()))))

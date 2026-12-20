"""Import compatible completed NQ test judgments before starting a new job."""
import argparse
import importlib
import json
from pathlib import Path

from llm_backend.files import now
from .job import frozen_protocol
from .unattended_state_v2 import State, run_lock


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def import_test(parent, run, planned):
    before = frozen_protocol(parent)
    after = frozen_protocol(run)
    if (before['asset'] != after['asset'] or after['asset'] != 'ndx' or
            before['workflow_version'] != after['workflow_version'] or
            before['validator_version'] != after['validator_version'] or
            before['effective_settings'] != after['effective_settings']):
        raise ValueError('NQ inherited judgment configuration mismatch')
    expected = {row['source_id'] for row in map(json.loads, planned.read_text(encoding='utf-8').splitlines())
                if row['action'] == 'reuse'}
    if not expected:
        raise ValueError('No planned reusable NQ judgments')
    parent_summary = read(parent / 'summary.json')
    if parent_summary['status'] != 'completed' or not all(parent_summary['audit'].values()):
        raise ValueError('NQ parent has not completed its integrity audit')
    contract = importlib.import_module(after['validator_module'])
    with run_lock(parent), run_lock(run):
        source = State(parent, readonly=True)
        target = State(run)
        try:
            if target.requests() or target.get('nq_imported_test'):
                raise ValueError('Import requires a fresh unprocessed checkpoint')
            old = {row['id']: row for row in source.all_sources()}
            current = {row['id']: row for row in target.all_sources()}
            copied = []
            prefixes = {}
            for sid in sorted(expected):
                prior, new = old[sid], current[sid]
                if prior['status'] != 'accepted' or new['status'] != 'untouched' or prior['text'] != new['text']:
                    raise ValueError('Inherited NQ source is not an unchanged completed judgment')
                old_meta, new_meta = read_metadata(prior), read_metadata(new)
                for key in ('publication_time', 'worldview_sha256', 'worldview_id'):
                    if old_meta[key] != new_meta[key]:
                        raise ValueError(f'Inherited NQ metadata mismatch: {key}')
                old_week, new_week = old_meta['judge_week'], new_meta['judge_week']
                old_prefix = parent / before['weekly_context']['weeks'][old_week]['prefix']
                new_prefix = run / after['weekly_context']['weeks'][new_week]['prefix']
                if sha(old_prefix) != sha(new_prefix):
                    raise ValueError('Inherited NQ Background or prompt changed')
                prefixes[new_week] = sha(new_prefix)
                judgment = json.loads(prior['judgment'])
                names = after['weekly_context']['weeks'][new_week]['topics']
                valid, errors, extras = contract.partition({'results': [judgment]},
                    [dict(source_id=str(sid), text=new['text'])], names)
                if errors or extras or len(valid) != 1 or valid[0]['judgment'] != judgment:
                    raise ValueError('Inherited NQ judgment failed its matching validator')
                original_provenance = json.loads(prior['provenance'])
                provenance = dict(parent_run=str(parent), parent_protocol_sha256=sha(parent / 'protocol.json'),
                    parent_judge_version=before['workflow_version'], parent_provenance=original_provenance,
                    available_at_utc=original_provenance['available_at_utc'], imported_test=True)
                copied.append(dict(source_id=sid, judgment=judgment, provenance=provenance,
                                   corrections=prior['corrections'], last_pass=prior['last_pass']))
            with target.db:
                for record in copied:
                    target.db.execute("""UPDATE sources SET status='accepted',initial_done=1,judgment=?,
                        provenance=?,corrections=?,last_pass=? WHERE id=?""",
                        (json.dumps(record['judgment'], ensure_ascii=False),
                         json.dumps(record['provenance'], ensure_ascii=False),
                         record['corrections'], record['last_pass'], record['source_id']))
                target.set('imported_correction_attempts',
                           {str(row['source_id']): row['corrections'] for row in copied if row['corrections']})
                target.set('imported_accepted', len(copied))
                target.set('nq_imported_test', True)
            proof = dict(at_utc=now(), parent_run=str(parent), parent_protocol_sha256=sha(parent / 'protocol.json'),
                parent_summary_sha256=sha(parent / 'summary.json'), imported_sources=len(copied),
                plan_sha256=sha(planned), prefix_hashes=prefixes, source_ids=sorted(expected), new_model_calls=0)
            proof_path = run / 'inputs/imported_test.json'
            proof_path.write_text(json.dumps(proof, indent=2) + '\n', encoding='utf-8')
            (run / 'inputs/imported_test_implementation.py').write_bytes(Path(__file__).read_bytes())
            after['inherited_judgments'] = proof
            for name in ('imported_test.json', 'imported_test_implementation.py'):
                after['frozen_files']['inputs/' + name] = sha(run / 'inputs' / name)
            (run / 'protocol.json').write_text(json.dumps(after, indent=2) + '\n', encoding='utf-8')
            (run / 'protocol.sha256').write_text(sha(run / 'protocol.json'), encoding='ascii')
            print(json.dumps(dict(imported=len(copied), remaining=len(current) - len(copied),
                                  verified_prefixes=len(prefixes))))
        finally:
            source.close()
            target.close()


def read_metadata(row):
    return json.loads(row['metadata'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('parent', type=Path)
    parser.add_argument('run', type=Path)
    parser.add_argument('plan', type=Path)
    args = parser.parse_args()
    import_test(args.parent.resolve(), args.run.resolve(), args.plan.resolve())

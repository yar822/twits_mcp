"""Read-only reconciliation of a completed frozen weekly judge run."""
import argparse
from collections import Counter
import importlib
import json
from pathlib import Path
import sqlite3

from llm_backend.files import save
from .job import frozen_protocol
from .partial_stream_recovery_v1 import recover_fragment, sha
from .unattended_v21 import write_rows


def read(path):
    return json.loads(path.read_bytes())


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line.strip()]


def reconcile(run, output):
    run, output = Path(run).resolve(), Path(output).resolve()
    if output.is_relative_to(run):
        raise ValueError('Reconciliation outputs must be outside the original frozen run')
    protocol = frozen_protocol(run)
    summary = read(run/'summary.json')
    audit = read(run/'FINAL_AUDIT.json')
    if summary['status'] != 'completed' or audit['status'] != 'passed' or not all(audit['checks'].values()):
        raise ValueError('Expected a completed run with a passing audit')
    contract = importlib.import_module(protocol['validator_module'])
    if sha(Path(contract.__file__)) != protocol['resource_hashes']['judge_validator']:
        raise ValueError('Current validator differs from the frozen run')
    reference = read(run/protocol['reference'])
    names = {topic['name'] for topic in reference['topics']}
    inputs = rows(run/'inputs/sources.jsonl')
    judgments = rows(run/'judgments.jsonl')
    unresolved_rows = rows(run/'pending.jsonl')
    originals = {row['source_id']: row['text'] for row in inputs}
    accepted = {row['source_id']: row for row in judgments}
    pending = {row['source_id']: row for row in unresolved_rows}
    if (len(accepted) != summary['accepted'] or len(pending) != summary['pending']
            or len(originals) != protocol['total_sources'] or accepted.keys() & pending.keys()
            or (len(originals), len(accepted), len(pending)) != (len(inputs), len(judgments), len(unresolved_rows))
            or accepted.keys() | pending.keys() != originals.keys()
            or any(row['text'] != originals[sid] for group in (accepted, pending) for sid, row in group.items())):
        raise ValueError('Original run exports fail source accounting')

    recovered, attempts = {}, []
    checkpoint = (run/'checkpoint.sqlite3').as_uri()+'?mode=ro'
    with sqlite3.connect(checkpoint, uri=True) as db:
        for token, input_ids, outcome_json in db.execute(
            "SELECT token,sources,outcome FROM requests WHERE status='done' ORDER BY rowid"
        ):
            outcome = json.loads(outcome_json)
            held = {sid for raw_sid, item in outcome.get('held', {}).items()
                    if item['scope'] == 'uncertain_delivery'
                    and (sid := int(raw_sid)) in pending
                    and pending[sid]['status'] == 'held' and pending[sid]['scope'] == 'uncertain_delivery'}
            if not held:
                continue
            records = list((run/'requests'/token/'execution/requests').glob('*/result.json'))
            if len(records) != 1:
                continue
            record = read(records[0])
            sources = [{'source_id': sid, 'text': originals[sid]} for sid in json.loads(input_ids)]
            valid, evidence = recover_fragment(run, protocol, token, records[0], record, sources, names, contract)
            if evidence is None:
                continue
            evidence['request_token'] = token
            evidence['validated_ids'] = []
            for item in valid:
                judgment = item['judgment']
                sid = judgment['source_id']
                if sid not in held:
                    continue
                if sid in recovered:
                    raise ValueError('Multiple partial attempts for one held ID')
                recovered[sid] = judgment
                evidence['validated_ids'].append(sid)
            attempts.append(evidence)

    combined = accepted | recovered
    unresolved = {sid: row for sid, row in pending.items() if sid not in recovered}
    corrections = [sid for sid, row in unresolved.items()
                   if row['status']=='technical' and row['correction_attempts'] < protocol['effective_settings']['max_correction_rounds']]
    output.mkdir(parents=True, exist_ok=True)
    paths = {name: output/f'{name}.jsonl' for name in ('judgments', 'high', 'unresolved', 'recovered')}
    write_rows(paths['judgments'], (combined[sid] for sid in originals if sid in combined))
    write_rows(paths['high'], (combined[sid] for sid in originals if sid in combined and combined[sid]['strength']=='high'))
    write_rows(paths['unresolved'], unresolved.values())
    write_rows(paths['recovered'], recovered.values())
    result = dict(original_protocol_sha256=sha(run/'protocol.json'), original_audit_sha256=sha(run/'FINAL_AUDIT.json'),
                  total=len(originals), runner_accepted=len(accepted), recovered=len(recovered), available=len(combined),
                  high=sum(row['strength']=='high' for row in combined.values()),
                  unresolved=len(unresolved), unresolved_scopes=dict(Counter(row['scope'] for row in unresolved.values())),
                  eligible_corrective_ids=corrections, attempts=attempts, new_model_calls=0,
                  files={path.name: sha(path) for path in paths.values()})
    save(output/'RECONCILIATION.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    result = reconcile(args.run, args.output)
    print(json.dumps({key: result[key] for key in ('total','recovered','available','high','unresolved','unresolved_scopes','eligible_corrective_ids','new_model_calls')}))


if __name__ == '__main__':
    main()

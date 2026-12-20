"""Export an audited recovery from Oil streams left incomplete by a worker exit."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sqlite3

from llm_backend.files import digest, now
from llm_backend.parsing import parse_stream
from .job import frozen_protocol
from .light_contract_v291 import VERSION as CONTRACT_VERSION
from . import light_contract_v291
from .partial_stream_recovery_v1 import complete_records
from .unattended_recovery_v1 import recover
from .weekly_context_v1 import prefix_path


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_rows(path, rows):
    with path.open('w', encoding='utf-8') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')


def response_model(raw_stream):
    models = []
    for line in raw_stream.splitlines():
        if not line.startswith('data:'):
            continue
        try:
            event = json.loads(line[5:])
        except ValueError:
            continue
        if isinstance(event, dict) and event.get('type') == 'message_start':
            models.append(event['message']['model'])
    return models


def export(run, output):
    protocol = frozen_protocol(run)
    if protocol['asset'] != 'oil' or protocol['validator_version'] != CONTRACT_VERSION:
        raise ValueError('Wrong Oil protocol or contract')
    summary = read(run / 'summary.json')
    if summary['status'] != 'completed' or not all(summary['audit'].values()):
        raise ValueError('Wait for the audited parent run to complete')
    recovered, evidence = {}, []
    with sqlite3.connect((run / 'checkpoint.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
        held = dict(db.execute("SELECT id,text FROM sources WHERE status='held' AND scope='uncertain_delivery'"))
        records = db.execute("SELECT token,sources,phase FROM requests WHERE status='done' ORDER BY created DESC").fetchall()
        for token, source_ids, phase in records:
            ids = json.loads(source_ids)
            targets = (set(ids) & held.keys()) - recovered.keys()
            if not targets:
                continue
            paths = list((run / 'requests' / token).glob('execution/requests/*/request.json'))
            if len(paths) != 1:
                continue
            envelope = read(paths[0])
            if (paths[0].parent / 'result.json').is_file():
                # The worker already checked sealed partial responses.
                continue
            stream = paths[0].parent / 'attempt/response.sse'
            outbound = paths[0].parent / 'attempt/outbound_prompt.json'
            if not stream.is_file() or not outbound.is_file():
                continue
            spec = envelope['request']
            messages = spec['body']['messages']
            expected_prefix = prefix_path(run, protocol, ids).read_text(encoding='utf-8')
            sources = [{'source_id': sid, 'text': db.execute(
                'SELECT text FROM sources WHERE id=?', (sid,)).fetchone()[0]} for sid in ids]
            actual = read(outbound)
            actual_prefix = ''.join(block['text'] for block in actual['system'])
            actual_user = ''.join(block['text'] for block in actual['messages'][0]['content'])
            if (digest(spec) != envelope['request_id'] or paths[0].parent.name != envelope['request_id'] or
                spec['provenance']['protocol_sha256'] != sha(run / 'protocol.json') or
                spec['provenance']['request_token'] != token or spec['provenance']['phase'] != phase or
                messages[0] != {'role': 'system', 'content': expected_prefix} or
                actual_prefix != expected_prefix or actual_user != messages[1]['content'] or
                json.loads(actual_user.split('\n\n')[-1]) != {'sources': sources}):
                raise ValueError(f'Raw stream input identity mismatch for {token}')
            raw_stream = stream.read_text(encoding='utf-8', errors='strict')
            if response_model(raw_stream) != [protocol['effective_settings']['model']]:
                continue
            answer, _, _ = parse_stream(raw_stream)
            rows, unfinished = complete_records(answer)
            if not rows:
                continue
            week = protocol['weekly_context']['source_weeks'][str(ids[0])]
            names = set(protocol['weekly_context']['weeks'][week]['topics'])
            checked = recover(json.dumps({'results': rows}), sources, names, light_contract_v291)
            if checked['extras']:
                continue
            hits = []
            for item in checked['valid']:
                judgment = item['judgment']
                sid = judgment['source_id']
                if sid not in targets or sid in unfinished:
                    continue
                recovered[sid] = dict(judgment=judgment, provenance=dict(
                    source_id=sid, request_token=token, request_id=envelope['request_id'],
                    phase=phase, recovery='saved_interrupted_stream',
                    stream_sha256=sha(stream), available_at_utc=now(),
                    text_echo_recovery=item.get('text_echo_recovery')))
                hits.append(sid)
            evidence.append(dict(request_token=token, request_id=envelope['request_id'],
                stream=stream.relative_to(run).as_posix(), stream_sha256=sha(stream),
                complete_rows=len(rows), recovered_ids=hits))

    def rows(name):
        return [json.loads(line) for line in (run / name).read_text(encoding='utf-8').splitlines()]

    original = rows('judgments.jsonl')
    pending = rows('pending.jsonl')
    accepted_ids = {row['source_id'] for row in original}
    pending_ids = {row['source_id'] for row in pending}
    if (len(accepted_ids) != len(original) or len(pending_ids) != len(pending)
            or accepted_ids & pending_ids or set(recovered) - pending_ids
            or len(accepted_ids | pending_ids) != protocol['total_sources']):
        raise ValueError('Parent source accounting mismatch')
    output.mkdir(parents=True, exist_ok=False)
    judgments = original + [entry['judgment'] for entry in recovered.values()]
    remaining = [row for row in pending if row['source_id'] not in recovered]
    write_rows(output / 'judgments.jsonl', judgments)
    write_rows(output / 'high.jsonl', [row for row in judgments if row['strength'] == 'high'])
    write_rows(output / 'pending.jsonl', remaining)
    write_rows(output / 'judgment_provenance.jsonl', rows('judgment_provenance.jsonl') +
               [entry['provenance'] for entry in recovered.values()])
    result = dict(parent_protocol_sha256=sha(run / 'protocol.json'),
                  parent_accepted=len(original), accepted=len(judgments),
                  locally_recovered=len(recovered), pending=len(remaining),
                  pending_by_scope=dict(Counter(row['scope'] or row['status'] for row in remaining)),
                  strengths=dict(Counter(str(row['strength']) for row in judgments)),
                  new_model_requests=0, stream_evidence=evidence,
                  files={path.name: sha(path) for path in output.iterdir()})
    (output / 'summary.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = export(args.run.resolve(), args.output.resolve())
    print(json.dumps({key: result[key] for key in ('accepted', 'locally_recovered', 'pending')}))

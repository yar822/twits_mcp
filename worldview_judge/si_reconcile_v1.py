"""Reconcile unresolved USD/RUB judgments against saved native responses."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sqlite3

from llm_backend.files import digest, now, save
from llm_backend.parsing import parse_stream
from . import light_contract_v291 as contract
from .job import frozen_protocol, read, sha
from .light_output_recovery_v1 import decode, strict_json
from .mx_prior_evidence_v1 import wire_source
from .oil_stream_recovery_v1 import response_model
from .partial_stream_recovery_v1 import complete_records
from .unattended_recovery_v1 import recover
from .weekly_context_v1 import prefix_path


def candidates(response):
    try:
        return decode(response)[0]['results'], set(), 'full_response'
    except ValueError:
        response = response.lstrip()
        for fence in ('```json\n', '```\n'):
            if response.startswith(fence):
                response = response[len(fence):].lstrip()
                break
        records, unfinished = complete_records(response)
        # Reparse each record in its original bytes to reject duplicate keys.
        cursor = response.find('[') + 1
        strict_records = []
        for record in records:
            while response[cursor:cursor + 1] in (' ', '\r', '\n', '\t', ','):
                cursor += 1
            _, end = json.JSONDecoder().raw_decode(response, cursor)
            try:
                strict_records.append(strict_json(response[cursor:end]))
            except ValueError:
                if type(record.get('source_id')) is int:
                    unfinished.add(record['source_id'])
            cursor = end
        # One malformed record can precede intact siblings. Only accept strict
        # records at explicit sibling boundaries with a unique ID in the stream.
        appearances = Counter(int(sid) for sid in re.findall(r'"source_id"\s*:\s*(\d+)', response))
        sibling = re.compile(r'\}\s*,\s*(\{\s*"source_id"\s*:\s*\d+\b)')
        decoder = json.JSONDecoder()
        suffix = []
        for match in sibling.finditer(response, cursor):
            start = match.start(1)
            try:
                _, end = decoder.raw_decode(response, start)
                record = strict_json(response[start:end])
            except ValueError:
                continue
            sid = record['source_id']
            if appearances[sid] == 1 and response[end:].lstrip()[:1] in (',', ']', ''):
                suffix.append(record)
                unfinished.discard(sid)
        return strict_records + suffix, unfinished, 'closed_records_with_suffix' if suffix else 'closed_records'


def inspect(run, protocol, protocol_sha, token, phase, ids, sources):
    envelopes = list((run / 'requests' / token).glob('execution/requests/*/request.json'))
    if len(envelopes) != 1:
        return [], None
    envelope = read(envelopes[0])
    folder = envelopes[0].parent
    result = folder / 'result.json'
    if not result.is_file():
        return [], None
    record = read(result)
    attempt = record['attempt']
    if attempt.get('backend') != 'python_api' or attempt.get('http_status') != 200:
        return [], None
    spec = envelope['request']
    messages = spec['body']['messages']
    wire = [wire_source(source, protocol['source_channels'][str(source['source_id'])],
                        protocol['prior_reports'].get(str(source['source_id']))) for source in sources]
    if (record['request'] != spec or record['request_id'] != envelope['request_id']
            or record['request_id'] != folder.name or digest(spec) != envelope['request_id']
            or record['record_hash'] != digest({k: v for k, v in record.items() if k != 'record_hash'})
            or spec['provenance']['protocol_sha256'] != protocol_sha
            or spec['provenance']['request_token'] != token or spec['provenance']['phase'] != phase
            or messages[0] != dict(role='system', content=prefix_path(run, protocol, ids).read_text(encoding='utf-8'))
            or json.loads(messages[1]['content'].split('\n\n')[-1]) != {'sources': wire}):
        raise ValueError(f'Saved USD/RUB input binding mismatch: {token}')
    stream = folder / 'attempt/response.sse'
    response_path = folder / 'attempt/response_text.txt'
    if not stream.is_file() or not response_path.is_file():
        return [], None
    raw = stream.read_text(encoding='utf-8')
    response = response_path.read_text(encoding='utf-8')
    replay, _, _ = parse_stream(raw)
    if response != replay or response_model(raw) != [protocol['effective_settings']['model']]:
        return [], None
    rows, unfinished, method = candidates(response)
    if not rows:
        return [], None
    channels = protocol['source_channels']
    projected, stripped = [], set()
    for row in rows:
        if isinstance(row, dict) and 'channel_id' in row:
            sid = row.get('source_id')
            if type(sid) is int and type(row['channel_id']) is int and channels.get(str(sid)) == row['channel_id']:
                stripped.add(sid)
                row = {key: value for key, value in row.items() if key != 'channel_id'}
        projected.append(row)
    week = protocol['weekly_context']['source_weeks'][str(ids[0])]
    names = protocol['weekly_context']['weeks'][week]['topics']
    checked = recover(json.dumps({'results': projected}), sources, names, contract)
    if checked['extras']:
        return [], None
    valid = [item for item in checked['valid'] if item['judgment']['source_id'] not in unfinished]
    proof = dict(request_token=token, request_id=record['request_id'], phase=phase,
                 method=method, result_sha256=sha(result), stream_sha256=sha(stream),
                 response_sha256=sha(response_path), dropped_verified_channel_echo=sorted(stripped))
    return valid, proof


def reconcile(run, stamp):
    protocol = frozen_protocol(run)
    protocol_sha = sha(run / 'protocol.json')
    summary = read(run / 'summary.json')
    if (protocol['asset'] != 'si' or protocol['validator_version'] != contract.VERSION
            or summary['status'] != 'completed' or not all(summary['audit'].values())):
        raise ValueError('Expected an audited completed USD/RUB run')
    with sqlite3.connect((run / 'checkpoint.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
        inventory = dict(db.execute('SELECT id,text FROM sources'))
        pending = dict(db.execute("SELECT id,coalesce(scope,status) FROM sources WHERE status IN ('held','exhausted')"))
        requests = db.execute("SELECT token,sources,phase FROM requests WHERE status='done' ORDER BY created DESC, token DESC").fetchall()
    if len(pending) != summary['pending']:
        raise ValueError('Unresolved inventory mismatch')
    recovered = {}
    attempted = 0
    eligible = {sid for sid, scope in pending.items() if scope in ('uncertain_delivery', 'exhausted')}
    for token, source_ids, phase in requests:
        ids = json.loads(source_ids)
        targets = set(ids) & (eligible - recovered.keys())
        if not targets:
            continue
        attempted += 1
        valid, proof = inspect(run, protocol, protocol_sha, token, phase, ids,
                               [dict(source_id=sid, text=inventory[sid]) for sid in ids])
        for item in valid:
            judgment = item['judgment']
            sid = judgment['source_id']
            if sid in targets:
                recovered[sid] = dict(judgment=judgment, parent_status=pending[sid],
                                      provenance=dict(proof, available_at_utc=stamp,
                                                      text_echo_recovery=item['text_echo_recovery']))
    return dict(parent_protocol_sha256=protocol_sha, reconciled_at_utc=stamp, inspected_requests=attempted,
                new_model_calls=0, recovered=recovered,
                recovered_by_scope=dict(Counter(row['parent_status'] for row in recovered.values())),
                remaining_by_scope=dict(Counter(scope for sid, scope in pending.items() if sid not in recovered)),
                remaining_ids=sorted(pending.keys() - recovered.keys()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    result = reconcile(args.run.resolve(), now())
    save(args.output, result)
    print(json.dumps({key: value for key, value in result.items() if key not in ('recovered', 'remaining_ids')}))

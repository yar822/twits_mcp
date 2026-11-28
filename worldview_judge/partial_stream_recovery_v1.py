"""Validate complete records in a saved HTTP 200 partial judge stream."""
import hashlib
import json
from pathlib import Path
import re

from llm_backend.files import digest
from llm_backend.parsing import parse_stream
from .unattended_recovery_v1 import recover
from .weekly_context_v1 import prefix_path

VERSION = 'light-partial-stream-recovery-v1'
RESULTS_START = re.compile(r'\s*\{\s*"results"\s*:\s*\[\s*')
SEPARATOR = re.compile(r'\s*,\s*')
ID = re.compile(r'"source_id"\s*:\s*(\d+)')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def complete_records(text):
    start = RESULTS_START.match(text)
    if not start:
        return [], set()
    offset = start.end()
    decoder = json.JSONDecoder()
    records = []
    while True:
        try:
            record, offset = decoder.raw_decode(text, offset)
        except ValueError:
            break
        if not isinstance(record, dict):
            return [], set()
        records.append(record)
        separator = SEPARATOR.match(text, offset)
        if separator is None:
            break
        offset = separator.end()
    return records, {int(match) for match in ID.findall(text[offset:])}


def recover_fragment(run, protocol, token, record_path, record, sources, names, contract):
    """Return validated judgments and evidence for one sealed partial response."""
    attempt = record['attempt']
    if attempt.get('backend') != 'python_api' or attempt.get('http_status') != 200:
        return [], None
    response_path = record_path.parent/'attempt/response_text.txt'
    stream_path = record_path.parent/'attempt/response.sse'
    if not response_path.is_file() or not stream_path.is_file():
        return [], None

    spec = record['request']
    messages = spec['body']['messages']
    ids = [source['source_id'] for source in sources]
    if (record['record_hash'] != digest({k: v for k, v in record.items() if k != 'record_hash'})
            or digest(spec) != record['request_id']
            or spec['provenance']['protocol_sha256'] != sha(run/'protocol.json')
            or spec['provenance']['request_token'] != token
            or messages[0] != {'role': 'system', 'content': prefix_path(run, protocol, ids).read_text(encoding='utf8')}
            or json.loads(messages[1]['content'].split('\n\n')[-1]) != {'sources': sources}):
        raise ValueError('Partial response does not bind to the frozen request')

    response = response_path.read_text(encoding='utf8')
    stream = stream_path.read_text(encoding='utf8', errors='replace')
    replayed, _, _ = parse_stream(stream)
    if replayed != response:
        raise ValueError('Partial response text differs from the saved stream')
    records, unfinished = complete_records(response)
    if not records:
        return [], None
    candidate = json.dumps({'results': records})
    validated = recover(candidate, sources, names, contract)
    if validated['extras']:
        return [], None
    valid = [item for item in validated['valid'] if item['judgment']['source_id'] not in unfinished]
    evidence = dict(version=VERSION, request_id=record['request_id'],
                    response_path=response_path.relative_to(run).as_posix(),
                    response_sha256=sha(response_path), stream_sha256=sha(stream_path),
                    complete_records=len(records),
                    validated_ids=[item['judgment']['source_id'] for item in valid])
    return valid, evidence

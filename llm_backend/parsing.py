"""Generic JSON and Anthropic-compatible text-stream decoding, without domain validation."""
import json
import hashlib
import re


def recover_numeric_id_quote(text, expected_ids):
    """Remove a stray closing quote after an exact supplied integer ID only."""
    if (not expected_ids or any(type(sid) is not int for sid in expected_ids)
            or len(set(expected_ids)) != len(expected_ids)):
        raise ValueError('Unique numeric expected IDs required')
    allowed = set(expected_ids)
    pattern = re.compile(r'(?P<key>"(?P<field>id|source_id)"\s*:\s*)(?P<number>0|[1-9][0-9]*)"(?=\s*[,}])')
    decoder = json.JSONDecoder()
    offset, repairs = 0, []
    while offset < len(text):
        if text[offset] != '"':
            offset += 1
            continue
        start = offset
        token, offset = decoder.raw_decode(text, start)
        if token not in ('id', 'source_id'):
            continue
        before = text[:start].rstrip()
        match = pattern.match(text, start)
        if not match or not before or before[-1] not in '{,':
            continue
        identifier = int(match['number'])
        if identifier not in allowed:
            raise ValueError('Numeric ID was not supplied')
        repairs.append({'start_offset': start, 'end_offset': match.end(),
                        'original_text': match.group(), 'replacement': match['key'] + match['number'],
                        'field': match['field'], 'id': identifier})
        offset = match.end()
    if not repairs or len({r['field'] for r in repairs}) != 1:
        raise ValueError('No unambiguous stray numeric-ID quote')
    repaired = text
    for repair in reversed(repairs):
        repaired = repaired[:repair['start_offset']] + repair['replacement'] + repaired[repair['end_offset']:]
    raw, extraction = recover_json_object(repaired)
    field = repairs[0]['field']
    results = raw.get('results')
    ids = [r.get(field) for r in results if isinstance(r, dict)] if isinstance(results, list) else []
    if (not isinstance(results, list) or len(ids) != len(results)
            or any(type(sid) is not int for sid in ids) or len(set(ids)) != len(ids)
            or not allowed <= set(ids)):
        raise ValueError('Repaired output must contain every supplied numeric ID exactly once')
    return raw, {'kind': 'stray_numeric_id_quote_removed', 'repairs': repairs,
                 'response_text_sha256': hashlib.sha256(text.encode('utf8')).hexdigest(),
                 'repaired_text_sha256': hashlib.sha256(repaired.encode('utf8')).hexdigest(),
                 'unknown_output_ids': [sid for sid in ids if sid not in allowed],
                 'extraction': extraction}


def recover_redundant_source_id_prefix(text, expected_ids):
    """Remove only a repeated namespace token before an exact supplied ID."""
    if (not expected_ids or any(not isinstance(sid, str) for sid in expected_ids)
            or len(set(expected_ids)) != len(expected_ids)):
        raise ValueError('Unique expected source IDs required')
    allowed = set(expected_ids)
    pattern = re.compile(
        r'(?P<key>"source_id"\s*:\s*)"(?P<prefix>[A-Za-z0-9_-]+)"\s*:\s*'
        r'(?P<value>"(?P<sid>[A-Za-z0-9_-]+(?::[A-Za-z0-9_-]+)+)")')
    decoder = json.JSONDecoder()
    repairs = []
    offset = 0
    # Decode each entire string token so text inside evidence_quote is never edited.
    while offset < len(text):
        if text[offset] != '"':
            offset += 1
            continue
        start = offset
        token, offset = decoder.raw_decode(text, start)
        if not isinstance(token, str):
            raise ValueError('Unexpected string token')
        if token != 'source_id':
            continue
        before = text[:start].rstrip()
        match = pattern.match(text, start)
        if not match or not before or before[-1] not in '{,':
            continue
        sid = match['sid']
        if sid not in allowed or not sid.startswith(match['prefix'] + ':'):
            raise ValueError('Redundant prefix does not match a supplied ID')
        replacement = match['key'] + match['value']
        repairs.append({'start_offset': start, 'end_offset': match.end(),
                        'original_text': match.group(), 'replacement': replacement, 'source_id': sid})
    if not repairs:
        raise ValueError('No exact redundant source-ID prefix pattern')
    repaired = text
    for repair in reversed(repairs):
        repaired = repaired[:repair['start_offset']] + repair['replacement'] + repaired[repair['end_offset']:]
    raw, extraction = recover_json_object(repaired)
    results = raw.get('results')
    ids = [r.get('source_id') for r in results if isinstance(r, dict)] if isinstance(results, list) else []
    if (not isinstance(results, list) or len(ids) != len(results) or len(ids) != len(allowed)
            or any(not isinstance(sid, str) for sid in ids) or set(ids) != allowed or len(set(ids)) != len(ids)):
        raise ValueError('Repaired output must contain every supplied ID exactly once')
    return raw, {'kind': 'redundant_source_id_prefix_removed', 'repairs': repairs,
                 'response_text_sha256': hashlib.sha256(text.encode('utf8')).hexdigest(),
                 'repaired_text_sha256': hashlib.sha256(repaired.encode('utf8')).hexdigest(),
                 'extraction': extraction}


def recover_json_object(text):
    """Extract one intact object; never repair syntax or choose among objects."""
    start = next((i for i, char in enumerate(text) if char in '{['), -1)
    if start < 0 or text[start] != '{':
        raise ValueError('No unambiguous JSON object')

    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate JSON key')
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError('Non-finite JSON constant')

    decoder = json.JSONDecoder(object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
    raw, end = decoder.raw_decode(text, start)
    if not isinstance(raw, dict) or any(char in '{}[]' for char in text[end:]):
        raise ValueError('Ambiguous JSON containers')
    return raw, {'kind': 'single_intact_json_object', 'start_offset': start, 'end_offset': end,
                 'response_text_sha256': hashlib.sha256(text.encode('utf8')).hexdigest(),
                 'json_text_sha256': hashlib.sha256(text[start:end].encode('utf8')).hexdigest()}


def parse_json(text, *, allow_fence=False):
    candidate = text
    if allow_fence and text.startswith("```") and text.endswith("```"):
        candidate = "\n".join(text.splitlines()[1:-1])
    return json.loads(candidate)


def parse_stream(text):
    parts, metadata = [], {}
    for line in text.splitlines():
        if not line.startswith('data:'):
            continue
        try:
            event = json.loads(line[5:].strip())
        except ValueError:
            continue
        delta = event.get('delta', {})
        if event.get('type') == 'content_block_delta' and delta.get('type') == 'text_delta':
            parts.append(delta['text'])
        if event.get('type') == 'message_start':
            metadata['initial_usage'] = event.get('message', {}).get('usage', {})
        if event.get('type') == 'message_delta':
            metadata.update(delta)
            metadata['usage'] = event.get('usage', {})
    answer = ''.join(parts).strip()
    try:
        raw = parse_json(answer, allow_fence=True)
    except ValueError:
        raw = None
    return answer, raw, metadata

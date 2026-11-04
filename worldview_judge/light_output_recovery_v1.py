"""Local recovery for seven-field light judgments; no inference or ID guessing."""
import copy
import hashlib
import json
import re

from . import light_contract_v27 as base

VERSION = 'light-seven-field-recovery-v1.0'
FIELDS = base.FIELDS


def strict_json(text):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ValueError('Duplicate JSON key')
            out[key] = value
        return out

    def constant(value):
        raise ValueError('Nonfinite JSON constant')

    return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)


def decode(text):
    """Entire object/array, optional fence, one diagnosed malformed text key."""
    original = text
    candidate = text.strip()
    edits = []
    fence = re.fullmatch(r'```(?:json)?\s*\n([\s\S]*?)\n```', candidate)
    if fence:
        candidate = fence.group(1)
        edits.append({'kind': 'remove_markdown_fence'})
    try:
        raw = strict_json(candidate)
    except json.JSONDecodeError as error:
        # Only the first parser-reported error at an object-key boundary.
        pattern = re.compile(r'(?P<boundary>[{,])(?P<space>\s*)(?P<key>" "text"\s*:)')
        matches = [m for m in pattern.finditer(candidate)
                   if error.msg == "Expecting ':' delimiter"
                   and m.start('key') <= error.pos <= m.end('key')]
        if len(matches) != 1:
            raise
        match = matches[0]
        start, end = match.span('key')
        replacement = '"text":'
        candidate = candidate[:start] + replacement + candidate[end:]
        raw = strict_json(candidate)
        edits.append({'kind': 'malformed_text_key', 'start_offset': start,
                      'end_offset': end, 'original': match['key'], 'replacement': replacement})
    if isinstance(raw, list):
        raw = {'results': raw}
        edits.append({'kind': 'results_array_wrapper'})
    if not isinstance(raw, dict) or set(raw) != {'results'} or not isinstance(raw['results'], list):
        raise ValueError('Invalid results container')
    return raw, {'version': VERSION, 'edits': edits,
                 'original_response_sha256': hashlib.sha256(original.encode()).hexdigest(),
                 'parsed_text_sha256': hashlib.sha256(candidate.encode()).hexdigest(),
                 'judgment_values_changed': False}


def partition(raw, sources, names, *, require_echo_match=False):
    """Accept only exact unique supplied IDs; attach canonical source text locally.

    Missing text still fails. Correction calls can require an exact/whitespace
    echo as an additional alignment check. All other v2.7 checks are retained.
    """
    expected = {int(s['source_id'].split(':')[-1]): s for s in sources}
    if len(expected) != len(sources):
        raise ValueError('Input IDs must be unique')
    canonical = copy.deepcopy(raw)
    echoes = {}
    if isinstance(canonical, dict) and isinstance(canonical.get('results'), list):
        for row in canonical['results']:
            if not isinstance(row, dict) or type(row.get('source_id')) is not int:
                continue
            sid = row['source_id']
            if sid not in expected or not isinstance(row.get('text'), str):
                continue
            original = expected[sid]['text']
            if row['text'] != original:
                if require_echo_match and re.sub(r'\s+', ' ', row['text']).strip() != re.sub(r'\s+', ' ', original).strip():
                    continue  # Base contract records a failed alignment check.
                echoes[sid] = {'kind': 'canonical_text_by_exact_id', 'model_text': row['text'],
                               'note': 'Returned text retained here; final text joined from original input.'}
                row['text'] = original
    good, errors, extras = base.partition(canonical, sources, names)
    for item in good:
        sid = item['judgment']['source_id']
        item['text_echo_recovery'] = echoes.get(sid) or item['text_echo_recovery']
    return good, errors, extras


def recover(text, sources, names, *, require_echo_match=False):
    raw, proof = decode(text)
    good, errors, extras = partition(raw, sources, names, require_echo_match=require_echo_match)
    return {'valid': good, 'errors': errors, 'extras': extras, 'recovery': proof}

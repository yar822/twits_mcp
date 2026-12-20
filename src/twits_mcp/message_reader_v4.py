"""Single read-only entry point for eligible original and stored search text.

Eligibility belongs to the versioned shared loaders. Normalization belongs to
ingestion. This facade neither downloads, filters independently nor lemmatizes
messages. Frozen historical loaders/runners retain their original imports.
"""
from contextlib import closing
import hashlib
import json
from pathlib import Path

from . import message_loader_v2 as eligibility
from . import message_search_store_v2 as store
from .message_loader import _id

VERSION = 'shared-message-reader-v4-phrase-aware'


def normalizer_identity(expected=None):
    from .search_normalization_registry_v2 import manifest
    return manifest(expected)['normalizer_id']


def _state(database, channel):
    # This is an optimistic-concurrency seal, not a second eligibility check.
    # The accepted loader and bulk join validate readiness/flags themselves.
    with closing(store.connect(database, True)) as c:
        c.execute('BEGIN')
        row = c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?', (channel,)).fetchone()
        if row is None:
            raise ValueError('Filtering absent/stale')
        return dict(row)


def read_normalized(database, channel_id, rows, *, normalizer_id=None):
    """Bulk attachment for already-read raw rows; exact IDs stay source scoped.

    A single read transaction checks originals, eligibility, manifest and derived
    hashes. No per-message library calls and no silent fallback to original text.
    """
    identity = normalizer_identity(normalizer_id)
    if not store.enabled(database):
        raise ValueError('Normalization is not installed; run the normalization backfill')
    originals = {}
    for row in rows:
        mid, text = row['message_id'], row['message']
        if 'channel_id' in row.keys() and row['channel_id'] != channel_id:
            raise ValueError('Normalized original belongs to another source')
        if type(mid) is not int or mid <= 0 or not isinstance(text, str) or mid in originals:
            raise ValueError('Require unique positive message IDs and complete originals')
        originals[mid] = text
    result = {}
    with closing(store.connect(database, True)) as c:
        c.execute('BEGIN')
        policy = store._ready(c, channel_id)
        registered = c.execute('SELECT manifest_json FROM message_search_normalizers WHERE normalizer_id=?', (identity,)).fetchone()
        from .search_normalization_registry_v2 import manifest
        if not registered or json.loads(registered['manifest_json']) != manifest(identity):
            raise ValueError('Normalization manifest missing or changed; run the normalization backfill')
        ids = list(originals)
        for offset in range(0, len(ids), 400):
            part = ids[offset:offset+400]
            found = c.execute('''SELECT m.message_id,m.message,m.message_datetime,
                f.input_hash,f.input_datetime,f.skip_processing,f.policy_hash,f.build_id,
                n.normalized_text,n.normalized_text_sha256
                FROM messages m LEFT JOIN message_filters_current f USING(channel_id,message_id)
                LEFT JOIN message_search_text n ON n.channel_id=m.channel_id AND n.message_id=m.message_id
                AND n.source_text_sha256=f.input_hash AND n.normalizer_id=?
                WHERE m.channel_id=? AND m.message_id IN ('''+','.join('?' for _ in part)+')',
                [identity, channel_id, *part]).fetchall()
            if {r['message_id'] for r in found} != set(part):
                raise ValueError('Normalized text requires a current eligible original')
            for r in found:
                mid = r['message_id']
                text_hash = store.sha(originals[mid])
                if r['message'] != originals[mid] or r['input_hash'] != text_hash or r['skip_processing'] != 0:
                    raise ValueError('Normalized text requires a current eligible original')
                if r['input_datetime'] != r['message_datetime'] or any(r[k] != policy[k] for k in ('policy_hash', 'build_id')):
                    raise ValueError('Normalized text requires current eligibility flags')
                if r['normalized_text'] is None:
                    raise ValueError('Normalized text missing or stale; run the normalization backfill/drain')
                if store.sha(r['normalized_text']) != r['normalized_text_sha256']:
                    raise ValueError('Normalized text integrity mismatch')
                result[mid] = dict(normalized_text=r['normalized_text'], normalizer_id=identity,
                                   source_text_sha256=text_hash)
    return result


def load_messages(database, *, channel_id, source_name, start, end_exclusive,
                  selected=None, normalized=True, normalizer_id=None):
    """Return existing {messages, excluded, provenance}, with additive search fields.

    UTC scope is [start,end_exclusive). Callers freeze the returned normalization
    identity, selected normalized inputs and compiled rules for processing/resume.
    normalized=False preserves the original-only loader contract.
    """
    if type(normalized) is not bool:
        raise ValueError('normalized must be a boolean')
    if not normalized and normalizer_id is not None:
        raise ValueError('normalizer_id requires normalized=True')
    if normalized:
        identity = normalizer_identity(normalizer_id)
    before = _state(database, channel_id)
    loaded = eligibility.load_messages(database, channel_id=channel_id, source_name=source_name,
                                       start=start, end_exclusive=end_exclusive, selected=selected)
    provenance = dict(loaded['provenance'])
    provenance.update(reader_version=VERSION, reader_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    if normalized:
        rows = [dict(message_id=_id(r.get('source_id', r.get('message_id')), source_name, channel_id), message=r['text'])
                for r in loaded['messages']]
        values = read_normalized(database, channel_id, rows, normalizer_id=identity)
        loaded['messages'] = [{**r, **values[row['message_id']]} for r, row in zip(loaded['messages'], rows)]
        inventory = [[row['message_id'], values[row['message_id']]['source_text_sha256'],
                      store.sha(values[row['message_id']]['normalized_text'])] for row in rows]
        provenance['normalization'] = dict(normalizer_id=identity, count=len(rows),
            inventory_sha256=store.sha(json.dumps(inventory, separators=(',', ':'))))
    if _state(database, channel_id) != before:
        raise ValueError('Source eligibility changed during shared reading; retry against a stable source')
    loaded['provenance'] = provenance
    return loaded


# Short public spelling; load_messages also supports existing loader adapters.
load = load_messages


def query_messages(database, *, normalized=False, normalizer_id=None, search_mode='original', source_name=None, **query):
    """Existing inclusive MCP pagination/count semantics through the same facade."""
    from .message_loader_query import query_messages as original_query
    if type(normalized) is not bool:
        raise ValueError('normalized must be a boolean')
    if normalizer_id is not None and not normalized:
        if search_mode != 'normalized':
            raise ValueError('normalizer_id requires normalized=True')
    if search_mode not in ('original', 'normalized'):
        raise ValueError('search_mode must be original or normalized')
    if search_mode == 'normalized':
        from .message_search_query_v3 import query_messages as normalized_query
        return normalized_query(database, source_name=source_name, normalized=normalized,
                                normalizer_id=normalizer_id, **query)
    result = original_query(database, **query)
    if normalized:
        result['normalized_records'] = read_normalized(database, query['channel_id'], result['rows'], normalizer_id=normalizer_id)
        result['normalizer_id'] = normalizer_identity(normalizer_id)
    return result

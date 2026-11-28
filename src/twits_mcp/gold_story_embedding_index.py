"""Versioned, cutoff-aware Qwen vector storage for the Gold story experiment."""
import argparse
from array import array
from contextlib import closing
from datetime import datetime, timezone
from itertools import islice
import json
import math
from pathlib import Path
from urllib.request import Request, urlopen

from . import message_loader
from .gold_story_archive_index import connect, encode_time, source_state
from .judged_messages import PROJECT, digest, instant, local
from .message_loader import load_messages

VERSION = 'gold-story-qwen3-embedding-v1'
INDEX_PATH = 'data/gold_story_embedding_v1.sqlite3'
PROFILE_PATH = 'config/message_sources/gold_marketfeed_v1.json'
ENDPOINT = 'http://172.19.0.1:1234'
MODEL = 'text-embedding-qwen3-embedding-0.6b'
WIDTH = 1024
PREFIX = ('Instruct: Given a financial news headline, retrieve earlier reports about the same specific '
          'event, policy action or data release.\nQuery:')
MODEL_BINDING = dict(endpoint=ENDPOINT, model=MODEL, quantization='Q8_0', model_bytes=639150592,
                     width=WIDTH, query_prefix=PREFIX)
LOADER_SHA256 = digest(Path(message_loader.__file__).read_bytes())
SCHEMA = (
    'CREATE TABLE IF NOT EXISTS metadata (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS documents (id INTEGER PRIMARY KEY, published TEXT NOT NULL, '
    'time TEXT NOT NULL, original TEXT NOT NULL, hash TEXT NOT NULL, permalink TEXT NOT NULL, vector BLOB NOT NULL)',
    'CREATE INDEX IF NOT EXISTS publication_range ON documents(published)',
    'CREATE TABLE IF NOT EXISTS anchor_vectors (hash TEXT PRIMARY KEY, vector BLOB NOT NULL)',
)


def api(path, payload=None):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
    with urlopen(Request(ENDPOINT + path, data=data, headers={'Content-Type': 'application/json'}),
                 timeout=60 if data else 10) as response:
        return json.load(response)


def verify_model():
    for model in api('/api/v1/models')['models']:
        if (model['key'] == MODEL and model['type'] == 'embedding'
                and model['format'] == 'gguf' and model['size_bytes'] == MODEL_BINDING['model_bytes']
                and model['quantization']['name'] == MODEL_BINDING['quantization']
                and any(instance['id'] == MODEL for instance in model['loaded_instances'])):
            return
    raise ValueError('The configured Qwen Q8_0 model is unavailable in LM Studio')


def packed(values):
    vector = array('f', values)
    length = math.sqrt(math.fsum(n*n for n in vector))
    if len(vector) != WIDTH or not math.isfinite(length) or not length:
        raise ValueError('Invalid Qwen embedding')
    return array('f', (n/length for n in vector)).tobytes()


def embed(texts):
    reply = api('/v1/embeddings', {'model': MODEL, 'input': texts})
    rows = sorted(reply['data'], key=lambda row: row['index'])
    if reply['model'] != MODEL or [row['index'] for row in rows] != list(range(len(texts))):
        raise ValueError('Unexpected LM Studio embedding response')
    return [packed(row['embedding']) for row in rows]


def batches(items, size=24):
    pending = iter(items)
    while batch := list(islice(pending, size)):
        yield batch


def profile_at(project):
    return json.loads(local(project, PROFILE_PATH).read_bytes())


def metadata(conn):
    row = conn.execute('SELECT value FROM metadata WHERE id=1').fetchone()
    return json.loads(row[0]) if row else None


def verify_index(info, profile, state):
    if (not info or info['version'] != VERSION or info['model'] != MODEL_BINDING
            or info['profile'] != profile or info['loader_sha256'] != LOADER_SHA256):
        raise ValueError('Embedding index binding differs from the configured model or source')
    if info['filter_state'] != state:
        # The accepted producer can append past a frozen coverage window
        # without changing evidence inside it.
        old = info['filter_state']
        unmodified_prefix = (all(old[key] == state[key] for key in
                            ('policy_hash', 'build_id', 'input_digest', 'min_datetime'))
                             and state['message_count'] > old['message_count']
                             and instant(old['max_datetime']) >= instant(info['end_exclusive']))
        if not unmodified_prefix:
            raise ValueError('Embedding index needs refresh against the accepted archive')


def pilot_vectors(path, rows, provenance):
    """Import only vectors aligned to a byte-bound, exact eligible inventory."""
    import numpy as np

    plan = json.loads((path/'plan.json').read_bytes())
    model = plan['model_metadata']
    binding = dict(endpoint=plan['endpoint'], model=plan['model'], width=plan['width'],
                   query_prefix=plan['query_prefix'], model_bytes=model['size_bytes'],
                   quantization=model['quantization']['name'])
    if binding != MODEL_BINDING:
        raise ValueError('Pilot vectors use a different model binding')
    for name, checksum in plan['source_sha256'].items():
        if digest((path/name).read_bytes()) != checksum:
            raise ValueError(f'Pilot source hash mismatch for {name}')
    input_provenance = json.loads((path/'input_provenance.json').read_bytes())['message_loader']
    originals = json.loads((path/'archive.json').read_bytes())
    anchors = json.loads((path/'anchors.json').read_bytes())
    if input_provenance['inventory_sha256'] != provenance['inventory_sha256'] or originals != rows:
        raise ValueError('Pilot does not match the selected eligible archive')
    with np.load(path/'vectors.npz', allow_pickle=False) as data:
        docs, queries = data['passages'], data['queries']
        if docs.shape != (len(rows), WIDTH) or queries.shape != (len(anchors), WIDTH):
            raise ValueError('Pilot vector dimensions or row counts changed')
        return ([packed(v) for v in docs], [(digest(r['text'].encode()), packed(v))
                                          for r, v in zip(anchors, queries, strict=True)],
                digest((path/'vectors.npz').read_bytes()))


def refresh(project, start, end, pilot=None):
    """Build a bounded index or reuse unchanged source vectors on an explicit refresh."""
    project = Path(project).resolve()
    profile = profile_at(project)
    archive = local(project, profile['archive_path'])
    state = source_state(archive, profile['channel_id'])
    loaded = load_messages(archive, channel_id=profile['channel_id'], source_name=profile['source'],
                           start=start.isoformat(), end_exclusive=end.isoformat())
    rows, provenance = loaded['messages'], loaded['provenance']
    if not rows:
        raise ValueError('No eligible source texts in the requested window')
    if any(provenance[key] != state[key] for key in ('policy_hash', 'build_id')):
        raise ValueError('Archive filter changed while preparing the embedding index')
    vectors, anchors, imported = pilot_vectors(Path(pilot), rows, provenance) if pilot else (None, [], None)

    path = local(project, INDEX_PATH)
    with closing(connect(path, 'rwc')) as conn, conn:
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('BEGIN IMMEDIATE')
        for statement in SCHEMA:
            conn.execute(statement)
        previous = metadata(conn)
        compatible = (previous and previous['version'] == VERSION and previous['model'] == MODEL_BINDING
                      and previous['profile'] == profile)
        if (compatible and not pilot and previous['filter_state'] == state
                and previous['start'] == encode_time(start) and previous['end_exclusive'] == encode_time(end)
                and previous['loader_sha256'] == LOADER_SHA256
                and previous['inventory_sha256'] == provenance['inventory_sha256']):
            return dict(previous, embedded=0, imported=0)
        saved = {sid: (text_hash, vector) for sid, text_hash, vector in conn.execute(
            'SELECT id,hash,vector FROM documents')} if compatible and vectors is None else {}
        records = [(int(row['source_id'].rsplit(':',1)[-1]), encode_time(instant(row['publication_time'])),
                    row['publication_time'], row['text'], row['source_text_sha256'], row['permalink'])
                   for row in rows]
        pending = [r for r in records if r[0] not in saved or saved[r[0]][0] != r[4]]
        if vectors is None and pending:
            verify_model()
            for group in batches(pending):
                for row, vector in zip(group, embed([r[3] for r in group]), strict=True):
                    saved[row[0]] = (row[4], vector)
        if source_state(archive, profile['channel_id']) != state:
            raise ValueError('Accepted archive changed while building the embedding index')
        if not compatible:
            conn.execute('DELETE FROM anchor_vectors')
        conn.execute('DELETE FROM documents')
        vector_rows = vectors if vectors is not None else [saved[r[0]][1] for r in records]
        conn.executemany('INSERT INTO documents VALUES (?,?,?,?,?,?,?)',
                         (r + (v,) for r, v in zip(records, vector_rows, strict=True)))
        conn.executemany('INSERT OR REPLACE INTO anchor_vectors VALUES (?,?)', anchors)
        info = dict(version=VERSION, model=MODEL_BINDING, profile=profile, filter_state=state,
                    start=encode_time(start), end_exclusive=encode_time(end), count=len(records),
                    built_at=datetime.now(timezone.utc).isoformat(),
                    inventory_sha256=provenance['inventory_sha256'], loader_sha256=provenance['loader_sha256'],
                    imported_vectors_sha256=imported)
        info['revision'] = digest(json.dumps(info, sort_keys=True).encode())
        conn.execute('INSERT OR REPLACE INTO metadata VALUES (1,?)', (json.dumps(info),))
        return dict(info, embedded=0 if vectors is not None else len(pending),
                    imported=len(vectors) if vectors is not None else 0)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start', required=True, type=instant)
    parser.add_argument('--end-exclusive', required=True, type=instant)
    parser.add_argument('--import-pilot', type=Path)
    args = parser.parse_args()
    print(json.dumps(refresh(PROJECT, args.start, args.end_exclusive, args.import_pilot), indent=2))

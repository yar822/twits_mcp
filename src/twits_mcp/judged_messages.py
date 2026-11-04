"""Read explicitly published light judgments. Never fetch, filter anew or infer."""
from collections import Counter
from copy import deepcopy
from datetime import datetime, time, timezone
from functools import lru_cache
import base64
import hashlib
import json
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
PUBLICATION = 'config/judge_publication.json'


def digest(value):
    return hashlib.sha256(value).hexdigest()


def local(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('Published path must stay within project')
    return path


def instant(value, end=False):
    if len(value) == 10:
        day = datetime.strptime(value, '%Y-%m-%d').date()
        return datetime.combine(day, time.max if end else time.min, timezone.utc)
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)


@lru_cache(maxsize=8)
def read_snapshot(root, manifest_path, manifest_hash, manifest_stat, data_stat):
    root = Path(root)
    raw = local(root, manifest_path).read_bytes()
    if digest(raw) != manifest_hash:
        raise ValueError('Published judge manifest hash mismatch')
    manifest = json.loads(raw)
    data = local(root, manifest['messages_path']).read_bytes()
    if digest(data) != manifest['messages_sha256']:
        raise ValueError('Published judge messages hash mismatch')
    rows = [json.loads(line) for line in data.splitlines() if line.strip()]
    ids = [r['source_id'] for r in rows]
    if len(ids) != len(set(ids)) or len(rows) != manifest['total_sources']:
        raise ValueError('Published judge inventory mismatch')
    if Counter(r['status'] for r in rows) != manifest['status_counts']:
        raise ValueError('Published judge status counts mismatch')
    return manifest, rows


def _legacy_query(*, asset='gold', start=None, end=None, strength=None, kind=None,
          status='judged', topic=None, source_ids=None, limit=100, cursor=None, project=PROJECT):
    if not 1 <= limit <= 500:
        raise ValueError('limit must be 1..500')
    if status not in {'judged', 'technical_pending', 'all'}:
        raise ValueError('Unknown status')
    if strength not in {None, 'high', 'medium', 'low'}:
        raise ValueError('Unknown strength')
    if kind not in {None, 'driver_information', 'price_only', 'unrelated', 'uncertain', 'excluded'}:
        raise ValueError('Unknown kind')
    if source_ids is not None and any(type(i) is not int or i <= 0 for i in source_ids):
        raise ValueError('source_ids must be positive numeric IDs')
    root = Path(project).resolve()
    mapping = json.loads((root/PUBLICATION).read_bytes())
    if asset not in mapping['current']:
        raise ValueError(f'No published light judgments for {asset}')
    entry = mapping['current'][asset]
    path = local(root, entry['manifest_path'])
    raw = path.read_bytes()
    if digest(raw) != entry['manifest_sha256']:
        raise ValueError('Published judge manifest hash mismatch')
    metadata = json.loads(raw)
    data_path = local(root, metadata['messages_path'])
    fingerprint = lambda p: (p.stat().st_mtime_ns, p.stat().st_size)
    manifest, rows = read_snapshot(str(root), entry['manifest_path'], entry['manifest_sha256'],
                                   fingerprint(path), fingerprint(data_path))
    begin = instant(start) if start else instant(manifest['publication_start_utc'])
    finish = instant(end, True) if end else instant(manifest['publication_end_inclusive_utc'])
    if begin > finish:
        raise ValueError('start must not exceed end')
    filters = dict(asset=asset, start=begin.isoformat(), end=finish.isoformat(), strength=strength,
                   kind=kind, status=status, topic=topic, source_ids=sorted(set(source_ids)) if source_ids is not None else None, limit=limit)
    binding = digest(json.dumps([entry['manifest_sha256'], filters], sort_keys=True).encode())
    offset = 0
    if cursor:
        try:
            token = json.loads(base64.urlsafe_b64decode(cursor.encode()))
            if token['binding'] != binding or type(token['offset']) is not int or token['offset'] < 0:
                raise ValueError()
            offset = token['offset']
        except Exception as error:
            raise ValueError('Cursor does not match snapshot/query; restart pagination') from error
    selected = [r for r in rows if begin <= instant(r['publication_time']) <= finish
                and (status == 'all' or r['status'] == status)
                and (strength is None or r['strength'] == strength)
                and (kind is None or r['kind'] == kind)
                and (topic is None or topic in r['topics'])
                and (source_ids is None or r['source_id'] in source_ids)]
    if offset > len(selected):
        raise ValueError('Cursor offset exceeds result set')
    page = selected[offset:offset+limit]
    next_cursor = (base64.urlsafe_b64encode(json.dumps({'binding':binding, 'offset':offset+limit}).encode()).decode()
                   if offset+limit < len(selected) else None)
    public_manifest = {k: v for k, v in manifest.items() if k not in {'messages_path', 'source_run', 'source_hashes'}}
    return dict(messages=deepcopy(page), count=len(page), total_count=len(selected), next_cursor=next_cursor,
                summary={'status':dict(Counter(r['status'] for r in selected)),
                         'strength':dict(Counter(r['strength'] for r in selected if r['strength'] is not None)),
                         'kind':dict(Counter(r['kind'] for r in selected if r['kind'] is not None))},
                dataset=deepcopy(public_manifest), filters=filters, timezone='UTC',
                coverage_note='Saved selected sources only; missing headlines are not inferred unrelated. Dates filter publication, not judgment availability. Retrospective judgments.',
                requested_outside_coverage=begin < instant(manifest['publication_start_utc']) or finish > instant(manifest['publication_end_inclusive_utc']),
                new_model_calls=0, telegram_fetches=0)


def query(*, asset='gold', start=None, end=None, strength=None, kind=None,
          status='judged', topic=None, source_ids=None, limit=100, cursor=None,
          dataset_id=None, configuration_version=None, as_of=None,
          availability_mode='historical_cutoff', project=PROJECT):
    mapping=json.loads((Path(project)/PUBLICATION).read_bytes())
    if mapping.get('version')not in (None,'light-judge-publication-v1','light-judge-publication-v2'):
        raise ValueError('Unsupported judge publication registry version')
    if mapping.get('version')!='light-judge-publication-v2' and not any([dataset_id,configuration_version,as_of]) and availability_mode=='historical_cutoff' and status!='held':
        return _legacy_query(asset=asset,start=start,end=end,strength=strength,kind=kind,status=status,
            topic=topic,source_ids=source_ids,limit=limit,cursor=cursor,project=project)
    from .judged_datasets_v2 import query as versioned_query
    return versioned_query(asset=asset,start=start,end=end,strength=strength,kind=kind,status=status,
        topic=topic,source_ids=source_ids,limit=limit,cursor=cursor,dataset_id=dataset_id,
        configuration_version=configuration_version,as_of=as_of,availability_mode=availability_mode,project=project,mapping=mapping)


def list_datasets(*,asset='gold',configuration_version=None,as_of=None,
                  availability_mode='historical_cutoff',project=PROJECT):
    from .judged_datasets_v2 import list_datasets as listing
    return listing(asset=asset,configuration_version=configuration_version,as_of=as_of,
        availability_mode=availability_mode,project=project)

"""Index-first normalized MCP search with whole-window integrity validation.

All stages share one read-only SQLite snapshot. Coverage/hash checks stream in
SQL; only candidate search text and result-page original records are materialized.
No eligibility policy or normalization is recalculated by this engine.
"""
from contextlib import closing
from datetime import timedelta
import hashlib
import json
import re

from . import message_search_store_v2 as store
from . import message_search_index_v1 as index
from .message_loader_v2 import _ready
from .message_loader import _instant
from .message_loader_query import count_duplicate_links, filter_metadata
from .message_matching_v3 import compile_rules, hits, VERSION as MATCHER_VERSION

VERSION = 'normalized-search-query-v3-phrase-aware'
WINDOW = '''m.channel_id=:channel AND m.message_datetime>=:low AND m.message_datetime<:high
    AND utc_key(m.message_datetime)>=:begin AND utc_key(m.message_datetime)<=:finish'''
JOINS = '''FROM messages m LEFT JOIN message_filters_current f USING(channel_id,message_id)
    LEFT JOIN message_search_text n ON n.channel_id=m.channel_id AND n.message_id=m.message_id
    AND n.source_text_sha256=f.input_hash AND n.normalizer_id=:normalizer'''


def stamp_key(value):
    return _instant(value).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def query_messages(database, *, channel_id, source_name, start, end, query='', limit=1000,
                   before=None, expected_filter=None, as_of=None, normalized=False, normalizer_id=None):
    from .message_reader_v4 import normalizer_identity
    begin, finish = _instant(start), _instant(end)
    if begin > finish or type(limit) is not int or limit < 1:
        raise ValueError('Invalid filtered query range/limit')
    if type(channel_id) is not int or not isinstance(source_name, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', source_name):
        raise ValueError('Normalized search requires an explicit channel/source')
    if type(normalized) is not bool:
        raise ValueError('normalized must be a boolean')
    if not isinstance(query,str):
        raise ValueError('query must be a string')
    identity = normalizer_identity(normalizer_id)
    rules = compile_rules([dict(id='search',keyword_rules=[[[query]]])], normalizer_id=identity) if query else None
    phrase = rules['topics'][0]['rules'][0]['include'][0][0] if rules and not rules['requires_original_text'] else None
    low = (begin.date()-timedelta(days=1)).isoformat()
    high = (finish.date()+timedelta(days=2)).isoformat()
    params = dict(channel=channel_id,low=low,high=high,begin=stamp_key(start),finish=stamp_key(end),normalizer=identity)
    before_key = (_instant(before[0]), int(before[1])) if before else None
    with closing(store.connect(database, True)) as c:
        c.execute('BEGIN')
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'message_search_normalizers','message_search_text'} <= tables:
            raise ValueError('Normalization is not installed; run the normalization backfill')
        policy = _ready(c,channel_id,low,high)
        if c.execute('SELECT 1 FROM duplicate_filter_pending WHERE channel_id=? LIMIT 1',(channel_id,)).fetchone():
            raise ValueError('Message filtering pending; complete the download/filter queue first')
        params.update(policy=policy['policy_hash'],build=policy['build_id'])
        from .search_normalization_registry_v2 import manifest
        registered = c.execute('SELECT manifest_json FROM message_search_normalizers WHERE normalizer_id=?',(identity,)).fetchone()
        if not registered or json.loads(registered['manifest_json']) != manifest(identity):
            raise ValueError('Normalization manifest missing or changed; run the normalization backfill')
        c.create_function('utc_key',1,stamp_key,deterministic=True)
        c.create_function('read_sha',1,lambda text:store.sha(text) if text is not None else None,deterministic=True)
        # Retain integrity checks even for excluded/off-page/nonmatching rows.
        # SQL emits only aggregates; no corpus-sized original-text objects.
        coverage = c.execute('''SELECT COUNT(*) AS raw_count,
            COALESCE(SUM(f.skip_processing=0),0) AS eligible_count,
            COALESCE(SUM(CASE WHEN f.message_id IS NULL OR f.input_datetime!=m.message_datetime
              OR f.policy_hash!=:policy OR f.build_id!=:build OR f.input_hash!=read_sha(m.message)
              THEN 1 ELSE 0 END),0) AS stale_flags,
            COALESCE(SUM(CASE WHEN f.skip_processing=0 AND n.rowid IS NULL THEN 1 ELSE 0 END),0) AS missing,
            COALESCE(SUM(CASE WHEN f.skip_processing=0 AND n.rowid IS NOT NULL
              AND n.normalized_text_sha256!=read_sha(n.normalized_text) THEN 1 ELSE 0 END),0) AS corrupt
            '''+JOINS+' WHERE '+WINDOW,params).fetchone()
        if coverage['stale_flags']:
            raise ValueError('Stale message/filter identity; reconcile filtering before reading headlines')
        if coverage['missing']:
            raise ValueError('Normalized text missing or stale; run the normalization backfill/drain')
        if coverage['corrupt']:
            raise ValueError('Normalized text integrity mismatch')
        shortlist = index.candidates(c,channel_id,identity,phrase,
            (low,high,params['begin'],params['finish'])) if phrase is not None else None
        fields = 'm.message_id,m.message_datetime,f.input_hash'
        if rules:
            fields += ',n.normalized_text'
            if rules['requires_original_text']:
                fields += ',m.message'
        sql = 'SELECT '+fields+' '+JOINS+' WHERE '+WINDOW+' AND f.skip_processing=0'
        matched = []
        candidate_count = 0
        def accept(rows):
            nonlocal candidate_count
            for row in rows:
                candidate_count += 1
                if rules and not hits(dict(text=row['message'] if rules['requires_original_text'] else '',normalized_text=row['normalized_text'],normalizer_id=identity),rules):
                    continue
                matched.append((_instant(row['message_datetime']),row['message_id'],row['message_datetime'],row['input_hash']))
        if shortlist is None:
            accept(c.execute(sql,params))
        else:
            ids = sorted(shortlist)
            for offset in range(0,len(ids),400):
                part = ids[offset:offset+400]
                arguments = dict(params)
                arguments.update({'id'+str(i):mid for i,mid in enumerate(part)})
                accept(c.execute(sql+' AND m.message_id IN ('+','.join(':id'+str(i) for i in range(len(part)))+')',arguments))
        matched.sort(key=lambda r:(r[0],r[1]),reverse=True)
        digest = hashlib.sha256()
        for _,mid,stamp,text_hash in matched:
            digest.update((json.dumps([mid,stamp_key(stamp),text_hash],separators=(',',':'))+'\n').encode())
        policy['result_sha256'] = digest.hexdigest()
        if expected_filter is not None and (any(expected_filter.get(k)!=v for k,v in policy.items()) or expected_filter.get('limit')!=limit):
            raise ValueError('Filtered results or policy changed; restart pagination with a fresh query')
        available = [r for r in matched if before_key is None or (r[0],r[1])<before_key]
        page = available[:limit]
        rows_by_id = {}
        normalized_records = {}
        for offset in range(0,len(page),400):
            part = [r[1] for r in page[offset:offset+400]]
            raw_sql = '''SELECT m.*,t.classification_json,f.input_hash,f.input_datetime,f.policy_hash,f.build_id,
                f.skip_processing,f.digest_decision,f.duplicate_decision FROM messages m
                JOIN message_filters_current f USING(channel_id,message_id)
                LEFT JOIN message_classifications t USING(channel_id,message_id)
                WHERE m.channel_id=? AND m.message_id IN ('''+','.join('?' for _ in part)+')'
            for row in c.execute(raw_sql,[channel_id,*part]):
                rows_by_id[row['message_id']] = row
            if normalized:
                for row in c.execute('''SELECT n.message_id,n.normalized_text,n.source_text_sha256 FROM message_search_text n
                    JOIN message_filters_current f USING(channel_id,message_id) WHERE n.channel_id=?
                    AND n.normalizer_id=? AND n.source_text_sha256=f.input_hash AND n.message_id IN ('''+','.join('?' for _ in part)+')',
                    [channel_id,identity,*part]):
                    normalized_records[row['message_id']] = dict(normalized_text=row['normalized_text'],normalizer_id=identity,source_text_sha256=row['source_text_sha256'])
        rows = [rows_by_id[r[1]] for r in page]
        total = len(matched)
        metadata = filter_metadata(c,channel_id,policy,total,total,0,0)
        metadata.update(search_mode='normalized',normalizer_id=identity,matcher_version=MATCHER_VERSION,
            normalization_counts_scope='Eligible originals only; excluded messages have no search normalization',
            fts_used=shortlist is not None,duplicate_count_as_of=as_of,
            phrase_original_predicate=bool(rules and rules['requires_original_text']))
        result = dict(rows=rows,has_more=len(available)>limit,total_matches=total,message_filter=metadata,
            duplicate_counts=count_duplicate_links(c,channel_id,policy,[r[1] for r in page],as_of=as_of),
            _diagnostics=dict(query_engine=VERSION,integrity_checked=coverage['raw_count'],eligible_window=coverage['eligible_count'],
                              normalized_candidates=candidate_count,original_records_loaded=len(rows)))
        if normalized:
            result.update(normalized_records=normalized_records,normalizer_id=identity)
        return result

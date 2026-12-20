"""Paginated MCP reads using the shared loader's accepted SQL eligibility.

One read-only transaction validates readiness and original hashes, counts all
matching eligible rows, and only then returns the requested page. No scoring.
"""
from contextlib import closing
from datetime import timedelta
import hashlib
import json
from pathlib import Path
import sqlite3

from .message_loader import VERSION as LEGACY_LOADER_VERSION
from .message_loader_v2 import VERSION as LOADER_VERSION, _instant, _ready, _sha


def count_duplicate_links(connection, channel_id, identity, message_ids, *,
                          as_of=None, inclusive=True):
    """Count saved links for the supplied originals in one accepted build."""
    if not message_ids:
        return {}
    state = connection.execute('SELECT policy_json FROM message_duplicate_filter_state WHERE channel_id=?', (channel_id,)).fetchone()
    if state and json.loads(state[0]).get('name') == 'markettwits-content-only-v1':
        return {mid: None for mid in message_ids}
    connection.create_function('publication_utc', 1, lambda value: _instant(value).isoformat(timespec='microseconds'))
    counts = {}
    for offset in range(0, len(message_ids), 500):
        batch = message_ids[offset:offset + 500]
        placeholders = ','.join('?' for _ in batch)
        sql = f"""
            SELECT duplicate_of_message_id, COUNT(*)
            FROM message_filters_current
            WHERE channel_id = ? AND policy_hash = ? AND build_id = ?
              AND duplicate_decision = 'skip'
              AND duplicate_of_message_id IN ({placeholders})
        """
        params = [channel_id, identity['policy_hash'], identity['build_id'], *batch]
        if as_of is not None:
            operator = '<=' if inclusive else '<'
            sql += f' AND publication_utc(input_datetime) {operator} ?'
            params.append(_instant(as_of).isoformat(timespec='microseconds'))
        sql += ' GROUP BY duplicate_of_message_id'
        counts.update(connection.execute(sql, params).fetchall())
    return counts


def filter_metadata(c, channel_id, identity, raw_matches, total, digest_skips, duplicate_skips):
    """One reporting contract for original and normalized MCP query engines."""
    policy=json.loads(c.execute('SELECT policy_json FROM message_duplicate_filter_state WHERE channel_id=?',(channel_id,)).fetchone()[0])
    content_only=policy.get('name')=='markettwits-content-only-v1'
    metadata={**identity,'loader_version':LOADER_VERSION if content_only else LEGACY_LOADER_VERSION,'digest_policy':policy['digest_filter'],
        'scorer':policy['scorer'],'threshold_percent':None if content_only else policy['threshold']*100,'window_minutes':policy['window_minutes'],
        'counts':{'raw_matches':raw_matches,'eligible_matches':total,'digest_excluded':digest_skips,'duplicate_excluded':duplicate_skips}}
    if content_only:
        metadata.update(content_policy=policy['content_filter'],deduplication_enabled=False,duplicate_count_status='disabled')
        metadata['counts'].update(content_excluded=digest_skips,digest_excluded=0)
    return metadata


def query_messages(database, *, channel_id, start, end, query='', limit=1000,
                   before=None, expected_filter=None, as_of=None, _text_match=None):
    begin,finish=_instant(start),_instant(end)
    if begin>finish or type(limit)is not int or limit<1:raise ValueError('Invalid filtered query range/limit')
    low=(begin.date()-timedelta(days=1)).isoformat()
    high=(finish.date()+timedelta(days=2)).isoformat()
    folded=query.casefold()
    stamp_key=lambda value:_instant(value).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    before_key=(_instant(before[0]),int(before[1])) if before else None
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True))as c:
        c.row_factory=sqlite3.Row;c.execute('BEGIN')
        tables={r[0]for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'message_filters_current','message_duplicate_filter_state','duplicate_filter_pending','duplicate_filter_downloads'}<=tables:
            raise ValueError('Accepted message filters are not installed; initialize source filtering before using filtered=true')
        identity=_ready(c,channel_id,low,high)
        if c.execute('SELECT 1 FROM duplicate_filter_pending WHERE channel_id=? LIMIT 1',(channel_id,)).fetchone():
            raise ValueError('Message filtering pending; complete the download/filter queue first')
        c.create_function('utc_key',1,stamp_key)
        sql=('SELECT m.*,t.classification_json,f.input_hash,f.input_datetime,f.policy_hash,f.build_id,'
             'f.skip_processing,f.digest_decision,f.duplicate_decision FROM messages m '
             'JOIN message_filters_current f USING(channel_id,message_id) '
             'LEFT JOIN message_classifications t USING(channel_id,message_id) '
             'WHERE m.channel_id=? AND m.message_datetime>=? AND m.message_datetime<? '
             'ORDER BY utc_key(m.message_datetime) DESC,m.message_id DESC')
        page=[];total=raw_matches=digest_skips=duplicate_skips=0;fingerprint=hashlib.sha256()
        for row in c.execute(sql,(channel_id,low,high)):
            at=_instant(row['message_datetime'])
            if not begin<=at<=finish:continue
            if (_sha(row['message'].encode())!=row['input_hash'] or row['message_datetime']!=row['input_datetime']
                or any(row[k]!=identity[k]for k in ('policy_hash','build_id'))):
                raise ValueError('Stale message/filter identity; reconcile filtering before reading headlines')
            if _text_match is not None:
                if not _text_match(row):continue
            elif folded and folded not in row['message'].casefold():continue
            raw_matches+=1
            if row['skip_processing']:
                if row['digest_decision']=='skip':digest_skips+=1
                else:duplicate_skips+=1
                continue
            total+=1
            fingerprint.update((json.dumps([row['message_id'],stamp_key(row['message_datetime']),row['input_hash']],separators=(',',':'))+'\n').encode())
            if (before_key is None or (at,row['message_id'])<before_key)and len(page)<limit+1:
                page.append(row)
        identity['result_sha256']=fingerprint.hexdigest()
        if expected_filter is not None and (any(expected_filter.get(k)!=v for k,v in identity.items())or expected_filter.get('limit')!=limit):
            raise ValueError('Filtered results or policy changed; restart pagination with a fresh query')
        metadata=filter_metadata(c,channel_id,identity,raw_matches,total,digest_skips,duplicate_skips)
        rows = page[:limit]
        duplicate_counts = count_duplicate_links(
            c, channel_id, identity, [row['message_id'] for row in rows], as_of=as_of,
        )
        metadata['duplicate_count_as_of'] = as_of
        return {'rows': rows, 'has_more': len(page)>limit, 'total_matches': total,
                'message_filter': metadata, 'duplicate_counts': duplicate_counts}

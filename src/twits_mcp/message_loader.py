"""Read accepted message eligibility for new jobs, without downloads or writes.

Raw messages remain the evidence. The SQL master owns digest/duplicate decisions;
this reader never runs another classifier or substitutes a duplicate's anchor.
"""
from datetime import datetime, timezone, timedelta
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3

VERSION = 'filtered-message-loader-v1'


def _instant(value):
    value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _id(value, source_name, channel_id):
    if isinstance(value, str) and ':' in value:
        prefix, value = value.rsplit(':', 1)
        if prefix not in (source_name, str(channel_id)):
            raise ValueError('Selected message belongs to another source')
    if isinstance(value, bool) or not re.fullmatch(r'[1-9][0-9]*', str(value)):
        raise ValueError('Require positive message IDs')
    return int(value)


def _ready(c,channel_id,low,high):
    """Validate stored policy without importing/executing the scoring library.

    Producer-side validation checks its installed RapidFuzz version. A reader
    verifies the immutable producer policy/hash and accepted code/config instead;
    it never needs that optional package merely to read already computed flags.
    """
    from .message_filter_pipeline_v1 import fingerprints
    from .filter_duplicate_settings import load_duplicate_settings
    from .filter_digest_settings_v2 import load_rules
    state=c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(channel_id,)).fetchone()
    if not state or state['status']!='current':raise ValueError('Filtering absent/stale')
    policy=json.loads(state['policy_json'])
    canonical=json.dumps(policy,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if _sha(canonical.encode())!=state['policy_hash']:raise ValueError('Stored filter policy hash mismatch')
    combined=policy.get('name')=='marketfeed-digest-duplicate-v2-structure'
    if policy.get('name') not in ('marketfeed-digest-duplicate-v2-structure','rapidfuzz80-2h-current-v1'):
        raise ValueError('Unsupported accepted message policy')
    expected={**load_duplicate_settings(),'scorer':'rapidfuzz.token_set_ratio','partition':'channel_id',
              'guards':'refined','plural_normalization':True,
              'anchors':'retained_digest_eligible_only' if combined else 'retained_only'}
    if any(policy.get(k)!=v for k,v in expected.items()):raise ValueError('Filter settings changed; reconciliation required')
    current=fingerprints()
    names=current if combined else ('overlap_dedup_v13.py','noun_plurals_v1.py','dedup_plural_lexicon_v1.json')
    if any(policy['source_sha256'].get(name)!=current[name]for name in names):
        raise ValueError('Filter code/resources changed; reconciliation required')
    if combined:
        rules=load_rules()
        if channel_id!=-1001263412188 or policy.get('digest_filter')!='marketfeed-digest-v2-structure' or policy.get('digest_settings')!=rules.document or policy.get('digest_settings_sha256')!=rules.sha256:
            raise ValueError('Digest settings/source changed; reconciliation required')
    elif policy.get('digest_filter')!='not_applied':raise ValueError('Unexpected channel digest policy')
    if c.execute('SELECT 1 FROM duplicate_filter_downloads WHERE channel_id=? LIMIT 1',(channel_id,)).fetchone():
        raise ValueError('Source download incomplete')
    if c.execute('SELECT 1 FROM messages m LEFT JOIN message_filters_current f USING(channel_id,message_id) '
        'WHERE m.channel_id=? AND m.message_datetime>=? AND m.message_datetime<=? AND '
        '(f.message_id IS NULL OR f.input_datetime!=m.message_datetime OR f.policy_hash!=? OR f.build_id!=?) LIMIT 1',
        (channel_id,low,high,state['policy_hash'],state['build_id'])).fetchone():
        raise ValueError('Message filtering pending')
    return {'policy_hash':state['policy_hash'],'build_id':state['build_id']}


def load_messages(database, *, channel_id, source_name, start, end_exclusive, selected=None):
    """Return {messages, excluded, provenance} from one read-only SQL transaction.

    UTC scope is [start, end_exclusive). Optional selected records retain their
    original fields/order and must provide source_id/message_id and original text.
    Missing, edited, out-of-range or unfiltered selections fail closed. All other
    channels/assets use their own accepted channel policy, never Gold defaults.
    """
    begin, finish = _instant(start), _instant(end_exclusive)
    if begin >= finish or type(channel_id) is not int or not source_name:
        raise ValueError('Require channel/source and a nonempty UTC date range')
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', source_name):
        raise ValueError('Require an exact source key')
    requested = None
    if selected is not None:
        requested = {}
        for record in selected:
            ident = _id(record.get('source_id', record.get('message_id')), source_name, channel_id)
            if ident in requested or not isinstance(record.get('text'), str):
                raise ValueError('Selected records require unique IDs and complete original text')
            requested[ident] = dict(record)
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro', uri=True)) as c:
        c.row_factory = sqlite3.Row
        c.execute('BEGIN')
        # Coarse day bounds cover all timestamp encodings/offsets; exact UTC
        # membership and text hashes are checked below before anything is returned.
        low = (begin.date()-timedelta(days=1)).isoformat()
        high = (finish.date()+timedelta(days=2)).isoformat()
        identity = _ready(c, channel_id, low, high)
        if c.execute('SELECT 1 FROM duplicate_filter_pending WHERE channel_id=? LIMIT 1', (channel_id,)).fetchone():
            raise ValueError('Message filtering pending; finish the download/filter queue first')
        state = c.execute('SELECT policy_json FROM message_duplicate_filter_state WHERE channel_id=?', (channel_id,)).fetchone()
        sql = ('SELECT m.message_id,m.message_datetime,m.message,f.* FROM messages m '
               'JOIN message_filters_current f USING(channel_id,message_id) WHERE m.channel_id=? ')
        if requested is None:
            raw = c.execute(sql+'AND m.message_datetime>=? AND m.message_datetime<? ORDER BY m.message_datetime,m.message_id', (channel_id,low,high)).fetchall()
        else:
            raw = []
            ids = list(requested)
            for offset in range(0,len(ids),500):
                part = ids[offset:offset+500]
                raw.extend(c.execute(sql+'AND m.message_id IN ('+','.join('?' for _ in part)+')', [channel_id,*part]).fetchall())
            by_id = {r['message_id']:r for r in raw}
            if set(by_id)!=set(requested):
                raise ValueError('Selected message missing from archive or accepted filter table')
            raw = [by_id[ident] for ident in requested]
        messages, excluded, audit = [], [], []
        for r in raw:
            stamp = _instant(r['message_datetime'])
            if not begin <= stamp < finish:
                if requested is not None:
                    raise ValueError('Selected message outside requested publication window')
                continue
            text_hash = _sha(r['message'].encode('utf8'))
            if (r['input_hash']!=text_hash or r['input_datetime']!=r['message_datetime'] or
                    any(r[k]!=identity[k] for k in ('policy_hash','build_id'))):
                raise ValueError('Stale message/filter identity; reconcile filtering before preparation')
            original = requested[r['message_id']] if requested is not None else None
            if original is not None:
                if original['text']!=r['message'] or original.get('source_text_sha256',text_hash)!=text_hash:
                    raise ValueError('Selected original text differs from current archive')
                for key in ('publication_time','ts'):
                    if key in original and _instant(original[key])!=stamp:
                        raise ValueError('Selected publication time differs from archive')
            record = dict(original) if original is not None else {
                'source_id':f"{source_name}:{r['message_id']}", 'publication_time':r['message_datetime'],
                'text':r['message'], 'source_text_sha256':text_hash,
                'permalink':f"https://t.me/{source_name}/{r['message_id']}"}
            detail = {k:r[k] for k in ('message_id','digest_decision','digest_reason','duplicate_decision','duplicate_reason','duplicate_of_message_id','similarity','gap_seconds')}
            detail.update(source_text_sha256=text_hash,publication_time=r['message_datetime'],skip_processing=bool(r['skip_processing']))
            audit.append(detail)
            if r['skip_processing']:
                excluded.append({'source':record,'filter':detail})
            else:
                messages.append(record)
        provenance = {'loader_version':VERSION,'loader_sha256':_sha(Path(__file__).read_bytes()),
            'channel_id':channel_id,'source_name':source_name,'start_utc':begin.isoformat(),
            'end_exclusive_utc':finish.isoformat(),'selected_input':requested is not None,
            **identity,'policy':json.loads(state['policy_json']),
            'counts':{'input':len(audit),'eligible':len(messages),'excluded':len(excluded)},
            'messages':audit}
        provenance['inventory_sha256'] = _sha(json.dumps(audit,sort_keys=True,separators=(',',':')).encode())
    return {'messages':messages,'excluded':excluded,'provenance':provenance}

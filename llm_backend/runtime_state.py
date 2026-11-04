"""Explicit offline reconciliation of legacy API-key pacing state, never inference."""
import copy
import hashlib
import json
from pathlib import Path

from .files import now, save, digest
from .rate_limit import api_key_rate_directory


def reconcile_states(states):
    """Preserve maxima/blocks; no successful old run can clear another stop."""
    states=list(states)
    for state in states:
        for key in ('lastStartMs','blockedUntilMs','lastRateLimitMs','cleanSuccesses','transportFailures'):
            value=state.get(key)
            if value is not None and (type(value) is not int or value<0):
                raise ValueError('Invalid legacy rate-controller state')
        if not isinstance(state.get('degraded',False),bool):raise ValueError('Invalid degraded flag')
        fatal=state.get('fatal')
        if fatal is not None and (not isinstance(fatal,dict) or type(fatal.get('atMs')) is not int):
            raise ValueError('Unvalidated legacy stop; preserve and review before migration')
    def maximum(key,default=None):
        return max((s[key] for s in states if s.get(key) is not None),default=default)
    stops=[s['fatal'] for s in states if s.get('fatal')]
    return {'lastStartMs':maximum('lastStartMs'),'blockedUntilMs':maximum('blockedUntilMs',0),
            'lastRateLimitMs':maximum('lastRateLimitMs'),
            'degraded':any(s.get('degraded',False) for s in states),
            'cleanSuccesses':min((s.get('cleanSuccesses',0) for s in states),default=0),
            'fatal':copy.deepcopy(max(stops,key=lambda s:s['atMs'])) if stops else None,
            'transportFailures':maximum('transportFailures',0)}


def reconcile_key(backend,key_file,sources):
    """Call explicitly with audited key/source association. Original files stay intact.

    All source and destination locks are acquired before reading state. Migration
    is idempotent and cannot replace newer live state or reset a blocked account.
    """
    secret=Path(key_file).read_text(encoding='utf-8-sig').strip()
    directory=api_key_rate_directory(backend,secret)
    sources=sorted({Path(source).resolve() for source in sources},key=str)
    target=directory/'state.json'
    if any(source==target for source in sources):raise ValueError('Source must be legacy state')
    migration=digest({'backend':backend,'sources':[str(p) for p in sources]})
    archive=directory/'migrations'/migration
    locks=[]
    directory.mkdir(parents=True,exist_ok=True)
    try:
        for parent in sorted({directory,*[p.parent for p in sources]},key=str):
            lock=parent/'state.lock'
            lock.mkdir()  # Fail closed if a controller is updating state.
            locks.append(lock)
        if (archive/'complete.json').exists():
            previous=json.loads((archive/'complete.json').read_text(encoding='utf-8'))
            for record in previous['sources']:
                if hashlib.sha256(Path(record['source']).read_bytes()).hexdigest()!=record['sha256']:
                    raise ValueError('Legacy state changed after reconciliation; review old workers before remigration')
            return previous
        records=[];states=[]
        for index,source in enumerate(sources):
            content=source.read_bytes()
            state=json.loads(content)
            states.append(state)
            records.append({'source':str(source),'sha256':hashlib.sha256(content).hexdigest(),
                            'snapshot':f'{index}.json','fatal':state.get('fatal')})
        if target.exists():states.append(json.loads(target.read_text(encoding='utf-8')))
        merged=reconcile_states(states)
        archive.mkdir(parents=True,exist_ok=True)
        for record,source in zip(records,sources):
            snapshot=archive/record['snapshot']
            if snapshot.exists() and hashlib.sha256(snapshot.read_bytes()).hexdigest()!=record['sha256']:
                raise ValueError('Migration interrupted and legacy state changed; manual review required')
            snapshot.write_bytes(source.read_bytes())
        manifest={'backend':backend,'target':str(target),'sources':records,
                  'merged_state':merged,'reconciled_at_utc':now(),'inference_calls':0}
        save(archive/'manifest.json',manifest)
        save(target,merged)
        save(archive/'complete.json',manifest)
        return manifest
    finally:
        for lock in reversed(locks):lock.rmdir()

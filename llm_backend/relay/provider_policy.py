"""Finite provider-policy resolution and audited, stopped-service state migration."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from llm_backend.files import now
from twits_mcp.workflow_settings import promotion_lock

ROOT=Path(__file__).resolve().parents[2]
FIELDS={'startConcurrency','maxConcurrency','normalIntervalMs'}

def identity(policy):
    return hashlib.sha256(json.dumps(policy,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def resolve(root,backend,*,document=None):
    root=Path(root)
    selector=json.loads((root/'config/relay.json').read_bytes())
    if document is None:document=json.loads((root/selector.get('provider_policies','config/relay_provider_policies.json')).read_bytes())
    schemas={'relay-provider-policies-v1':{'zcode_cli','claude_cli'},'relay-provider-policies-v2':{'zcode_cli','claude_cli','openrouter'},'relay-provider-policies-v3':{'zcode_cli','claude_cli','openrouter'},
             'relay-provider-policies-v4':{'zcode_cli','claude_cli','codex_cli','openrouter'},
             'relay-provider-policies-v5':{'zcode_cli','claude_cli','codex_cli','openrouter'}}
    if (set(document)!={'schema','providers'} or document.get('schema')not in schemas or
        set(document['providers'])!=schemas[document['schema']]):
        raise ValueError('Explicit provider profiles required for the selected schema')
    for name,p in document['providers'].items():
        schema=document['schema']
        ceiling=20 if (schema=='relay-provider-policies-v5' and name!='zcode_cli' or
                       name=='openrouter' and schema in ('relay-provider-policies-v3','relay-provider-policies-v4')) else 10
        if (set(p)!=FIELDS or any(type(p[k])is not int or p[k]<1 for k in FIELDS) or
            p['startConcurrency']>p['maxConcurrency'] or p['maxConcurrency']>ceiling):
            raise ValueError('Invalid provider admission policy: '+name)
    if backend not in document['providers']:raise ValueError('Unknown Relay provider')
    return {**json.loads((root/selector['policy']).read_bytes()),**document['providers'][backend]}

def migrate(backend,expected_sha256,reason,*,root=ROOT,profile_file=None,start_at_initial=False,preflight_only=False):
    """Only explicitly migrate drained provider gates. Never touches workflows."""
    root=Path(root)
    if type(start_at_initial)is not bool:raise ValueError('Explicit boolean capacity rebaseline required')
    if not reason.strip():raise ValueError('Migration reason required')
    with promotion_lock(root):
        selector=json.loads((root/'config/relay.json').read_bytes())
        profile=root/(profile_file or selector.get('provider_policies','config/relay_provider_policies.json'))
        if not profile.resolve().is_relative_to((root/'config').resolve()):raise ValueError('Provider profile must be in project config')
        raw=profile.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=expected_sha256:raise ValueError('Provider profiles changed')
        policy=resolve(root,backend,document=json.loads(raw))
        selector=json.loads((root/'config/relay.json').read_bytes())
        runtime=root/selector['runtime']
        if (runtime/'endpoint.json').exists():raise ValueError('Manually drain/stop Relay before migration')
        gate_root=root/'llm_backend/runtime'/backend/('credentials'if backend in('zcode_cli','openrouter')else'accounts')
        files=sorted(p/'task_scheduler.sqlite3'for p in gate_root.iterdir()if re.fullmatch('[a-f0-9]{64}',p.name))if gate_root.exists()else[]
        files=[p for p in files if p.is_file()]
        # Preflight every gate before committing any gate; never reap active leases here.
        for path in files:
            if not path.resolve().is_relative_to(gate_root.resolve()):raise ValueError('Noncanonical provider gate')
            with sqlite3.connect(path)as db:
                row=db.execute('SELECT value FROM state WHERE id=1').fetchone()
                if not row:continue
                state=json.loads(row[0]);s=state['taskSchedulerV1']
                if any(l.get('active')for l in s['leases'].values()):raise ValueError('Provider has active leases; migration refused')
                if identity(s['policy'])!=s['policyId']:raise ValueError('Stored provider policy hash mismatch')
                if {k:v for k,v in s['policy'].items()if k not in FIELDS}!={k:v for k,v in policy.items()if k not in FIELDS}:
                    raise ValueError('Migration supports only the three provider settings')
        if preflight_only:return dict(status='verified',backend=backend,gates=len(files))
        runtime.mkdir(parents=True,exist_ok=True)
        journal=runtime/'provider_policy_migrations.jsonl'
        migrated=0
        for path in files:
            with sqlite3.connect(path)as db:
                db.execute('BEGIN IMMEDIATE')
                row=db.execute('SELECT value FROM state WHERE id=1').fetchone()
                if not row:continue
                state=json.loads(row[0]);s=state['taskSchedulerV1']
                if any(l.get('active')for l in s['leases'].values()):raise ValueError('Provider became active; migration refused')
                if s['policyId']==identity(policy):continue
                event=dict(at_utc=now(),backend=backend,gate=path.parent.name,reason=reason,
                    previous_policy=s['policy'],new_policy=policy,previous_policy_id=s['policyId'],
                    new_policy_id=identity(policy),previous_current=s['current'],
                    new_current=policy['startConcurrency']if start_at_initial else min(s['current'],policy['maxConcurrency']),
                    start_at_initial=start_at_initial)
                with journal.open('a',encoding='utf8')as stream:stream.write(json.dumps(dict(event,event='migration_intent'))+'\n')
                s.update(policy=policy,policyId=identity(policy),current=event['new_current'])
                s['events'].append(dict(event,event='provider_policy_migration'))
                db.execute('UPDATE state SET value=? WHERE id=1',(json.dumps(state),))
            with journal.open('a',encoding='utf8')as stream:stream.write(json.dumps(dict(event,event='migration_applied'))+'\n')
            migrated+=1
        return dict(status='migrated',backend=backend,gates=migrated)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend',required=True,choices=['zcode_cli','claude_cli','codex_cli','openrouter'])
    parser.add_argument('--expected-sha256',required=True)
    parser.add_argument('--reason',required=True)
    args=parser.parse_args()
    print(json.dumps(migrate(args.backend,args.expected_sha256,args.reason)))

if __name__=='__main__':main()

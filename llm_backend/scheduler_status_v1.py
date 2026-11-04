"""Read a saved scheduler/workflow status snapshot; no keys, inference or service calls."""
from collections import Counter
import json
from pathlib import Path

def status(run):
    data=json.loads((Path(run)/'task_status.json').read_bytes());s=data['global_scheduler']
    return dict(recorded_at_utc=data['at_utc'],sources=data['counts'],workflow=data['workflow'],
        local_recovery=data['local_recovery'],deferred_tasks=data.get('deferred_tasks',0),
        api_executors=data['api_executors'],shared_capacity=s.get('current'),shared_cap=s.get('maximum'),
        actual_lease_phases=dict(Counter(l['phase']for l in s['leases'])),
        shared_queued_tasks=len([t for t in s['tasks']if t['status']=='queued']),
        server_cooldown_until_ms=s.get('blockedUntil'),protected_stop=s.get('protectedStop'),
        validated_seed=data['validated_seed'],note='Saved snapshot; verify process ownership separately for liveness.')

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--run',required=True,type=Path);a=p.parse_args()
    print(json.dumps(status(a.run),indent=2))

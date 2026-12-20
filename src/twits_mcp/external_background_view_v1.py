"""Small deterministic view of an accepted Background; full audit stays in MCP."""
from pathlib import Path
from . import external_jobs as jobs


def view(request_id, *, registry=jobs.REGISTRY, project=jobs.PROJECT):
    job=jobs.inspect_job(request_id,registry=registry,project=project,operation='outputs')['result']
    if job['workflow']!='asset_background' or not job['computation_complete']:
        raise ValueError('A complete accepted Background is required')
    artifacts=[a for a in job['outputs'] if a['kind']=='accepted_background']
    if len(artifacts)!=1:raise ValueError('Exact accepted Background artifact required')
    artifact=artifacts[0]
    from worldview_create.background_inputs import read_snapshot
    path=Path(artifact['path']).resolve()
    descriptor,summary,rows=read_snapshot(dict(path=path.relative_to(Path(project).resolve()).as_posix(),sha256=artifact['sha256']),project=project)
    small={k:descriptor[k] for k in ('schema','status','published','revision','instrument','channel','channel_id','scope','available_at_utc','summary','decisions') if k in descriptor}
    provenance=descriptor.get('message_filter') or {}
    small['message_filter']={k:provenance[k] for k in ('loader_version','loader_sha256','policy_hash','build_id','counts','inventory_sha256') if k in provenance}
    if descriptor.get('lineage'):
        small['lineage']={k:v for k,v in descriptor['lineage'].items() if k in ('parent_run','parent_protocol_sha256','original_summary','original_decisions','original_pending','action','plan')}
    result=dict(view_version='external-background-view-v1',request_id=request_id,request_sha256=job['request_sha256'],
        source_artifact=artifact,descriptor=small,view_sha256=jobs.identity(small),candidate_count=summary['candidate_count'],
        accepted_count=len(rows),actual_available_at_utc=artifact['available_at_utc'],
        verification='MCP accepted snapshot verifier; deterministic view, not a replacement artifact identity')
    if len(__import__('json').dumps(result,ensure_ascii=False).encode())>65536:raise ValueError('Compact Background view exceeds64KiB')
    return jobs.envelope('background_view',result)

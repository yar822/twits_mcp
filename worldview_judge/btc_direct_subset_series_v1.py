"""Frozen direct-fallback BTC subset preparation and finite sequential processing."""
import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from twits_mcp import workflow_settings as settings
from worldview_judge import job
from worldview_judge.btc_v2_series_preparation_v1 import (
    archive_incomplete_download_preparation, prepare_binding, verify_segment, write, write_lines,
)
from worldview_judge.unattended_state_v2 import run_lock

PROJECT = job.PROJECT
VERSION = 'btc-direct-fallback-series-v1'
PARENT = PROJECT/'worldview_judge/results/btc/btc_judge_v1_worldv2_dated_series_20261206_v1'
EXPECTED = 6642
WORKFLOW = 'worldview_judging'


def read(path):
    return json.loads(Path(path).read_bytes())


def rows(path):
    return [json.loads(line) for line in Path(path).read_bytes().splitlines() if line.strip()]


def direct_subset(decisions, originals):
    selected = {r['source_id'] for r in decisions if r['direct_asset_match'] is True}
    result = [r for r in originals if r['source_id'] in selected]
    if len(result) != len(selected) or len({r['source_id'] for r in result}) != len(result):
        raise ValueError('Direct-only selection does not resolve uniquely to saved originals')
    return result


def compare_context(parent, child):
    p, c = job.frozen_protocol(parent), job.frozen_protocol(child)
    for key in ('worldview_sha256', 'normalizer_id', 'workflow_version', 'validator_version'):
        if p[key] != c[key]:
            raise ValueError('Subset changed its frozen parent binding: '+key)
    for week, context in c['weekly_context']['weeks'].items():
        previous = p['weekly_context']['weeks'][week]
        if job.sha(parent/previous['prefix']) != job.sha(child/context['prefix']):
            raise ValueError('Weekly prefix changed from the saved parent')


EXPORT_BOOTSTRAP = '''import hashlib,json,sys
from pathlib import Path
run,output=map(lambda p:Path(p).resolve(),sys.argv[1:3])
p=json.loads((run/'protocol.json').read_bytes())
assert hashlib.sha256((run/'protocol.json').read_bytes()).hexdigest()==(run/'protocol.sha256').read_text().strip()
for name,digest in p['frozen_files'].items():
    target=(run/name).resolve()
    assert target.is_relative_to(run) and hashlib.sha256(target.read_bytes()).hexdigest()==digest
sys.path.insert(0,str(run/'runtime'))
from worldview_judge.btc_dataset_v1 import build
manifest=build(run,output)
(run/'dataset_export.json').write_text(json.dumps(manifest,indent=2)+'\\n',encoding='utf-8')
print(json.dumps(dict(status='exported',judged=manifest['judged'],pending=manifest['technical_pending'])))
'''

CONTROLLER_BOOTSTRAP = '''import hashlib,importlib.util,json,sys
from pathlib import Path
root=Path(sys.argv[1]).resolve()
seal=json.loads((root/'controller_manifest.json').read_bytes())
for name,digest in seal['files'].items():
    target=(root/name).resolve()
    assert target.is_relative_to(root) and hashlib.sha256(target.read_bytes()).hexdigest()==digest
sys.path.insert(0,seal['project'])
spec=importlib.util.spec_from_file_location('worldview_judge._frozen_direct_series',root/'controller.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
module.execute(root)
'''


def prepare(root):
    active = settings.load_active()
    baseline = deepcopy(active['instruments']['btc']['workflows'][WORKFLOW])
    if (baseline['version'], baseline['defaults']['model'], baseline['defaults']['reasoning'],
            baseline['defaults']['batch_size']) != ('light-worldview-judge-btc-v1.0','GLM-5.3','low',20):
        raise ValueError('Unexpected current BTC Judge/model/batch settings')
    parent = read(PARENT/'plan.json')
    if parent['source']['source'] != 'marketfeed' or parent['source']['channel_id'] != -1001263412188:
        raise ValueError('Direct subset requires MarketFeed only')
    if (root/'preparation_progress.json').exists():
        plan = read(root/'preparation_progress.json')
        if plan['baseline_workflow'] != baseline or plan['parent_plan_sha256'] != job.sha(PARENT/'plan.json'):
            raise ValueError('Preparation configuration changed; preserve this container')
    else:
        plan = dict(version=VERSION, created_at_utc=settings.now(), project=str(PROJECT),
            selection='Only frozen parent decisions with direct_asset_match=true; topic-only sources excluded.',
            parent=str(PARENT), parent_plan_sha256=job.sha(PARENT/'plan.json'),
            start_utc=parent['start_utc'], end_exclusive_utc=parent['end_exclusive_utc'],
            baseline_workflow=baseline, planned_backend='GLM-5.3 Low via Relay', batch_size=20,
            publication_authorized=False, segments=[])
        write(root/'preparation_progress.json',plan)
    expected_ids = set()
    for original in parent['segments']:
        source = PROJECT/original['folder']
        job.frozen_protocol(source/'run')
        for name,digest in original['artifacts'].items():
            if job.sha(source/name) != digest:
                raise ValueError('Parent preparation artifact changed: '+name)
        selection = read(source/'selection.json')
        chosen = direct_subset(selection['decisions'],rows(source/'sources.jsonl'))
        ids = {r['source_id'] for r in chosen}
        if expected_ids & ids:
            raise ValueError('Duplicate direct message across worldview segments')
        expected_ids.update(ids)
        if any(s['cutoff']==original['cutoff'] for s in plan['segments']):
            continue
        folder = root/original['cutoff'];folder.mkdir(exist_ok=True)
        write_lines(folder/'sources.jsonl',chosen)
        decisions = [r for r in selection['decisions'] if r['source_id'] in ids]
        write(folder/'selection.json',dict(parent_selection_sha256=job.sha(source/'selection.json'),
            predicate='direct_asset_match is true', source='marketfeed', channel_id=-1001263412188,
            selected=len(chosen), selected_ids=sorted(ids), decisions=decisions))
        world_path = PROJECT/'worldview_create/results'/original['worldview_id']/'worldview.json'
        segment = {k:original[k] for k in ('cutoff','start','end','worldview_id','worldview_sha256')}
        if not (folder/'run/protocol.json').exists():
            if (folder/'run').exists():
                archive_incomplete_download_preparation(folder)
            for attempt in range(3):
                try:
                    prepare_binding(folder,segment,world_path,read(world_path),baseline)
                    break
                except subprocess.CalledProcessError:
                    if attempt==2:
                        raise
                    archive_incomplete_download_preparation(folder)
        report = verify_segment(folder,segment)
        if set(report.pop('selected_ids')) != ids or report['selected'] != len(chosen):
            raise ValueError('Frozen subset differs from the authorized direct-only IDs')
        compare_context(source/'run',folder/'run')
        actual = rows(folder/'run/inputs/sources.jsonl')
        if [(r['source_id'],r['text']) for r in actual] != [(r['source_id'],r['text']) for r in chosen]:
            raise ValueError('Subset original evidence changed')
        segment.update(folder=folder.relative_to(PROJECT).as_posix(), selected=len(chosen),
            parent_folder=original['folder'], protocol_sha256=job.sha(folder/'run/protocol.json'),
            verification=report, selection_sha256=job.sha(folder/'selection.json'))
        plan['segments'].append(segment)
        write(root/'preparation_progress.json',plan)
        print(json.dumps(dict(cutoff=segment['cutoff'],selected=len(chosen),status='prepared',new_model_calls=0)),flush=True)
    if len(expected_ids)!=EXPECTED or sum(s['selected'] for s in plan['segments'])!=EXPECTED:
        raise ValueError('Expected exactly 6,642 authorized direct-fallback messages')
    if settings.load_active()['instruments']['btc']['workflows'][WORKFLOW] != baseline:
        raise ValueError('Standing BTC workflow was not restored')
    plan.update(selected=EXPECTED,initial_batches=sum(s['verification']['initial_batches'] for s in plan['segments']),
        weekly_prefixes=sum(s['verification']['weekly_prefixes'] for s in plan['segments']),
        status='prepared_direct_only',all_weekly_prefixes_equal_parent=True,new_model_calls=0)
    write(root/'plan.json',plan)
    (root/'controller.py').write_bytes(Path(__file__).read_bytes())
    (root/'export_bootstrap.py').write_text(EXPORT_BOOTSTRAP,encoding='utf-8')
    (root/'controller_bootstrap.py').write_text(CONTROLLER_BOOTSTRAP,encoding='utf-8')
    seal = dict(project=str(PROJECT),files={name:job.sha(root/name) for name in
        ('controller.py','export_bootstrap.py','controller_bootstrap.py','plan.json')})
    write(root/'controller_manifest.json',seal)
    print(json.dumps(dict(status=plan['status'],selected=EXPECTED,initial_batches=plan['initial_batches'],
        weekly_prefixes=plan['weekly_prefixes'],new_model_calls=0)),flush=True)
    return plan


def verify_export(output,run):
    manifest = read(output/'manifest.json')
    if manifest['protocol_sha256']!=job.sha(run/'protocol.json') or Path(manifest['source_run'])!=run:
        raise ValueError('Local export belongs to another frozen run')
    for name,digest in manifest['files'].items():
        if job.sha(output/name)!=digest:
            raise ValueError('Local export file changed')
    return manifest


def aggregate(root,plan):
    records={name:[] for name in ('judgments.jsonl','policy_exclusions.jsonl','pending.jsonl','provenance.jsonl')}
    sources=set();segments=[]
    for segment in plan['segments']:
        run=PROJECT/segment['folder']/'run'
        output=root/'exports'/('btc_direct_v2_'+segment['cutoff'].replace('-',''))
        manifest=verify_export(output,run)
        for name in records:
            new=rows(output/name)
            if name=='provenance.jsonl':
                for row in new:
                    if row['source_id'] in sources:
                        raise ValueError('Duplicate source in combined export')
                    sources.add(row['source_id'])
                    row.update(worldview_id=segment['worldview_id'],worldview_sha256=segment['worldview_sha256'],
                        worldview_cutoff_exclusive_utc=segment['start'],source_run=str(run))
            records[name].extend(new)
        segments.append(dict(cutoff=segment['cutoff'],selected=segment['selected'],
            manifest_path=str(output/'manifest.json'),manifest_sha256=job.sha(output/'manifest.json')))
    if len(sources)!=EXPECTED or sum(len(records[n]) for n in ('judgments.jsonl','policy_exclusions.jsonl','pending.jsonl'))!=EXPECTED:
        raise ValueError('Combined pool does not account for all direct-only inputs')
    expected_ids = {row['source_id'] for segment in plan['segments']
                    for row in rows(PROJECT/segment['folder']/'sources.jsonl')}
    if sources != expected_ids:
        raise ValueError('Combined provenance differs from the authorized selected IDs')
    output=root/'aggregate_dataset'
    if output.exists():
        raise ValueError('Preserve the existing immutable aggregate export')
    manifest=dict(version=VERSION,status='completed',asset='btc',source='marketfeed',requested=EXPECTED,
        judged=len(records['judgments.jsonl']),policy_exclusions=len(records['policy_exclusions.jsonl']),
        technical_pending=len(records['pending.jsonl']),strengths=dict(Counter(r['strength'] or 'ungraded' for r in records['judgments.jsonl'])),
        start_utc=plan['start_utc'],end_exclusive_utc=plan['end_exclusive_utc'],segments=segments,
        published=False)
    with TemporaryDirectory(dir=root,prefix='aggregate-stage-') as temporary:
        stage=Path(temporary)/'dataset';stage.mkdir()
        for name,values in records.items():
            write_lines(stage/name,values)
        manifest['files']={name:job.sha(stage/name) for name in records}
        write(stage/'manifest.json',manifest)
        stage.rename(output)
    write(root/'completion.json',dict(manifest_path=str(output/'manifest.json'),manifest_sha256=job.sha(output/'manifest.json'),**manifest))
    return manifest


def execute(root):
    with run_lock(root):
        seal=read(root/'controller_manifest.json')
        for name,digest in seal['files'].items():
            if job.sha(root/name)!=digest:
                raise ValueError('Frozen controller/plan hash mismatch')
        plan=read(root/'plan.json')
        if plan['selected']!=EXPECTED:
            raise ValueError('Unauthorized cohort size')
        if (root/'completion.json').exists():
            completion=read(root/'completion.json')
            if completion['manifest_sha256']!=job.sha(root/'aggregate_dataset/manifest.json'):
                raise ValueError('Existing completed export changed')
            for name,digest in completion['files'].items():
                if job.sha(root/'aggregate_dataset'/name)!=digest:
                    raise ValueError('Existing completed output changed')
            return
        write(root/'execution_state.json',dict(status='running',started_at_utc=settings.now(),selected=EXPECTED))
        try:
            for segment in plan['segments']:
                if (root/'stop_after_active.json').exists():
                    write(root/'execution_state.json',dict(status='stopped_after_active',at_utc=settings.now()))
                    return
                run=PROJECT/segment['folder']/'run'
                output=root/'exports'/('btc_direct_v2_'+segment['cutoff'].replace('-',''))
                if output.exists():
                    verify_export(output,run)
                    continue
                if job.sha(run/'protocol.json')!=segment['protocol_sha256']:
                    raise ValueError('Prepared segment binding changed')
                state=dict(status='running',cutoff=segment['cutoff'],at_utc=settings.now(),selected=EXPECTED)
                write(root/'execution_state.json',state)
                code=subprocess.run([sys.executable,'-m','worldview_judge.job','resume','--run',str(run)],cwd=PROJECT).returncode
                if code not in (0,2) or read(run/'summary.json')['status']!='completed':
                    raise RuntimeError(f'Segment {segment["cutoff"]} stopped; preserve checkpoint and delivery evidence (exit {code})')
                from llm_backend.python_runtime import executable_for_run
                subprocess.run([executable_for_run(run),'-I',str(root/'export_bootstrap.py'),str(run),str(output)],check=True,cwd=PROJECT)
                verify_export(output,run)
            manifest=aggregate(root,plan)
            write(root/'execution_state.json',dict(status='completed',at_utc=settings.now(),**{k:manifest[k] for k in ('requested','judged','policy_exclusions','technical_pending','strengths')}))
        except BaseException as exc:
            write(root/'execution_state.json',dict(status='stopped_for_review',at_utc=settings.now(),
                error_type=type(exc).__name__,reason=str(exc)[:240]))
            raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    args=parser.parse_args()
    root=args.root.resolve()
    if not root.is_relative_to(PROJECT/'worldview_judge/results/btc'):
        raise ValueError('Use the canonical BTC run directory')
    root.mkdir(parents=True,exist_ok=True)
    with run_lock(root):
        prepare(root)


if __name__=='__main__':
    main()

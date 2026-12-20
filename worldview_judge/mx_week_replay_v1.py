"""Replay selected prior-week MX cohorts with their original worldview bindings."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys

from twits_mcp import workflow_settings as settings
from . import job
from .btc_weekly_context_v1_1 import bounds
from .mx_series_v1 import WORKFLOW, bind_and_prepare, read, write
from .unattended_state_v2 import run_lock
from .weekly_context_v1 import instant


def jsonl(path):
    with path.open(encoding='utf-8') as stream:
        return [json.loads(line) for line in stream if line.strip()]


def prepare(root, series, weeks):
    baseline = settings.load_active()['instruments']['mx']['workflows'][WORKFLOW]
    defaults = baseline['defaults']
    if (baseline['version'], defaults['model'], defaults['reasoning'], defaults['batch_size']) != (
            'light-worldview-judge-mx-v1.4', 'GLM-5.3', 'low', 20):
        raise ValueError('Expected MX Judge v1.4 with GLM-5.3 Low and batch 20')
    series_plan = read(series/'plan.json')['segments']
    plan = []
    for week in weeks:
        _, start, end = bounds(week)
        if datetime.fromisoformat(week).date().isoformat() != week:
            raise ValueError('Use a Monday date in YYYY-MM-DD format')
        matching = [v for v in series_plan if instant(v['start']) <= start < end <= instant(v['end'])]
        if len(matching) != 1:
            raise ValueError(f'{week} requires one original series segment with full coverage')
        anchor = matching[0]
        parent = Path(anchor['run'])
        protocol = job.frozen_protocol(parent)
        if protocol['worldview_sha256'] != anchor['worldview_sha256']:
            raise ValueError('Original worldview binding changed')
        old_inputs = jsonl(parent/'inputs/sources.jsonl')
        selected = [r for r in old_inputs if start <= instant(r['metadata']['publication_time']) < end]
        folder = root/f'{root.name}_{week}'
        folder.mkdir()
        with (folder/'sources.jsonl').open('w', encoding='utf-8') as output:
            for row in selected:
                metadata = dict(row['metadata'])
                metadata.pop('judge_week', None)
                metadata.pop('worldview_application', None)
                output.write(json.dumps(dict(metadata, source_id=row['source_id'], text=row['text']),
                                        ensure_ascii=False) + '\n')
        spec = dict(week=week, cutoff=anchor['cutoff'], start=start.isoformat(), end=end.isoformat(),
                    worldview_id=anchor['worldview_id'], worldview_sha256=anchor['worldview_sha256'],
                    parent_run=str(parent), parent_protocol_sha256=job.sha(parent/'protocol.json'),
                    run=str(folder/'run'), selected=len(selected),
                    selected_by_channel=dict(Counter(r['metadata']['source'] for r in selected)))
        world_path = job.PROJECT/'worldview_create/results'/anchor['worldview_id']/'worldview.json'
        if job.sha(world_path) != spec['worldview_sha256']:
            raise ValueError('Saved worldview differs from original protocol')
        bind_and_prepare(folder, spec, world_path, read(world_path), baseline)
        frozen = job.frozen_protocol(folder/'run')
        prepared = jsonl(folder/'run/inputs/sources.jsonl')
        if ({(r['source_id'], r['text']) for r in prepared} != {(r['source_id'], r['text']) for r in selected}
                or frozen['worldview_sha256'] != spec['worldview_sha256']
                or set(frozen['weekly_context']['weeks']) != {week}):
            raise ValueError('Offline preparation changed the cohort, worldview or decision week')
        spec['background_observations'] = frozen['weekly_context']['weeks'][week]['observation_count']
        plan.append(spec)
        write(root/'plan_progress.json', dict(segments=plan))
        print(json.dumps(spec, ensure_ascii=False), flush=True)
    write(root/'plan.json', dict(segments=plan))
    return plan


def execute(root, plan):
    results = {}
    for spec in plan:
        run = Path(spec['run'])
        if (root/'stop_after_active.json').exists() or (run/'stop_after_active.json').exists():
            return 4
        receipt = run/'dataset_export.json'
        if not receipt.exists():
            result = subprocess.run([sys.executable, '-m', 'worldview_judge.job', 'resume', '--run', str(run)])
            if result.returncode not in (0, 2) or not receipt.exists():
                raise RuntimeError(f'{spec["week"]} needs checkpoint review')
        export = read(receipt)
        output = Path(export['output'])
        manifest_path = output/'manifest.json'
        manifest = read(manifest_path)
        if (job.sha(manifest_path) != export['manifest_sha256']
                or manifest['protocol_sha256'] != job.sha(run/'protocol.json')
                or any(job.sha(output/name) != digest for name, digest in manifest['files'].items())):
            raise ValueError(f'{spec["week"]} output integrity check failed')
        ids = {r['source_id'] for r in jsonl(run/'inputs/sources.jsonl')}
        parent = Path(spec['parent_run'])
        old = [r for r in jsonl(parent/'judgments.jsonl') if r['source_id'] in ids]
        results[spec['week']] = dict(selected=spec['selected'], new=manifest['strengths'],
            old=dict(Counter(r['strength'] or 'ungraded' for r in old)),
            technical_pending=manifest['technical_pending'], policy_exclusions=manifest['policy_exclusions'],
            manifest=str(manifest_path))
        write(root/'results.json', results)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('series', type=Path)
    parser.add_argument('weeks', nargs='+')
    args = parser.parse_args()
    root = args.root.resolve()
    with run_lock(root):
        frozen_plan = root/'plan.json'
        plan = read(frozen_plan)['segments'] if frozen_plan.exists() else prepare(
            root, args.series.resolve(), args.weeks)
        if [entry['week'] for entry in plan] != args.weeks:
            raise ValueError('Requested weeks differ from the frozen replay plan')
        return execute(root, plan)


if __name__ == '__main__':
    raise SystemExit(main())

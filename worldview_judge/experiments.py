"""Bindings for file-only experiments; no model requests or service management."""
import argparse
from dataclasses import asdict
from pathlib import Path

from twits_mcp import worldview_store as store
from twits_mcp import worldview_harness as h

CONTRACT = 'worldview-judge-experiment/v1'


def immutable(path, value):
    if path.exists():
        if h.digest(store.read(path)) != h.digest(value):
            raise ValueError('Frozen experiment differs; choose a new run: '+str(path))
    else:
        h.save(path, value)


def parent_reference(value, project):
    if not value:
        return None
    parts = value.split('/')
    if len(parts) != 2:
        raise ValueError('Parent run must be asset/run')
    path = Path(project)/'worldview_judge/results'/store.label(parts[0])/store.label(parts[1])/'manifest.json'
    return dict(run_id=value, manifest_file=str(path.resolve()), manifest_sha256=store.sha(path))


def prepare_cli(bundle, argv=None, *, project=None):
    """Choose an accepted worldview and freeze cached inputs before backend choice."""
    from twits_mcp.gold_story_judge import prepare, read_jsonl
    bundle = Path(bundle).resolve()
    project = Path(project) if project is not None else bundle.parents[2]
    store.verify_version('judge', bundle.name, project=project)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--headlines', type=Path, required=True)
    p.add_argument('--history', type=Path)
    p.add_argument('--profile', type=Path, default=bundle/'gold.json')
    p.add_argument('--worldview-id', required=True)
    p.add_argument('--start', required=True)
    p.add_argument('--end-exclusive', required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--timing-mode', choices=('retrospective','as_available'), default='retrospective')
    p.add_argument('--cutoff-test-override', action='store_true')
    p.add_argument('--parent-run')
    p.add_argument('--change-note', required=True)
    args = p.parse_args(argv)
    if not args.change_note.strip():
        raise ValueError('Describe the experimental change')
    if args.profile.resolve() != bundle/'gold.json':
        raise ValueError('Asset criteria are frozen in this judge bundle; create a new version to change them')
    root = args.output.resolve()
    relative = root.relative_to((Path(project)/'worldview_judge/results').resolve())
    if len(relative.parts) != 2:
        raise ValueError('Use results/asset/run_name')
    if root.exists():
        raise ValueError('Choose a new preparation directory')
    binding = store.bind_judgment(args.worldview_id, args.start, args.end_exclusive,
        mode=args.timing_mode, test_override=args.cutoff_test_override, project=project)
    _, worldview = store.get_worldview(args.worldview_id, project=project)
    if relative.parts[0] != worldview['asset']:
        raise ValueError('Result asset differs from worldview asset')
    worldview_path = Path(project)/'worldview_create/results'/args.worldview_id
    data, audit = prepare(read_jsonl(args.headlines), args.profile,
        worldview_root=worldview_path, start=args.start, end=args.end_exclusive,
        history=read_jsonl(args.history) if args.history else (), timing_mode=args.timing_mode,
        cutoff_test_override=args.cutoff_test_override)
    if not data['weeks']:
        raise ValueError('No candidate headlines; choose another period/input')
    sources = {name:dict(path=str(path.resolve()), sha256=store.sha(path))
        for name,path in [('headlines',args.headlines),('history',args.history)] if path is not None}
    parent = parent_reference(args.parent_run, project)
    h.save(root/'inputs.json', data)
    h.save(root/'prepared_inputs.json', data)
    h.rows(root/'prefilter.jsonl', audit)
    for stage in ('selection','dedup','judge'):
        (root/(stage+'_prompt.txt')).write_text(
            h.protocol_for(data).prompt(stage, data['instrument'], data['criteria'][stage]), encoding='utf8')
    record = dict(contract=CONTRACT, run_id='/'.join(relative.parts),
        judge_version=bundle.name, judge_bundle_sha256=store.sha(bundle/'version.json'),
        worldview=binding, sources=sources, prepared_inputs_sha256=store.sha(root/'prepared_inputs.json'),
        prepared_input_digest=h.digest(data), parent=parent, change_note=args.change_note.strip(),
        backend_selection='unselected_until_explicit_policy', context_storage='prepared_inputs.json and normalized inputs.json',
        created_at_utc=h.now(), published=False)
    h.save(root/'experiment.json', record)
    seal(root, bundle.name, project=project)
    print(dict(run_id=record['run_id'], status='prepared', new_model_calls=0))


def verify_prepared(root, source, *, project=None):
    root = Path(root).resolve()
    project = Path(project) if project is not None else root.parents[3]
    record = store.read(root/'experiment.json')
    if record.get('contract') != CONTRACT:
        raise ValueError('Unsupported experiment contract')
    if root != (project/'worldview_judge/results'/record['run_id']).resolve():
        raise ValueError('Experiment location differs from run identity')
    bundle = store.verify_version('judge', record['judge_version'], project=project)
    if store.sha(bundle/'version.json') != record['judge_bundle_sha256']:
        raise ValueError('Judge bundle changed')
    if store.sha(root/'prepared_inputs.json') != record['prepared_inputs_sha256']:
        raise ValueError('Prepared inputs/context changed')
    _, worldview = store.get_worldview(record['worldview']['worldview_id'], project=project)
    if worldview['worldview_sha256'] != record['worldview']['worldview_sha256']:
        raise ValueError('Worldview binding changed')
    for ref in record['sources'].values():
        if store.sha(ref['path']) != ref['sha256']:
            raise ValueError('Cached source changed')
    parent = record.get('parent')
    if parent and store.sha(parent['manifest_file']) != parent['manifest_sha256']:
        raise ValueError('Parent experiment manifest changed')
    path = root/'execution_binding.json'
    expected = store.read(path)['input_hash'] if path.exists() else record['prepared_input_digest']
    if h.digest(source) != expected:
        raise ValueError('Frozen input/context differs; choose a new run')
    return record


def bind_execution(root, data, recipe, policy):
    root = Path(root)
    record = store.read(root/'experiment.json')
    binding = dict(contract=CONTRACT, judge_version=record['judge_version'],
        judge_bundle_sha256=record['judge_bundle_sha256'], worldview=record['worldview'],
        input_hash=h.digest(data), context_hash=h.digest([
            {key:week.get(key) for key in ('id','history','messages')} for week in data['weeks']]),
        prompt_hashes=recipe['prompt_hashes'], resolved_policy=asdict(policy),
        output_limits='Per-request max_tokens is saved in request records; CLI hard cap 32768',
        review_scope=recipe['review_scope'], passes=recipe['passes'], parent=record['parent'],
        change_note=record['change_note'], automatic_publication=False)
    immutable(root/'execution_binding.json', binding)


def seal(root, version, *, project=store.PROJECT):
    root = Path(root)
    result = store.seal_run('judge', root, version, project=project)
    result['experiment'] = store.read(root/'experiment.json')
    if (root/'execution_binding.json').exists():
        result['execution_binding'] = store.read(root/'execution_binding.json')
    store.write(root/'manifest.json', result)
    return result

"""Publish the sealed full BTC Background result without inference or services."""
import argparse
from collections import Counter
from datetime import timedelta
import json
import os
from pathlib import Path
import re

from llm_backend.files import save
from worldview_create import background_publication as store
from worldview_create import evidence_selection as selection
from worldview_create.background import instant, utc
from worldview_create.background_job_universal_v14 import verify
from worldview_judge.unattended_state_v2 import run_lock
from . import workflow_settings as settings

JOURNAL = Path('_journal/BACKGROUND_PUBLICATION_CHANGELOG.jsonl')


def reference(path, project):
    return dict(path=path.relative_to(project).as_posix(), sha256=selection.sha(path))


def validate(base, *, project=store.PROJECT):
    base, project = Path(base).resolve(), Path(project).resolve()
    if not base.is_relative_to(project):
        raise ValueError('Publication source must be inside project')
    run = base / 'run'; continuation = base / 'rate_rejection_continuation_v1'
    protocol = verify(run)
    frozen = settings.verify_snapshot(run, project=project)
    settings.verify_snapshot(continuation, project=project)
    if (frozen['asset'], frozen['workflow'], protocol['api_transport']) != ('btc', 'asset_background', 'python_api'):
        raise ValueError('Frozen BTC Background run required')
    cp = settings.read(continuation / 'protocol.json')
    if (selection.sha(continuation / 'protocol.json') != (continuation / 'protocol.sha256').read_text().strip()
            or cp['parent_protocol_sha256'] != selection.sha(run / 'protocol.json')
            or cp['parent_summary_sha256'] != selection.sha(run / 'summary.json')
            or cp['sources_sha256'] != selection.sha(continuation / 'sources.jsonl')):
        raise ValueError('Continuation provenance changed')
    _, manifest, inputs, config = selection.verified(run / 'selection')
    originals = {r['source_id']: r for r in inputs['sources']}
    expected = {}
    for folder in (run, continuation):
        summary = settings.read(folder / 'summary.json')
        for name, h in summary['files'].items():
            if Path(name).name != name or selection.sha(folder / name) != h:
                raise ValueError('Parent result changed')
        for row in selection.rows(folder / 'decisions.jsonl'):
            if row['source_id'] in expected:
                raise ValueError('Continuation rejudged accepted source')
            expected[row['source_id']] = row
    if selection.rows(continuation / 'pending.jsonl'):
        raise ValueError('Incomplete continuation')
    if {r['source_id'] for r in selection.rows(run / 'pending.jsonl')} != {r['source_id'] for r in selection.rows(continuation / 'decisions.jsonl')}:
        raise ValueError('Continuation does not resolve original holds exactly')
    decisions = base / 'consolidated/decisions.jsonl'
    rows = selection.rows(decisions); completion = settings.read(base / 'completion.json')
    if (len(rows) != len(originals) or {r['source_id'] for r in rows} != set(originals)
            or len(expected) != len(originals) or any(row != expected.get(row['source_id']) for row in rows)
            or completion['technical_pending'] != 0
            or selection.sha(decisions) != completion['files']['consolidated/decisions.jsonl']):
        raise ValueError('Consolidated decisions differ from sealed completed results')
    if any(any(r[k] != originals[r['source_id']][k] for k in ('text','source_text_sha256','publication_time','permalink')) for r in rows):
        raise ValueError('Original source changed')
    counts = dict(Counter(r['decision'] for r in rows))
    if counts != completion['counts'] or completion['filtered_candidates'] != len(rows):
        raise ValueError('Completed counts mismatch')
    filters = settings.read(run / 'processing/filter_provenance.json')
    policy = filters['policy']
    # Bound current-day coverage by the latest source in the frozen inventory,
    # rather than claiming the future end of the requested calendar day.
    last = None
    with (run / 'processing/eligible_inventory.jsonl').open(encoding='utf8') as stream:
        for line in stream:
            stamp = instant(json.loads(line)['publication_time'])
            last = max(last, stamp) if last is not None else stamp
    observed = min(instant(frozen['scope']['end_exclusive_utc']), last + timedelta(microseconds=1))
    summary = dict(created_at_utc=completion['at_utc'], available_at_utc=completion['at_utc'],
        scope=frozen['scope'], pending=0, candidate_count=len(rows), counts=counts,
        prompt=completion['prompt'], asset_profile_version=completion['asset_profile'],
        rendered_prompt_sha256=manifest['scope']['prompt_sha256'],
        candidate_preparation=completion.get('candidate_preparation', 'universal-background-candidates-v1.1-selected-casepack'),
        backend=config.backend, model=config.model, reasoning=config.reasoning_effort,
        files={'decisions.jsonl':selection.sha(decisions)},
        lineage={'parent_protocol':reference(run / 'protocol.json',project),
            'continuation_protocol':reference(continuation / 'protocol.json',project),
            'completion':reference(base / 'completion.json',project),
            'reused_judgments':completion['reused_judgments'], 'newly_judged':completion['newly_judged']})
    return summary, decisions, observed, dict(loader_version=filters['loader_version'],
        policy_hash=filters['policy_hash'], build_id=filters['build_id'],
        digest_version=policy['digest_filter'], threshold_percent=round(policy['threshold']*100,8),
        window_minutes=policy['window_minutes'], counts=filters['counts'])


def publish(base, revision, *, reason, expected_index_sha256, project=store.PROJECT):
    project = Path(project).resolve(); base = Path(base).resolve()
    if not re.fullmatch(r'v4-btc-[a-z0-9-]+', revision) or not reason.strip():
        raise ValueError('BTC v4 revision and reason required')
    summary, decisions, observed, filters = validate(base, project=project)
    index_path = project / store.INDEX
    lock = index_path.parent / '.publication-lock'; lock.mkdir(exist_ok=True)
    with run_lock(lock):
        index, before = store.read_index(project)
        if before != expected_index_sha256:
            raise ValueError('Background publication index changed')
        folder = index_path.parent / revision; folder.mkdir(exist_ok=True)
        target = folder / 'publication.json'; summary_path = folder / 'summary.json'
        if summary_path.exists() and settings.read(summary_path) != summary:
            raise ValueError('Immutable BTC publication summary already differs')
        if not summary_path.exists():
            save(summary_path,summary)
        descriptor = dict(schema=store.ASSET_SCHEMA,status='complete',revision=revision,
            instrument=store.BTC_SCOPE[0],channel=store.BTC_SCOPE[1],channel_id=store.BTC_SCOPE[2],
            published_at_utc=settings.now(),scope=summary['scope'],
            observed_through_exclusive_utc=utc(observed),
            coverage_note='Frozen locally cached MarketFeed candidates; coverage stops at observed_through_exclusive_utc and the final calendar day may be partial. No claim of complete upstream collection.',
            run_id=base.name,pipeline_version='universal-background-runner-v1.4-selected-terminal-client',
            summary=reference(summary_path,project),decisions=reference(decisions,project),message_filter=filters,
            lineage=summary['lineage'])
        if target.exists():
            old = settings.read(target); descriptor['published_at_utc'] = old['published_at_utc']
            if descriptor != old:
                raise ValueError('Immutable BTC publication descriptor already differs')
        else:
            save(target,descriptor)
        selected = reference(target,project)
        store.read_snapshot(selected,project=project)
        key = 'BTCUSD/marketfeed'; publications = index.setdefault('asset_publications',{})
        previous = publications.get(key,{})
        if previous.get('v4',{}).get('snapshot') == selected and previous.get('default_version') == 'v4':
            return descriptor
        history = list(previous.get('v4',{}).get('historical_revisions',[]))
        prior = previous.get('v4',{}).get('active_revision')
        if prior and prior != revision and prior not in history:
            history.append(prior)
        publications[key] = dict(instrument=store.BTC_SCOPE[0],channel=store.BTC_SCOPE[1],channel_id=store.BTC_SCOPE[2],
            default_version='v4',v4=dict(active_revision=revision,snapshot=selected,historical_revisions=[x for x in history if x!=revision]))
        event = dict(at_utc=settings.now(),instrument='BTCUSD',channel='marketfeed',revision=revision,
            previous_revision=prior or 'v1-patterns-r4',reason=reason,prior_index_sha256=before,snapshot=selected)
        journal = project / JOURNAL; journal.parent.mkdir(exist_ok=True,parents=True)
        with journal.open('a',encoding='utf8') as stream:
            stream.write(json.dumps({**event,'status':'prepared'})+'\n');stream.flush();os.fsync(stream.fileno())
            save(index_path,index)
            stream.write(json.dumps({**event,'status':'selected','index_sha256':store.read_index(project)[1]})+'\n');stream.flush();os.fsync(stream.fileno())
    return descriptor


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True);p.add_argument('--revision',required=True)
    p.add_argument('--reason',required=True);p.add_argument('--expected-index-sha256',required=True)
    args = p.parse_args()
    print(json.dumps(publish(args.source,args.revision,reason=args.reason,expected_index_sha256=args.expected_index_sha256),indent=2))

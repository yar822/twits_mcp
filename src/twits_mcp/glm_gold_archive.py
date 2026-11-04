"""Expose the completed cached GLM Gold run as a separate immutable MCP view."""
import argparse
import copy
import json
from collections import Counter
from pathlib import Path

from . import worldview_harness as h
from .gold_story_judge import read_jsonl
from .storage import parse_utc
from .worldview_archive import jsonbytes, sha
from .worldview_v2_archive import public_utc
from . import worldview_v22_archive as grouped

VIEW = 'v2_glm53_low'
VERSION = 'gold-glm53-low-export-v1'
PROFILE = dict(view=VIEW, version=VERSION, model='GLM-5.3', backend='zcode_cli',
               source_version=VIEW, label='GLM full-v2', derive_events=False)


def validate(metadata, rows, upstream, opening, events, *, profile=None):
    profile = profile or PROFILE
    if (metadata.get('view'), metadata.get('version'), metadata.get('model'),
            metadata.get('backend'), metadata.get('reasoning_effort')) != (
            profile['view'], profile['version'], profile['model'], profile['backend'], 'low'):
        raise ValueError('Invalid GLM snapshot identity')
    # Failed judgments have no classification availability. Validate the separately
    # recorded failure time without presenting it as a model classification time.
    checked = copy.deepcopy(rows)
    for row in checked:
        if not row.get('classification_available_at_utc'):
            if not row['pending'] or row['processing_status'] != 'processing_failed':
                raise ValueError('Missing completed classification availability')
            row['classification_available_at_utc'] = row['processing_failure_available_at_utc']
        if row.get('run_version') != profile['source_version'] or row.get('reasoning_effort') != 'low':
            raise ValueError('Mixed GLM run provenance')
    return grouped.validate({**metadata, 'view':grouped.VIEW, 'version':grouped.VERSION,
                            'reconciliation':metadata.get('reconciliation') or metadata.get('novelty_reconciliation')},
                            checked, upstream, opening, events)


def publish(source, output, *, profile=None):
    profile = profile or PROFILE
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output or source in output.parents or output in source.parents:
        raise ValueError('Publish outside analysis source')
    if (output/'manifest.json').exists() and h.load(output/'manifest.json').get('version') != profile['version']:
        raise ValueError('Do not overwrite another worldview view')
    manifest, summary, execution, inputs = [h.load(source/name) for name in (
        'manifest.json','summary.json','execution.json','inputs.json')]
    hashes = h.load(source/'artifact_hashes.json')
    for name in ('judgments.jsonl','summary.json'):
        if sha((source/name).read_bytes()) != hashes[name]:
            raise ValueError('Saved GLM artifact hash mismatch')
    if (execution['status'] != 'completed_main_and_failed_only_review'
            or summary['status'] != execution['status'] or manifest['version'] != profile['source_version']
            or h.digest(inputs) != manifest['input_hash']
            or h.digest((source/'judge_prompt.txt').read_text(encoding='utf8')) != manifest['prompt_hash']):
        raise ValueError('GLM run is incomplete or frozen inputs changed')
    rows = read_jsonl(source/'judgments.jsonl')
    if dict(Counter(r['effective_classification'] for r in rows)) != summary['counts']:
        raise ValueError('Saved GLM counts mismatch')
    targets = {t['source_id']:t for t in inputs['payload']['targets']}
    if {r['id'] for r in rows} != set(targets):
        raise ValueError('Saved GLM target mismatch')
    failures = {}
    for phase in ('main','review'):
        for path in (source/'run/batches').glob('*/'+phase+'.json'):
            out = h.load(path)
            if h.digest({k:v for k,v in out.items() if k != 'outcome_hash'}) != out['outcome_hash']:
                raise ValueError('Invalid cached outcome hash')
            for alias in out['errors']:
                failures[out['task']['source_ids'][alias]] = out
    when = h.now()
    for row in rows:
        target = targets[row['id']]
        if row['text'] != target['text'] or row['publication_time'] != target['at']:
            raise ValueError('Saved source text/time differs from frozen target')
        packet = target.get('event_packet')
        members = packet['members'] if packet else [dict(id=row['id'],at=target['at'],text=target['text'])]
        if max(parse_utc(m['at']) for m in members) != parse_utc(target['at']):
            raise ValueError('Packet must match at its completion time')
        if set(row['source_ids']) != {m['id'] for m in members}:
            raise ValueError('Saved source membership mismatch')
        level = row['effective_classification']
        row.update(unit_id=row['id'], model_strength=row['strength'], materiality_strength=row['strength'],
            strength=level, classification=None if level=='pending' else level,
            classification_status='pending' if level=='pending' else 'completed',
            pending=level=='pending', pending_reasons=[row['pending_category']] if level=='pending' else [],
            channel='marketfeed', channel_id=-1001263412188, published=True,
            published_at_utc=when, actionable=None, metadata_pending_fields=[],
            judgment_unit='event_group' if packet else 'headline')
        row['source_messages'] = [dict(id=m['id'],publication_time=m['at'],text=m['text'],
            permalink='https://t.me/marketfeed/'+m['id'].split(':')[-1]) for m in members]
        row['source_headline_id'] = None if packet else members[0]['id']
        row['permalink'] = None if packet else row['source_messages'][0]['permalink']
        if not row.get('classification_available_at_utc'):
            outcome = failures[row['id']]
            row['processing_failure_available_at_utc'] = outcome['validation_available_at_utc']
            row['failed_source_task_id'] = outcome['task_hash']
        for key, default in dict(impact_kind='uncertain',direction='unclear',relation='uncertain',
                                 topic='unknown',reason=row.get('processing_error') or 'Pending').items():
            row.setdefault(key, default)
        # Do not turn upstream dedup hints into a new validated novelty review.
        row.setdefault('novelty_status','unvalidated')
        row.setdefault('refreshes_driver_state',False)
    upstream = read_jsonl(source/'upstream_pending.jsonl')
    for row in upstream:
        row.update(classification=None, classification_status='pending', pending=True,
                   pending_reasons=['selection_or_dedup_uncertainty'])
    opening = copy.deepcopy(inputs['data']['worldview'])
    byid = {r['id']:r for r in rows}
    events = []
    if profile['derive_events']:
        # Use only existing conservative identities; no new semantic merging.
        buckets = {}
        for row in rows:
            if row['strength'] == 'high':
                buckets.setdefault(row.get('canonical_event_id') or row['id'], []).append(row)
        saved_events = [dict(event_id=ident, identity_basis='Inherited cached canonical_event_id; not newly reconciled',
            fundamentals=members, market_reactions=[], other=[]) for ident,members in buckets.items()]
    else:
        saved_events = read_jsonl(source/'high_events.jsonl')
    for event in saved_events:
        ids = [r['id'] for kind in ('fundamentals','market_reactions','other') for r in event[kind]]
        if any(i not in byid or byid[i]['strength'] != 'high' for i in ids):
            raise ValueError('Invalid saved high event')
        events.append(dict(event_id=event['event_id'],high_unit_ids=ids,
            identity_basis=event['identity_basis'],source_ids=list(dict.fromkeys(
                ident for i in ids for ident in byid[i]['source_ids']))))
    if Counter(i for e in events for i in e['high_unit_ids']) != Counter(r['id'] for r in rows if r['strength']=='high'):
        raise ValueError('Saved high event coverage mismatch')
    metadata = dict(version=profile['version'],view=profile['view'],instrument='GC1!',channel='marketfeed',channel_id=-1001263412188,
        start_utc=manifest['start_utc'],end_exclusive_utc=manifest['end_exclusive_utc'],
        latest_cached_headline_utc=manifest['latest_cached_headline_utc'],counts=summary['counts'],
        judged_messages=len(rows),upstream_pending_count=len(upstream),model=profile['model'],backend=profile['backend'],
        source_run_version=profile['source_version'],
        reasoning_effort='low',pipeline_version=manifest['protocol_version'],prompt_hash=manifest['prompt_hash'],
        worldview_source_cutoff_utc=opening['state_as_of_utc'],worldview_application='retrospective_fixed',
        strict_historical_isolation=False,published_at_utc=when,timezone='UTC',
        source_completion_hash=sha((source/'execution.json').read_bytes()),
        quality=dict(classification_results_provisional=True,selection_dedup_reused=True,
            novelty='No additional novelty reconciliation. Model novelty and inherited source novelty are separate; no driver refresh inferred.',
            grouping='Inherited conservative cached identities; not independent shock votes.'))
    for value in (metadata,rows,upstream,opening,events):
        public_utc(value)
    validate(metadata,rows,upstream,opening,events,profile=profile)
    content = {'metadata.json':jsonbytes(metadata),'opening.json':jsonbytes(opening),'events.json':jsonbytes(events)}
    for name, values in (('decisions.jsonl',rows),('upstream_pending.jsonl',upstream)):
        content[name] = ''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in values).encode('utf8')
    hashes = {name:sha(data) for name,data in content.items()}
    sid = grouped.snapshot_id(hashes);folder = output/sid;folder.mkdir(parents=True,exist_ok=True)
    for name,data in content.items():
        path = folder/name
        if path.exists() and path.read_bytes() != data:
            raise ValueError('Immutable snapshot collision')
        if not path.exists():
            path.write_bytes(data)
    temp = output/'manifest.json.tmp'
    temp.write_bytes(jsonbytes(dict(version=profile['version'],snapshot_id=sid,files=hashes)))
    temp.replace(output/'manifest.json')
    return dict(view=profile['view'],snapshot_id=sid,counts=metadata['counts'],upstream_pending=len(upstream),output=str(output))


class GlmGoldArchive(grouped.WorldviewV22Archive):
    view = VIEW
    version = VERSION
    validate_snapshot = staticmethod(validate)
    profile = PROFILE

    def query(self, **kwargs):
        result = super().query(**kwargs)
        result['judgment_pending_summary']['categories'] = dict(Counter(
            r['pending_category'] for r in result['review_pending']))
        result['judgment_pending_summary']['freshness_unresolved'] = sum(
            bool(r.get('freshness_pending')) for r in result['review_pending'])
        interpretation=('Cached source novelty review covers High units; original GLM materiality and direction are preserved. '
            'Consult novelty_status, novelty_detail, refreshes_driver_state and novelty_review_pending. '
            'Repeats/reaffirmations/observations cannot refresh pressure. New report novelty does not verify the claim or make mixed direction actionable. '
            'Review availability is separate from original classification availability.'
            if result['worldview_summary'].get('reconciliation') else
            'Novelty is not newly reconciled; no driver-state refresh is inferred.')
        result['worldview_summary'].update(backend=self.profile['backend'],reasoning_effort='low',run_version=self.profile['source_version'],
            interpretation='Frozen '+self.profile['label']+' results, not rejudged at query time. Materiality, direction and novelty are separate. Packet publication is latest-member time. '+interpretation)
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=Path('research/headline_judging/gold/v2_glm53_low'))
    parser.add_argument('--output',type=Path,default=Path('worldview_output/gold_v2_glm53_low'))
    args = parser.parse_args()
    print(publish(args.source,args.output))

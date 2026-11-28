"""Background v3: pinned v6.2.1 selections; no database, network or inference."""
from collections import Counter
from datetime import timedelta
import hashlib
import json
from pathlib import Path

from .background import instant, utc
from .digest_filter import VERSION as DIGEST_POLICY, digest_exclusion_reason
from .background_single_story_v2 import VERSION as HEADLINE_POLICY, headline_exclusion_reason

PROJECT = Path(__file__).resolve().parents[1]
MANIFEST = 'worldview_create/background_versions/v3-evidence-v621-r5/version.json'


def load_dataset():
    version = json.loads((PROJECT/MANIFEST).read_text(encoding='utf8'))
    reference = version['dataset_manifest']
    path = (PROJECT/reference['path']).resolve()
    if not path.is_relative_to(PROJECT.resolve()):
        raise ValueError('Unsafe background v3 dataset path')
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest()!=reference['sha256']:
        raise ValueError('Background v3 dataset manifest changed')
    manifest = json.loads(content)
    if manifest['status']!='complete' or manifest['dataset_version']!=version['dataset_version']:
        raise ValueError('Unexpected background v3 dataset')
    data = {}
    for name in ('decisions.jsonl','coverage.json','summary.json','judgment_contract.json'):
        file = path.parent/name
        raw = file.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=manifest['files'][name]:
            raise ValueError('Background v3 cached evidence changed: '+name)
        data[name] = ([json.loads(line) for line in raw.decode('utf8').splitlines() if line.strip()]
                      if name.endswith('.jsonl') else json.loads(raw))
    rows, summary = data['decisions.jsonl'], data['summary.json']
    seen = set()
    for row in rows:
        if row['source_id'] in seen or not row['source_id'].startswith('marketfeed:'):
            raise ValueError('Invalid background v3 source identity')
        seen.add(row['source_id'])
        int(row['source_id'].split(':')[-1])
        if hashlib.sha256(row['text'].encode('utf8')).hexdigest()!=row['source_text_sha256']:
            raise ValueError('Background v3 source text changed')
        if row['decision'] not in ('include','exclude','uncertain') or not row['reason'].strip():
            raise ValueError('Invalid background v3 judgment')
        if row['origin_prompt_version']!=summary['prompt'] or not row['consolidation_provenance']['source_run_records']:
            raise ValueError('Invalid background v3 provenance')
        instant(row['publication_time']); instant(row['selection_available_at_utc'])
    if (summary['sources']!=len(rows) or summary['pending']!=0 or
            dict(Counter(r['decision'] for r in rows))!=summary['counts'] or
            data['coverage.json']['processing_pending']!=0):
        raise ValueError('Background v3 completion/count mismatch')
    reference = version.get('message_filter_snapshot')
    if reference:
        snapshot_path = (PROJECT/reference['path']).resolve()
        if not snapshot_path.is_relative_to(PROJECT.resolve()):
            raise ValueError('Unsafe background filter snapshot path')
        raw = snapshot_path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=reference['sha256']:
            raise ValueError('Background filter snapshot changed')
        snapshot = json.loads(raw)
        filters = snapshot['messages']
        includes = {r['source_id']:r for r in rows if r['decision']=='include'}
        if set(filters)!=set(includes):
            raise ValueError('Background filter snapshot coverage mismatch')
        for ident, record in filters.items():
            if (record['source_text_sha256']!=includes[ident]['source_text_sha256'] or
                    record['digest_decision'] not in ('keep','skip') or
                    record['duplicate_decision'] not in ('keep','skip','not_evaluated_digest') or
                    type(record['skip_processing']) is not bool or
                    record['skip_processing']!=(record['digest_decision']=='skip' or record['duplicate_decision']=='skip')):
                raise ValueError('Background filter snapshot decision mismatch')
        data['message_filter_snapshot'] = snapshot
    return version, data


def get_asset_background(instrument, channel, channel_id, start, end, as_of):
    if instrument!='GC1!' or channel!='marketfeed' or channel_id!=-1001263412188:
        raise ValueError('Background v3 supports GC1!/marketfeed only; no fallback')
    begin, finish, cutoff = map(instant,(start,end,as_of))
    if begin>finish:
        raise ValueError('start must not be later than end')
    version, data = load_dataset()
    summary, coverage = data['summary.json'], data['coverage.json']
    messages, counts, display_exclusions = [], Counter(), []
    snapshot = data.get('message_filter_snapshot')
    for row in data['decisions.jsonl']:
        published = instant(row['publication_time'])
        if not (begin<=published<=finish and published<cutoff):
            continue
        # Defense in depth: future pinned data must not leak a mislabeled digest.
        exclusion = digest_exclusion_reason(row['text']) or headline_exclusion_reason(row['text'])
        if snapshot and row['decision']=='include':
            filtered = snapshot['messages'][row['source_id']]
            # The accepted combined filter supersedes older display rules for saved includes.
            exclusion = (filtered['digest_reason'] if filtered['digest_decision']=='skip'
                         else filtered['duplicate_reason']) if filtered['skip_processing'] else None
        decision='exclude' if exclusion else row['decision']
        if exclusion and row['decision'] == 'include':
            display_exclusions.append({'source_id':row['source_id'], 'reason':exclusion})
        counts[decision]+=1
        if decision!='include':
            continue
        messages.append({'id':f"{channel_id}:{row['source_id'].split(':')[-1]}",
            'source_id':row['source_id'],'ts':utc(published),'channel':channel,'channel_id':channel_id,
            'text':row['text'],'raw_text':row['text'],'permalink':row['permalink'],
            'decision':'include','reason':row['reason'],'reason_type':'llm_summary',
            'explanation_spans':[],
            'selection_available_at_utc':row['selection_available_at_utc'],
            'execution_request_id':row['execution_request_id'],'cache_path':row['cache_path'],
            'provenance':row['provenance'],'consolidation_provenance':row['consolidation_provenance']})
    messages.sort(key=lambda r:(instant(r['ts']),int(r['id'].split(':')[-1])),reverse=True)
    effective_end = min(finish,cutoff-timedelta(microseconds=1))
    low = instant(coverage['processed_start_inclusive_utc'])
    high = instant(coverage['processed_through_inclusive_utc'])
    gaps = []
    if begin<=effective_end:
        if begin<low:
            gaps.append({'start':utc(begin),'end':utc(min(effective_end,low-timedelta(microseconds=1)))})
        if effective_end>high:
            gaps.append({'start':utc(max(begin,high+timedelta(microseconds=1))),'end':utc(effective_end)})
    return {'instrument':instrument,'channel':channel,'start':utc(begin),'end':utc(finish),
        'as_of':utc(cutoff),'timezone':'UTC','background_version':'v3',
        'rule_version':version['revision'],'selection_method':'cached_llm_evidence_selection',
        'count':len(messages),'messages':messages,'source_status_counts':dict(counts),
        'processing_pending_count':0,'review_pending':[],
        'headline_policy':HEADLINE_POLICY,'display_exclusions':display_exclusions,
        'message_filter':snapshot['policy'] if snapshot else None,
        'coverage':{'complete':not gaps,'gaps':gaps,
            'effective_end':utc(effective_end) if effective_end>=begin else None,
            'processed_start_inclusive_utc':utc(low),'processed_through_inclusive_utc':utc(high),
            'scope':'classified broad Gold candidates after filter v2.5 and 48h wording-copy removal; not all raw messages'},
        'dataset':{'status':'complete','revision':version['revision'],'version':summary['dataset_version'],
            'manifest_path':version['dataset_manifest']['path'],
            'manifest_sha256':version['dataset_manifest']['sha256'],
            'prompt_version':summary['prompt'],'pipeline_version':summary['pipeline'],
            'filter_version':summary['filter'],'backend':summary['backend'],'model':summary['model'],
            'reasoning_effort':summary['reasoning_effort'],'source_count':summary['sources'],
            'counts':summary['counts'],'retrospective':True,
            'background_exclusion_policy':DIGEST_POLICY,
            'headline_policy':HEADLINE_POLICY,
            'postprocessing':summary.get('postprocessing')},
        'as_of_policy':'publication_time_exclusive; judgment availability is returned separately and is not filtered by as_of; historical source text edits are not reconstructed',
        'new_model_calls':0,'telegram_fetches':0}

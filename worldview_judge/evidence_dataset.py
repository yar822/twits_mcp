"""Consolidate completed evidence selections offline, preserving original runs."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
import argparse
import hashlib
import json
import shutil

from worldview_create.evidence_selection import cached_source

PROJECT = Path(__file__).resolve().parents[1]
BASE = PROJECT/'worldview_judge/results/gold'
DEFAULT_RUNS = [BASE/'gold_v6_2_1_mar01_sep21_20261027_v1',
                BASE/'gold_v6_2_1_full_archive_20261026_resume2']
DEFAULT_OUTPUT = BASE/'gold_v6_2_1_consolidated_20261027_v1'
MATCH_FIELDS = ('source_id','publication_time','source_text_sha256','text','permalink',
                'decision','reason','selection_available_at_utc','execution_request_id','origin_prompt_version')


def load(path):
    return json.loads(Path(path).read_text(encoding='utf8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def stamp(value):
    parsed = datetime.fromisoformat(value.replace('Z','+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('Timestamp must contain a timezone')
    return parsed.astimezone(timezone.utc)


def save(path, value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


def write_rows(path, values):
    path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in values),encoding='utf8')


def merge_records(entries):
    """Fail closed on identity/judgment disagreement; never dedup by semantic topic."""
    groups = defaultdict(list)
    for row, origin in entries:
        if hashlib.sha256(row['text'].encode('utf8')).hexdigest()!=row['source_text_sha256']:
            raise ValueError('Source text hash mismatch: '+row['source_id'])
        if row['decision'] not in ('include','exclude','uncertain') or not isinstance(row['reason'],str) or not row['reason'].strip():
            raise ValueError('Invalid judgment: '+row['source_id'])
        stamp(row['publication_time']); stamp(row['selection_available_at_utc'])
        groups[row['source_id']].append((row,origin))
    merged, overlaps = [], []
    for sid, versions in groups.items():
        first = versions[0][0]
        for other, _ in versions[1:]:
            conflicts = [k for k in MATCH_FIELDS if other[k]!=first[k]]
            if conflicts:
                raise ValueError(f'Conflicting overlap {sid}: {conflicts}')
        # Prefer the earlier run over a later import of the identical judgment.
        versions.sort(key=lambda pair:(stamp(pair[1]['run_created_at_utc']),pair[1]['run_id']))
        primary, primary_origin = versions[0]
        result = {**primary,'consolidation_provenance':{
            'primary_run_id':primary_origin['run_id'],
            'source_run_records':[origin for _,origin in versions],
            'overlap_records_removed':len(versions)-1}}
        merged.append(result)
        if len(versions)>1:
            overlaps.append({'source_id':sid,'text':first['text'],'decision':first['decision'],
                'records_seen':len(versions),'records_removed':len(versions)-1,
                'all_identity_and_judgment_fields_equal':True,
                'primary_run_id':primary_origin['run_id'],
                'source_run_records':[origin for _,origin in versions]})
    merged.sort(key=lambda r:(stamp(r['publication_time']),int(r['source_id'].split(':')[-1])))
    overlaps.sort(key=lambda r:r['source_id'])
    return merged, overlaps


def run_snapshot(root):
    """Check all frozen artifacts and hash the hash manifest itself for later comparison."""
    expected = load(root/'artifact_hashes.json')
    for name, value in expected.items():
        path = (root/name).resolve()
        if not path.is_relative_to(root) or sha(path)!=value:
            raise ValueError('Original artifact mismatch: '+str(path))
    return {**expected,'artifact_hashes.json':sha(root/'artifact_hashes.json')}


def consolidate(output=DEFAULT_OUTPUT, runs=DEFAULT_RUNS):
    output = Path(output).resolve()
    runs = [Path(p).resolve() for p in runs]
    if output.exists():
        raise ValueError('Use a new dataset name; never overwrite a snapshot')
    if len(set(runs))!=len(runs) or any(output==r or output.is_relative_to(r) for r in runs):
        raise ValueError('Inputs must be distinct and output outside original runs')
    snapshots = {str(r):run_snapshot(r) for r in runs}
    entries, inputs, copies = [], [], {}
    contract = None
    for root in runs:
        summary, protocol = load(root/'summary.json'), load(root/'protocol.json')
        if summary['status']!='completed' or summary['pending']!=0 or (root/'pending.jsonl').read_text(encoding='utf8').strip():
            raise ValueError('Input run is not complete: '+str(root))
        scope = load(root/'phases/000_main/selection/manifest.json')['scope']
        if contract is None:
            contract = scope
        if scope!=contract or protocol['prompt']!='generic_asset_v6_2_1_draft':
            raise ValueError('Incompatible judgment contracts')
        prepared = Path(protocol['input_prepared'])
        pm, ps = load(prepared/'manifest.json'), load(prepared/'summary.json')
        for name, expected in pm['files'].items():
            if sha(prepared/name)!=expected:
                raise ValueError('Prepared artifact mismatch: '+str(prepared/name))
        candidates = {r['source_id']:r for r in
                      (json.loads(line) for line in (prepared/'candidates.jsonl').read_text(encoding='utf8').splitlines())}
        lines = (root/'decisions.jsonl').read_text(encoding='utf8').splitlines()
        decisions_hash = sha(root/'decisions.jsonl')
        seen = set()
        for number, line in enumerate(lines,1):
            row = json.loads(line)
            sid = row['source_id']
            if sid in seen or sid not in candidates:
                raise ValueError('Duplicate or unexpected source: '+sid)
            seen.add(sid)
            source = candidates[sid]
            if any(row[k]!=source[k] for k in ('text','publication_time','source_text_sha256')):
                raise ValueError('Source differs from frozen candidate: '+sid)
            if row['origin_prompt_version']!=protocol['prompt']:
                raise ValueError('Unexpected prompt version: '+sid)
            cache_path = Path(row['cache_path'])
            cache = cached_source(cache_path,source,scope)
            if cache is None or cache['selection']!={k:row[k] for k in ('source_id','reason','decision')}:
                raise ValueError('Invalid original cache: '+sid)
            if (cache['selection_available_at_utc']!=row['selection_available_at_utc'] or
                    cache['execution_request_id']!=row['execution_request_id']):
                raise ValueError('Judgment provenance mismatch: '+sid)
            origin = {'run_id':root.name,'run_path':str(root),'run_created_at_utc':protocol['created_at_utc'],
                'decisions_path':str(root/'decisions.jsonl'),'decisions_sha256':decisions_hash,
                'line_number':number,'line_sha256':hashlib.sha256(line.encode('utf8')).hexdigest(),
                'cache_path':str(cache_path),'cache_sha256':sha(cache_path),
                'original_provenance':row['provenance']}
            entries.append((row,origin))
        if seen!=set(candidates) or len(seen)!=summary['valid']:
            raise ValueError('Incomplete candidate partition')
        for line in (prepared/'duplicates.jsonl').read_text(encoding='utf8').splitlines():
            row = json.loads(line)
            existing = copies.get(row['source_id'])
            if existing and existing['original_record']!=row:
                raise ValueError('Conflicting skipped-copy metadata')
            if existing:
                existing['source_runs'].append(root.name)
            else:
                copies[row['source_id']]={'original_record':row,'source_runs':[root.name]}
        inputs.append({'run_id':root.name,'path':str(root),'records':len(lines),
            'scope_start_utc':pm['start_utc'],'scope_end_exclusive_utc':pm['end_exclusive_utc'],
            'archive_rows_in_window':ps['archive_rows_in_window'],
            'protocol_sha256':sha(root/'protocol.json'),'prepared_manifest_path':str(prepared/'manifest.json'),
            'prepared_manifest_sha256':sha(prepared/'manifest.json'),
            'original_artifact_snapshot':snapshots[str(root)]})
    merged, overlaps = merge_records(entries)
    if set(copies)&{r['source_id'] for r in merged}:
        raise ValueError('A skipped-copy identity is also retained in another run; review boundary')
    # These frozen snapshots distinguish actual raw availability from the wider
    # nominal date window requested in the older candidate preparation.
    download = PROJECT/'research/mcp_checks/marketfeed_backfill_20261027'
    before_path, after_path = download/'before.json', download/'after.json'
    before, after = load(before_path), load(after_path)
    old = next(r for r in inputs if r['run_id']=='gold_v6_2_1_full_archive_20261026_resume2')
    early = next(r for r in inputs if r['run_id']=='gold_v6_2_1_mar01_sep21_20261027_v1')
    if before['messages']['count']!=old['archive_rows_in_window']:
        raise ValueError('Older archive snapshot does not match input inventory')
    old_coverage = before['coverage'][0]
    if not (stamp(early['scope_end_exclusive_utc'])>=stamp(old_coverage['covered_from']) and
            stamp(early['scope_end_exclusive_utc'])<=stamp(after['coverage'][0]['covered_to'])):
        raise ValueError('Uncovered historical join')
    horizon = old_coverage['covered_to']
    if any(stamp(r['publication_time'])>stamp(horizon) for r in merged):
        raise ValueError('Classification later than documented processed horizon')
    coverage = {'timezone':'UTC','processed_start_inclusive_utc':early['scope_start_utc'],
        'processed_through_inclusive_utc':horizon,'continuous_within_frozen_candidate_inventories':True,
        'processing_pending':0,'nominal_input_intervals':[{k:r[k] for k in
            ('run_id','scope_start_utc','scope_end_exclusive_utc')} for r in inputs],
        'raw_archive_now_extends_through_utc':after['coverage'][0]['covered_to'],
        'raw_archive_extension_is_not_classification_coverage':True,
        'evidence':[{'path':str(p),'sha256':sha(p)} for p in (before_path,after_path)],
        'availability':'publication_time is source publication; selection_available_at_utc is actual historical judgment availability. Consolidation time is separate. Retrospective classifications must not be treated as available at publication.'}
    weeks = defaultdict(list)
    for row in merged:
        y,w,_ = stamp(row['publication_time']).isocalendar()
        weeks[f'{y}-W{w:02}'].append(row)
    counts = dict(Counter(r['decision'] for r in merged))
    summary = {'created_at_utc':datetime.now(timezone.utc).isoformat(),'dataset_version':'gold-v6.2.1-consolidated-v1',
        'sources':len(merged),'input_records':len(entries),'overlap_records_removed':len(entries)-len(merged),
        'counts':counts,'pending':0,'skipped_copy_sources':len(copies),'weekly_records':len(weeks),
        'instrument':'GC1!','channel':'marketfeed','prompt':'generic_asset_v6_2_1_draft',
        'pipeline':contract['pipeline_version'],'model':contract['config']['model'],
        'backend':contract['config']['backend'],'reasoning_effort':contract['config']['reasoning_effort'],
        'filter':'gold-evidence-candidates-v2.5','published_to_mcp':False,'new_llm_calls':0,
        'deduplication':'Exact channel/message source ID only; require matching text, attribution, judgment and availability. Preserve every original record reference. No semantic/event merging or new labeling.'}
    # All semantic/identity checks complete before creating the output folder.
    output.mkdir(parents=True,exist_ok=False)
    write_rows(output/'decisions.jsonl',merged)
    for decision, filename in [('include','selected.jsonl'),('exclude','excluded.jsonl'),('uncertain','uncertain.jsonl')]:
        write_rows(output/filename,[r for r in merged if r['decision']==decision])
    write_rows(output/'pending.jsonl',[])
    write_rows(output/'overlap_deduplication.jsonl',overlaps)
    write_rows(output/'skipped_copies.jsonl',[copies[sid] for sid in sorted(copies)])
    write_rows(output/'weekly_summary.jsonl',[{'iso_week':name,'sources':len(values),
        'counts':dict(Counter(r['decision'] for r in values)),'pending':0,
        'first_publication_utc':values[0]['publication_time'],'last_publication_utc':values[-1]['publication_time']}
        for name,values in sorted(weeks.items())])
    save(output/'summary.json',summary)
    save(output/'coverage.json',coverage)
    save(output/'judgment_contract.json',contract)
    save(output/'input_runs.json',inputs)
    # Verify every original artifact again after consolidation; never write to inputs.
    for root in runs:
        if run_snapshot(root)!=snapshots[str(root)]:
            raise ValueError('Original artifacts changed during consolidation')
    save(output/'verification.json',{'at_utc':datetime.now(timezone.utc).isoformat(),
        'unique_source_ids':len(merged),'all_source_texts_and_caches_valid':True,
        'all_overlap_identity_and_judgment_fields_agree':True,'original_artifacts_unchanged':True,
        'original_files_checked_before_and_after':sum(len(s) for s in snapshots.values()),
        'decisions_partition_exact':sum(counts.values())==len(merged),'weekly_total':sum(len(v) for v in weeks.values())})
    report = ['# Consolidated Gold v6.2.1 evidence','',
        f"**{len(merged):,} unique classifications; {counts.get('include',0):,} included, {counts.get('exclude',0):,} excluded, {counts.get('uncertain',0):,} uncertain; zero pending.**",
        f"{len(entries):,} input records; {len(entries)-len(merged)} identical overlap removed. {len(copies)} skipped wording copies retained as an audit, without inherited judgments.",'',
        'Use **selected.jsonl** for the existing strict explained-price-move selection shared by background retrieval and worldview construction. Use **decisions.jsonl** for all classifications; uncertain remains separate from processing pending. All source texts are complete and unchanged. This does not expand worldview evidence beyond the selection criteria used in the original runs.','',
        f"Processed news coverage: **{early['scope_start_utc']} through {horizon} inclusive**. The last day is partial. Raw messages collected later are not classified by this snapshot. [Coverage details](coverage.json).",
        'Filter v2.5; unchanged generic prompt v6.2.1, selector v2.11, ZCode CLI / GLM-5.3 Low. [Frozen judgment contract](judgment_contract.json).','',
        'Rows retain source_id, publication_time, original text/hash, decision/reason, execution_request_id, selection_available_at_utc, original cache_path and provenance. consolidation_provenance.source_run_records links every original run row (1-based line number, original line/file hashes, cache hash and original provenance). An identical overlap keeps the earlier run as primary. Any disagreement fails consolidation.','',
        'For a retrospective date window filter publication_time; for an availability-aware replay also constrain selection_available_at_utc. Consolidation timestamp does not replace either. Inclusion is source-reported attribution, not a new causal or semantic review. Known v6.2.1 limitations remain.','',
        '[All classifications](decisions.jsonl), [included](selected.jsonl), [excluded](excluded.jsonl), [uncertain](uncertain.jsonl), [weekly summary](weekly_summary.jsonl), [overlap audit](overlap_deduplication.jsonl), [skipped copies](skipped_copies.jsonl), [input runs and original hashes](input_runs.json), [verification](verification.json).','',
        'Original run artifacts are unchanged. No LLM calls, service changes or MCP publication. This immutable snapshot is the consolidated downstream handoff; use a new versioned folder for future revisions.']
    (output/'README.md').write_text('\n'.join(report)+'\n',encoding='utf8')
    shutil.copyfile(__file__,output/'frozen_builder.py')
    save(output/'manifest.json',{'created_at_utc':summary['created_at_utc'],'dataset_version':summary['dataset_version'],
        'builder_path':str(Path(__file__).resolve()),'builder_sha256':sha(__file__),
        'source_run_ids':[r.name for r in runs],'files':{p.name:sha(p) for p in output.iterdir() if p.is_file()},
        'status':'complete','accepted_for_downstream_use':True,'published_to_mcp':False,'new_llm_calls':0})
    return summary


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    print(json.dumps(consolidate(args.output),ensure_ascii=False),flush=True)

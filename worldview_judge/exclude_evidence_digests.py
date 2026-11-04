"""User-authorized saved-data correction; no inference or original artifact edits."""
from collections import Counter,defaultdict
from datetime import datetime,timezone
from pathlib import Path
import hashlib
import json
import shutil

from worldview_create.digest_filter import VERSION,digest_exclusion_reason

PROJECT=Path(__file__).resolve().parents[1]
PARENT=PROJECT/'worldview_judge/results/gold/gold_v6_2_1_consolidated_20261027_v1'
OUTPUT=PROJECT/'worldview_judge/results/gold/gold_v6_2_1_consolidated_no_digests_20261028_v2'


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def load(path):return json.loads(Path(path).read_text(encoding='utf8'))
def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
def write(path,values):path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in values),encoding='utf8')


def main():
    assert not OUTPUT.exists(),'Use a new revision; never overwrite'
    manifest=load(PARENT/'manifest.json')
    before={name:sha(PARENT/name) for name in manifest['files']}
    assert before==manifest['files']
    rows=[json.loads(s) for s in (PARENT/'decisions.jsonl').read_text(encoding='utf8').splitlines()]
    stamp=datetime.now(timezone.utc).isoformat()
    corrected=[];audit=[]
    for row in rows:
        rule=digest_exclusion_reason(row['text'])
        if not rule:
            corrected.append(row);continue
        correction={'at_utc':stamp,'policy':VERSION,'detected_by':rule,
            'authorization':'User explicitly requested manual exclusion of digests from saved data, no LLM calls.',
            'previous_decision':row['decision'],'previous_reason':row['reason'],
            'new_decision':'exclude','new_reason':'Manual exclusion: multi-story news digest or broad market roundup; excluded even when it contains a Gold price explanation.'}
        corrected.append({**row,'decision':'exclude','reason':correction['new_reason'],
            'decision_origin':'manual_digest_exclusion','decision_available_at_utc':stamp,
            'original_llm_judgment':{'decision':row['decision'],'reason':row['reason'],
                'selection_available_at_utc':row['selection_available_at_utc'],
                'execution_request_id':row['execution_request_id']},
            'manual_corrections':[*row.get('manual_corrections',[]),correction]})
        audit.append({'source_id':row['source_id'],'publication_time':row['publication_time'],
            'text':row['text'],'source_text_sha256':row['source_text_sha256'],**correction})
    assert len(audit)==194, 'Review new detector matches before changing the saved data'
    assert sum(r['previous_decision']=='include' for r in audit)==63
    assert sum(r['previous_decision']=='uncertain' for r in audit)==18
    assert {r['source_id'] for r in corrected}=={r['source_id'] for r in rows}
    for old,new in zip(rows,corrected):
        for field in ('source_id','text','source_text_sha256','publication_time','selection_available_at_utc',
                      'execution_request_id','cache_path','provenance','consolidation_provenance','origin_prompt_version'):
            assert old[field]==new[field]
    OUTPUT.mkdir()
    write(OUTPUT/'decisions.jsonl',corrected)
    for decision,name in [('include','selected.jsonl'),('exclude','excluded.jsonl'),('uncertain','uncertain.jsonl')]:
        write(OUTPUT/name,[r for r in corrected if r['decision']==decision])
    write(OUTPUT/'pending.jsonl',[])
    write(OUTPUT/'manual_corrections.jsonl',audit)
    for name in ('coverage.json','input_runs.json','judgment_contract.json','overlap_deduplication.jsonl','skipped_copies.jsonl'):
        shutil.copyfile(PARENT/name,OUTPUT/name)
    weeks=defaultdict(list)
    for row in corrected:
        y,w,_=datetime.fromisoformat(row['publication_time'].replace('Z','+00:00')).isocalendar()
        weeks[f'{y}-W{w:02}'].append(row)
    write(OUTPUT/'weekly_summary.jsonl',[{'iso_week':week,'sources':len(values),
        'counts':dict(Counter(r['decision'] for r in values)),'pending':0,
        'first_publication_utc':values[0]['publication_time'],'last_publication_utc':values[-1]['publication_time']}
        for week,values in sorted(weeks.items())])
    policy={'version':VERSION,'created_at_utc':stamp,'manual_review_scope':'188 named digests plus six explicit broad market-wrap headings',
        'corrected_rows':len(audit),'decision_changes':sum(r['previous_decision']!='exclude' for r in audit),
        'previous_decisions':dict(Counter(r['previous_decision'] for r in audit)),
        'parent_manifest_path':str(PARENT/'manifest.json'),'parent_manifest_sha256':sha(PARENT/'manifest.json'),
        'original_llm_prompt':'generic_asset_v6_2_1_draft','new_llm_calls':0,
        'prompt_v6_2_2_status':'new draft only; never used to relabel original inference',
        'availability':'Original selection_available_at_utc retained; decision_available_at_utc records this manual correction.'}
    save(OUTPUT/'postprocessing_contract.json',policy)
    summary={**load(PARENT/'summary.json'),'created_at_utc':stamp,
        'dataset_version':'gold-v6.2.1-consolidated-no-digests-v2',
        'counts':dict(Counter(r['decision'] for r in corrected)),
        'postprocessing':policy,'published_to_mcp':False,'new_llm_calls':0}
    save(OUTPUT/'summary.json',summary)
    assert summary['counts']=={'exclude':2691,'include':619,'uncertain':169}
    assert all(not digest_exclusion_reason(r['text']) for r in corrected if r['decision']=='include')
    assert all(sha(PARENT/name)==value for name,value in before.items())
    save(OUTPUT/'verification.json',{'at_utc':stamp,'sources':len(corrected),'all_ids_text_and_original_provenance_preserved':True,
        'parent_artifacts_unchanged':True,'no_included_digests':True,'pending':0,'counts':summary['counts'],
        'non_digest_rows_unchanged':all(a==b for a,b in zip(rows,corrected) if not digest_exclusion_reason(a['text']))})
    shutil.copyfile(__file__,OUTPUT/'frozen_builder.py')
    shutil.copyfile(PROJECT/'worldview_create/digest_filter.py',OUTPUT/'frozen_digest_filter.py')
    (OUTPUT/'README.md').write_text('# Gold v6.2.1 evidence — manual digest exclusions, revision2\n\n'
        '3,479 sources: **619 include,2,691 exclude,169 uncertain;zero pending**.\n\n'
        'User-authorized manual correction excludes188 named digests plus6 explicit market wraps. '
        '63 former includes and18 uncertain decisions changed to exclude;113 were already exclude. '
        'All194 now carry the manual reason,original LLM judgment and timestamped correction audit.\n\n'
        'Use selected.jsonl for background/worldview evidence. Original source texts,dates,LLM prompt/version, '
        'judgment availability,cache references and full provenance remain unchanged. '
        'This is **v6.2.1 inference plus manual digest exclusion**,not executed v6.2.2 results.\n\n'
        'Coverage remains1March2025–20October2026 11:44:14.977930UTC inclusive,last day partial. '
        'Original consolidated snapshot and run artifacts are unchanged. No LLM calls. '
        'The separate market-wrap video promotion744028 remains unchanged;it is not a digest-heading match.\n\n'
        '[Correction audit](manual_corrections.jsonl),[policy](postprocessing_contract.json),'
        '[verification](verification.json),[parent snapshot](../gold_v6_2_1_consolidated_20261027_v1/README.md).\n',encoding='utf8')
    save(OUTPUT/'manifest.json',{'created_at_utc':stamp,'dataset_version':summary['dataset_version'],
        'parent_manifest_path':policy['parent_manifest_path'],'parent_manifest_sha256':policy['parent_manifest_sha256'],
        'source_run_ids':manifest['source_run_ids'],'builder_path':str(Path(__file__).resolve()),'builder_sha256':sha(__file__),
        'files':{p.name:sha(p) for p in OUTPUT.iterdir() if p.is_file()},
        'status':'complete','accepted_for_downstream_use':True,'published_to_mcp':False,'new_llm_calls':0})
    print(json.dumps({'output':str(OUTPUT),'counts':summary['counts'],'audited_exclusions':len(audit),
        'changed_decisions':policy['decision_changes']}),flush=True)


if __name__=='__main__':main()

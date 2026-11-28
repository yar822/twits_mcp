"""New Background preparation from the shared SQL eligibility reader; no inference."""
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from twits_mcp.message_loader import load_messages
from .evidence_candidates_v3_2 import PROJECT, instant, utc, sha, encoded

VERSION = 'asset-evidence-preparation-v3.4-mechanism'
DEFAULT_PROFILE = PROJECT / 'config/worldview_construction/gold_evidence_candidates_v2_9.json'
PATTERN_FIELDS = ('asset_pattern', 'non_price_subject_pattern', 'movement_pattern',
                  'mechanism_pattern', 'development_pattern')
ADMISSION_REASONS = {'observed_response_candidate', 'mechanism_candidate'}


def candidate_reason(text, profile):
    if not re.search(profile['asset_pattern'], text, re.I):
        return 'no_asset_mention'
    if '\n' not in text.strip() and re.search(profile['non_price_subject_pattern'], text.strip(), re.I):
        return 'non_price_subject'
    if re.search(profile['movement_pattern'], text, re.I):
        return 'observed_response_candidate'
    if (re.search(profile['mechanism_pattern'], text, re.I)
            and re.search(profile['development_pattern'], text, re.I)):
        return 'mechanism_candidate'
    return 'no_response_or_mechanism_cue'


def prepare_candidates(database,start,end_exclusive,output,profile_path=DEFAULT_PROFILE,batch_size=20,*,_loader=None):
    output=Path(output).resolve()
    if output.exists():raise ValueError('Use a new output directory')
    if type(batch_size)is not int or not 1<=batch_size<=20:raise ValueError('Use batch size 1..20')
    profile_bytes=Path(profile_path).read_bytes();profile=json.loads(profile_bytes)
    for name in PATTERN_FIELDS:
        if re.compile(profile[name], re.I).search(''):
            raise ValueError(f'{name} must not match empty text')
    import twits_mcp.message_loader as live_loader
    loader=_loader or live_loader
    loaded=loader.load_messages(database,channel_id=profile['channel_id'],source_name=profile['channel'],start=start,end_exclusive=end_exclusive)
    candidates=[];audit=[];excluded=[];counts=Counter()
    for row in loaded['messages']:
        reason=candidate_reason(row['text'],profile);counts[reason]+=1
        if reason=='no_asset_mention':continue
        audit.append({k:v for k,v in row.items() if k!='text'}|{'decision':reason})
        if reason in ADMISSION_REASONS:candidates.append(row)
        else:excluded.append({**row,'reason':reason})
    candidates.sort(key=lambda r:(instant(r['publication_time']),int(r['source_id'].split(':')[-1])))
    duplicates=[{**r['source'],'duplicate_of':f"{profile['channel']}:{r['filter']['duplicate_of_message_id']}"}
                for r in loaded['excluded'] if r['filter']['duplicate_decision']=='skip']
    batches=[[r['source_id']for r in candidates[i:i+batch_size]]for i in range(0,len(candidates),batch_size)]
    policy={k:v for k,v in loaded['provenance'].items()if k!='messages'}
    summary={'pipeline_version':VERSION,'asset_profile_version':profile['version'],'asset':profile['asset'],
        'instrument':profile['instrument'],'channel':profile['channel'],'start_utc':utc(instant(start)),
        'end_exclusive_utc':utc(instant(end_exclusive)),'archive_rows_in_window':loaded['provenance']['counts']['input'],
        'eligible_archive_rows':len(loaded['messages']),'asset_mention_sources':len(audit),'candidate_count':len(candidates),
        'excluded_asset_sources':len(excluded),'duplicate_count':len(duplicates),'deduplication':policy['policy'],
        'decision_counts':dict(counts),'candidate_counts_by_day':dict(Counter(r['publication_time'][:10]for r in candidates)),
        'batch_size':batch_size,'batch_count':len(batches),'batch_sizes':list(map(len,batches)),
        'message_filter':policy,'new_model_calls':0,'status':'prepared_not_judged',
        'coverage_note':'Accepted filter completeness for locally archived rows; not proof of complete Telegram history.'}
    files={'asset_profile.json':profile_bytes,'candidates.jsonl':b''.join((json.dumps(r,ensure_ascii=False)+'\n').encode()for r in candidates),
        'asset_audit.jsonl':b''.join((json.dumps(r,ensure_ascii=False)+'\n').encode()for r in audit),
        'duplicates.jsonl':b''.join((json.dumps(r,ensure_ascii=False)+'\n').encode()for r in duplicates),
        'filter_provenance.json':encoded(loaded['provenance']),'filter_exclusions.json':encoded(loaded['excluded']),
        'batches.json':encoded(batches),'summary.json':encoded(summary)}
    # Freeze the exact loader as preparation provenance. Execution consumes only
    # candidates.jsonl; resuming never reloads SQL eligibility.
    files['message_loader.py']=Path(loader.__file__).read_bytes()
    output.mkdir(parents=True)
    for name,content in files.items():(output/name).write_bytes(content)
    manifest={'created_at_utc':utc(datetime.now(timezone.utc)),'database':str(Path(database).resolve()),
        'pipeline_version':VERSION,'asset_profile_sha256':sha(profile_bytes),'implementation_sha256':sha(Path(__file__).read_bytes()),
        'files':{name:sha(content)for name,content in files.items()},'message_filter':policy,
        'start_utc':summary['start_utc'],'end_exclusive_utc':summary['end_exclusive_utc'],'new_model_calls':0,'published':False}
    (output/'manifest.json').write_bytes(encoded(manifest))
    return summary


def prepare_from_snapshot(run,*,project=PROJECT):
    """Production entry: consume copied profile/loader and frozen date/settings scope."""
    import importlib.util
    from twits_mcp import workflow_settings as settings
    run=Path(run).resolve();resolved=settings.verify_snapshot(run,project=project)
    if resolved['workflow']!='asset_background':raise ValueError('Background settings snapshot required')
    def copied(name):
        entry=resolved['resources'][name]
        if entry['snapshot']!='copy':raise ValueError('Copied preparation resource required')
        return settings.local_path(run,entry['run_path'])
    if sha(Path(__file__).read_bytes())!=resolved['resources']['background_candidate_harness']['sha256']:
        raise ValueError('Candidate harness differs from frozen snapshot')
    profile_path=copied(resolved['asset_settings']['candidate_profile_resource'])
    profile=json.loads(profile_path.read_bytes())
    source=json.loads(copied(resolved['asset_settings']['message_source_resource']).read_bytes())
    if (source['source'],source['channel_id'])!=(profile['channel'],profile['channel_id']):
        raise ValueError('Candidate/source profile mismatch')
    loader_path=copied('message_loader')
    spec=importlib.util.spec_from_file_location('twits_mcp._snapshot_message_loader',loader_path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    scope=resolved['scope']
    return prepare_candidates(settings.local_path(project,source['archive_path']),scope['start_utc'],
        scope['end_exclusive_utc'],run/'processing',profile_path,resolved['effective_settings']['batch_size'],_loader=module)


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--settings-run',type=Path,required=True)
    a=p.parse_args();print(json.dumps(prepare_from_snapshot(a.settings_run),indent=2))

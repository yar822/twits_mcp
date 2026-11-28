"""Audited, zero-decision-change handoff from code vocabulary to settings."""
import argparse
import json
from pathlib import Path

from . import message_filter_pipeline_v1 as pipeline
from . import marketfeed_digest_v1 as digest
from .filter_digest_settings import load_rules
from .duplicate_filter_store import canonical,text_hash,rows_digest,utc_now

PARENT_POLICY='4efe2754bd3fd82de0474dde3179fca7897ba7e92175778871faa120ad45533c'
EXPORTED_SETTINGS='3c4fba3b38145ebe23875721c397613593220f05b1b9b654b58e733152c0909f'


def decision_hash(c):
    cols=[n for n in pipeline.FIELDS.split(',') if n!='policy_hash']+['skip_processing']
    return rows_digest(c.execute('SELECT '+','.join(cols)+' FROM message_filters_current ORDER BY channel_id,message_id'))


def adopt(database,proof_file,output):
    proof=json.loads(Path(proof_file).read_text(encoding='utf8'));rules=load_rules()
    if (proof.get('status')!='passed' or proof.get('decision_changes')!=0 or proof.get('reason_changes')!=0
        or proof.get('settings_sha256')!=rules.sha256 or rules.sha256!=EXPORTED_SETTINGS
        or proof.get('current_source_sha256')!=pipeline.fingerprints()):
        raise ValueError('A zero-change replay for the original exported settings is required')
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    report_file=output/'settings_handoff.json'
    if report_file.exists():raise FileExistsError(report_file)
    with pipeline.connect(database) as c:
        c.execute('BEGIN IMMEDIATE')
        state=c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(digest.CHANNEL,)).fetchone()
        if state['status']!='current' or state['policy_hash']!=PARENT_POLICY or proof['parent_policy_hash']!=PARENT_POLICY:
            raise ValueError('Parent policy/state changed; explicit new handoff required')
        if c.execute('SELECT 1 FROM duplicate_filter_downloads LIMIT 1').fetchone():raise ValueError('Finish incomplete downloads before handoff')
        old=json.loads(state['policy_json'])
        if text_hash(canonical(old))!=PARENT_POLICY:raise ValueError('Parent policy hash mismatch')
        if state['message_count']!=proof['parent_processed_count'] or decision_hash(c)!=proof['decision_rows_sha256']:
            raise ValueError('Filtering decisions changed after replay')
        raw=list(pipeline.source_rows(c,digest.CHANNEL,proof['last']))
        if len(raw)!=proof['rows_checked'] or rows_digest(raw)!=proof['source_input_digest']:
            raise ValueError('Raw snapshot changed after replay')
        runtimes=[dict(r) for r in c.execute('SELECT * FROM duplicate_filter_runtime')]
        old_processor_hash=text_hash(canonical(old['source_sha256']))
        if any((r['processor_version'],r['processor_sha256'])!=('message-filter-pipeline-v1',old_processor_hash) for r in runtimes):
            raise ValueError('Unexpected active processor identity')
        affected=[r[0] for r in c.execute('SELECT message_id FROM message_filters_current WHERE channel_id=? ORDER BY message_id',(digest.CHANNEL,))]
        previous={'state':dict(state),'runtimes':runtimes,'affected_message_ids':affected,
                  'parent_policy_hash':PARENT_POLICY,'at_utc':utc_now()}
        (output/'previous_metadata.json').write_text(json.dumps(previous,indent=2)+'\n',encoding='utf8')
        updated={**old,'source_sha256':pipeline.fingerprints(),'digest_settings':rules.document,
                 'digest_settings_sha256':rules.sha256,
                 'configuration_profile':{'parent_policy_hash':PARENT_POLICY,
                     'evidence':str(output.resolve()),'kind':'zero_change_settings_move'}}
        new_hash=text_hash(canonical(updated))
        c.execute('UPDATE message_filters_current SET policy_hash=? WHERE channel_id=? AND policy_hash=?',
                  (new_hash,digest.CHANNEL,PARENT_POLICY))
        c.execute('UPDATE message_duplicate_filter_state SET policy_hash=?,policy_json=? WHERE channel_id=?',
                  (new_hash,canonical(updated),digest.CHANNEL))
        c.execute('UPDATE duplicate_filter_runtime SET processor_version=?,processor_sha256=?',
                  (pipeline.VERSION,pipeline.processor_hash()))
        if decision_hash(c)!=proof['decision_rows_sha256']:raise ValueError('Decision change during metadata handoff')
        pipeline.require_ready(c,digest.CHANNEL)
        report={'status':'adopted','old_policy_hash':PARENT_POLICY,'new_policy_hash':new_hash,
                'digest_settings_sha256':rules.sha256,'decision_changes':0,'reason_changes':0,
                'metadata_rows_rebound':len(affected),'processor_version':pipeline.VERSION,'at_utc':utc_now()}
    report_file.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--database',type=Path,required=True);p.add_argument('--proof',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if not a.database.is_file():p.error('Existing database required')
    print(json.dumps(adopt(a.database,a.proof,a.output),indent=2))


if __name__=='__main__':main()

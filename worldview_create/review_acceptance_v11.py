"""Seal reviewed worldview copies for any configured asset. Never calls a model."""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

from worldview_create import construction_v31 as runner, grouping_audit_v3 as grouping, light_contract_v3 as contract
from worldview_create import normalized_retrieval_v3 as checks

VERSION='universal-worldview-review-acceptance-v11-keyword-design'
def load(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,v):
    assert not p.exists(), 'Preserve existing artifact: '+str(p)
    p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def apply(value, edits):
    result=copy.deepcopy(value);log=[]
    for edit in edits:
        node=result
        for key in edit['path'][:-1]: node=node[key]
        key=edit['path'][-1]
        assert isinstance(edit.get('reason'),str) and edit['reason'].strip()
        log.append({**edit,'before':copy.deepcopy(node[key]),'after':copy.deepcopy(edit['value'])})
        node[key]=copy.deepcopy(edit['value'])
    return result,log

def accept(run,spec_path,output='reviewed_v1'):
    run=Path(run).resolve();spec_path=Path(spec_path).resolve();out=run/'outputs'
    runner.verify(run)
    protocol=load(run/'protocol.json');spec=load(spec_path)
    assert spec['decision']=='accept' and spec['blocking_issues']==[]
    source=(out/spec.get('refinement_subdirectory','.')).resolve()
    assert source.is_relative_to(out) and source.is_dir()
    assert spec['raw_refinement_sha256']==sha(source/'refined.json')
    assert spec['raw_audit_sha256']==sha(source/'refined_grouping_audit.json')
    raw=load(source/'refined.json');raw_audit=load(source/'refined_grouping_audit.json')
    from worldview_create.compression_review_v1 import validate as validate_compression
    compression_path=source/'compression_review.json'
    assert spec['compression_review_sha256']==sha(compression_path)
    compression=load(compression_path)
    numeric_ids={int(r['source_id'].split(':')[-1]) for r in load(run/'inputs/local_sources.json')}
    validate_compression(compression,load(out/'draft.json'),raw,numeric_ids)
    from worldview_create.upstream_dependencies_v2 import validate_projection
    dep_path=source/'refined_context_dependencies.json';account_path=source/'refined_dependency_accounting.json'
    assert spec['context_dependencies_sha256']==sha(dep_path)
    assert spec['dependency_accounting_sha256']==sha(account_path)
    dependencies=load(dep_path);accounting=load(account_path)
    validate_projection(raw,dependencies,accounting,numeric_ids)
    view,edits=apply(raw,spec['edits']);audit,audit_edits=apply(raw_audit,spec['audit_edits'])
    assert [t['id'] for t in view['topics']]==[t['id'] for t in raw['topics']]
    assert [(c['candidate_id'],c['disposition'],c['topic_ids']) for c in audit['candidates']]==[(c['candidate_id'],c['disposition'],c['topic_ids']) for c in raw_audit['candidates']]
    sources=load(run/'inputs/local_sources.json');ids={int(r['source_id'].split(':')[-1]) for r in sources}
    contract.validate(view,ids);grouping.validate_audit(audit,view,ids)
    validate_projection(view,dependencies,accounting,ids)
    cited={i for t in view['topics'] for i in t['evidence_ids']}|{i for t in view['topics'] for v in t['observed_strength'] for i in v['evidence_ids']}
    cited|={i for d in dependencies for i in d['evidence_ids']}
    assert cited==set(spec['cited_sources_reviewed'])
    from worldview_create.keyword_design_gate_v1 import validate as validate_keyword_design
    direct_resource=spec.get('retrieval_companion')
    if not direct_resource or sha(direct_resource['path'])!=direct_resource['sha256']:
        raise ValueError('Exact direct companion required for keyword-design review')
    keyword_report=validate_keyword_design(run,spec,base=load(source/'refined_base.json'),
        dependencies=dependencies,view=view,direct=load(direct_resource['path']))
    accepted=(out/output).resolve()
    assert accepted.is_relative_to(out) and accepted!=out
    accepted.mkdir(exist_ok=False)
    save(accepted/'keyword_design_review.json',keyword_report)
    save(accepted/'reviewed.json',view);save(accepted/'grouping_audit.json',audit)
    save(accepted/'compression_review.json',compression)
    save(accepted/'context_dependencies.json',dependencies);save(accepted/'dependency_accounting.json',accounting)
    save(accepted/'corrections.json',{'worldview':edits,'audit':audit_edits,'model_topic_ids_changed':False,'candidate_dispositions_changed':False})
    eligibility=grouping.eligibility_review(audit,view,ids)
    save(accepted/'refine_eligibility_review.json',eligibility)
    assert set(spec['reviewed_omission_flag_ids'])=={f['candidate_id'] for f in eligibility['omission_flags']}
    diagnostic=checks.evaluate(view,ids,load(run/'inputs/lexical_diagnostic_suite.json'),contract.validate,include_confirmation=True)
    assert diagnostic['schema_valid']
    diagnostic.update(worldview_sha256=sha(accepted/'reviewed.json'),suite_sha256=sha(run/'inputs/lexical_diagnostic_suite.json'))
    save(accepted/'checks.json',diagnostic)
    from twits_mcp.message_matching_v2 import compile_rules
    save(accepted/'compiled_retrieval_rules.json',compile_rules(view['topics'],normalizer_id=protocol['normalizer_id']))
    at=datetime.now(timezone.utc).isoformat()
    seal={'version':grouping.VERSION,'decision':'accept','blocking_issues':[], 'reviewed_at_utc':at,
      'worldview_sha256':sha(accepted/'reviewed.json'),'audit_sha256':sha(accepted/'grouping_audit.json'),
      'continuity_sha256':sha(out/'consistency_review.json'),'eligibility_review_sha256':sha(accepted/'refine_eligibility_review.json'),
      'reviewed_omission_flag_ids':spec['reviewed_omission_flag_ids'],'findings':spec['findings'],
      'model_selected_topics':[t['id'] for t in raw['topics']]}
    save(accepted/'final_grouping_review.json',seal)
    gate=accepted/'gate'
    copies=[*[(out/n,'outputs/'+n) for n in ('draft.json','draft_grouping_audit.json','consistency_review.json')],
      *[(run/'inputs'/n,'inputs/'+n) for n in ('local_sources.json','evidence_payload.json')],
      (run/'protocol.json','protocol.json'),(accepted/'reviewed.json','outputs/refined.json'),
      (accepted/'grouping_audit.json','outputs/refined_grouping_audit.json'),
      (accepted/'refine_eligibility_review.json','outputs/refine_eligibility_review.json'),
      (accepted/'final_grouping_review.json','outputs/final_grouping_review.json')]
    for original,target in copies:
        target=gate/target;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(original,target)
    grouping.validate_final_review(gate)
    review={k:v for k,v in spec.items() if k not in ('edits','audit_edits')}
    review.update(reviewed_at_utc=at,accepted_sha256=sha(accepted/'reviewed.json'),diagnostics_sha256=sha(accepted/'checks.json'),
      corrections_sha256=sha(accepted/'corrections.json'),live_use_approved=False,publication_authorized=True,
      status='source_reviewed_accepted_reference',acceptance_component=VERSION,acceptance_component_sha256=sha(Path(__file__)))
    review['keyword_design_review_sha256']=sha(accepted/'keyword_design_review.json')
    save(accepted/'final_review.json',review)
    asset=protocol['asset'].lower();effective=protocol['effective_settings']
    wrapper={'version':protocol['workflow_version']+'-source-reviewed-v1','prompt_version':protocol['workflow_version'],
      'schema_version':contract.SCHEMA,'asset':asset,'instrument':protocol['instrument'],
      'start_inclusive_utc':protocol['start_inclusive_utc'],'cutoff_exclusive_utc':protocol['cutoff_exclusive_utc'],
      'available_at_utc':at,'backend':effective['backend'],'model':effective['model'],'reasoning_effort':effective['reasoning'],
      'harness':protocol['version'],'application':'retrospective_source_bounded','source_payload_sha256':sha(run/'inputs/evidence_payload.json'),
      'grouping_review':{'audit_sha256':sha(accepted/'grouping_audit.json'),'review_sha256':sha(accepted/'final_grouping_review.json')},
      'provenance':{'run':str(run),'protocol_sha256':sha(run/'protocol.json'),'raw_refinement_sha256':spec['raw_refinement_sha256'],
       'raw_audit_sha256':spec['raw_audit_sha256'],'refinement_subdirectory':spec.get('refinement_subdirectory','.'),
       'review_spec_sha256':sha(spec_path),'acceptance_component':VERSION,'acceptance_component_sha256':sha(Path(__file__)),
       'normalizer_id':protocol['normalizer_id'],'compiled_rules_sha256':sha(accepted/'compiled_retrieval_rules.json'),
       'keyword_design_review_sha256':sha(accepted/'keyword_design_review.json'),'source_identity_map_sha256':sha(run/'inputs/source_identity_map.json'),'compression_review_sha256':sha(accepted/'compression_review.json'),'upstream_dependencies_sha256':sha(accepted/'context_dependencies.json'),'dependency_accounting_sha256':sha(accepted/'dependency_accounting.json')},'result':view}
    if spec.get('retrieval_companion'):
        resource=spec['retrieval_companion'];path=Path(resource['path']).resolve()
        assert sha(path)==resource['sha256']
        policy=load(path)
        assert policy['asset']==asset and policy['direct_asset_retrieval']['asset']==asset
        wrapper['retrieval_config']=policy
        save(accepted/'retrieval_companion.json',policy)
        save(accepted/'acceptance_settings.json',{'version':VERSION,'stage':'local_retrieval_companion',
          'resource':resource,'model_prompt_changed':False,'original_frozen_processing_settings_changed':False,
          'judging_activated':False,'at_utc':at})
    save(accepted/'worldview.json',wrapper)
    for n,target in [('local_sources.json','topic_evidence.json'),('source_identity_map.json','source_identity_map.json')]:
        shutil.copyfile(run/'inputs'/n,accepted/target)
    lines=[protocol['asset_name']+' worldview — cutoff '+protocol['cutoff_exclusive_utc'][:10],
      protocol['workflow_version']+'; '+effective['model']+' '+effective['reasoning']+'; source reviewed.',
      'Evidence: '+protocol['start_inclusive_utc'][:10]+' to '+protocol['cutoff_exclusive_utc'][:10]+' exclusive.',
      'Actual construction availability: '+at,'',view['summary']]
    for i,t in enumerate(view['topics'],1):
        lines+=['',str(i)+'. '+t['name'],'Subtopics: '+'; '.join(t['subtopics']),t['mechanism']]
    lines+=['','Coverage gaps:']+['- '+v for v in view['coverage_gaps']]
    (accepted/'WORLDVIEW.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return {'status':'source_reviewed_accepted_reference','asset':asset,'cutoff':protocol['cutoff_exclusive_utc'],
      'topics':len(view['topics']),'edits':len(edits),'audit_edits':len(audit_edits),'worldview':str(accepted/'worldview.json'),'new_model_calls':0}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,required=True);parser.add_argument('--spec',type=Path,required=True)
    parser.add_argument('--output',default='reviewed_v1');args=parser.parse_args()
    print(json.dumps(accept(args.run,args.spec,args.output)))
if __name__=='__main__':main()

"""Frozen semantic keyword acceptance checks around the unchanged source sealer.

No model calls. Real-news assessments are explicit human review, not inferred
from matcher successes or counts. Existing accepted and frozen runs are unchanged.
"""
import copy
import hashlib
import json
from pathlib import Path

from worldview_create import construction_v26 as runner
from worldview_create import review_acceptance_v6 as prior
from twits_mcp.message_matching_v2 import compile_rules, hits

VERSION = 'worldview-keyword-guard-acceptance-v1'
load = prior.load


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def controls(worldview, direct_policy, policy, normalizer_id):
    from twits_mcp.search_normalization import normalize_text
    compiled=compile_rules(worldview['topics'],normalizer_id=normalizer_id)
    direct=compile_rules([{'id':'direct_asset','keyword_rules':direct_policy['direct_asset_retrieval']['keyword_rules']}],normalizer_id=normalizer_id)
    result=[]
    for case in policy['cases']:
        row={'text':case['text'],'normalized_text':normalize_text(case['text'],normalizer_id=normalizer_id),'normalizer_id':normalizer_id}
        topic_ids=hits(row,compiled);direct_hit=bool(hits(row,direct))
        actual={'topics':bool(topic_ids),'direct':direct_hit,'either':bool(topic_ids)or direct_hit}[case['route']]
        result.append({**case,'topic_ids':topic_ids,'direct_hit':direct_hit,'passed':actual==case['expected_match']})
    return result


def validate_review(worldview,direct_policy,policy,review,archive,normalizer_id):
    if review.get('decision')!='accept' or review.get('blocking_issues')!=[]:
        raise ValueError('Unresolved keyword relevance review')
    if review.get('worldview_content_sha256')!=canonical_hash(worldview):
        raise ValueError('Keyword review binds different worldview content')
    if review.get('direct_policy_sha256')!=canonical_hash(direct_policy):
        raise ValueError('Keyword review binds different direct routes')
    actual=controls(worldview,direct_policy,policy,normalizer_id)
    if review.get('controls')!=actual or not all(c['passed']for c in actual):
        raise ValueError('Keyword semantic controls failed or changed')
    expected={(t['id'],i)for t in worldview['topics']for i,_ in enumerate(t['keyword_rules'])}
    rows=review.get('rule_reviews',[])
    if len(rows)!=len(expected) or {(r['topic_id'],r['rule_index'])for r in rows}!=expected:
        raise ValueError('Every final retrieval branch needs explicit sense/exclusion review')
    for row in rows:
        if row.get('exclusion_decision')not in ('used','positive_disambiguation','no_known_ambiguity'):
            raise ValueError('Exclusion decision required')
        if not isinstance(row.get('reason'),str)or not row['reason'].strip():
            raise ValueError('Rule review reason required')
    for key in ('retained_reports','removed_reports'):
        reports=review.get(key)
        if not isinstance(reports,list)or not reports:
            raise ValueError('Review retained and removed real reports')
        for r in reports:
            original=archive.get(r.get('source_id'))
            if not original or r.get('source_text_sha256')!=original['source_text_sha256']:
                raise ValueError('Real-news review must bind an exact frozen original')
            if r.get('assessment')not in ('include','background','exclude','uncertain')or not r.get('reason'):
                raise ValueError('Explicit real-news relevance assessment required')
            if r.get('unresolved_lost_evidence')is not False:
                raise ValueError('Unresolved evidence loss remains')
    if review.get('limits_acknowledged')is not True:
        raise ValueError('Development samples do not establish precision or recall')
    return {'version':VERSION,'controls_passed':len(actual),'rules_reviewed':len(rows),
        'retained_reports_reviewed':len(review['retained_reports']),'removed_reports_reviewed':len(review['removed_reports'])}


def accept(run,spec_path,output='reviewed_v1'):
    run=Path(run).resolve();spec_path=Path(spec_path).resolve();runner.verify(run)
    spec=load(spec_path);resolved=load(run/'settings/resolved_settings.json')
    policy_path=runner.resource(run,resolved,'mx_keyword_guard_policy')
    review_path=Path(spec['keyword_review_path']).resolve()
    if runner.sha(review_path)!=spec['keyword_review_sha256']:
        raise ValueError('Keyword review hash mismatch')
    source=(run/'outputs'/spec.get('refinement_subdirectory','.')).resolve()
    if not source.is_relative_to(run/'outputs'):raise ValueError('Invalid reviewed source')
    worldview,_=prior.apply(load(source/'refined.json'),spec['edits'])
    direct_path=Path(spec['retrieval_companion']['path']).resolve()
    if runner.sha(direct_path)!=spec['retrieval_companion']['sha256']:
        raise ValueError('Direct policy hash mismatch')
    archive={x['source_id']:x for x in runner.eligible_archive_rows(run)}
    checked=validate_review(worldview,load(direct_path),load(policy_path),load(review_path),archive,load(run/'protocol.json')['normalizer_id'])
    if spec.get('keyword_acceptance_component')!=VERSION or spec.get('keyword_acceptance_component_sha256')!=runner.sha(__file__):
        raise ValueError('Acceptance component must be frozen and bound')
    result=prior.accept(run,spec_path,output)
    target=run/'outputs'/output
    prior.save(target/'keyword_semantic_acceptance.json',{**checked,'review_sha256':runner.sha(review_path),
        'policy_sha256':runner.sha(policy_path),'worldview_content_sha256':canonical_hash(worldview)})
    return {**result,'keyword_acceptance':checked}

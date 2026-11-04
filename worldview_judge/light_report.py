"""Offline reporting for the frozen light Gold experiment; zero model requests."""
from collections import Counter, defaultdict
from pathlib import Path
import json

from llm_backend.files import save, now
from .light_pipeline import load, rows, sha, write_rows, instant
from .light_continue_untouched import ROOT

def report(root=ROOT):
    p=load(root/'protocol.json');plan=load(root/'continuation.json')
    sources={r['source_id']:r for r in rows(root/'candidates.jsonl')}
    decisions=[];errors=[];extras=[]
    for f in sorted((root/'validated').glob('*.json')):
        v=load(f)
        for r in v['valid']:
            decisions.append({**sources[r['source_id']],**r,'classification_available_at_utc':v['available_at_utc'],
                'execution_request_id':v['request_id'],'worldview_sha256':p['worldview_sha256'],
                'novelty_status':'not_semantically_validated','retrospective':True})
        for sid,e in v['errors'].items():errors.append({**sources[sid],'error':e,'batch':v['batch'],'execution_request_id':v['request_id']})
        extras.extend({'batch':v['batch'],'row':r} for r in v['extras'])
    decisions.sort(key=lambda r:(instant(r['publication_time']),r['source_id']))
    byid={r['source_id']:r for r in decisions}
    assert len(byid)==len(decisions)
    requested={r['source_id'] for r in decisions}|{r['source_id'] for r in errors}
    not_submitted=[s for sid,s in sources.items() if sid not in requested]
    parent=Path(plan['parent']);attempts=[]
    for base in (parent,root):
        for f in sorted((base/'execution/requests').glob('*/result.json')):
            v=load(f);attempts.append({'path':str(f),'request_id':v['request_id'],'status':v['status'],
                'available_at_utc':v['available_at_utc'],**{k:v['attempt'].get(k) for k in ('elapsed_seconds','http_status','connection_attempts','cache_metrics')}})
    weekly=defaultdict(list)
    for r in decisions:
        year,week,_=instant(r['publication_time']).isocalendar();weekly[f'{year}-W{week:02d}'].append(r)
    weekly=[{'iso_week':w,'sources':len(rs),'materiality':dict(Counter(r['strength'] for r in rs)),
             'relevance':dict(Counter(r['relevance'] for r in rs))} for w,rs in sorted(weekly.items())]
    topic_stats=[]
    for t in load(root/'worldview.json')['result']['topics']:
        rs=[r for r in decisions if t['id'] in r['topics']]
        topic_stats.append({'id':t['id'],'name':t['name'],'judged_sources':len(rs),
            'retrieved_sources':sum(t['id'] in s['matched_topics'] for s in sources.values()),
            'materiality':dict(Counter(r['strength'] for r in rs)),
            'scenarios':dict(Counter(r['scenario'] for r in rs)),
            'feedback':dict(Counter(r['worldview_feedback'] for r in rs))})
    feedback=[r for r in decisions if r['worldview_feedback']!='none' or r['worldview_fit'] in ('new_driver','partial')]
    escapes=[r for r in decisions if r['lane']!='worldview_rules' and r['relevance']=='relevant']
    quality=[]
    for r in decisions:
        # Diagnostic lexical flags only; do not alter judgments or call these errors automatically.
        if any(s in r['reason'].lower() for s in ('duplicate','already priced','already reported','previous report','repeated report')):
            quality.append({**r,'review_flag':'Possible unsupported earlier/peer baseline; inspect original text manually'})
    stats={'at_utc':now(),'worldview':p['worldview_version'],'period':[p['start_inclusive_utc'],p['end_exclusive_utc']],
        'batches_validated':len(list((root/'validated').glob('*.json'))),'batches_total':p['batches'],
        'raw':p['raw_count'],'retained_sources':len(sources),'valid':len(decisions),'validation_pending':len(errors),'not_submitted':len(not_submitted),
        'strength':dict(Counter(r['strength'] for r in decisions)),'relevance':dict(Counter(r['relevance'] for r in decisions)),
        'direction':dict(Counter(r['direction'] for r in decisions)),'worldview_fit':dict(Counter(r['worldview_fit'] for r in decisions)),
        'feedback':dict(Counter(r['worldview_feedback'] for r in decisions)),
        'relevant_escape_sources':len(escapes),'escape_high':sum(r['strength']=='high' for r in escapes),
        'requests':len(attempts),'connections':sum(a.get('connection_attempts') or 0 for a in attempts),
        'cache_hits':sum(bool((a.get('cache_metrics') or {}).get('cache_hit')) for a in attempts),
        'summed_execution_seconds':sum(a.get('elapsed_seconds') or 0 for a in attempts),'cost_usd':None,
        'quality_flags':len(quality),'published':False,
        'limitations':['Fixed historical-evidence worldview built retrospectively in2026; no historically deployed availability.',
          'Only retrieved/escape/control candidates judged; unmatched audit is a sample, not exhaustive recall.',
          'Individual source judgments, no semantic deduplication, event packets or prior-source baseline. Highs are not independent new events.',
          'New protocol and different period: no controlled causal comparison with v2_glm53_low or old worldview.',
          'Worldview feedback is model-proposed diagnostic material, not independently validated errors. No cards changed.',
          'Invalid outputs retained/pending; none automatically replayed. Valid citations do not establish semantic correctness.']}
    out=root/'report';out.mkdir(exist_ok=True)
    save(out/'summary.json',stats);save(out/'topics.json',topic_stats);save(out/'weekly_counts.json',weekly);save(out/'execution_metrics.json',attempts)
    write_rows(out/'decisions.jsonl',decisions);write_rows(out/'validation_pending.jsonl',errors)
    write_rows(out/'not_submitted.jsonl',not_submitted);write_rows(out/'extras.jsonl',extras)
    write_rows(out/'worldview_feedback.jsonl',feedback);write_rows(out/'retrieval_escapes.jsonl',escapes);write_rows(out/'baseline_quality_flags.jsonl',quality)
    write_rows(out/'high.jsonl',[r for r in decisions if r['strength']=='high'])
    lines=['Gold light worldview: October20–December31 2025 UTC',f'Generated {now()}',
           f"Coverage: {stats['batches_validated']}/{stats['batches_total']} batches; {len(decisions)} valid, {len(errors)} validation pending, {len(not_submitted)} not submitted.",
           'Backend: ZCode CLI / GLM-5.3 Low. Worldview construction: GLM-5.3 Max.',
           f"Raw {p['raw_count']}; retained {len(sources)}; copies {p['skipped_copies']}.",
           'Materiality: '+json.dumps(stats['strength']), 'Relevance: '+json.dumps(stats['relevance']),
           'Worldview fit: '+json.dumps(stats['worldview_fit']), 'Feedback: '+json.dumps(stats['feedback']),
           f"Rule escape positives: {len(escapes)} relevant, {stats['escape_high']} High. These include Gold escape and sampled unmatched controls.",
           f"Execution: {len(attempts)} logical requests, {stats['connections']} physical connections, {stats['cache_hits']} reported cache hits; cash cost unavailable.",
           '', 'PER TOPIC (overlapping memberships; do not sum as independent events)']
    lines += [t['id']+': '+json.dumps({k:t[k] for k in ('judged_sources','retrieved_sources','materiality','feedback')}) for t in topic_stats]
    lines += ['', 'ILLUSTRATIVE WORLDVIEW FEEDBACK (model suggestions, not reviewed truth)']
    examples=[]
    for tag in ('missing_driver','boundary_ambiguity','scenario_too_narrow','conflicting_channels','insufficient_source_context'):
        examples.extend([r for r in feedback if r['worldview_feedback']==tag][:3])
    for r in examples:
        lines += [f"{r['source_id']} | {r['publication_time']} | {r['strength']} | {r['worldview_feedback']} | {r['reason']}",r['text'],'']
    lines += ['LIMITATIONS']+stats['limitations']
    (out/'REPORT.txt').write_text('\n'.join(lines)+'\n',encoding='utf8')
    save(out/'artifact_hashes.json',{str(f.relative_to(out)):sha(f) for f in out.iterdir() if f.is_file() and f.name!='artifact_hashes.json'})
    print(json.dumps({k:stats[k] for k in ('batches_validated','valid','validation_pending','not_submitted','strength','requests')}),flush=True)
    return stats

if __name__=='__main__':report()

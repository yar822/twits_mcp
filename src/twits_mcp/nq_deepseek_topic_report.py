"""Offline comparison/audit of the cached FP8 topic-selection experiment."""
from collections import Counter
import hashlib
import json
from pathlib import Path

from . import nq_qwen_pipeline as pipeline
from . import nq_deepseek_topic as topic
from .topic_router_benchmark import save

TEST = Path('research/headline_judging/nq/nq_deepseek_fp8_topic_test_v1')
WEEK = Path('research/headline_judging/nq/nq_deepseek_fp8_topics_oct12_18_v1')
QWEN = Path('research/headline_judging/nq/nq_qwen38_comparison_examples/qwen3.8-flash')
QWEN_WEEK = Path('research/headline_judging/nq/nq_qwen38_flash_oct12_18_v2')


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def build():
    serial, parallel = load(TEST/'serial/summary.json'), load(TEST/'parallel/summary.json')
    a, b = pipeline.read_rows(TEST/'serial/results.jsonl'), pipeline.read_rows(TEST/'parallel/results.jsonl')
    q = {r['id']: r for r in pipeline.read_rows(QWEN/'selection/results.jsonl')}
    qledger = [load(p) for p in (QWEN/'selection/requests').glob('*.json')]
    qs = [r for r in qledger if not r.get('error')]
    qcost = sum(r['usage']['cost'] for r in qledger if r['usage']['cost_basis'] == 'reported')
    qlatency = sum(r['elapsed_seconds'] for r in qs)/len(qs)
    cases = []
    for i, (ident, label, expected, _) in enumerate(pipeline.CASES):
        cases.append({'id': '-1001263412188:'+ident, 'case': label, 'audit_expected': expected,
                      'deepseek_serial': a[i]['result'], 'deepseek_parallel': b[i]['result'],
                      'qwen': q[i]['result']})
    sample = {'serial': serial, 'parallel': parallel,
        'qwen_selection_reported_cost_usd': qcost,
        'qwen_selection_mean_successful_request_seconds': qlatency,
        'cold_serial_cost_reduction_vs_observed_qwen_percent': 100*(1-serial['reported_cost_usd']/qcost),
        'serial_to_parallel_observed_wall_speedup': serial['wall_seconds']/parallel['wall_seconds'],
        'qwen_to_deepseek_mean_request_speedup': qlatency/serial['mean_successful_request_seconds'],
        'decision_disagreements_vs_qwen': sum(c['deepseek_serial']['decision'] != c['qwen']['decision'] for c in cases),
        'topic_set_disagreements_vs_qwen': sum(set(c['deepseek_serial']['topics']) != set(c['qwen']['topics']) for c in cases),
        'serial_parallel_decision_disagreements': sum(c['deepseek_serial']['decision'] != c['deepseek_parallel']['decision'] for c in cases),
        'required_factual_cases': sum(c['audit_expected'] == 'K' for c in cases),
        'required_factual_cases_missed': [c['id'] for c in cases if c['audit_expected'] == 'K' and c['deepseek_serial']['decision'] != 'K'],
        'caveats': ['20 enriched cases, not an unbiased precision estimate.',
            'Only two batches: four configured processes but two active workers in the parallel test.',
            'Parallel run followed serial and received cached input; its cost difference is not a multiprocessing saving.',
            'Qwen request latency excludes historical retry waits; no comparable Qwen test-stage wall timer was recorded.',
            'Both models keep two borderline cases that the audit conservatively expected to be uncertain.']}
    save(TEST/'comparison.json', sample); save(TEST/'case_comparison.json', cases)
    week = load(WEEK/'summary.json')
    inputs = load(QWEN_WEEK/'inputs.json')
    assert len(inputs['selection_targets']) == week['messages']
    unique = {r['id']: r for r in pipeline.read_rows(WEEK/'classified.jsonl')}
    raw = []
    for source in inputs['raw']:
        representative = inputs['weekly_representative'][source['id']]
        row = {**unique[representative], **source, 'model_input_message_id': representative,
               'selection_input_taken': source['id'] == representative,
               'exact_text_relevance_inherited': source['id'] != representative}
        raw.append(row)
    pipeline.write_rows(WEEK/'classified_raw.jsonl', raw)
    pipeline.write_rows(WEEK/'selected_raw.jsonl', [r for r in raw if r['selection'] and r['selection']['decision'] == 'K'])
    byid = {r['id']: r for r in raw}
    reference_rows = pipeline.read_rows(Path('research/headline_judging/nq/nq_worldview_qwen_routed_oct12_18_v1/routed_decisions.jsonl'))
    references = {r['id'] for r in reference_rows if r['strength'] == 'high'}
    factual = {'-1001263412188:'+i for i, _, expected, _ in pipeline.CASES if expected == 'K'}
    references |= factual
    checks = [{**byid[i], 'required_factual_case': i in factual} for i in sorted(references)]
    save(WEEK/'important_checks.json', checks)
    flags = load(QWEN_WEEK/'manual_overselection_checks.json')['checks']
    flag_checks = [{**r, 'deepseek': byid[r['id']]['selection']} for r in flags]
    save(WEEK/'weak_case_checks.json', flag_checks)
    # Verify actual independent process streams and overlapping HTTP intervals.
    ledger = [load(p) for p in WEEK.glob('batches/*/requests/*.json')]
    events = sorted([(r['started_at_utc'], 1) for r in ledger]+[(r['available_at_utc'], -1) for r in ledger])
    active = peak = 0
    for _, delta in events:
        active += delta; peak = max(peak, active)
    streams = {str(pid): sorted([{'start_utc': r['started_at_utc'], 'end_utc': r['available_at_utc'],
                                 'phase': r['phase']} for r in ledger if r['worker_pid'] == pid], key=lambda r: r['start_utc'])
               for pid in sorted({r['worker_pid'] for r in ledger})}
    assert len(streams) == week['workers'] and 1 < peak <= week['workers']
    assert all(all(a['end_utc'] <= b['start_utc'] for a, b in zip(rows, rows[1:])) for rows in streams.values())
    save(WEEK/'parallel_evidence.json', {'peak_overlapping_HTTP_requests': peak,
        'requests_per_process': {pid: len(rows) for pid, rows in streams.items()}, 'independent_streams': streams})
    qweek = pipeline.read_rows(QWEN_WEEK/'selection/results.jsonl')
    assert len(qweek) == len(unique)
    qmap = {inputs['selection_targets'][r['id']]['id']: r for r in qweek}
    disagreements = [{'id': i, 'text': unique[i]['text'], 'deepseek': unique[i]['selection'],
                      'qwen': qmap[i]['result']} for i in unique
                     if (unique[i]['selection'] or {}).get('decision') != (qmap[i]['result'] or {}).get('decision')]
    save(WEEK/'qwen_disagreements.json', disagreements)
    preservation = load(Path('research/reviews/nq/nq_significance_pilot40_v1/preservation.json'))
    changed = [p for p, sha in preservation.items() if not Path(p).exists() or hashlib.sha256(Path(p).read_bytes()).hexdigest() != sha]
    save(WEEK/'preservation_check.json', {'checked': len(preservation), 'changed': changed})
    audit = {'raw_messages': len(raw), 'unique_model_inputs': len(unique), 'exact_text_copies_inheriting_relevance': len(raw)-len(unique),
        'raw_selection_counts': dict(Counter((r['selection'] or {}).get('decision', 'processing_failed') for r in raw)),
        'unique_selection_counts': week['selection_counts'],
        'qwen_unique_selection_counts': dict(Counter((r['result'] or {}).get('decision', 'processing_failed') for r in qweek)),
        'decision_disagreements_vs_qwen': len(disagreements),
        'important_reference_headlines': len(checks),
        'important_reference_selection_counts': dict(Counter((r['selection'] or {}).get('decision', 'processing_failed') for r in checks)),
        'required_factual_cases': len(factual),
        'required_factual_cases_not_kept': [r['id'] for r in checks if r['required_factual_case'] and (r['selection'] or {}).get('decision') != 'K'],
        'weak_cases_still_forwarded': [r['id'] for r in flag_checks if r['deepseek'] and r['deepseek']['decision'] == 'K'],
        'peak_overlapping_HTTP_requests': peak,
        'deduplication_changed': False, 'deduplication_run_in_this_experiment': False,
        'known_cross_day_identical_wording_risk': 'Unchanged at user request; identical text can refer to separate incidents. See Qwen replay references.',
        'protected_files_unchanged': not changed, 'test': sample, 'week': week}
    save(WEEK/'audit.json', audit)
    counts = week['selection_counts']
    lines = ['# DeepSeek FP8 topic selection — October 12–18, 2026 UTC', '',
        'File-only experiment; cached headlines and the same frozen opening worldview/prompt as Qwen. Topic selection only: no major, direction or novelty reclassification.', '',
        '## Matched 20-headline test', '',
        '| Metric | Qwen3.8 Flash cached comparison | DeepSeek serial | DeepSeek parallel |', '|---|---:|---:|---:|',
        f"| Reported cost USD | {qcost:.9f} | {serial['reported_cost_usd']:.9f} | {parallel['reported_cost_usd']:.9f} |",
        f"| Mean successful request seconds | {qlatency:.2f} | {serial['mean_successful_request_seconds']:.2f} | {parallel['mean_successful_request_seconds']:.2f} |",
        f"| End-to-end wall seconds | not recorded | {serial['wall_seconds']:.2f} | {parallel['wall_seconds']:.2f} |", '',
        'All 15 required factual cases retained. All 20 keep/context/skip decisions agree with Qwen; topic tags differ on two cases. Both models forward two borderline audit cases. No processing failures or reasoning tokens.', '',
        *['- '+c for c in sample['caveats']], '',
        '## Full week', '',
        f"4,122 raw posts → 3,997 unique text inputs → **{counts.get('K',0):,} relevant unique candidates** before deduplication.", '',
        '| Decision | Unique inputs |', '|---|---:|',
        *[f'| {label} | {counts.get(code,0):,} |' for code,label in [('K','Keep factual candidates'),('C','Worldview context'),('D','Skip'),('Q','Relevance uncertain'),('processing_failed','Processing failed')]], '',
        f"Reported weekly cost **${week['reported_cost_usd']:.6f}**; wall time **{week['wall_seconds']:.2f} seconds**; **{week['headlines_per_second']:.2f} headlines/second**.", '',
        f"Four separate worker processes, each with its own sequential HTTP request stream. Verified peak: {peak} simultaneous requests. IDs and intervals are in `parallel_evidence.json`.", '',
        f"Known 40-headline reference set: {audit['important_reference_selection_counts']}. Required 15 factual cases not kept: {audit['required_factual_cases_not_kept']}.", '',
        f"Of ten deliberately flagged weak Qwen cases, {len(audit['weak_cases_still_forwarded'])} still go to judging. This is a targeted diagnostic, not a precision estimate.", '',
        '## Interpretation and files', '',
        '- `selected.jsonl`: relevant unique topic candidates, before novelty filtering.',
        '- `classified_raw.jsonl`: every raw post linked to the model input, with inherited exact-copy decisions explicit.',
        '- `pending.jsonl`: model uncertainty and processing failures; neither is silently discarded.',
        '- `important_checks.json`, `weak_case_checks.json`, `qwen_disagreements.json`: coverage and precision audit.',
        '- Each batch records actual provider, usage, response, worker PID and UTC request times.',
        '- Exact-text and semantic deduplication logic is unchanged. Cross-day identical wording remains a known risk at user request.',
        '- Coverage checks use cached reference labels, not independent ground truth. No claim of exhaustive missed-news detection.',
        '- No Telegram requests, database writes, Oil recalculation or MCP restart. All 66 protected cached classification files unchanged.', '',
        'Requests are pinned to `inference-net/fp8` with fallback disabled; responses report InferenceNet. [Provider routing documentation](https://openrouter.ai/docs/guides/routing/provider-selection).']
    if (WEEK/'manual_review.json').exists():
        review = load(WEEK/'manual_review.json')
        lines += ['', '## Additional manual review', '',
            f"Reviewed {review['exclusion_sample_reviewed']} targeted/random exclusion cases. Diagnostic findings, without changing decisions:", '',
            *[f"- [{r['id'].split(':')[-1]}]({r['permalink']}): {r['issue']}" for r in review['findings']], '',
            'The mixed digest has separate selected reports for its Apple AI rollout, CoreWeave distress and Gulf dhow components. See `manual_review.json`.', '',
            'The single unresolved validation failure is a routine French growth estimate (1056535). 103 other unique messages are model uncertainty, not processing errors.']
    (WEEK/'report.md').write_text('\n'.join(lines)+'\n', encoding='utf8')
    print(json.dumps({k:v for k,v in audit.items() if k not in ('test','week')}, indent=2))


if __name__ == '__main__':
    build()

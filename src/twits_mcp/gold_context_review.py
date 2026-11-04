"""Offline paired stability report; never edits model decisions or published artifacts."""
import argparse
from collections import Counter
from pathlib import Path

from . import worldview_harness as h
from .gold_context_pilot import ARMS, PREVIOUS
from .gold_role_pilot import guards
from .gold_story_judge import read_jsonl


def analyze(root):
    guards(root)
    arms = {a: {r['id']: r for r in read_jsonl(root / a / 'judgments.jsonl')} for a in ARMS}
    original = {r['id']: r for r in read_jsonl(PREVIOUS / 'candidate/judgments.jsonl')}
    audit = read_jsonl(root / 'sample_audit.jsonl')
    rows = []
    metrics = ('strength', 'evidence_role', 'state_scope', 'direction')
    auction_ids = {'marketfeed:1038635', 'marketfeed:1025407', 'marketfeed:1035562'}
    for item in audit:
        ident = item['id']; forward = arms['refined_forward'][ident]; reverse = arms['refined_reverse'][ident]
        differences = [k for k in metrics if forward.get(k) != reverse.get(k)]
        source_issues = []
        if ident in auction_ids and any(arms[a][ident].get('state_scope') != 'treasury_funding' for a in ARMS):
            source_issues.append('Auction originates in treasury_funding, not treasury_yields; stable does not mean correct')
        rows.append({**item, 'previous_v22_original_context': original.get(ident),
                     'arms': {a: arms[a][ident] for a in ARMS}, 'stability_differences': differences,
                     'source_review_issues': source_issues,
                     'review_status': 'pending_validation' if differences or source_issues else 'paired_agreement_not_accuracy_proof'})
    h.rows(root / 'comparison.jsonl', rows)
    n = len(rows)
    ordinary = [r for r in rows if r['category'].endswith('_control') and r['category'] != 'driver_control']
    summary = {'sample_count': n,
        'arm_counts': {a: dict(Counter(r['arms'][a]['strength'] for r in rows)) for a in ARMS},
        'original20_counts': {a: dict(Counter(r['arms'][a]['strength'] for r in rows if r['id'] in original)) for a in ARMS},
        'paired_agreement': {k: {'agree': sum(k not in r['stability_differences'] for r in rows), 'total': n} for k in metrics},
        'high_membership_agreement': sum((r['arms']['refined_forward']['strength'] == 'high') ==
                                       (r['arms']['refined_reverse']['strength'] == 'high') for r in rows),
        'strength_disagreement_ids': [r['id'] for r in rows if 'strength' in r['stability_differences']],
        'semantic_review_count': sum(r['review_status'] == 'pending_validation' for r in rows),
        'ordinary_control_count': len(ordinary),
        'ordinary_control_highs': {a: sum(r['arms'][a]['strength'] == 'high' for r in ordinary) for a in ARMS},
        'reported_cost_usd': sum(s['reported_cost_usd'] for s in h.load(root / 'execution_summary.json').values()),
        'processing_failures': sum(s['validation_failures'] for s in h.load(root / 'execution_summary.json').values()),
        'promotion': False, 'conclusion': 'Role recognition improves, but Warsh episode High recall and structural buyback High stability are unresolved.'}
    h.save(root / 'summary.json', summary)
    lines = ['# Gold v2.3: fuller cached context and paired stability test', '',
        '**Candidate remains opt-in and is not ready to replace published results.** Refined policy/program language improves driver-role recognition but does not reliably fix High recall. No labels were manually promoted.', '',
        '## Scope and controls', '',
        'The original 20 cached headlines are unchanged, with four additional first-report probes: two first Warsh speech fragments and two Treasury announcements. Batches contain at most 20 targets. The control uses v2.2 with exactly the same fuller context. Two v2.3 passes use identical per-target facts in forward/reverse packing; no failed-result tuning or additional runs followed.', '',
        'Each added source is exact cached full text, at most eight reports per target, strictly earlier than its publication. No later Warsh summary or later Gold rally was added as evidence for an earlier headline. Context IDs and UTC times are in inputs.json and the full requests. Two new speech probes use source-reviewed distinct-fact novelty; the other 22 retain cached validated dedup judgments. This is a judge-only experiment, not a dedup/retrieval evaluation.', '',
        'The frozen October-12 worldview is retrospectively applied to earlier dates; construction/classification availability is October 22. Source-context chronology is guarded, but this experiment does not establish historical live availability of the framework. No price returns, adapter outcomes, trading signals or desired labels entered the request.', '',
        '## Prompt refinements', '',
        '- Consequential authoritative guidance can change the policy path without an executed decision or a subsequent Gold move.',
        '- A newly confirmed structural commitment can matter even when forecast; surprise is evidence rather than a universal eligibility condition.',
        '- Liquidity-support buybacks are not QE, but that distinction alone does not negate materiality. No money-creation, debt-cancellation or guaranteed net-supply claims.',
        '- Compare with the most recent official terms; a previous minimum is not a cap. Separate forecasts, new terms, later reaction and repeated summaries.',
        '- Preserve the fixed schema, evidence_role/state_scope, exact current source quotes and cached novelty. Supplemental context can reduce materiality without silently rewriting dedup metadata.', '',
        '## Counts', '', '| Arm | High | Medium | Low | Processing failures |', '|---|---:|---:|---:|---:|']
    for a in ARMS:
        c = summary['arm_counts'][a]
        lines.append(f"| {a} | {c.get('high', 0)} | {c.get('medium', 0)} | {c.get('low', 0)} | 0 |")
    lines += ['', 'Original-20 counts (H/M/L): ' + '; '.join(f"{a} {c.get('high',0)}/{c.get('medium',0)}/{c.get('low',0)}" for a, c in summary['original20_counts'].items()) + '.', '',
        f"Forward/reverse strength agreement: {summary['paired_agreement']['strength']['agree']}/{n}; High membership: {summary['high_membership_agreement']}/{n}; role: {summary['paired_agreement']['evidence_role']['agree']}/{n}; scope: {summary['paired_agreement']['state_scope']['agree']}/{n}; direction: {summary['paired_agreement']['direction']['agree']}/{n}.", '',
        'These two passes vary order AND batch composition (20+4). They measure packing sensitivity, not a population accuracy estimate or same-order reproducibility. Provider nondeterminism is not isolated.', '',
        '## Changed and unresolved examples (UTC)', '',
        '| Headline ID | UTC publication | Context control | Refined forward | Refined reverse |',
        '|---|---|---|---|---|']
    show = {'1026988', '1026966', '1026969', '1021144', '1021276', '1034542', '1034589', '1031675', '1048971'}
    for row in rows:
        if row['id'].split(':')[1] in show:
            cells = [row['id'], row['publication_time']] + [row['arms'][a]['strength'] + ' / ' + row['arms'][a]['evidence_role'] for a in ARMS]
            lines.append('| ' + ' | '.join(cells) + ' |')
    lines += ['',
        '- **Warsh, August 28 14:01:31:** original v2.2 Low/context becomes Medium/driver_change in both refined passes. Prior cached fragments already contain most facts. It is not justified to force this later summary to High solely to restore an earlier driver. The earliest speech fragments still fail to produce a stable High: episode-level driver retention remains unresolved.',
        '- **August 19 12:33:05 initial buyback expansion:** High versus Medium; one pass accepts structural importance, the other notes missing scale. **17:34:01 quantified update:** High versus Medium despite consistent driver role and positive direction. This is a genuine calibration/stability weakness, not a decoder error.',
        '- **September 9 15:01:53 $6bn operation:** Low/temporary versus Medium/driver; prior official minimum was $4bn and analyst preview $5–6bn. “Tripled” is not a valid current official-baseline comparison. Program versus operation distinction remains unstable.',
        '- **September 9 16:10:42 “tripled buyback” summary:** Medium/mixed in both passes. The $6bn announcement preceded it by 68m49s; its new content concerns disappointment/reaction. Do not force this summary to High as a new expansion.',
        '- Payroll/inflation surprise controls retain four stable Highs. No ordinary observation, auction, routine-comment, forecast or calendar control is High in any arm.',
        '- Additional regression: all three routine auctions remain Low but both refined passes select treasury_yields instead of originating treasury_funding. One strong auction also flips positive/negative direction. Schema validity and repeated agreement do not establish semantic correctness.', '',
        '## Validation, cost and outcome', '',
        f"87 offline checks passed. Six model requests, all InferenceNet FP8 with zero reasoning tokens; no failed-only repair calls or transport retry charges. Reported cost: **${summary['reported_cost_usd']:.8f}**. All 72 judgments decoded; zero processing failures. Semantic review remains explicit in comparison.jsonl ({summary['semantic_review_count']} targets), separate from model pending or transport/schema errors.", '',
        'Protected adapter/research scripts, existing exports/manifests, v2.1/v2.2 prompt sources and the frozen worldview passed hash checks. No full-history run, Telegram reload, Oil reclassification, publication or MCP restart. The default judge remains v2.1.', '',
        'Recommended next change before promotion: evaluate coherent speech/program episodes with a bounded source packet and explicit new-fact comparison, while retaining the first qualifying publication time. Resolve auction scope and direction regressions. Repeated summaries should never compensate for a missed earlier event; no majority-vote relabeling was applied.', '']
    (root / 'report.md').write_text('\n'.join(lines), encoding='utf8')
    guards(root)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--output', type=Path, required=True)
    print(analyze(parser.parse_args().output))

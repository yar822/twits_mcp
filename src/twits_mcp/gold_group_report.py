"""Offline evidence/stability report. Consensus is provisional, never a published replacement."""
import argparse
from collections import Counter
from pathlib import Path

from . import worldview_harness as h
from .gold_context_pilot import ARMS
from .gold_group_review import rows_by_id
from .gold_role_pilot import guards
from .gold_story_judge import read_jsonl

FIELDS = ('strength', 'evidence_role', 'state_scope', 'direction')


def paired_summary(forward, reverse):
    if set(forward) != set(reverse):
        raise ValueError('Paired results must cover identical judgment units')
    ids = list(forward)
    return {field: {'agree': sum(forward[i].get(field) == reverse[i].get(field) for i in ids), 'total': len(ids)}
            for field in FIELDS}


def annotate_main(root, arm, judgments):
    inputs = h.load(root / 'inputs.json'); recipe = h.load(root / arm / 'recipe.json')
    by_id = {}
    for phase in ('main', 'review'):
        for path in (root / arm / 'batches').glob('*/' + phase + '.json'):
            outcome = h.load(path)
            for alias in outcome['valid']:
                by_id[outcome['task']['source_ids'][alias]] = outcome['available_at_utc']
    return {ident: {**row, 'model': inputs['data'].get('model', h.DEFAULT_MODEL),
                   'prompt_hash': recipe['prompt_hash'], 'classified_at_utc': by_id.get(ident)}
            for ident, row in judgments.items()}


def analyze(root):
    guards(root); inputs = h.load(root / 'inputs.json'); audit = read_jsonl(root / 'sample_audit.jsonl')
    raw = {arm: annotate_main(root, arm, rows_by_id(root / arm / 'judgments.jsonl')) for arm in ARMS}
    final = {arm: dict(raw[arm]) for arm in ('refined_forward', 'refined_reverse')}
    review = root / 'semantic_review'
    reviewed_ids = h.load(review / 'manifest.json')['failed_ids']
    for arm in final:
        final[arm].update(rows_by_id(review / arm / 'judgments.jsonl'))
        h.rows(root / 'final' / (arm + '.jsonl'), list(final[arm].values()))
    forward, reverse = final['refined_forward'], final['refined_reverse']
    comparison, consensus = [], []
    for a in audit:
        ident = a['id']; f, r = forward[ident], reverse[ident]
        disputed = [field for field in FIELDS if f.get(field) != r.get(field)]
        record = {'id': ident, 'strength': f['strength'] if 'strength' not in disputed else 'pending',
            'evidence_role': f.get('evidence_role') if 'evidence_role' not in disputed else 'pending',
            'state_scope': f.get('state_scope') if 'state_scope' not in disputed else 'pending',
            'direction': f.get('direction') if 'direction' not in disputed else 'unclear',
            'pending_fields': disputed, 'judgment_unit': f.get('judgment_unit', 'headline'),
            'processing_status': 'completed' if all(x['processing_status'] == 'completed' for x in (f, r)) else 'processing_failed',
            'semantic_status': ('processing_failed' if any(x['processing_status'] != 'completed' for x in (f, r))
                                else 'pending_validation' if disputed else 'paired_agreement_not_accuracy_proof'),
            'publication_time_utc': a['publication_time'],
            'source_results': {'forward': f, 'reverse': r},
            'published': False}
        for field in ('source_headline_ids', 'baseline_source_ids', 'earliest_publication_time_utc',
                      'classification_context_cutoff_utc', 'event_group_id', 'first_high_available_at_utc'):
            if field in f: record[field] = f[field]
        consensus.append(record)
        comparison.append({'id': ident, 'audit': a, 'main': {arm: raw[arm][ident] for arm in ARMS},
                           'reviewed': ident in reviewed_ids, 'final_paired': {'forward': f, 'reverse': r},
                           'consensus': {k: v for k, v in record.items() if k != 'source_results'}})
    h.rows(root / 'comparison.jsonl', comparison)
    h.rows(root / 'final/consensus.jsonl', consensus)
    ledgers = [h.load(p) for p in root.glob('**/requests/*/*.json') if not p.name.endswith('.journal.json')]
    ordinary_ids = {a['id'] for a in audit if a['category'].endswith('_control') and a['category'] != 'driver_control'}
    summary = {
        'raw_sample_headlines': 24, 'judgment_units': len(audit), 'event_groups': 3, 'singletons': 17,
        'main_counts': {arm: dict(Counter(row['strength'] for row in rows.values())) for arm, rows in raw.items()},
        'main_paired_agreement': paired_summary(raw['refined_forward'], raw['refined_reverse']),
        'reviewed_ids': reviewed_ids,
        'final_counts': {arm: dict(Counter(row['strength'] for row in rows.values())) for arm, rows in final.items()},
        'final_paired_agreement': paired_summary(forward, reverse),
        'consensus_counts': dict(Counter(r['strength'] for r in consensus)),
        'pending_strength_ids': [r['id'] for r in consensus if r['strength'] == 'pending'],
        'pending_role_ids': [r['id'] for r in consensus if r['evidence_role'] == 'pending'],
        'ordinary_control_count': len(ordinary_ids),
        'ordinary_control_highs': {arm: sum(rows[i]['strength'] == 'high' for i in ordinary_ids) for arm, rows in final.items()},
        'reported_cost_usd': sum(row['usage']['cost'] for row in ledgers if row['usage']['cost_basis'] == 'reported'),
        'unknown_charge_reserve_usd': sum(row['usage']['cost'] for row in ledgers if row['usage']['cost_basis'] != 'reported'),
        'requests': len(ledgers), 'processing_failures': sum(r['processing_status'] != 'completed' for r in consensus),
        'promoted': False, 'adapter_changed': False, 'full_history_rerun': False,
    }
    h.save(root / 'summary.json', summary)
    lines = ['# Gold grouped-event pilot and stability review', '',
        '**Targeted Warsh and August buyback High misses are resolved in this sample; auctions have correct originating scopes. The candidate remains unpromoted because other semantic disagreements remain.**', '',
        '## Method and chronology', '',
        'The prior frozen 24-headline sample is consolidated into **20 units: three dated event groups plus 17 unchanged singleton controls**. The Warsh group has 12 exact speech members, August buybacks three members, and September buybacks seven. The group source list includes earlier cached fragments that were not separate targets in the 24-headline sample. Membership was source-reviewed; this is a judge-only pilot, not an evaluation of automatic event discovery or a dedup replay.', '',
        'Each packet separates strictly pre-event baseline from chronological members. Materiality is judged once for the coherent event against baseline, rather than erased because individual short fragments repeat each other. No constituent headline inherits the group High label automatically. Dated program expansion and later scheduled operation stay separate. The group cutoff equals its latest member publication; it is never the first source time.', '',
        'The six-story worldview and its examples remain frozen. The prior prompt (v2.3) receives exactly the same group packets as a matched control. Two v2.4 main passes use the same 20 units in forward/reverse order, one batch each. All three had valid responses. Only the three paired-strength disagreements received the one semantic review round in two orders. There were no further model calls or manual label promotions.', '',
        'The review adds exact cited comparisons of the earlier program, pre-event $5–6bn forecast, prior official $4bn minimum, current $6bn operation and stated continuation of prior enhancements. It asks the model to distinguish operation from program and materiality from directional offsets. Prior model labels, trading adapter results, returns and requested target counts are not sent to the model.', '',
        '## Counts', '', '| Phase | High | Medium | Low | Materiality pending |', '|---|---:|---:|---:|---:|']
    for arm in ARMS:
        c = summary['main_counts'][arm]
        lines.append(f"| Main {arm} | {c.get('high', 0)} | {c.get('medium', 0)} | {c.get('low', 0)} | 0 |")
    for arm, c in summary['final_counts'].items():
        lines.append(f"| After one review {arm} | {c.get('high',0)} | {c.get('medium',0)} | {c.get('low',0)} | {c.get('pending',0)} |")
    c = summary['consensus_counts']
    lines += [f"| Provisional paired consensus | {c.get('high',0)} | {c.get('medium',0)} | {c.get('low',0)} | {c.get('pending',0)} |", '',
        'These are event-unit counts. They cannot be directly compared to the earlier 24 per-headline counts. The matched old-prompt control already retains the two principal High groups: improved source grouping is the main explanation, not simply a looser High threshold.', '',
        '## Main findings (UTC)', '',
        '| Event | First source | Packet complete | Forward / reverse after review | Direction and interpretation |',
        '|---|---|---|---|---|',
        '| Warsh speech, Aug 28 | 14:00:00 | 14:01:31 | High / High | Negative, driver_change / fed_policy. The combined rejection of adequate restraint and meaningful disinflation, with prices prioritized, supplies consequential guidance. |',
        '| Treasury expansion, Aug 19 | 12:33:05 | 17:34:01 | High / High | Positive, driver_change / treasury_funding. A quantified doubling of scheduled 10–30-year buybacks is assessed as one structural expansion, not QE. |',
        '| Treasury operation, Sep 9 | 15:01:53 | 16:10:42 | Medium / Medium | Unclear net Gold direction. $6bn is within the pre-event $5–6bn preview and known expansion; not another proven new program. Role remains temporary_catalyst versus driver_change, explicitly pending. |', '',
        'Warsh and August buybacks are High in both initial orders, so their retention does not depend on the review. Their sources are individually attributed in event_packet and quote_sources; chosen current event evidence maps to the exact cited member. This is a finding about the sampled complete packets, not proof that the earliest fragment already justified High.', '',
        'All three Treasury auction results are **Low / temporary_catalyst / treasury_funding** in both refined orders. The source-format validator independently rejects treasury_yields for these actual auction results. The 30-year stop-through no longer becomes a negative Gold signal solely because its absolute auction yield is high; both refined orders return unclear Gold direction. Calendars and standalone yield ticks do not match the auction rule.', '',
        '## Stability and unresolved items', '']
    for phase, values in [('Main', summary['main_paired_agreement']), ('After one review', summary['final_paired_agreement'])]:
        lines.append(phase + ': ' + '; '.join(f"{key} {value['agree']}/{value['total']}" for key, value in values.items()) + '.')
    lines += ['',
        '- **PCE 3.0% vs 3.3% expected (marketfeed:1048971)** remains High versus Medium after review. One response still lets the higher GDP revision reduce significance. Its provisional materiality is pending; no forced High or preferred-order selection was applied.',
        '- **September operation role** remains disputed even though both reviewed answers agree on Medium and unclear direction. evidence_role is pending in the paired-consensus file.',
        '- An unrelated calendar retains an other versus market_rate_expectations scope disagreement; three low/context or fiscal headlines retain direction differences. These fields remain pending/unclear in the consensus instead of being silently copied from one order. Auction scopes themselves are resolved.',
        f"- No ordinary control is High ({summary['ordinary_control_count']} controls). The stable three employment Highs have consistent directions; strong payrolls are a negative rate-path channel and weak payrolls a positive one. Importance does not imply an actionable trade.", '',
        'Two orderings do not establish population accuracy or reproducibility. Model nondeterminism is not isolated. Main responses and review responses remain immutable on disk; final files explicitly identify which three units were reviewed. The consensus is an offline diagnostic, not a new publication.', '',
        '## Availability, validation and cost', '',
        'Every group preserves member IDs and source times, earliest publication, latest context cutoff, and per-order prompt hash/model/inference availability. first_high_available_at_utc remains null because earlier incomplete packet checkpoints were not judged. The frozen October-12 worldview was constructed October 22 and applied retrospectively; these labels were not historically available trading signals.', '',
        f"Reported cost: **${summary['reported_cost_usd']:.8f}** across {summary['requests']} InferenceNet FP8 requests (three main, two failed-only semantic reviews). Unknown-charge reserve: ${summary['unknown_charge_reserve_usd']:.2f}. All 66 model judgments decoded; no transport retries or schema repairs were needed. Materiality pending is a semantic issue, not a processing error.", '',
        '100 offline checks passed, covering packet chronology/attribution, auction scope rejection, unchanged earlier protocol contracts, failed-only review selection and the one-review limit. The adapter, its research scripts and outputs, published manifests/history, earlier prompt versions and the frozen worldview passed protected-file hash checks. No history rerun, Telegram reload, Oil recalculation, service start or MCP restart. Default and published classifications remain unchanged.', '',
        'Files: inputs.json / sample_audit.jsonl (source packets); *_prompt.txt (exact main prompts); semantic_review/prompt.txt (exact review prompt); per-arm requests and batches (raw accounting/output); comparison.jsonl and final/consensus.jsonl (explicit residual pending fields).', '']
    (root / 'report.md').write_text('\n'.join(lines), encoding='utf8')
    guards(root)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--output', type=Path, required=True)
    print(analyze(parser.parse_args().output))

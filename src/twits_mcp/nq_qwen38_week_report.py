"""Offline export/audit of the completed Qwen weekly replay; no API calls."""
import json
from pathlib import Path

from . import nq_qwen38_week as week
from . import nq_qwen_pipeline as pipeline
from .topic_router_benchmark import save

ROOT = Path('research/headline_judging/nq/nq_qwen38_flash_oct12_18_v2')


def main():
    inputs = json.loads((ROOT/'inputs.json').read_text(encoding='utf8'))
    selection = {r['id']: r for r in pipeline.read_rows(ROOT/'selection/results.jsonl')}
    novelty = {r['id']: r for r in pipeline.read_rows(ROOT/'novelty/results.jsonl')}
    aliases = {int(k): {int(a): ident for a, ident in v.items()} for k, v in
               json.loads((ROOT/'candidate_aliases.json').read_text(encoding='utf8')).items()}
    week.export(ROOT, inputs, selection, novelty, aliases)
    summary = json.loads((ROOT/'summary.json').read_text(encoding='utf8'))
    rows = pipeline.read_rows(ROOT/'qwen_results.jsonl')
    byid = {r['id']: r for r in rows}
    pairs = []
    novel_inputs = {r['id']: r for r in pipeline.read_rows(ROOT/'novelty_inputs.jsonl')}
    for ident, row in novelty.items():
        verdict = row['result'] or {}
        if verdict.get('novelty') != 'R':
            continue
        current = novel_inputs[ident]
        prior = next(p for p in current['earlier'] if p['id'] == verdict['candidate_alias'])
        pairs.append({'source_id': inputs['selection_targets'][ident]['id'], 'current': current,
                      'prior': prior, 'verdict': verdict,
                      'measure_difference_flag': ('HARMONIZED' in current['text']) != ('HARMONIZED' in prior['text'])})
    pipeline.write_rows(ROOT/'semantic_repeat_audit.jsonl', pairs)
    flags = json.loads((ROOT/'manual_overselection_checks.json').read_text(encoding='utf8'))
    for row in flags['checks']:
        row['actual'] = byid[row['id']]
    save(ROOT/'manual_overselection_checks.json', flags)
    body = ['# Qwen3.8 Flash full-week replay: October 12–18, 2026 UTC', '',
        'Original file-only selection plus novelty experiment. DeepSeek FP8 topic-stage results are a separate comparison in `nq_deepseek_fp8_topics_oct12_18_v1`.', '',
        f"Before: **{summary['raw_messages']:,} raw posts**, **{summary['unique_weekly_texts']:,} unique weekly texts**.",
        f"After: **{summary['selected_period_headlines_including_earlier_representatives']:,} filtered period headlines**, including earlier representatives of validated repeats.", '',
        '| Raw headline route | Count |', '|---|---:|',
        *[f'| {label} | {summary["raw_route_counts"].get(code,0):,} |' for code,label in
          [('keep','Relevant retained targets'),('repeat','Exact/semantic repeats'),('context','Worldview context'),
           ('skip','Skipped'),('review','Unresolved relevance')]], '',
        f"Within retained targets, **{summary['retained_with_novelty_review']}** have an unresolved novelty check or a rejected suppression. They remain in the filtered file. Review counts overlap with retained counts.", '',
        f"Relevance: {summary['selection_counts_unique']}. Technical relevance failures: {summary['processing_failed']}; explicit relevance uncertainty: {summary['relevance_uncertain']} raw posts.", '',
        f"Known reference coverage (40 headlines): {summary['important_coverage']}. A repeat is covered only through its retained earlier representative; it is not counted as another independent event.", '',
        f"Reported inference cost **${summary['reported_cost_usd']:.6f}**, including the interrupted initial attempt. Unknown-charge bookkeeping reserves **${summary['unknown_charge_reserve_usd']:.2f}** are not reported spending. Two additional diagnostic 429 responses returned no usage.", '',
        '## Representative cases', '', '| Case | Route | Novelty |', '|---|---|---|']
    for ident, label in [('1058228','CoreWeave distressed bonds'),('1058697','Broader AI CDS stress'),
        ('1058720','CoreWeave bond recovery'),('1058570','TSMC guidance'),('1057914','Core monthly CPI component'),
        ('1058830','IEA 100M-barrel repeat'),('1058831','Separate diesel proposal'),
        ('1058844','Diesel confirmation'),('1059459','IMF hypothetical AI-bust scenario')]:
        row = byid['-1001263412188:'+ident]
        body.append(f"| [{label}]({row['permalink']}) | {row['route']} | {row['novelty_status']} |")
    body += ['', '## Audit and limitations', '',
        '- Some generic diplomacy, regional data and strategist commentary are over-selected; examples are in `manual_overselection_checks.json`.',
        '- Exact-text suppression is unchanged at user request. Identical Hormuz alerts a week apart can describe different incidents; details are in `dedup_review.json`.',
        '- A national/EU-harmonized German CPI measure difference can be incorrectly suppressed when numbers coincide. The complete accepted repeat pairs and measure flags are in `semantic_repeat_audit.jsonl`. No automatic overrides were applied.',
        '- Novelty validation failures preserve relevant headlines. This favors coverage over maximal compression.',
        '- `selected.jsonl` and `selected.md` contain the filtered period; `qwen_results.jsonl` accounts for every raw headline. `review.jsonl` keeps pending explicit.',
        '- Published time, actual classification availability, model/prompt versions and conservative visible batch-context cutoff are retained. Later peers were visible in batches: this is not a lookahead-free historical simulation.',
        '- No new price-outcome evidence is used. Relevance is separate from importance, credibility and direction.',
        '- Cached inputs only. No Telegram fetch, database writes, Oil recalculation or MCP process management.']
    (ROOT/'report.md').write_text('\n'.join(body)+'\n', encoding='utf8')


if __name__ == '__main__':
    main()

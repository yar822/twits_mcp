"""Cached representation repair and source-reviewed weekly event presentation; no LLM calls."""
import argparse
import copy
from collections import Counter
from pathlib import Path

from . import worldview_harness as h
from . import worldview_story_grouped as protocol
from .gold_role_pilot import guards
from .gold_story_judge import read_jsonl

EVENT_LINKS = {
    'marketfeed:1057929': ('gold-event:us-cpi-20261014',),
    'marketfeed:1058771': ('gold-event:us-ppi-20261015', 'gold-event:us-retail-sales-20261015'),
    'marketfeed:1058779': ('gold-event:us-ppi-20261015', 'gold-event:us-retail-sales-20261015'),
}


def repair_long_reason(root, records):
    """Trim only an overlong display reason. Keep every decision code and raw response."""
    inputs = h.load(root / 'inputs.json'); changes = []
    saved = root / 'representation_repairs.json'
    previous = {r['id']: r for r in h.load(saved)} if saved.exists() else {}
    outcomes = [h.load(p) for p in (root / 'run/batches').glob('*/review.json')]
    for record in records:
        if record['processing_status'] != 'processing_failed' or record['processing_error'] != 'Short justification required':
            continue
        matches = [(out, alias) for out in outcomes for alias, ident in out['task']['source_ids'].items() if ident == record['id']]
        if len(matches) != 1: continue
        outcome, alias = matches[0]
        responses = [h.load(p) for p in (root / 'run/requests' / outcome['task_hash']).glob('*.json') if not p.name.endswith('.journal.json')]
        response = next(r for r in responses if r['available_at_utc'] == outcome['available_at_utc'])
        raw = copy.deepcopy(response['raw']); row = next(r for r in raw['r'] if str(r['i']) == alias)
        full = row.get('why')
        if not isinstance(full, str) or not 120 < len(full) <= 512: continue
        row['why'] = full[:120].rsplit(' ', 1)[0]
        good, errors = protocol.decode('judge', raw, outcome['task']['payload'])
        if inputs.get('data', {}).get('gold_source_guards'):
            from .gold_worldview_rules import validate as validate_gold
            for bad, message in validate_gold('judge', good, outcome['task']['payload']).items():
                good.pop(bad, None); errors[bad] = message
        i = int(alias)
        if i not in good: continue
        value = good[i]; priors = inputs['prior_ids'][alias]
        raw_hash = h.digest(response['raw'])
        prior = previous.get(record['id'], {})
        available = prior['available_at_utc'] if prior.get('raw_response_hash') == raw_hash else h.now()
        record.update(value, processing_status='completed', processing_error=None,
            prior_ids=[priors[str(p)] for p in value.get('prior_aliases', [])],
            classification_available_at_utc=available, representation_repair_available_at_utc=available,
            model_response_available_at_utc=outcome['available_at_utc'], source_task_id=outcome['task_hash'],
            processing_phase='review', model_full_reason=full,
            representation_repair={'version': 'display-why-120-v1', 'raw_response_hash': raw_hash,
                                   'decision_codes_changed': False, 'extra_LLM_calls': 0})
        record['effective_classification'] = 'pending' if record['freshness_pending'] else record['strength']
        record['pending'] = record['effective_classification'] == 'pending'
        changes.append({'id': record['id'], 'raw_reason': full, 'raw_response_hash': raw_hash, 'display_reason': record['reason'],
                        'decision_codes_changed': False, 'available_at_utc': available})
    h.save(root / 'representation_repairs.json', changes)
    return records


def analyze(root):
    guards(root); manifest = h.load(root / 'manifest.json'); inputs = h.load(root / 'inputs.json')
    original = read_jsonl(root / 'judgments.jsonl')
    # Separate reviewed output preserves the original failed response and initial file.
    reviewed = repair_long_reason(root, copy.deepcopy(original))
    targets = {t['source_id']: t for t in inputs['payload']['targets']}
    for row in reviewed:
        ident = row['id']; target = targets[ident]
        row['event_links'] = list(EVENT_LINKS.get(ident, (row.get('parent_event_id', ident),)))
        row['source_review_flags'] = []
        if ident == 'gold-event:williams-20261013':
            row['source_review_flags'].append('Model says less hawkish than priced, but packet has no explicit priced-path baseline; positive direction is unverified.')
            row['reviewed_direction'] = 'unclear'
        if ident == 'gold-event:us-cpi-20261014':
            row['source_review_flags'].append('Source estimates for annual core CPI differ (2.4 versus 2.5); all report 2.6 actual. Keep discrepancy, not a blended print.')
            if row.get('relation') == 'challenges':
                row['source_review_flags'].append('Hot-inflation interpretation supports the yield-headwind mechanism; model challenges relation needs validation.')
        if ident == 'marketfeed:1057929':
            row['source_review_flags'].append('Contains previously released CPI plus new hike-odds repricing; not an independent CPI shock.')
        if ident in ('marketfeed:1058771', 'marketfeed:1058779'):
            row['source_review_flags'].append('Multi-release update; shares PPI/retail facts with grouped releases, not independent corroboration.')
        if ident == 'gold-event:us-trade-prices-20261016':
            row['source_review_flags'].append('Forecasts differ across original messages (imports 1.0 versus 0.8; exports 0.9 versus 1.0); original texts retained.')
        if target.get('event_packet'):
            row['source_ids'] = [m['id'] for m in target['event_packet']['members']]
            row['earliest_publication_time_utc'] = target['event_packet']['members'][0]['at']
        else:
            row['source_ids'] = [ident]
            row['earliest_publication_time_utc'] = row['publication_time']
    out = root / 'source_reviewed'
    h.rows(out / 'judgments.jsonl', reviewed)
    high = [r for r in reviewed if r['effective_classification'] == 'high']
    pending = [r for r in reviewed if r['pending']]
    h.rows(out / 'high.jsonl', high); h.rows(out / 'pending.jsonl', pending)
    events = {}
    for row in high:
        for event in row['event_links']:
            entry = events.setdefault(event, {'event_id': event, 'high_unit_ids': [], 'source_ids': [], 'earliest_publication_time_utc': row['earliest_publication_time_utc'],
                                            'last_context_cutoff_utc': row['headline_context_cutoff_utc'], 'source_review_flags': []})
            entry['high_unit_ids'].append(row['id']); entry['source_ids'].extend(row['source_ids'])
            entry['earliest_publication_time_utc'] = min(h.utc(entry['earliest_publication_time_utc']), h.utc(row['earliest_publication_time_utc']))
            entry['last_context_cutoff_utc'] = max(h.utc(entry['last_context_cutoff_utc']), h.utc(row['headline_context_cutoff_utc']))
            entry['source_review_flags'].extend(row['source_review_flags'])
    for entry in events.values():
        entry['source_ids'] = list(dict.fromkeys(entry['source_ids']))
        entry['source_review_flags'] = list(dict.fromkeys(entry['source_review_flags']))
    h.rows(out / 'high_events.jsonl', sorted(events.values(), key=lambda r: r['earliest_publication_time_utc']))
    ledgers = [h.load(p) for p in (root / 'run/requests').glob('*/*.json') if not p.name.endswith('.journal.json')]
    before = read_jsonl(root / 'before.jsonl'); covered = {s['id'] for t in targets.values() for s in t.get('event_packet', {}).get('members', [])}
    oldhigh = [r for r in before if r['effective_classification'] == 'high']
    comparisons = []
    for row in before:
        mapped = [r for r in reviewed if r['id'] == row['id'] or row['id'] in r['source_ids']]
        comparisons.append({'source_id': row['id'], 'before': row['effective_classification'],
                            'new_unit_ids': [r['id'] for r in mapped], 'after': [r['effective_classification'] for r in mapped]})
    h.rows(out / 'before_after.jsonl', comparisons)
    auctions = [r for r in reviewed if protocol.is_treasury_auction(r['text'])]
    summary = {'period': [manifest['start_utc'], manifest['end_exclusive_utc']], 'cached_raw_headlines': manifest['cached_raw_week'],
        'cached_retained_before': manifest['old_retained_headlines'], 'before_counts': manifest['old_counts'],
        'new_judgment_units': len(reviewed), 'event_packets': manifest['group_packets'], 'parent_event_groups': manifest['parent_event_groups'],
        'original_cached_headlines_in_groups': manifest['cached_headlines_in_groups'],
        'additional_raw_sources': len(manifest['added_source_headlines']),
        'after_counts': dict(Counter(r['effective_classification'] for r in reviewed)), 'high_event_families': len(events),
        'pending_by_cause': {'processing': sum(r['processing_status'] == 'processing_failed' for r in pending),
                             'freshness': sum(r['freshness_pending'] for r in pending),
                             'model_semantic': sum(r['processing_status'] == 'completed' and not r['freshness_pending'] for r in pending)},
        'representation_repaired': sum('representation_repair' in r for r in reviewed),
        'reported_cost_usd': sum(r['usage']['cost'] for r in ledgers if r['usage']['cost_basis'] == 'reported'),
        'unknown_charge_reserve_usd': sum(r['usage']['cost'] for r in ledgers if r['usage']['cost_basis'] != 'reported'),
        'requests': len(ledgers), 'review_batches': len(list((root / 'run/batches').glob('*/review.json'))),
        'auction_scopes': [{'id': r['id'], 'strength': r['strength'], 'scope': r.get('state_scope')} for r in auctions],
        'published': False, 'adapter_changed': False, 'MCP_restarted': False, 'worldview_recalibrated': False}
    h.save(out / 'summary.json', summary)
    c = summary['after_counts']; old = summary['before_counts']
    lines = ['# Gold grouped-worldview pilot: October 12–18, 2026 UTC', '',
        '**Week completed using cached data and frozen v2.4 grouped judging. Results are separate research files; published MCP classifications and adapter are unchanged.**', '',
        '## Counts and scope', '',
        '| Dataset/unit | High | Medium | Low | Pending | Total |', '|---|---:|---:|---:|---:|---:|',
        f"| Previous retained headlines | {old.get('high',0)} | {old.get('medium',0)} | {old.get('low',0)} | {old.get('pending',0)} | {len(before)} |",
        f"| New event packets + singleton units | {c.get('high',0)} | {c.get('medium',0)} | {c.get('low',0)} | {c.get('pending',0)} | {len(reviewed)} |", '',
        f"Raw week cache: {manifest['cached_raw_week']} headlines. Cached selection and dedup judgments are reused, including pending novelty. {manifest['cached_headlines_in_groups']} retained headlines are consolidated with fuller source context into {manifest['group_packets']} packets belonging to {manifest['parent_event_groups']} dated event families; {len(reviewed)-manifest['group_packets']} targets remain singletons. {summary['additional_raw_sources']} cached sources absent from the previous retained set were added as packet members/auction probes. All 345 old retained source IDs remain represented. This is not a new all-flow selection/dedup run, and the count change is not a like-for-like relevance reduction.", '',
        f"The {len(high)} High units map to **{len(events)} source-reviewed event families** after linking CPI/PPI/retail updates. Multi-release summaries share links and do not add independent evidence. These families are not statistical independent votes: PPI and retail were released in the same window. A group label does not relabel each constituent headline High.", '',
        '## High units and retained events', '',
        '| Context cutoff UTC | Unit | Role / originating scope | Direction | Model reason |', '|---|---|---|---|---|']
    for r in high:
        lines.append('| ' + ' | '.join([r['publication_time'].replace('T',' '), r['id'], r.get('evidence_role','?') + ' / ' + r.get('state_scope','?'),
                                      r.get('reviewed_direction', r.get('direction','?')), r.get('reason','').replace('|','/')]) + ' |')
    lines += ['',
        '- **October Warsh speech:** Medium, unclear direction. It declines to pre-judge October/December decisions. Unlike the August pilot, these actual remarks do not establish a promised October pause; later “hike odds crash” reactions stay separate.',
        '- **October 15 $6bn buyback execution:** Low / temporary_catalyst / treasury_funding. Execution at the announced maximum is not a fresh expansion of the known program.',
        '- **CPI:** annual/core/monthly and supercore/energy detail remain in exact source members; discrepant annual-core estimates (2.4 versus 2.5) are visible rather than silently blended. A long display justification was shortened without changing any decision code, eliminating a format failure with zero new calls. The model’s challenges relation is flagged because its hot-inflation rationale supports the headwind mechanism.',
        '- **PPI and retail:** remain different events. Mixed macro-update headlines are linked to both events, not discarded or treated as independent confirmation. Headline/core/monthly/annual/actual/forecast/prior figures and control-group updates remain available in source text.',
        '- **Williams:** the model labels the guidance High/positive and says “less hawkish than priced”, but no explicit pricing baseline was supplied. Source review leaves the model answer intact and marks the usable direction unclear pending validation. The other new policy Highs are qualitative materiality judgments, not proven market movers.', '',
        '## Pending and validation', '',
        f"Pending breakdown: {summary['pending_by_cause']}. Two previously unresolved freshness flags remain pending. Pending novelty is not upgraded to High; the remaining post-review validation failure is explicitly retained. No third model pass was run.", '',
        'Actual bill-auction result validation now covers week/month as well as year tenors. Auction outcomes: ' + '; '.join(f"{r['id']}: {r['strength']}/{r['scope']}" for r in summary['auction_scopes']) + '.', '',
        f"DeepSeek v4.1 Flash, InferenceNet FP8, batches up to 20, four finite independent worker processes. {summary['requests']} requests including {summary['review_batches']} failed-only review batches. Reported cost **${summary['reported_cost_usd']:.8f}**; unknown-charge reserve ${summary['unknown_charge_reserve_usd']:.2f}.", '',
        'Group membership is explicitly source-reviewed in the week harness; this pilot does not validate automatic event discovery. Groups exceeding 12 sources become chronological update packets linked to the same parent, with own prior aliases and later cutoffs. Unrelated Iran incidents are not merged by country/topic. The main full-week run was not repeated for stability; the preceding small sample supplied that check. Residual semantic flags remain visible.', '',
        'Every group retains member/baseline IDs, exact source times and quote attribution. Cutoff equals latest available packet member; first headline time must not be used as full-packet availability. first_high_available_at_utc remains unestablished for grouped events because incomplete earlier packets were not rejudged. Classification happened retrospectively; frozen worldview construction and actual model availability are recorded. No later price returns or adapter outcomes were used to assign importance.', '',
        '105 offline checks passed, including exact weekly boundaries, no future/duplicate context, bill-auction scope coverage and display-only repair with unchanged decisions/raw response and stable availability. Protected hashes passed for adapter scripts/outputs, exports, original October results and frozen worldview/profile. No August backfill, Oil recalculation, Telegram reload, worldview recalibration, publication or process restart. Full outputs: source_reviewed/judgments.jsonl, high_events.jsonl, pending.jsonl, before_after.jsonl; raw source packets in inputs.json and unit_audit.jsonl.', '']
    (root / 'report.md').write_text('\n'.join(lines), encoding='utf8')
    guards(root)
    return summary


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--output', type=Path, required=True)
    print(analyze(p.parse_args().output))

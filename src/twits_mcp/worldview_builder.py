"""Compact, auditable cached-evidence construction; no headline classification or services."""
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
import urllib.error
import urllib.request
from .llm_transport import gated_urlopen

from .topic_router_benchmark import digest, save
from .worldview_reconcile import load, now, subtract_months

VERSION = 'compact-worldview-builder-v2'
REVIEW_CHECKS = ('source_grounding', 'asset_index_linkage', 'generic_conditional_patterns',
                'fundamentals_reactions_separate', 'temporal_and_claim_status',
                'contradictions_and_sampling', 'no_price_confirmation_gate')


def regex(text):
    return re.compile(text, re.I)


def normalize(text):
    return re.sub(r'\s+', ' ', re.sub(r'https?://\S+', '', text)).strip().casefold()


def excerpts(text, profile):
    """Select a verbatim passage, retaining offsets and an explicit truncation flag."""
    cap = profile['max_excerpt_chars']
    if len(text) <= cap:
        return {'text': text, 'start': 0, 'end': len(text), 'excerpted': False}
    paragraphs = list(re.finditer(r'[^\n]+(?:\n(?!\n)[^\n]+)*', text))
    index = regex(profile['index_pattern'])
    region = regex(profile['region_pattern'])
    action = regex(profile['action_pattern'])
    body = [m for m in paragraphs if not (len(m.group()) < 100 and '#' in m.group())] or paragraphs
    chosen = max(body, key=lambda m: (10 * bool(index.search(m.group())) +
                                           5 * bool(region.search(m.group())) + 2 * bool(action.search(m.group())) +
                                           min(len(m.group()), cap) / cap, -m.start()))
    start = chosen.start()
    if len(chosen.group()) > cap:
        mention = index.search(chosen.group())
        if mention and mention.start() > cap // 2:
            start += max(0, mention.start() - cap // 3)
    end = min(start + cap, chosen.end())
    if end < chosen.end():
        boundary = text.rfind(' ', start, end)
        if boundary > start:
            end = boundary
    return {'text': text[start:end], 'start': start, 'end': end, 'excerpted': True}


def candidates(rows, profile):
    compiled = {k: regex(profile[k]) for k in ('index_pattern', 'region_pattern', 'broad_equities_pattern',
                'causal_pattern', 'action_pattern', 'publication_pattern', 'satire_pattern', 'cross_asset_pattern')}
    groups = [(r['id'], regex(r['pattern'])) for r in profile['topics']]
    output, reasons = [], Counter()
    seen = {}
    for row in rows:
        text = row['text']
        direct = bool(compiled['index_pattern'].search(text))
        region = bool(compiled['region_pattern'].search(text))
        cross = bool(compiled['cross_asset_pattern'].search(text))
        if not (direct or region or cross):
            reasons['outside_asset_candidate_scope'] += 1
            continue
        topics = [name for name, pattern in groups if pattern.search(text)]
        causal = bool(compiled['causal_pattern'].search(text))
        action = bool(compiled['action_pattern'].search(text))
        broad = region and bool(compiled['broad_equities_pattern'].search(text))
        role = profile.get('reference_role', 'index_reference') if direct else profile.get('context_role', 'broad_equity_context') if broad else 'regional_context' if region else 'cross_asset_context'
        item = {**row, 'topics': topics, 'primary_topic': topics[0] if topics else 'unmatched',
                'role': role, 'causal_word_match': causal, 'selection_status': 'eligible',
                'excerpt': excerpts(text, profile)}
        if compiled['publication_pattern'].search(text):
            item['selection_status'] = 'publication_or_advertisement'
        elif compiled['satire_pattern'].search(text):
            item['selection_status'] = 'explicit_satire_cue'
        elif regex(profile.get('non_target_pattern', r'(?!)')).search(text):
            item['selection_status'] = 'explicit_non_target_context'
        elif direct and not topics and (len(text.split()) < 18 or not causal):
            item['selection_status'] = 'index_tick_without_economic_explanation'
        elif not direct and not (action or broad):
            item['selection_status'] = 'regional_mention_without_specific_development'
        key = (row['publication_time'][:10], normalize(text))
        if item['selection_status'] == 'eligible':
            if key in seen:
                item.update(selection_status='same_day_text_copy', duplicate_of=seen[key])
            else:
                seen[key] = row['id']
        item['score'] = (8 * direct + 3 * broad + 2 * causal + 2 * action +
                         bool(re.search(r'\d', text)) + min(len(text), 500) / 500 -
                         2 * (role == 'cross_asset_context') +
                         8 * bool(regex(profile.get('counterexample_pattern', r'(?!)')).search(text)))
        reasons[item['selection_status']] += 1
        output.append(item)
    return output, dict(reasons)


def balanced(rows, limit, counts, topic_cap):
    cells = defaultdict(list)
    for row in rows:
        # Date strata keep sparse early months and recent periods visible.
        cells[(row['publication_time'][:7], row['primary_topic'])].append(row)
    queues = {}
    for key, values in cells.items():
        values.sort(key=lambda r: (-r['score'], r['publication_time'], r['id']))
        # Keep early and recent comparable examples, not only oldest ties.
        if len(values) > 2:
            last = max(values, key=lambda r: r['publication_time'])
            values.remove(last)
            values.insert(1, last)
        queues[key] = deque(values)
    result = []
    while queues and len(result) < limit:
        for key in sorted(list(queues)):
            queue = queues[key]
            if counts[key[1]] >= topic_cap:
                del queues[key]
                continue
            result.append(queue.popleft())
            counts[key[1]] += 1
            if not queue:
                del queues[key]
            if len(result) == limit:
                break
    return result


def packet_row(row):
    return {'id': row['id'], 'utc': row['publication_time'], 'role': row['role'],
            'mechanical_group': row['primary_topic'], 'text': row['excerpt']['text'],
            'fragment': row['excerpt']['excerpted']}


def select(rows, profile):
    eligible = [r for r in rows if r['selection_status'] == 'eligible']
    counts = Counter()
    reference_role = profile.get('reference_role', 'index_reference')
    references = [r for r in eligible if r['role'] == reference_role]
    # Optional recent-source reserve prevents global topic caps exhausting the
    # latest partial month before the historical sample reaches it.
    recent_quota = min(profile.get('recent_reference_quota', 0), profile['index_quota'])
    latest_month = max((r['publication_time'][:7] for r in references), default='')
    selected = balanced([r for r in references if r['publication_time'][:7] == latest_month], recent_quota, counts, 18)
    used = {r['id'] for r in selected}
    selected += balanced([r for r in references if r['id'] not in used], profile['index_quota'] - len(selected), counts, 18)
    used = {r['id'] for r in selected}
    selected += balanced([r for r in eligible if r['id'] not in used and r['role'] != reference_role
                          and r['primary_topic'] != 'unmatched'], profile['context_quota'], counts, 18)
    used = {r['id'] for r in selected}
    selected += balanced([r for r in eligible if r['id'] not in used and
                          (r['primary_topic'] == 'unmatched' or r['role'] == 'cross_asset_context')],
                         profile['exploration_quota'], counts, 22)
    # A hard payload cap is checked using the exact model-visible encoding.
    while len(selected) > profile['max_evidence'] or len(json.dumps([packet_row(r) for r in selected], ensure_ascii=False)) > profile['max_packet_chars']:
        selected.pop()
    used = {r['id'] for r in selected}
    for row in rows:
        if row['selection_status'] == 'eligible':
            row['selection_status'] = 'selected' if row['id'] in used else 'not_selected_by_evidence_budget'
    return sorted(selected, key=lambda r: (r['publication_time'], r['id']))


def prepare(root, profile_path, database, cutoff, months=6):
    root.mkdir(parents=True, exist_ok=True)
    profile = load(profile_path)
    stamp = datetime.fromisoformat(cutoff)
    if stamp.tzinfo is None or not 1 <= months <= 12:
        raise ValueError('Use an explicit timezone and a 1-12 calendar-month window')
    cutoff = stamp.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')
    start = subtract_months(datetime.fromisoformat(cutoff), months).isoformat().replace('+00:00', 'Z')
    prompts = {'generic': (profile_path.parent / 'generic.txt').read_text(encoding='utf8'),
               'asset': (profile_path.parent / profile['asset_prompt']).read_text(encoding='utf8')}
    recipe = {'version': VERSION, 'profile': profile, 'prompts': prompts, 'start_utc': start,
              'cutoff_exclusive_utc': cutoff, 'months': months}
    if (root / 'recipe.json').exists():
        if load(root / 'recipe.json') != recipe:
            raise ValueError('Frozen recipe differs; use a new output directory for a new profile/prompt')
        return load(root / 'preparation_summary.json')
    connection = sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        rows = [{'id': f'{profile["channels"][str(ch)]}:{i}', 'headline_id': str(i),
                 'channel': profile['channels'][str(ch)], 'publication_time': t, 'text': text,
                 'permalink': f'https://t.me/{profile["channels"][str(ch)]}/{i}'}
                for i, t, text, ch in connection.execute(
                    'SELECT message_id,message_datetime,message,channel_id FROM messages '
                    'WHERE message_datetime>=? AND message_datetime<? ORDER BY message_datetime,message_id', (start, cutoff))
                if str(ch) in profile['channels']]
    finally:
        connection.close()
    candidate_rows, reasons = candidates(rows, profile)
    selected = select(candidate_rows, profile)
    packet = {'asset': profile['asset'], 'instrument': profile['name'], 'start_utc': start,
              'cutoff_exclusive_utc': cutoff,
              'sampling_note': 'Mechanical groups and quotas are sampling aids, not true driver labels or causal weights. Source roles are lexical selection roles, not validated causality. Excerpts may be incomplete; no unseen context or absent fact may be invented.',
              'evidence': [packet_row(r) for r in selected]}
    summary = {'cached_period_rows': len(rows), 'candidate_rows': len(candidate_rows),
               'pre_budget_counts': reasons, 'selected': len(selected),
               'selected_channels': dict(Counter(r['channel'] for r in selected)),
               'selected_roles': dict(Counter(r['role'] for r in selected)),
               'selected_months': dict(Counter(r['publication_time'][:7] for r in selected)),
               'selected_topics': dict(Counter(r['primary_topic'] for r in selected)),
               'packet_chars': len(json.dumps(packet, ensure_ascii=False)), 'packet_hash': digest(packet),
               'recipe_hash': digest(recipe),
               'policy': 'One compact Pro construction, at most two explicit targeted revisions; no monthly model maps.',
               'Telegram_requests': 0, 'headline_classification_run': False, 'MCP_restarted': False}
    save(root / 'recipe.json', recipe)
    save(root / 'evidence_packet.json', packet)
    save(root / 'selected_sources.json', selected)
    with (root / 'candidate_audit.jsonl').open('w', encoding='utf8') as target:
        for row in candidate_rows:
            target.write(json.dumps(row, ensure_ascii=False) + '\n')
    summary['candidate_audit_sha256'] = hashlib.sha256((root / 'candidate_audit.jsonl').read_bytes()).hexdigest()
    save(root / 'preparation_summary.json', summary)
    return summary


def verified_packet(root):
    packet = load(root / 'evidence_packet.json')
    summary = load(root / 'preparation_summary.json')
    if digest(packet) != summary['packet_hash']:
        raise ValueError('Frozen evidence packet changed')
    recipe = load(root / 'recipe.json')
    if summary.get('recipe_hash', digest(recipe)) != digest(recipe):
        raise ValueError('Frozen prompt/profile recipe changed')
    selected = {r['id']: r for r in load(root / 'selected_sources.json')}
    if len(selected) != len(packet['evidence']) or set(selected) != {r['id'] for r in packet['evidence']}:
        raise ValueError('Frozen source inventory differs')
    for item in packet['evidence']:
        source = selected[item['id']]
        span = source['excerpt']
        if item['text'] != source['text'][span['start']:span['end']] or item['text'] != span['text']:
            raise ValueError('Excerpt is not verbatim source text')
        if item['utc'] != source['publication_time'] or not packet['start_utc'] <= item['utc'] < packet['cutoff_exclusive_utc']:
            raise ValueError('Source timestamp outside frozen period')
    return packet


def validate(raw, packet):
    if not isinstance(raw, dict) or raw.get('asset') != packet['asset'] or raw.get('cutoff_exclusive_utc') != packet['cutoff_exclusive_utc']:
        raise ValueError('Wrong asset/cutoff or invalid JSON object')
    sources = {r['id']: r for r in packet['evidence']}
    result = copy.deepcopy(raw)
    if not isinstance(result.get('summary'), str) or not result['summary'].strip():
        raise ValueError('Missing summary')
    drivers = result.get('drivers')
    if not isinstance(drivers, list) or not 1 <= len(drivers) <= 6:
        raise ValueError('Need 1-6 grounded drivers; do not invent six if evidence is weak')
    warnings, ids = [], set()

    def references(refs):
        if not isinstance(refs, list) or not refs or any(i not in sources for i in refs):
            raise ValueError('Missing/unknown evidence IDs: ' + str(refs))
        if any(not packet['start_utc'] <= sources[i]['utc'] < packet['cutoff_exclusive_utc'] for i in refs):
            raise ValueError('Evidence outside historical source window')

    for d in drivers:
        if not isinstance(d, dict) or not re.fullmatch(r'[a-z][a-z0-9_]{1,50}', str(d.get('id', ''))) or d['id'] in ids:
            raise ValueError('Invalid/duplicate stable driver ID')
        ids.add(d['id'])
        for field in ('name', 'mechanism', 'why_now', 'uncertainty'):
            if not isinstance(d.get(field), str) or not d[field].strip():
                raise ValueError('Missing driver field: ' + field)
        for field, allowed in [('prominence', ('dominant', 'active', 'watch', 'uncertain')),
                               ('state', ('supported', 'challenged', 'contested', 'attention_only', 'uncertain')),
                               ('linkage', ('reported_attribution', 'reported_association', 'inferred_transmission', 'attention_only'))]:
            if d.get(field) not in allowed:
                raise ValueError('Invalid ' + field)
        references(d.get('evidence_ids'))
        if d['prominence'] == 'dominant' and d['linkage'] in ('inferred_transmission', 'attention_only'):
            warnings.append(d['id'] + ': dominance unsupported by established index linkage')
        for field in ('high_positive_patterns', 'high_negative_patterns', 'market_reaction_patterns'):
            if not isinstance(d.get(field), list) or len(d[field]) > 2:
                raise ValueError('Invalid pattern list: ' + field)
            for pattern in d[field]:
                if not isinstance(pattern, dict) or not isinstance(pattern.get('text'), str) or not pattern['text'].strip():
                    raise ValueError('Missing pattern text')
                references(pattern.get('evidence_ids'))
                if field == 'market_reaction_patterns':
                    if pattern.get('direction') not in ('positive', 'negative', 'mixed', 'unclear'):
                        raise ValueError('Invalid market reaction direction')
                elif pattern.get('basis') not in ('observed_generalization', 'inferred_opposite', 'hypothesis'):
                    pattern['basis'] = 'unspecified_requires_review'
                    warnings.append(d['id'] + ': missing pattern basis, local review required')
        if not isinstance(d.get('keywords'), list) or not d['keywords'] or not isinstance(d.get('insufficient_for_high'), list):
            raise ValueError('Missing keywords or exclusion criteria')
    for change in result.get('regime_changes', []):
        references(change.get('evidence_ids'))
    return result, warnings


def review_packet(root, feedback=None, inherited=()):
    """Allow a small, audited evidence correction without mutating frozen inputs."""
    packet = copy.deepcopy(verified_packet(root))
    extras = {r['id']: r for r in inherited}
    additions = (feedback or {}).get('additional_evidence', [])
    if len(additions) > 12 or len(extras) + len(additions) > 12:
        raise ValueError('At most 12 supplemental source records per construction')
    if additions or extras:
        audit_hash = hashlib.sha256((root / 'candidate_audit.jsonl').read_bytes()).hexdigest()
        if load(root / 'preparation_summary.json').get('candidate_audit_sha256') != audit_hash:
            raise ValueError('Frozen candidate audit changed or lacks a checksum')
    if additions:
        wanted = {r['id'] for r in additions}
        audited = {}
        with (root / 'candidate_audit.jsonl').open(encoding='utf8') as source:
            for line in source:
                row = json.loads(line)
                if row['id'] in wanted:
                    audited[row['id']] = row
        for addition in additions:
            if not addition.get('reason') or addition['id'] not in audited:
                raise ValueError('Supplement needs an audited cached source and review reason')
            row = audited[addition['id']]
            if addition.get('source_hash') != digest(row):
                raise ValueError('Supplement source hash differs from the frozen candidate audit')
            if row['selection_status'] in ('publication_or_advertisement', 'explicit_satire_cue'):
                raise ValueError('Rejected publication/satire cannot silently enter evidence')
            extras[row['id']] = {**row, 'supplement_review_reason': addition['reason']}
    base_ids = {r['id'] for r in packet['evidence']}
    for ident, source in extras.items():
        span = source['excerpt']
        if span['text'] != source['text'][span['start']:span['end']] or not packet['start_utc'] <= source['publication_time'] < packet['cutoff_exclusive_utc']:
            raise ValueError('Supplement has invalid source span or historical timestamp')
        if ident not in base_ids:
            packet['evidence'].append(packet_row(source))
    if len(json.dumps(packet, ensure_ascii=False)) > 60000:
        raise ValueError('Supplemented evidence packet exceeds 60,000 characters')
    return packet, list(extras.values())


def request(root, key_file, feedback_file=None):
    recipe = load(root / 'recipe.json')
    profile = recipe['profile']
    packet = verified_packet(root)
    attempts = sorted(root.glob('attempt_*.json'))
    if attempts and feedback_file is None:
        return load(attempts[-1])  # Idempotent invocation: show latest, never another paid call.
    if len(attempts) >= min(3, profile['max_requests']):
        raise ValueError('One construction plus two revisions exhausted; do not call again')
    feedback = load(feedback_file) if feedback_file else None
    if feedback and (not attempts or feedback.get('source_attempt_hash') != digest(load(attempts[-1]))):
        raise ValueError('Feedback must bind to the latest immutable attempt')
    if feedback and not feedback.get('issues'):
        raise ValueError('A revision needs concrete quality issues, not an empty review')
    inherited = load(attempts[-1]).get('supplementary_sources', []) if attempts else []
    packet, supplementary_sources = review_packet(root, feedback, inherited)
    known = sum((load(p).get('usage') or {}).get('cost', .10) for p in attempts)
    if known + .15 > profile['budget_usd']:
        raise ValueError('Finite construction budget reached')
    payload = {'evidence_packet': packet}
    if feedback:
        payload.update(previous_result=load(attempts[-1]).get('raw'), review=feedback)
    prompt = recipe['prompts']['generic'] + '\n\n' + recipe['prompts']['asset']
    if feedback and feedback.get('prompt_amendment'):
        prompt += '\n\nVERSIONED REVIEW AMENDMENT:\n' + feedback['prompt_amendment']
    reasoning = profile.get('reasoning', {'enabled': False})
    overrides = (feedback or {}).get('request_overrides', {})
    if set(overrides) - {'reasoning'} or ('reasoning' in overrides and overrides['reasoning'] != {'enabled': False}):
        raise ValueError('Only an explicit reasoning-disable transport correction is supported')
    reasoning = overrides.get('reasoning', reasoning)
    body = {'model': profile['model'], 'provider': profile['provider'], 'temperature': 0,
            'reasoning': reasoning, 'max_tokens': profile['max_tokens'],
            'response_format': {'type': 'json_object'},
            'messages': [{'role': 'system', 'content': prompt}, {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}]}
    path = root / f'attempt_{len(attempts) + 1:02d}.json'
    started = time.monotonic()
    out = {'state': 'started', 'started_at_utc': now(), 'body': body, 'request_hash': digest(body),
           'feedback': feedback, 'usage': {'cost': .10, 'cost_basis': 'unknown_charge_reserve'},
           'supplementary_sources': supplementary_sources, 'raw': None, 'validated_result': None}
    save(path, out)  # An interrupted/unknown request is recorded and never silently resent.
    try:
        key = key_file.read_text(encoding='utf-8-sig').strip()
        if not key or '\n' in key or '\r' in key:
            raise ValueError('Invalid private key file')
        req = urllib.request.Request('https://openrouter.ai/api/v1/chat/completions', data=json.dumps(body).encode(),
                                     headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
        with gated_urlopen(req, timeout=180) as response:
            data = json.load(response)
        out['response'] = data
        usage = data.get('usage') or {}
        if usage.get('cost') is not None:
            out['usage'] = {**usage, 'cost_basis': 'reported'}
        if data.get('provider') != 'Baidu':
            raise ValueError('Unexpected provider')
        choice = data['choices'][0]
        if choice['finish_reason'] != 'stop':
            raise ValueError('Incomplete completion: ' + str(choice['finish_reason']))
        out['raw'] = json.loads(choice['message']['content'])
        out['validated_result'], out['quality_warnings'] = validate(out['raw'], packet)
        out['state'] = 'draft_needs_source_review'
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        out.update(state='pending_review', error=type(exc).__name__ + ': ' + str(exc)[:350])
    out.update(available_at_utc=now(), elapsed_seconds=time.monotonic() - started)
    save(path, out)
    return out


def source_review_corrections(result, corrections, packet):
    """Explicit reviewer edits of source-bound text; never mutate a model reply."""
    result = copy.deepcopy(result)
    known = {r['id'] for r in packet['evidence']}
    for correction in corrections:
        path = correction.get('path', [])
        allowed = (path == ['summary'] or
                   (len(path) == 2 and path[0] == 'uncertainties' and type(path[1]) is int) or
                   (len(path) == 3 and path[0] == 'regime_changes' and type(path[1]) is int and path[2] == 'description') or
                   (len(path) == 3 and path[0] == 'drivers' and type(path[1]) is int and path[2] in
                    ('mechanism', 'why_now', 'uncertainty', 'prominence', 'state', 'linkage')) or
                   (len(path) == 4 and path[0] == 'drivers' and type(path[1]) is int and
                    path[2] == 'insufficient_for_high' and type(path[3]) is int) or
                   (len(path) == 5 and path[0] == 'drivers' and type(path[1]) is int and
                    path[2] in ('high_positive_patterns', 'high_negative_patterns', 'market_reaction_patterns') and
                    type(path[3]) is int and (path[4] in ('text', 'basis') or
                                             (path[2] == 'market_reaction_patterns' and path[4] == 'direction'))))
        refs = correction.get('evidence_ids')
        if not allowed or not correction.get('reason') or not isinstance(refs, list) or not refs or any(i not in known for i in refs):
            raise ValueError('Reviewer correction needs an allowed text path, reason and supplied evidence IDs')
        parent = result
        for key in path[:-1]:
            parent = parent[key]
        if digest(parent[path[-1]]) != correction.get('before_hash'):
            raise ValueError('Reviewer correction does not match the exact original text')
        value = correction.get('replacement')
        if not isinstance(value, str) or not value.strip():
            raise ValueError('Reviewer correction must supply nonempty text')
        parent[path[-1]] = value
    return result


def accept(root, review_file):
    attempt_path = sorted(root.glob('attempt_*.json'))[-1]
    attempt, review = load(attempt_path), load(review_file)
    if review.get('source_attempt_hash') != digest(attempt) or review.get('decision') != 'accept':
        raise ValueError('Acceptance review must bind to the latest exact attempt')
    if review.get('blocking_issues') or not all(review.get('checks', {}).get(k) is True for k in REVIEW_CHECKS):
        raise ValueError('Unresolved quality checks; keep worldview pending')
    actual_packet, extras = review_packet(root, inherited=attempt.get('supplementary_sources', []))
    candidate = copy.deepcopy(attempt.get('validated_result'))
    for patch in review.get('local_pattern_basis', []):
        if patch.get('field') not in ('high_positive_patterns', 'high_negative_patterns') or not patch.get('reason'):
            raise ValueError('Only documented local pattern-basis corrections are allowed')
        driver = next(d for d in candidate['drivers'] if d['id'] == patch['driver_id'])
        driver[patch['field']][patch['index']]['basis'] = patch['basis']
    candidate = source_review_corrections(candidate, review.get('source_corrections', []), actual_packet)
    sent_packet = json.loads(attempt['body']['messages'][1]['content'])['evidence_packet'] if attempt['body'].get('messages') else actual_packet
    if digest(actual_packet) != digest(sent_packet):
        raise ValueError('Accepted evidence differs from the packet actually sent to the model')
    result, warnings = validate(candidate, actual_packet)
    if warnings:
        raise ValueError('Unresolved structural quality warnings: ' + str(warnings))
    sources = {r['id']: r for r in load(root / 'selected_sources.json')}
    sources.update({r['id']: r for r in extras})
    ids = {i for d in result['drivers'] for i in d['evidence_ids']}
    ids |= {i for d in result['drivers'] for f in ('high_positive_patterns', 'high_negative_patterns', 'market_reaction_patterns') for p in d[f] for i in p['evidence_ids']}
    ids |= {i for r in result.get('regime_changes', []) for i in r['evidence_ids']}
    ids |= {i for correction in review.get('source_corrections', []) for i in correction['evidence_ids']}
    snapshot = {'result': result, 'available_at_utc': now(), 'source_cutoff_exclusive_utc': result['cutoff_exclusive_utc'],
                'model': attempt['body']['model'], 'prompt_version': load(root / 'recipe.json')['version'],
                'review_protocol_version': VERSION,
                'provider': (attempt.get('response') or {}).get('provider'),
                'model_response_available_at_utc': attempt.get('available_at_utc'),
                'asset_profile_version': load(root / 'recipe.json')['profile']['profile_version'],
                'prompt_hash': digest(attempt['body']['messages'][0]['content']) if attempt['body'].get('messages') else None,
                'evidence_packet_hash': digest(actual_packet),
                'source_attempt_hash': digest(attempt), 'source_review': review,
                'model_result_status': 'corrected_after_source_review' if review.get('source_corrections') else 'accepted_without_source_edits',
                'evidence': {i: sources[i] for i in sorted(ids)},
                'limitations': ['Retrospectively reconstructed from pre-cutoff claims; not a proven causal model.',
                                'Mechanical sampling can miss or mis-group evidence; an inferred transmission is not an established asset sensitivity.',
                                'Not published to MCP; headline classification has not run.']}
    save(root / 'worldview.json', snapshot)
    save(root / 'topic_cards.json', {'asset': result['asset'], 'cutoff_exclusive_utc': result['cutoff_exclusive_utc'],
          'worldview_hash': digest(snapshot), 'topics': [{'id': d['id'], 'hypothesis': d['mechanism'], 'keywords': d['keywords']} for d in result['drivers']],
          'rules': ['No direct instrument mention required for incoming news with a grounded transmission.',
                    'Keep an escape route for new drivers; a topic match alone is insufficient for high impact.']})
    ledger = [load(p) for p in sorted(root.glob('attempt_*.json'))]
    summary = {**load(root / 'preparation_summary.json'), 'status': 'accepted', 'model_requests': len(ledger),
               'reported_cost_usd': sum(a['usage']['cost'] for a in ledger if a['usage']['cost_basis'] == 'reported'),
               'unknown_charge_reserve_usd': sum(a['usage']['cost'] for a in ledger if a['usage']['cost_basis'] != 'reported'),
               'input_tokens': sum(a['usage'].get('prompt_tokens', 0) for a in ledger),
               'output_tokens': sum(a['usage'].get('completion_tokens', 0) for a in ledger),
               'reasoning_tokens': sum((a['usage'].get('completion_tokens_details') or {}).get('reasoning_tokens', 0) for a in ledger),
               'model_request_seconds': sum(a.get('elapsed_seconds', 0) for a in ledger), 'drivers': len(result['drivers'])}
    summary['supplemental_sources'] = len(extras)
    summary['final_evidence_records'] = len(actual_packet['evidence'])
    summary['documented_source_corrections'] = len(review.get('source_corrections', []))
    save(root / 'summary.json', summary)
    lines = ['# ' + load(root / 'recipe.json')['profile']['name'] + ' opening worldview', '', f"Sources: {actual_packet['start_utc']} inclusive to {result['cutoff_exclusive_utc']} exclusive; all dates UTC. Model: {snapshot['model']}.", '', result['summary'], '',
             load(root / 'recipe.json')['profile'].get('direction_definition', 'Positive/negative means RUB-denominated index pressure, separate from materiality and actionability.') + ' Source IDs and excerpts below are attached locally, not regenerated by the model.']
    if review.get('source_corrections'):
        lines += ['', f"Source-reviewed version: {len(review['source_corrections'])} documented text/basis corrections. The original model result is unchanged in the attempt ledger; worldview.json preserves each before-hash, replacement, source IDs and rationale. No extra model calls were used for these corrections."]
    for d in result['drivers']:
        lines += ['', '## ' + d['name'], '', f"{d['prominence']}; {d['state']}; linkage: {d['linkage']}.", '', d['mechanism'], '', d['why_now']]
        for f, label in [('high_positive_patterns', 'High positive'), ('high_negative_patterns', 'High negative'), ('market_reaction_patterns', 'Separate market reaction')]:
            for p in d[f]:
                lines += ['', label + ' (' + p.get('basis', p.get('direction', '')) + '): ' + p['text'],
                          'Sources: ' + ', '.join(f'[{i}]({sources[i]["permalink"]})' for i in p['evidence_ids'])]
        lines += ['', 'Evidence:']
        for i in d['evidence_ids']:
            s = sources[i]
            lines += [f'- [{i}]({s["permalink"]}) {s["publication_time"]}: {s["excerpt"]["text"]}']
        lines += ['', 'Insufficient for high: ' + '; '.join(d['insufficient_for_high']), '', 'Uncertainty: ' + d['uncertainty']]
    lines += ['', '## Limits', '', *snapshot['limitations'], '', *result.get('uncertainties', []), '',
              f"Requests: {summary['model_requests']}; reported cost ${summary['reported_cost_usd']:.6f}; request time {summary['model_request_seconds']:.1f}s. No Telegram fetching, per-headline classification, Oil/NQ recalculation or MCP restart."]
    (root / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('prepare', 'request', 'accept'))
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--profile', type=Path, default=Path('config/worldview_construction/mx.json'))
    p.add_argument('--database', type=Path, default=Path('data/market_twits.sqlite3'))
    p.add_argument('--cutoff', default='2026-10-12T00:00:00Z')
    p.add_argument('--months', type=int, default=6)
    p.add_argument('--key-file', type=Path)
    p.add_argument('--backend', choices=('openrouter',), help='Explicit backend required for request; never inferred from a saved profile')
    p.add_argument('--feedback-file', type=Path)
    p.add_argument('--review-file', type=Path)
    a = p.parse_args()
    if a.action == 'prepare':
        out = prepare(a.output, a.profile, a.database, a.cutoff, a.months)
    elif a.action == 'request':
        if not a.key_file or a.backend != 'openrouter':
            p.error('request needs --key-file and explicit --backend openrouter; no fallback')
        result = request(a.output, a.key_file, a.feedback_file)
        out = {k: result.get(k) for k in ('state', 'error', 'quality_warnings', 'usage', 'elapsed_seconds')}
    else:
        if not a.review_file:
            p.error('accept needs --review-file')
        out = accept(a.output, a.review_file)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

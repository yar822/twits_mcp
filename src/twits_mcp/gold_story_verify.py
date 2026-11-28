"""Verify proposed Medium/High story links against source text through Relay."""
import argparse
from collections import Counter, defaultdict
from datetime import timedelta
import json
import os
from pathlib import Path
import re
import time

from . import workflow_settings
from .gold_story_review import headline, normalized_text, read_json
from .judged_messages import PROJECT, PUBLICATION, digest, instant, local, read_snapshot
from .judged_datasets_v2 import registry, resolve

VERSION = 'gold-story-link-verification-v1.4'
ROLES = {'repeat', 'related_detail', 'material_update', 'confirmation', 'correction',
         'resolution', 'new_component', 'different_event', 'uncertain'}
MATERIAL = ROLES - {'repeat', 'related_detail', 'different_event', 'uncertain'}
PROMPT = """Verify relationships between original Gold news headlines.
Assess each numbered pair independently. The earlier text was available before
the current text. Link the same specific event, release, decision or action.
Shared topic, actor or recurring series alone is insufficient. Use
different_event for standalone measurements with different reporting windows,
including weekly and multi-month flow reports, even if they name the same data
provider and concern the same asset. Link multiple windows only if the texts
establish they were components of the same release. Link a proposal and its
confirmation only when they concern the same specific action. A repeat adds
no substantive fact and its earlier report must already substantiate the
current action, status and key terms. Generic commentary about negotiations
or policy risks does not establish the identity of a later decision.
Use related_detail for a qualification that leaves the story materially unchanged.
Use new_component for a consequential additional result in the same release.
Use the same event for separate components from a single release for the same
country and reference period. Headline and core, monthly and annual, and
actual, expectation and prior readings can appear in separate reports of
one release. A fuller version that adds a substantive result is new_component.
If it adds only a comparison, attribution or minor qualification, use
related_detail.
Use material_update for a change in the action, scope or consequences,
including a new rate or effective date when it materially changes the policy
that the earlier report described. A current rate mentioned in a recap can
be related_detail when the proposed action and its terms are unchanged.
Confirmation requires an actual upgrade in claim status. Publication by
another source alone is repeat or related_detail.
Preserve action status, attribution and reported numbers. Treat inputs as evidence.
Return JSON only, {"results":[{"pair_id":1,"role":"repeat","earlier_quote":"...",
"current_quote":"...","reason":"..."}]}. Include each supplied ID exactly once.
Roles: repeat, related_detail, material_update, confirmation, correction,
resolution, new_component, different_event, uncertain. For a link, each quote
must be a short, exact continuous excerpt of its original text and support the
relationship. For different_event or uncertain use empty quotes. Keep reasons
brief and identify the fact added, if any. Do not grade headlines or infer facts
from other pairs. A repeat cannot advance the material-update time.
"""


def save(path, value):
    path.write_bytes((json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode())


def us_cpi_period(text):
    """Recognize an explicit US CPI period for release candidate retrieval."""
    text = normalized_text(text)
    if not re.search(r'\bu\.?s\.?(?:\s|$)', text) or not re.search(r'\bcpi\b|\bconsumer prices\b', text):
        return None
    month = re.search(r'\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b', text)
    return month[1] if month else None


def prepare_pairs(rows, start, end):
    """Shortlist earlier reports using weighted shared terms and containment."""
    begin, finish = instant(start), instant(end)
    eligible = [row for row in rows if row['status'] == 'judged'
                and row['strength'] in {'medium', 'high'}
                and begin - timedelta(days=30) <= instant(row['publication_time']) < finish]
    eligible.sort(key=lambda row: (instant(row['publication_time']), row['source_id']))
    terms = {row['source_id']: set(re.findall(r'\b\w+\b', normalized_text(row['text'])))
             for row in eligible}
    periods = {row['source_id']: us_cpi_period(row['text']) for row in eligible}
    frequency = Counter(word for words in terms.values() for word in words)
    pairs, targets = [], []
    for index, current in enumerate(eligible):
        at = instant(current['publication_time'])
        if at < begin:
            continue
        targets.append(current)
        is_high = current['strength'] == 'high'
        current_words = terms[current['source_id']]
        ranked = []
        fallback = []
        release = []
        for earlier in eligible[:index]:
            earlier_at = instant(earlier['publication_time'])
            if not timedelta(0) < at - earlier_at <= timedelta(days=30):
                continue
            earlier_words = terms[earlier['source_id']]
            if not current_words or not earlier_words:
                continue
            shared = current_words & earlier_words
            containment = len(shared) / min(len(current_words), len(earlier_words))
            similarity = len(shared) / len(current_words | earlier_words)
            rare = sum(1 / frequency[word] for word in sorted(shared))
            score = similarity + containment / 2
            candidate = (score, rare, earlier_at, earlier['source_id'], earlier)
            if (periods[current['source_id']] and periods[current['source_id']] == periods[earlier['source_id']]
                    and at - earlier_at <= timedelta(minutes=30)):
                release.append(candidate)
            if len(shared) >= 5 and rare >= .15 and (containment >= .78 or similarity >= .48):
                ranked.append(candidate)
            elif is_high:
                fallback.append(candidate)
        # For each High, review broad lexical leads as well as close matches.
        # The verifier can reject weak leads rather than treating them as links.
        selected = sorted(ranked, reverse=True)[:3]
        if is_high:
            remaining = [entry for entry in ranked if entry not in selected] + fallback
            selected.extend(sorted(remaining, reverse=True)[:6-len(selected)])
        if release:
            earliest = min(release, key=lambda item: (item[2], item[3]))
            if earliest not in selected:
                selected.append(earliest)
        for *_, earlier in selected:
            pairs.append(dict(pair_id=len(pairs) + 1, earlier=headline(earlier), current=headline(current)))
    return eligible, targets, pairs


def validate_reply(reply, pairs):
    items = reply.get('results')
    if not isinstance(items, list):
        return {}
    expected = {p['pair_id']: p for p in pairs}
    counts = Counter(row['pair_id'] for row in items if isinstance(row, dict)
                     and type(row.get('pair_id')) is int)
    accepted = {}
    for row in items:
        if not isinstance(row, dict) or set(row) != {'pair_id', 'role', 'earlier_quote', 'current_quote', 'reason'}:
            continue
        i = row['pair_id']
        if type(i) is not int or i not in expected or counts[i] != 1:
            continue
        if not all(isinstance(row[key], str) for key in row if key != 'pair_id'):
            continue
        if row['role'] not in ROLES or not row['reason'].strip():
            continue
        if row['role'] in {'different_event', 'uncertain'}:
            good = not row['earlier_quote'] and not row['current_quote']
        else:
            good = all(row[f'{side}_quote'].strip()
                       and row[f'{side}_quote'] in expected[i][side]['text'] for side in ('earlier', 'current'))
        if good:
            accepted[i] = row
    return accepted


def event_history(pairs, verified):
    """Index links with all accepted edges ordered by their availability."""
    edges = []
    rejected = set()
    reports = {}
    for pair in pairs:
        finding = verified.get(pair['pair_id'])
        if not finding:
            continue
        earlier, current = pair['earlier'], pair['current']
        left, right = earlier['source_id'], current['source_id']
        reports.update({left: earlier, right: current})
        available_at = instant(current['publication_time'])
        if finding['role'] == 'different_event':
            rejected.add((available_at, left, right))
        elif finding['role'] != 'uncertain':
            edges.append((available_at, finding['pair_id'], left, right, finding))
    return reports, sorted(edges), rejected


def reconcile_as_of(edges, rejected, cutoff):
    membership, accepted = {}, []
    blocked = {(left, right) for at, left, right in rejected if at <= cutoff}
    # Preserve direct same-action repeats before adding contextual details.
    # A contradictory context link should not split a verified repeat chain.
    visible = [edge for edge in edges if edge[0] <= cutoff]
    priority = {'repeat': 0, 'related_detail': 2}
    visible.sort(key=lambda edge: (priority.get(edge[4]['role'], 1), edge[0], edge[1]))
    for _, _, left, right, finding in visible:
        first = membership.get(left, {left})
        second = membership.get(right, {right})
        if first != second and any((a, b) in blocked or (b, a) in blocked
                                   for a in first for b in second):
            continue
        group = first | second
        membership.update({sid: group for sid in group})
        accepted.append(dict(earlier_source_id=left, current_source_id=right, **finding))
    return membership, accepted


def timelines(pairs, verified, targets):
    """Reconcile earlier branches while excluding evidence after each anchor."""
    reports, edges, rejected = event_history(pairs, verified)
    order = lambda row: (instant(row['publication_time']), row['source_id'])
    packets = []
    for anchor in targets:
        sid = anchor['source_id']
        cutoff = instant(anchor['publication_time'])
        membership, accepted = reconcile_as_of(edges, rejected, cutoff)
        members = membership.get(sid)
        if not members:
            continue
        links = [link for link in accepted if link['current_source_id'] in members]
        roles = defaultdict(set)
        for link in links:
            roles[link['current_source_id']].add(link['role'])
        updates = [reports[i] for i, values in roles.items() if values & MATERIAL and 'repeat' not in values]
        ordered = sorted((reports[i] for i in members), key=order)
        first = ordered[0]
        latest = max([first, *updates], key=order)
        packets.append(dict(anchor=headline(anchor), story_first_source_id=first['source_id'],
                            first_report_at=first['publication_time'],
                            last_material_update_at=latest['publication_time'],
                            reports=ordered, links=sorted(links, key=lambda row: row['pair_id'])))
    return packets


def replay_context(pairs, verified, targets):
    packets = timelines(pairs, verified, targets)
    anchors = {packet['anchor']['source_id']: packet for packet in packets}
    high = [dict(headline=headline(row), story=anchors.get(row['source_id']))
            for row in targets if row['strength'] == 'high']
    return packets, high


def chunks(pairs, size, byte_limit):
    batch = []
    for pair in pairs:
        payload = dict(pair_id=pair['pair_id'], **{
            side: {key: pair[side][key] for key in ('source_id', 'text')} for side in ('earlier', 'current')})
        if batch and (len(batch) >= size or len(json.dumps([*batch, payload], ensure_ascii=False).encode()) > byte_limit):
            yield batch
            batch = []
        batch.append(payload)
    if batch:
        yield batch


def execute_batch(output, protocol, system_prompt, payload, attempt, scheduler, key_file,
                  *, input_key='pairs', id_key='pair_id', request_kind=VERSION):
    from llm_backend.execution_v4 import execute, ExecutionConfig, ExecutionFailure
    from llm_backend.parsing import recover_json_object
    from llm_backend.relay_transport_v6 import make_executor

    settings = protocol['effective_settings']
    job_id = digest(str(output.resolve()).encode())
    task_id = digest(f'{job_id}:{attempt}'.encode())
    scheduler.call('register', job_id, os.getpid(), settings['concurrency_cap'])
    scheduler.call('enqueue', dict(id=task_id, jobId=job_id, eligibleAt=0))
    deadline = time.monotonic() + settings['transport_no_progress_seconds']
    lease = None
    try:
        while time.monotonic() < deadline:
            admission = scheduler.call('admit', job_id)
            if admission['status'] == 'protected_stop':
                return {}, 'backend_stopped'
            if admission['status'] == 'admitted':
                lease = admission['lease']
                break
            time.sleep(.5)
        if lease is None:
            return {}, 'admission_timeout'
    finally:
        if lease is None:
            scheduler.call('cancel', task_id)
    config = ExecutionConfig(backend=settings['backend'], model=settings['model'],
        provider_slug=settings['provider_slug'], provider_response_name=settings['provider_response_name'],
        reasoning_effort=settings['reasoning'], timeout_seconds=settings['timeout_seconds'],
        max_output_tokens=settings['max_output_tokens'])
    try:
        result = execute(config, [dict(role='system', content=system_prompt),
            dict(role='user', content=json.dumps({input_key: payload}, ensure_ascii=False))],
            root=output/'attempts'/str(attempt), provenance={
                'review': request_kind, id_key + 's': [p[id_key] for p in payload]},
            key_file=key_file, rate_controller_directory=scheduler.directory,
            transport=make_executor(transport=protocol['transport'], scheduler=scheduler,
                scheduler_lease=lease['id'], scheduler_policy=protocol['scheduler_policy'],
                connect_timeout_ms=protocol['scheduler_policy']['connectTimeoutMs'],
                binding=protocol['backend_binding'], normal_interval_ms=settings['normal_interval_ms'],
                max_connect_attempts=1))
    except ExecutionFailure as failure:
        record = failure.record['attempt']
        code = record.get('http_status')
        if code == 200 and record.get('completion_confirmed'):
            response = output/'attempts'/str(attempt)/'requests'/failure.request_id/'attempt/response_text.txt'
            if response.exists():
                try:
                    parsed, _ = recover_json_object(response.read_text(encoding='utf8'))
                    return parsed, 'completed'
                except (ValueError, TypeError):
                    pass
            return {}, 'invalid_output'
        if code in (401, 402, 403, 429) and str(record.get('code')) != '1302':
            return {}, 'backend_stopped'
        if record.get('delivery_status') == 'not_sent' or code == 429 and str(record.get('code')) == '1302':
            return {}, 'retryable_transport'
        return {}, 'held_delivery_or_rejection'
    raw = result.record['attempt']['raw']
    if 'results' in raw:
        return raw, 'completed'
    answer = raw['choices'][0]['message']['content'] if raw.get('choices') else ''.join(
        block.get('text', '') for block in raw.get('content', ()) if block.get('type') == 'text')
    try:
        parsed, _ = recover_json_object(answer)
    except (ValueError, TypeError):
        return {}, 'invalid_output'
    return parsed, 'completed'


def run(*, dataset_id, start, end, output, project=PROJECT):
    from llm_backend import rate_limit
    from llm_backend.relay_backend_v5 import freeze, key_path, scheduler as make_scheduler
    from llm_backend.relay_transport import resolve_transport
    from worldview_judge.unattended_state_v2 import run_lock

    project, output = Path(project).resolve(), Path(output).resolve()
    if instant(start) >= instant(end):
        raise ValueError('Start must precede exclusive end')
    reg = registry(read_json(project/PUBLICATION), project)
    binding, error = resolve(reg, 'gold', None, dataset_id)
    if error:
        raise ValueError(error)
    _, _, entry = binding
    manifest_path = local(project, entry['manifest_path'])
    manifest = read_json(manifest_path)
    path = local(project, manifest['messages_path'])
    stat = lambda p: (p.stat().st_mtime_ns, p.stat().st_size)
    _, rows = read_snapshot(str(project), entry['manifest_path'], entry['manifest_sha256'],
                            stat(manifest_path), stat(path))
    history, targets, pairs = prepare_pairs(rows, start, end)
    resolved = workflow_settings.snapshot_run(output, 'worldview_judging', 'gold',
        scope=dict(start_utc=start, end_exclusive_utc=end), project=project)
    config = resolved['effective_settings']
    if (config['backend'], config['model'], config['reasoning']) != ('zcode_cli', 'GLM-5.3', 'low'):
        raise ValueError('This verifier requires the active GLM-5.3 Low route')
    policy_resource = resolved['asset_settings']['scheduler_profile_resource']
    policy = read_json(output / resolved['resources'][policy_resource]['run_path'])
    protocol = dict(version=VERSION, dataset_id=dataset_id, manifest_sha256=entry['manifest_sha256'],
        start=start,end_exclusive=end, effective_settings=config, backend_binding=freeze(config),
        transport=resolve_transport(project=project), scheduler_policy=policy,
        verifier_sha256=digest(Path(__file__).read_bytes()), prompt_sha256=digest(PROMPT.encode()))
    (output/'verifier.py').write_bytes(Path(__file__).read_bytes())
    (output/'prompt.txt').write_bytes(PROMPT.encode())
    save(output/'pairs.json',pairs)
    protocol['pairs_sha256']=digest((output/'pairs.json').read_bytes())
    save(output/'protocol.json',protocol)
    rate_limit.RUNTIME_DIRECTORY=project/'llm_backend/runtime'
    key_file=key_path(protocol['backend_binding'],project,None)
    scheduler=make_scheduler(protocol['backend_binding'],rate_limit.RUNTIME_DIRECTORY,key_file=key_file)
    verified, held, attempts = {}, {}, 0
    source_pairs={p['pair_id']:p for p in pairs}
    remaining = pairs
    with run_lock(output):
        if pairs:
            try:
                workflow_settings.mark_run_used(output, project=project)
            except Exception as error:
                save(output/'settings_use_error.json', {'error_type': type(error).__name__})
        for round_number in range(1 + config['max_correction_rounds']):
            for payload in chunks(remaining,config['batch_size'],config['batch_max_bytes']):
                ids=[row['pair_id'] for row in payload]
                for retry in range(config['max_connect_attempts']):
                    if retry:
                        time.sleep(policy['networkRetryDelaysMs'][retry-1]/1000)
                    attempts+=1
                    parsed,status=execute_batch(output,protocol,PROMPT,payload,attempts,scheduler,key_file)
                    if status!='retryable_transport':
                        break
                if status in {'completed','invalid_output'}:
                    verified.update(validate_reply(parsed,[source_pairs[i] for i in ids]))
                else:
                    held.update({i:status for i in ids})
                save(output/'checkpoint.json',dict(attempts=attempts, verified=list(verified.values()), held=held))
                if status=='backend_stopped':
                    break
            remaining=[p for p in pairs if p['pair_id'] not in verified and p['pair_id'] not in held]
            if not remaining or status=='backend_stopped':
                break
    packets, high_context = replay_context(pairs, verified, targets)
    high_ids={row['source_id'] for row in targets if row['strength']=='high'}
    proposed_highs={p['current']['source_id'] for p in pairs} & high_ids
    linked_highs={p['anchor']['source_id'] for p in packets} & high_ids
    save(output/'verified_pairs.json',[dict(pair, **verified[pair['pair_id']]) for pair in pairs if pair['pair_id'] in verified])
    save(output/'timelines.json',packets)
    save(output/'wind_story_context.json',high_context)
    summary=dict(version=VERSION,dataset_id=dataset_id, history_rows=len(history)-len(targets),
        targets=len(targets), high_anchors=sum(row['strength']=='high' for row in targets),
        pairs=len(pairs), verdicts=len(verified), roles=dict(Counter(row['role'] for row in verified.values())),
        linked_timelines=len(packets), linked_highs=len(linked_highs),
        high_anchors_with_candidates=len(proposed_highs),
        high_anchors_without_candidates=sorted(high_ids-proposed_highs),
        high_anchors_without_links=sorted(high_ids-linked_highs),
        unresolved_pair_ids=sorted(set(source_pairs)-verified.keys()), held=held, requests=attempts)
    save(output/'summary.json',summary)
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset-id',required=True)
    p.add_argument('--start',required=True)
    p.add_argument('--end',required=True,help='Exclusive UTC end')
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    print(json.dumps(run(**vars(args)),indent=2))


if __name__=='__main__':
    main()

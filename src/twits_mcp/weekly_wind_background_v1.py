"""Run-local cumulative Background for the selected Weekly Wind Gate Judges."""
from collections import Counter
import json
from pathlib import Path
import re

from worldview_create import background_inputs, background_publication as published
from worldview_judge.job import frozen_protocol

from . import external_jobs as jobs, workflow_settings as settings
from .weekly_wind_inputs import VersionDecision, workflow, workflow_identity
from .weekly_wind_sources import EvidencePending, clock, digest

POLICY = 'config/windgate_weekly_background_v1.json'
SCHEMA = 'weekly-cumulative-background-v1'
OIL_CLASSIFIER = dict(
    path='config/workflow_configurations/oil_background_marketfeed_response_v2.json',
    sha256='ef8ca243baa26cd18be58c92ecb31aa12d45ceb7d2fbedf7c44843e8df064097',
)
NQ_CLASSIFIER = dict(
    path='config/workflow_configurations/ndx_background_marketfeed_response_v3.json',
    sha256='47dea1f21e40e616355ec1806d8add40bb9b17c060e5cb77c080453cb638668e',
)
LABEL = re.compile(r'(explained_move|driver_evidence)\s*\|\s*(usd_rub|broad_rub_fx|other_rub_pair)'
                   r'\s*\|\s*(observed|announced|expected)\s*\|\s*(\S.*)', re.I | re.S)


class SourceReviewPending(EvidencePending):
    """The saved classifier output needs a source review before use."""


def reference(path, project):
    return dict(path=Path(path).resolve().relative_to(project).as_posix(), sha256=jobs.sha(path))


def frontier(descriptor):
    return clock(descriptor.get('observed_through_exclusive_utc', descriptor['scope']['end_exclusive_utc']))


def snapshot(ref, *, project):
    """Read an immutable public or local input while retaining its actual availability."""
    data = json.loads(published.checked_bytes(project, ref, 'weekly descriptor'))
    if data.get('schema') != SCHEMA:
        return published.read_snapshot(ref, project=project)
    if data['published_at_utc'] is not None or data['status'] != 'complete':
        raise ValueError('Invalid local cumulative Background status')
    summary = json.loads(published.checked_bytes(project, data['summary'], 'weekly summary'))
    rows = [json.loads(line) for line in published.checked_bytes(project, data['decisions'], 'weekly decisions').splitlines()]
    if (summary['scope'] != data['scope'] or summary['pending'] or summary['candidate_count'] != len(rows)
            or summary['counts'] != dict(Counter(r['decision'] for r in rows))
            or len({r['source_id'] for r in rows}) != len(rows)
            or summary['files']['decisions.jsonl'] != data['decisions']['sha256']):
        raise ValueError('Local cumulative Background inventory differs from its seal')
    return data, summary, rows


def available(descriptor):
    return clock(descriptor.get('available_at_utc') or descriptor['published_at_utc'])


def selection(config, asset):
    chosen = config['instruments'][asset]['workflows']['asset_background']
    return chosen, {key: config['resources'][key] for key in chosen['resources']}


def classifier_config(project, asset, pin):
    config = json.loads(published.checked_bytes(project, pin, 'weekly Background configuration'))
    chosen, resources = selection(config, asset)
    # Copy only this selected workflow's resources. Other workflows cannot run in this projection.
    instrument = config['instruments'][asset]
    workflows = {key: dict(version='unconfigured', validation_status='not_selected', resources=[],
                          defaults={}, asset_settings={}) for key in instrument['workflows']}
    workflows['asset_background'] = chosen
    return dict(config, instruments={asset: dict(instrument, workflows=workflows)}, resources=resources)


def oil_judge_delta(service, entry, start, end, allow, authorization, resume_id):
    from .weekly_wind_inputs import OIL_CONTEXT

    project = service.project
    baseline = json.loads(published.checked_bytes(project, OIL_CONTEXT, 'Brent Judge Background'))
    frontier_utc = frontier(baseline)
    if frontier_utc >= end:
        return {}
    holds = [json.loads(line) for line in published.checked_bytes(project, baseline['pending'], 'Brent Background holds').splitlines()]
    if any(start <= clock(row['publication_time']) < frontier_utc for row in holds):
        raise EvidencePending('Brent Judge context has unresolved historical Background in the required window')
    service.ensure_coverage(entry, 'marketfeed', frontier_utc, end, allow)
    config = classifier_config(project, 'oil', OIL_CLASSIFIER)
    chosen, resources = selection(config, 'oil')
    baseline_run = (project / baseline['summary']['path']).parent
    baseline_summary = json.loads(published.checked_bytes(project, baseline['summary'], 'Brent Background summary'))
    baseline_processing = jobs.read(baseline_run / 'processing/manifest.json')
    baseline_selection = jobs.read(baseline_run / 'selection/manifest.json')
    plan = dict(start_utc=frontier_utc.isoformat().replace('+00:00', 'Z'),
                end_exclusive_utc=end.isoformat().replace('+00:00', 'Z'),
                workflow_sha256=workflow_identity(chosen, resources), classifier=OIL_CLASSIFIER,
                baseline=OIL_CONTEXT, prompt_sha256=baseline_selection['scope']['prompt_sha256'],
                policy_hash=jobs.read(baseline_run / 'processing/filter_provenance.json')['policy_hash'])
    return classify_judge_delta(service, entry, 'oil', config, plan, baseline_processing, baseline_summary,
                                authorization, resume_id)


def nq_judge_delta(service, entry, end, allow, authorization, resume_id):
    from .weekly_wind_preparation import sealed_read

    project = service.project
    index, _ = published.read_index(project)
    publication = published.publication_entry(index, published.NQ_SCOPE)
    if not publication or not publication['snapshot']:
        raise EvidencePending('Nasdaq-100 has no compatible published Judge Background context')
    ref = publication['snapshot']
    baseline, summary = published.read_metadata(ref, project=project)
    first = frontier(baseline)
    if first >= end:
        return {}
    review_path = entry / 'judge-background-candidate-review.json'
    if not review_path.is_file():
        raise EvidencePending('Nasdaq-100 Judge Background requires a reviewed candidate casepack for the missing week')
    review = sealed_read(review_path)
    if list(map(clock, review['scope'])) != [first, end]:
        raise EvidencePending('Nasdaq-100 Background candidate review covers a different interval')
    service.ensure_coverage(entry, 'marketfeed', first, end, allow)
    config = classifier_config(project, 'ndx', NQ_CLASSIFIER)
    chosen, resources = selection(config, 'ndx')
    profile = resources[chosen['asset_settings']['candidate_profile_resource']]
    policy_hash = baseline['message_filter']['policy_hash']
    if (review['policy_hash'] != policy_hash or review['profile']['sha256'] != profile['sha256']
            or summary['candidate_preparation'] != jobs.read(project / profile['path'])['version']):
        raise VersionDecision('Nasdaq-100 weekly Background review uses a different candidate profile or filter')
    selected = json.loads(published.checked_bytes(project, review['candidates'], 'Nasdaq-100 reviewed candidates'))
    profile_data = jobs.read(project / profile['path'])
    if len(selected) != review['accepted_for_classification']:
        raise ValueError('Nasdaq-100 reviewed Background count differs from the casepack')
    config['resources'][profile_data['selected_records_resource']] = dict(review['candidates'], snapshot='copy')
    plan = dict(start_utc=first.isoformat().replace('+00:00', 'Z'),
                end_exclusive_utc=end.isoformat().replace('+00:00', 'Z'),
                workflow_sha256=workflow_identity(chosen, config['resources']), classifier=NQ_CLASSIFIER,
                baseline=ref, prompt_sha256=summary['rendered_prompt_sha256'], policy_hash=policy_hash,
                candidate_review=reference(review_path, project))
    baseline_processing = dict(asset_profile_sha256=profile['sha256'],
                               implementation_sha256=resources['background_candidate_harness']['sha256'])
    return classify_judge_delta(service, entry, 'ndx', config, plan, baseline_processing, summary,
                                authorization, resume_id)


def classify_judge_delta(service, entry, asset, config, plan, baseline_processing, baseline_summary,
                         authorization, resume_id):
    project = service.project
    def prepare(folder, run):
        path = folder / 'configuration.json'
        if not path.exists():
            jobs.write(path, config)
        elif jobs.read(path) != config:
            raise ValueError('Weekly Judge Background configuration changed')
        code = service.invoke('twits_mcp.workflow_selection', ['--run', run, '--configuration', path,
            '--configuration-sha256', settings.configuration_digest(config), '--workflow', 'asset_background',
            '--instrument', asset, '--start-utc', plan['start_utc'], '--end-exclusive-utc', plan['end_exclusive_utc']],
            folder, 'prepare', project=project)
        if code:
            raise ValueError('Weekly Judge Background preparation failed; inspect child preparation logs')

    def check(run):
        protocol = frozen_protocol(run)
        processing = jobs.read(run / 'processing/manifest.json')
        filter_proof = jobs.read(run / 'processing/filter_provenance.json')
        for field in ('asset_profile_sha256', 'implementation_sha256'):
            if processing[field] != baseline_processing[field]:
                raise VersionDecision('Weekly Judge Background candidate selection changed')
        if (jobs.sha(run / 'selection/selection_prompt.txt') != plan['prompt_sha256']
                or filter_proof['policy_hash'] != plan['policy_hash']
                or any(protocol['effective_settings'][field] != baseline_summary[field]
                       for field in ('backend', 'model', 'reasoning'))):
            raise VersionDecision('Weekly Judge Background prompt, filter or model changed')

    run = service.child(entry, 'judge-background-marketfeed', 'background', plan, prepare,
                        authorization, resume_id, preflight=check, allow_empty=True)
    return {'marketfeed': reference(run / 'accepted_background.json', project)} if run else None


def si_candidates(project, binding, channel, start, end):
    from worldview_create.background_exchange_rate_typed_probe_v1 import scan_source

    profile = json.loads(published.checked_bytes(project, binding['retrieval'], 'weekly USD/RUB retrieval'))
    profile['start_utc'] = start
    spec = profile['sources'][channel]
    spec['end_exclusive_utc'] = end
    rows, audit = scan_source(profile, channel, project / spec['archive_path'])
    fields = ('source_id', 'publication_time', 'text', 'source_text_sha256', 'permalink')
    return [{key: row[key] for key in fields} for row in rows], audit


def bind_si_candidates(config, asset, binding, channel, start, end, folder, project):
    chosen, resources = selection(config, asset)
    name = chosen['asset_settings']['candidate_profile_resource']
    profile = jobs.read(project / resources[name]['path'])
    records, audit = si_candidates(project, binding, channel, start, end)
    candidate_file = folder / 'candidates.json'
    audit_file = folder / 'retrieval.json'
    jobs.write(candidate_file, records)
    jobs.write(audit_file, dict(profile=binding['retrieval'], scope=[start, end], **audit))
    records_name = profile['selected_records_resource']
    resources[records_name] = dict(reference(candidate_file, project), snapshot='copy')
    resources['weekly_background_candidate_audit'] = dict(reference(audit_file, project), snapshot='copy')
    chosen['resources'].append('weekly_background_candidate_audit')
    config['resources'] = resources


def staged_run(project, binding, start, end):
    pin = binding.get('staged_protocol')
    if not pin:
        return None
    data = json.loads(published.checked_bytes(project, pin, 'staged weekly Background protocol'))
    if clock(data['start_utc']) == start and clock(data['end_exclusive_utc']) <= end:
        return (project / pin['path']).parent
    if clock(data['start_utc']) == start and (project / pin['path']).parent.joinpath('execution/started.json').exists():
        # Preserve a longer already-started stage, even when backfilling an earlier week.
        return (project / pin['path']).parent
    return None


def verify_candidate_inputs(run, project, previous, prior_summary, expected, *, recheck=False):
    from . import message_loader_v2

    protocol = frozen_protocol(run)
    profile = jobs.read(run / 'processing/asset_profile.json')
    provenance = jobs.read(run / 'processing/filter_provenance.json')
    prompt = jobs.sha(run / 'selection/selection_prompt.txt')
    model = protocol['effective_settings']
    if (tuple(profile[key] for key in ('instrument', 'channel', 'channel_id')) !=
            tuple(previous[key] for key in ('instrument', 'channel', 'channel_id'))
            or prompt != prior_summary['rendered_prompt_sha256']
            or any(model[k] != prior_summary[k] for k in ('backend', 'model', 'reasoning'))
            or any(provenance[k] != previous['message_filter'][k] for k in ('loader_version', 'policy_hash'))
            or clock(protocol['start_utc']) != frontier(previous)
            or clock(protocol['end_exclusive_utc']) != clock(expected)):
        raise VersionDecision('Weekly Background delta changed classifier, filter policy, source or interval')
    inputs = jobs.read(run / 'selection/inputs.json')['sources']
    if recheck:
        settings = workflow_settings_for_source(run, project)
        loaded = message_loader_v2.load_messages(project / settings['archive_path'],
            channel_id=profile['channel_id'], source_name=profile['channel'], start=protocol['start_utc'],
            end_exclusive=protocol['end_exclusive_utc'],
            selected=inputs if provenance['selected_input'] else None)
        now_proof = loaded['provenance']
        if (now_proof['policy_hash'] != provenance['policy_hash'] or
                (not provenance['selected_input'] and now_proof['inventory_sha256'] != provenance['inventory_sha256'])
                or (provenance['selected_input'] and loaded['excluded'])):
            raise EvidencePending('Background candidate eligibility changed after staging; reconcile the frozen child')
    return protocol, inputs


def workflow_settings_for_source(run, project):
    resolved = settings.verify_snapshot(run, project=project)
    source = resolved['resources'][resolved['asset_settings']['message_source_resource']]
    return jobs.read(settings.local_path(run, source['run_path']))


def typed_decision(row):
    if row['decision'] != 'include':
        return row
    match = LABEL.fullmatch(row['reason'].strip())
    if not match:
        raise SourceReviewPending(f"USD/RUB Background needs source review for {row['source_id']}: invalid evidence labels")
    evidence, scope, status, reason = match.groups()
    evidence, scope, status = evidence.lower(), scope.lower(), status.lower()
    if evidence == 'explained_move' and status != 'observed':
        raise SourceReviewPending(f"USD/RUB Background needs source review for {row['source_id']}: unobserved price move")
    return dict(row, evidence_type=evidence, benchmark_scope=scope, evidence_status=status, reason=reason)


def commit(part, run, project, parent, previous, summary, old_rows, end):
    from .weekly_wind_preparation import sealed_write

    _, inputs = verify_candidate_inputs(run, project, previous, summary, end)
    delta_ref = reference(run / 'accepted_background.json', project)
    delta, _, rows = background_inputs.read_snapshot(delta_ref, project=project)
    expected = [(r['source_id'], r['text'], clock(r['publication_time'])) for r in inputs]
    if [(r['source_id'], r['text'], clock(r['publication_time'])) for r in rows] != expected:
        raise ValueError('Weekly Background delta differs from frozen candidates')
    if previous['instrument'] == 'USDRUB':
        rows = [typed_decision(row) for row in rows]
    if {r['source_id'] for r in old_rows}.intersection(r['source_id'] for r in rows):
        raise ValueError('Weekly Background delta overlaps previously accepted originals')
    scope = dict(previous['scope'], end_exclusive_utc=end, cutoff_exclusive_utc=end)
    rows = old_rows + rows
    decisions = part / 'decisions.jsonl'
    settings.atomic_write(decisions, ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows).encode())
    summary_file = part / 'summary.json'
    jobs.write(summary_file, dict(summary, scope=scope, pending=0, candidate_count=len(rows),
                                 counts=dict(Counter(r['decision'] for r in rows)),
                                 files={'decisions.jsonl': jobs.sha(decisions)}))
    descriptor = part / 'background.json'
    jobs.write(descriptor, dict(previous, schema=SCHEMA, status='complete', scope=scope,
        observed_through_exclusive_utc=end, revision='weekly-local-' + jobs.sha(run / 'protocol.json')[:16],
        available_at_utc=max(available(previous), available(delta)).isoformat(), published_at_utc=None,
        parent=parent, delta=delta_ref, protocol_sha256=jobs.sha(run / 'protocol.json'),
        summary=reference(summary_file, project), decisions=reference(decisions, project)))
    result = reference(descriptor, project)
    snapshot(result, project=project)
    sealed_write(part / 'extension.json', result)
    return result


def prepared_part(service, part, asset, channel, policy, start, end, previous, summary):
    from .weekly_wind_preparation import sealed_read, sealed_write

    path = part / 'scope.json'
    if path.exists():
        return sealed_read(path)
    project = service.project
    run = staged_run(project, policy, start, end)
    if run is not None:
        protocol = frozen_protocol(run)
        end = clock(protocol['end_exclusive_utc'])
        unstarted = not (run / 'execution/started.json').exists()
        verify_candidate_inputs(run, project, previous, summary, end.isoformat(), recheck=unstarted)
        if 'retrieval' in policy and unstarted:
            expected, _ = si_candidates(project, policy, channel, protocol['start_utc'], protocol['end_exclusive_utc'])
            inputs = jobs.read(run / 'selection/inputs.json')['sources']
            if {r['source_id']: r['source_text_sha256'] for r in inputs} != {
                    r['source_id']: r['source_text_sha256'] for r in expected}:
                raise EvidencePending('Staged USD/RUB candidates differ from the selected typed retrieval')
        config = jobs.read(run / 'settings/active_workflows.json')
        first, last = protocol['start_utc'], protocol['end_exclusive_utc']
    else:
        first, last = start.isoformat(), end.isoformat()
        config = classifier_config(project, asset, policy['configuration'])
        if 'retrieval' in policy:
            bind_si_candidates(config, asset, policy, channel, first, last, part, project)
        jobs.write(part / 'configuration.json', config)
    chosen, resources = selection(config, asset)
    info = dict(start_utc=first, end_exclusive_utc=last, workflow_sha256=workflow_identity(chosen, resources),
                staged_protocol=policy['staged_protocol'] if run is not None else None)
    if run is None:
        info['configuration_sha256'] = jobs.sha(part / 'configuration.json')
    sealed_write(path, info)
    return info


def extend(service, entry, series, asset, channel, base, policy, end, allow, authorization, resume_id):
    from .weekly_wind_preparation import sealed_read, sealed_write

    # Each source lineage has one coverage frontier, including held and unfinished intervals.
    identity = digest(dict(series=series, channel=channel, base=base, classifier=policy))
    chain = service.registry / '_background' / identity
    chain.mkdir(parents=True, exist_ok=True)
    links = entry / 'background_links'
    links.mkdir(exist_ok=True)
    try:
        with jobs.owner(chain / '.owner.lock'):
            while True:
                previous, summary, rows = snapshot(base, project=service.project)
                start = frontier(previous)
                if start >= end:
                    if available(previous) > service.now():
                        raise EvidencePending(f'{channel} cumulative Background is not yet available')
                    return base
                stage = 'background-' + channel + '-' + digest(base)
                part = chain / stage
                part.mkdir(exist_ok=True)
                sealed_write(links / (digest(stage) + '.json'), dict(chain=identity, stage=stage))
                completed = part / 'extension.json'
                if completed.exists():
                    successor = sealed_read(completed)
                    descriptor, _, _ = snapshot(successor, project=service.project)
                    if descriptor['parent'] != base or frontier(descriptor) <= start:
                        raise ValueError('Invalid weekly Background lineage')
                    base = successor
                    continue
                scope_path = part / 'scope.json'
                if scope_path.exists():
                    info = sealed_read(scope_path)
                else:
                    staged = staged_run(service.project, policy, start, end)
                    planned_end = clock(jobs.read(staged / 'protocol.json')['end_exclusive_utc']) if staged else end
                    if planned_end > end:
                        raise EvidencePending(f'{channel} Background is held by a later staged interval')
                    service.ensure_coverage(entry, channel, start, planned_end, allow)
                    info = prepared_part(service, part, asset, channel, policy, start, end, previous, summary)
                stop = clock(info['end_exclusive_utc'])
                if stop > end:
                    raise EvidencePending(f'{channel} Background is held by a later unfinished interval')
                service.ensure_coverage(entry, channel, start, stop, allow)
                staged = info['staged_protocol']
                override = (service.project / staged['path']).parent if staged else None

                def prepare(folder, run):
                    path = folder / 'configuration.json'
                    if jobs.sha(path) != info['configuration_sha256']:
                        raise ValueError('Weekly Background configuration changed')
                    config = jobs.read(path)
                    # The pinned candidate manifest writes the UTC designator as Z.
                    first = clock(info['start_utc']).isoformat().replace('+00:00', 'Z')
                    last = clock(info['end_exclusive_utc']).isoformat().replace('+00:00', 'Z')
                    code = service.invoke('twits_mcp.workflow_selection', ['--run', run, '--configuration', path,
                        '--configuration-sha256', settings.configuration_digest(config), '--workflow', 'asset_background',
                        '--instrument', asset, '--start-utc', first, '--end-exclusive-utc', last],
                        folder, 'prepare', project=service.project)
                    if code:
                        raise ValueError('Weekly Background preparation failed; inspect child preparation logs')

                def check(run):
                    verify_candidate_inputs(run, service.project, previous, summary, info['end_exclusive_utc'])
                    if staged and jobs.sha(run / 'protocol.json') != staged['sha256']:
                        raise ValueError('Staged Background protocol changed')

                run = service.child(chain, stage, 'background', info, prepare, authorization, resume_id,
                                    progress_entry=entry, run_override=override, preflight=check, allow_empty=True)
                if run is None:
                    return None
                try:
                    base = commit(part, run, service.project, base, previous, summary, rows, info['end_exclusive_utc'])
                except SourceReviewPending as exc:
                    service.progress(entry, 'held', stage, str(exc))
                    return None
    except ValueError as exc:
        if str(exc) != 'Job boundary already has a live owner':
            raise
        raise EvidencePending(f'{channel} cumulative Background is being advanced by another weekly job') from exc


def references(service, entry, request, pin, baseline, start, end, allow, authorization, resume_id):
    from .weekly_wind_export import ASSETS

    series = request['series']
    policy = jobs.read(service.project / POLICY)[series]
    asset, instrument, _, _, _ = ASSETS[series]
    _, chosen, resources = workflow(service.project, asset, 'worldview_judging', pin,
                                    background_baseline=baseline)
    refs = {}
    for channel, binding in policy.items():
        key = (chosen['asset_settings']['background_v4_resource'] if asset == 'btc'
               else f'{asset}_judge_bg_{channel}')
        base = {field: resources[key][field] for field in ('path', 'sha256')}
        desc, _, _ = snapshot(base, project=service.project)
        if (desc['instrument'], desc['channel'], desc['channel_id']) != (
                instrument, channel, service.settings.for_channel(channel).channel_id):
            raise ValueError('Weekly Background source differs from the selected Judge')
        if clock(desc['scope']['start_utc']) > start:
            raise EvidencePending(f'{channel} Background begins after the required Judge context begins')
        ref = extend(service, entry, series, asset, channel, base, binding, end, allow, authorization, resume_id)
        if ref is None:
            return None
        refs[channel] = dict(ref, resource_key=key)
    return refs


def packet_background(refs, project, start, end, at):
    rows, provenance = [], {}
    for name, ref in refs.items():
        desc, _, decisions = snapshot(ref, project=project)
        if clock(desc['scope']['start_utc']) > start or frontier(desc) < end or available(desc) > at:
            raise EvidencePending(f'{name} weekly packet Background coverage or availability is incomplete')
        for row in decisions:
            if row['decision'] == 'include' and start <= clock(row['publication_time']) < end:
                rows.append(dict(row, id=row['source_id'], ts=row['publication_time'], channel=name, raw_text=row['text']))
        provenance[name] = dict(manifest_sha256=ref['sha256'], revision=desc['revision'],
                                published_at_utc=desc['published_at_utc'], available_at_utc=available(desc).isoformat())
    coverage = dict(complete=True, start_utc=start.isoformat(), end_exclusive_utc=end.isoformat())
    proof = dict(complete=True, sha256=digest(dict(rows=rows, sources=provenance, coverage=coverage)),
                 available_at_utc=max(clock(item['available_at_utc']) for item in provenance.values()).isoformat(),
                 publications=provenance, coverage=coverage)
    return rows, proof

"""Resolve and freeze owner-side inputs for the weekly preparation coordinator."""
import asyncio
from collections import Counter
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3

from . import external_jobs as jobs, judged_messages, message_reader_v4, workflow_settings
from .weekly_wind_export import ASSETS, previous_quarter
from .weekly_wind_sources import EvidencePending, TICK, clock, compatible_datasets, digest, segment_window


class VersionDecision(EvidencePending):
    """The selected archive recipe has no compatible forward workflow."""


CHANNELS = {'all': ('marketfeed', 'markettwits'), 'marketfeed': ('marketfeed',)}
OIL_CONTEXT = dict(path='research/worldview_construction/oil/oil_brent_worldview_pilots_20261207_v1/bindings/background.json',
                   sha256='ec01e32a6f23ad1552266affbc35b6aa823205f1921a2e77724c7afd1683137e')
OIL_OVERLAY = dict(path='research/reviews/oil/judge_selection_counts_v2_20261207_v1/supply_demand_overlay_v0_4/compiled_rules.json',
                   sha256='7b0e39d21a95c0481e482d3764595bffbe61eef518cdc09bdf987f16d1ca5316')


def gaps(windows, start, end):
    cursor = start
    for left, right in sorted(windows):
        if right <= cursor or left >= end:
            continue
        if left > cursor:
            yield cursor, left
        cursor = max(cursor, right)
    if cursor < end:
        yield cursor, end


def archive_coverage(settings, channel, start, end):
    source = settings.for_channel(channel)
    with closing(sqlite3.connect(source.database_path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        return [(clock(left), clock(right) + TICK) for left, right in db.execute(
            'SELECT covered_from, covered_to FROM sync_coverage_ranges WHERE channel_id=?', (source.channel_id,))
            if clock(left) < end and clock(right) >= start]


def collect(settings, channel, start, end):
    """Ask the already running MCP to extend coverage using its shared filter queue."""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    async def call():
        async with asyncio.timeout(120):
            async with streamablehttp_client(f'http://127.0.0.1:{settings.port}/mcp') as (reader, writer, _):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    value = await session.call_tool('get_messages', arguments=dict(channel=channel,
                        start=start.isoformat(), end=(end-TICK).isoformat(), as_of=(end-TICK).isoformat(),
                        limit=1, filtered=True))
                    if value.isError:
                        raise EvidencePending(f'{channel} MCP collection returned an error')
                    return value.structuredContent or json.loads(value.content[0].text)

    try:
        result = asyncio.run(call())
    except (OSError, TimeoutError, ExceptionGroup) as exc:
        raise EvidencePending(f'{channel} MCP collection did not finish; check coverage and retry') from exc
    if (result.get('channel') != channel or result.get('filtered') is not True
            or not result.get('sync', {}).get('requested_range_covered')):
        raise EvidencePending(f'{channel} MCP collection did not cover the requested range')
    return {key: result[key] for key in ('sync', 'message_filter')}


def workflow_identity(workflow, resources):
    return digest(dict(workflow=workflow, resources=resources))


def workflow(project, asset, name, pin, *, background_baseline=None):
    active = workflow_settings.load_active(project=project)
    selected = active['instruments'][asset]['workflows'][name]
    resources = {k: active['resources'][k] for k in selected['resources']}
    if workflow_identity(selected, resources) != pin:
        if not background_baseline or workflow_identity(selected, {**resources, **background_baseline}) != pin:
            raise VersionDecision(f'Active {asset} {name} resource identity differs from the weekly preparation binding')
        check_background_extension(project, background_baseline, resources)
    return active, selected, resources


def check_background_extension(project, baseline, resources):
    """Only let an active native Judge follow a compatible, registered Background extension."""
    from worldview_create import background_publication as store

    index, _ = store.read_index(project)
    recipe = ('prompt', 'rendered_prompt_sha256', 'asset_profile_version', 'candidate_preparation',
              'backend', 'model', 'reasoning')
    filter_policy = ('loader_version', 'policy_hash')
    for key, original in baseline.items():
        current = resources[key]
        if current == original:
            continue
        old, old_summary, old_rows = store.read_snapshot(original, project=project)
        new, new_summary, new_rows = store.read_snapshot(current, project=project)
        scope_fields = ('instrument', 'channel', 'channel_id')
        scope = tuple(old[field] for field in scope_fields)
        entry = store.publication_entry(index, scope) or {}
        registered = {field: current[field] for field in ('path', 'sha256')}
        if entry.get('snapshot') != registered or entry.get('active_revision') != new['revision']:
            raise EvidencePending(f'{key} active Judge Background and the v4 publication registry must agree')
        if (tuple(new[field] for field in scope_fields) != scope
                or current['snapshot'] != original['snapshot']
                or any(old_summary.get(field) != new_summary.get(field) for field in recipe)
                or any(old['message_filter'].get(field) != new['message_filter'].get(field) for field in filter_policy)):
            raise VersionDecision(f'{key} Background changed its source, classifier or filtering policy')
        previous_end = clock(old.get('observed_through_exclusive_utc', old['scope']['end_exclusive_utc']))
        new_end = clock(new.get('observed_through_exclusive_utc', new['scope']['end_exclusive_utc']))
        if (new_end <= previous_end
                or clock(new['scope']['start_utc']) != clock(old['scope']['start_utc'])
                or clock(new['published_at_utc']) < clock(old['published_at_utc'])):
            raise VersionDecision(f'{key} Background is not a forward extension of the approved scope')
        frozen_originals = {row['source_id']: row for row in old_rows}
        prior_originals = {row['source_id']: row for row in new_rows if clock(row['publication_time']) < previous_end}
        if frozen_originals != prior_originals:
            raise VersionDecision(f'{key} Background changed decisions or originals inside the approved scope')


def saved_judge(sources, policy, start, end, at):
    inventory = judged_messages.list_datasets(asset=policy['asset'], project=sources.project)
    channels = CHANNELS['all' if policy['asset'] == 'si' else 'marketfeed']
    candidates = []
    for item in compatible_datasets(inventory['datasets'], policy):
        if max(clock(item['registered_at_utc']), clock(item['dataset']['published_at_utc'])) > at:
            continue
        windows = sorted((max(start, low), min(end, high))
                         for low, high in map(segment_window, item['eligible_segments'])
                         if low < end and high > start)
        merged = []
        for low, high in windows:
            if merged and low <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], high))
            else:
                merged.append((low, high))
        elapsed = sum((high-low for low, high in merged), timedelta())
        if merged:
            candidates.append(((elapsed, item['is_preferred_dataset']), item, merged))
    if not candidates:
        return [], [], {name: [] for name in channels}
    score = max(key for key, _, _ in candidates)
    choices = [(item, windows) for key, item, windows in candidates if key == score]
    if len(choices) != 1:
        raise EvidencePending('Multiple compatible Judge publications cover the same amount of the week')
    chosen, windows = choices[0]
    rows, proofs = [], []
    by_channel = {name: [] for name in channels}
    for low, high in windows:
        portion, proof, dataset = sources.read_judged(policy, chosen, low, high, at)
        if any(proof['source_status_counts'].get(key) for key in ('held', 'technical_pending')):
            raise EvidencePending('Compatible saved Judge coverage contains unresolved judgments in the required week')
        ends = dataset.get('source_ends_exclusive_utc', {})
        source_limits = {}
        for name in channels:
            if len(channels) > 1 and name not in ends:
                raise EvidencePending(f'The saved Judge publication has no {name} coverage boundary')
            covered_end = min(high, clock(ends[name])) if name in ends else high
            if low < covered_end:
                source_limits[name] = covered_end
                by_channel[name].append((low, covered_end))
        rows.extend(row for row in portion if row['channel'] in source_limits
                    and clock(row['publication_time']) < source_limits[row['channel']])
        proofs.append(dict(proof, start_utc=low.isoformat(), end_exclusive_utc=high.isoformat(),
                           source_ends_exclusive_utc={name: stamp.isoformat() for name, stamp in source_limits.items()}))
    return rows, proofs, by_channel


def bound_si_worldview(sources, policy, cutoff):
    inventory = judged_messages.list_datasets(asset=policy['asset'], project=sources.project)
    candidates = [s for item in compatible_datasets(inventory['datasets'], policy)
                  for s in item['eligible_segments']
                  if clock(s['worldview_cutoff_exclusive_utc']) < cutoff
                  and clock(s['worldview_available_at_utc']) < cutoff]
    if not candidates:
        raise EvidencePending('The USD/RUB Judge lineage has no pre-cutoff available worldview')
    latest = max(clock(s['worldview_cutoff_exclusive_utc']) for s in candidates)
    pins = {(s['worldview_id'], s['worldview_sha256']) for s in candidates
            if clock(s['worldview_cutoff_exclusive_utc']) == latest}
    if len(pins) != 1:
        raise EvidencePending('USD/RUB Judge lineage needs a unique pre-cutoff worldview binding')
    world_id, expected = pins.pop()
    world, raw = sources.worldview(policy, cutoff, bound=world_id)
    if world['worldview_sha256'] != expected:
        raise ValueError('USD/RUB Judge worldview differs from its saved lineage')
    return world, raw


def judge_context(sources, request, resources, world, start, at, *, background_refs=None):
    from worldview_create import background_publication
    from .weekly_wind_export import ASSETS

    asset, instrument, channel, _, _ = ASSETS[request['series']]
    begin = clock(world['evidence_end_exclusive_utc'])
    if begin >= start:
        return [], []
    index, _ = background_publication.read_index(sources.project)
    outputs, proofs = [], []
    for name in CHANNELS[channel]:
        scope = (instrument, name, sources.settings.for_channel(name).channel_id)
        delta_ref = None
        if asset == 'oil':
            reference = OIL_CONTEXT
            desc = json.loads(background_publication.checked_bytes(sources.project, reference, 'Oil Background'))
            rows = [json.loads(line) for line in background_publication.checked_bytes(
                sources.project, desc['decisions'], 'Oil Background decisions').splitlines()]
            pending = [json.loads(line) for line in background_publication.checked_bytes(
                sources.project, desc['pending'], 'Oil Background holds').splitlines()]
            if any(begin <= clock(row['publication_time']) < start for row in pending):
                raise EvidencePending('Brent Judge context has unresolved historical Background in the required window')
            ref_at = None
        elif asset == 'si' and background_refs is not None:
            from .weekly_wind_background_v1 import available, snapshot

            reference = {key: background_refs[name][key] for key in ('path', 'sha256')}
            desc, summary, rows = snapshot(reference, project=sources.project)
            ref_at = available(desc).isoformat()
        else:
            entry = background_publication.publication_entry(index, scope)
            reference = entry['snapshot'] if entry else None
            if not reference:
                raise EvidencePending(f'{name} has no compatible published Judge Background context')
            desc, summary, rows = background_publication.read_snapshot(reference, project=sources.project)
            if asset == 'si':
                _, old = background_publication.read_metadata(resources['si_judge_bg_' + name], project=sources.project)
                keys = ('prompt', 'rendered_prompt_sha256', 'asset_profile_version', 'candidate_preparation',
                        'backend', 'model', 'reasoning')
                if any(old.get(k) != summary.get(k) for k in keys):
                    raise VersionDecision(f'{name} USD/RUB Judge context changed its Background selection binding')
            elif (summary.get('prompt'), summary.get('asset_profile_version'), summary.get('candidate_preparation'),
                  summary.get('backend'), summary.get('model'), summary.get('reasoning')) != (
                    'background_explained_response_v2', 'ndx-background-response-only-v1',
                    'ndx-marketfeed-frozen-price-move-v3', 'zcode_cli', 'GLM-5.3', 'low'):
                raise VersionDecision('Nasdaq-100 Judge context changed its Background selection binding')
            ref_at = desc['published_at_utc']
        if tuple(desc[k] for k in ('instrument', 'channel', 'channel_id')) != scope:
            raise ValueError('Judge Background belongs to a different source')
        covered_to = clock(desc.get('observed_through_exclusive_utc', desc['scope']['end_exclusive_utc']))
        if background_refs and asset in ('oil', 'ndx'):
            from worldview_create.background_inputs import read_snapshot

            delta_ref = background_refs[name]
            delta, _, additions = read_snapshot(delta_ref, project=sources.project)
            # The pinned Nasdaq classifier uses NDX and its Judge publication uses NQ1!.
            delta_instrument = 'NDX' if asset == 'ndx' else instrument
            if (tuple(delta[key] for key in ('instrument', 'channel', 'channel_id')) != (delta_instrument, name, scope[2])
                    or clock(delta['scope']['start_utc']) != covered_to
                    or clock(delta['scope']['end_exclusive_utc']) != start
                    or {row['source_id'] for row in rows}.intersection(row['source_id'] for row in additions)):
                raise ValueError('Judge Background extension differs from the missing window')
            covered_to = start
            rows.extend(additions)
            ref_at = max(clock(ref_at), clock(delta['available_at_utc'])) if ref_at else clock(delta['available_at_utc'])
            ref_at = ref_at.isoformat()
        if clock(desc['scope']['start_utc']) > begin or covered_to < start:
            raise EvidencePending(f'{name} {instrument} Judge Background context must cover [{begin.isoformat()}, {start.isoformat()}); saved through {covered_to.isoformat()}')
        subset = [dict(row, source=name) for row in rows if row['decision'] in ('include', 'uncertain')
                  and begin <= clock(row['publication_time']) < start]
        stamps = [clock(row['selection_available_at_utc']) for row in subset]
        if ref_at:
            stamps.append(clock(ref_at))
        if stamps and max(stamps) > at:
            raise EvidencePending('Judge Background context is not yet available')
        outputs.extend(subset)
        proofs.append(dict(reference, channel=name, start_utc=begin.isoformat(), end_exclusive_utc=start.isoformat(),
                           inventory_sha256=digest(subset), available_at_utc=max(stamps).isoformat() if stamps else None))
        if delta_ref:
            proofs[-1]['extension'] = delta_ref
    return sorted(outputs, key=lambda row: (clock(row['publication_time']), row['source_id'])), proofs


def judge_plan(sources, request, pin, world, raw, start, end, windows, at, *, background_refs=None):
    from . import message_matching_v2, message_matching_v3, search_normalization
    from worldview_judge.btc_weekly_context_v1_1 import dated_observation
    from worldview_judge.si_all_template_v1 import CARDS, public_fields
    from worldview_judge.si_weekly_context_v1 import dated_observation as si_observation
    from worldview_judge.si_unattended_pilot_v1 import MARKER

    asset, instrument, channel, _, _ = ASSETS[request['series']]
    _, selected, resources = workflow(sources.project, asset, 'worldview_judging', pin)
    if clock(world['evidence_end_exclusive_utc']) > start:
        raise EvidencePending('The prospective Judge worldview must cover the whole headline week')
    context, context_proofs = judge_context(sources, request, resources, world, start, at,
                                           background_refs=background_refs)
    prompt_key = {'oil': 'oil_judge_prompt', 'ndx': 'nq_judge_prompt', 'si': 'si_judge_prompt'}[asset]
    prompt = (sources.project / resources[prompt_key]['path']).read_text(encoding='utf-8').strip()
    topics = raw['result']['topics']
    cards = CARDS if asset == 'si' else ('name', 'scope', 'mechanism', 'observed_strength')
    reference = dict(instrument=instrument, topics=[public_fields({k: t[k] for k in cards if k in t}) for t in topics])
    names = [topic['name'] for topic in reference['topics']]
    if len(names) != len(set(names)):
        raise ValueError('Ambiguous weekly Judge topic names')
    marker = {'oil': 'OIL WORLDVIEW', 'ndx': 'NQ WORLDVIEW', 'si': MARKER}[asset]
    background_marker = 'HISTORICAL BACKGROUND (chronological JSON lines)' if asset == 'si' else 'DATED BACKGROUND'
    observation = si_observation if asset == 'si' else dated_observation
    week = dict(week_start_utc=start.isoformat(), week_end_utc=end.isoformat(),
                week_end_exclusive_utc=end.isoformat(), worldview_id=world['worldview_id'],
                worldview_sha256=world['worldview_sha256'], worldview_available_at_utc=world['available_at_utc'],
                worldview_cutoff_exclusive_utc=world['evidence_end_exclusive_utc'],
                background_start_utc=world['evidence_end_exclusive_utc'], background_end_exclusive_utc=start.isoformat())
    prefix = (f'{prompt}\n\n{marker}\n' + json.dumps(reference, ensure_ascii=False, separators=(',', ':'))
              + f'\n\n{background_marker}\n' + ''.join(observation(row) for row in context))
    if asset == 'si':
        prefix += '\nCONTEXT WINDOWS\n' + json.dumps(dict(timezone='Europe/Istanbul',
            **{key: week[key] for key in ('background_start_utc', 'background_end_exclusive_utc',
                                         'week_start_utc', 'week_end_exclusive_utc')})) + '\n'
    matcher = message_matching_v3 if asset == 'si' else message_matching_v2
    normalizer = selected['asset_settings'].get('normalizer_id') or search_normalization.manifest()['normalizer_id']
    direct = raw['retrieval_config']['direct_asset_retrieval']['keyword_rules']
    rules = matcher.compile_rules(topics + [dict(id='weekly_direct_asset', keyword_rules=direct)], normalizer_id=normalizer)
    overlay = None
    if asset == 'oil':
        from worldview_create.background_publication import checked_bytes
        overlay = json.loads(checked_bytes(sources.project, OIL_OVERLAY, 'Oil Judge overlay'))
    rows, source_proofs = [], []
    for name in CHANNELS[channel]:
        for low, high in windows[name]:
            profile = sources.settings.for_channel(name)
            # The published Oil and NQ Judge cohorts are explicitly conservative v3.
            if asset == 'si':
                reader = message_reader_v4
            else:
                from . import message_reader as reader
            loaded = reader.load_messages(profile.database_path, channel_id=profile.channel_id, source_name=name,
                                          start=low.isoformat(), end_exclusive=high.isoformat(), normalizer_id=normalizer)
            source_proofs.append(dict(channel=name, start_utc=low.isoformat(), end_exclusive_utc=high.isoformat(),
                                      sha256=digest(loaded), provenance=loaded['provenance']))
            for row in loaded['messages']:
                routes = matcher.hits(row, rules)
                if not routes:
                    continue
                overlay_routes = matcher.hits(row, overlay) if overlay else []
                if overlay and 'weekly_direct_asset' not in routes and not overlay_routes:
                    continue
                sid = int(str(row['source_id']).rsplit(':', 1)[-1])
                channel_id = CHANNELS[channel].index(name)
                rows.append(dict(source_id=sid * 2 + channel_id if asset == 'si' else sid,
                    text=row['text'], metadata=dict(origin_source_id=sid, publication_time=row['publication_time'],
                        channel=name, source=name, channel_id=channel_id, judge_week='weekly',
                        worldview_id=world['worldview_id'], worldview_sha256=world['worldview_sha256'],
                        source_text_sha256=row['source_text_sha256'], normalized_text=row['normalized_text'],
                        normalizer_id=row['normalizer_id'],
                        routes=routes, overlay_routes=overlay_routes)))
    rows.sort(key=lambda row: (clock(row['metadata']['publication_time']), row['source_id']))
    if len({r['source_id'] for r in rows}) != len(rows):
        raise ValueError('Duplicate weekly Judge source IDs')
    return dict(rows=rows, week=week, prefix=prefix, topics=names, start_utc=start.isoformat(),
                end_exclusive_utc=end.isoformat(), worldview=world, workflow_sha256=pin,
                configuration_version=request['policy']['configuration_version'], source_proofs=source_proofs,
                context_proofs=context_proofs, rules=rules, rules_sha256=digest(rules),
                overlay=dict(OIL_OVERLAY, compiled_rules=overlay) if overlay else None,
                windows={name: [(a.isoformat(), b.isoformat()) for a, b in portions]
                         for name, portions in windows.items()})


def native_judge_plan(sources, request, pin, world, start, end, windows, at, *, background_baseline=None,
                      background_refs=None):
    """Supply originals to the selected BTC or MOEX runner's own preparation."""
    from worldview_create.background_publication import read_metadata
    from worldview_judge.btc_weekly_context_v1_1 import bounds, week_start
    from . import message_reader

    asset, instrument, source, _, _ = ASSETS[request['series']]
    _, selected, resources = workflow(sources.project, asset, 'worldview_judging', pin,
                                      background_baseline=background_baseline)
    asset_settings = selected['asset_settings']
    if world['worldview_sha256'] != asset_settings['prepared_prefix_worldview_sha256']:
        raise VersionDecision('The selected native Judge prefix binds another worldview')
    source_profile = resources[asset_settings['message_source_resource']]
    profile = json.loads((sources.project / source_profile['path']).read_bytes())
    profiles = {row['source']: row for row in profile['sources']} if asset == 'mx' else {source: profile}
    context_start, context_end, _ = bounds(week_start(start.isoformat()))
    if asset == 'mx':
        context_start = clock(world['evidence_end_exclusive_utc'])
    context = []
    active_identity = workflow_identity(selected, resources)
    local = False
    for channel, spec in profiles.items():
        key = spec['background_resource'] if asset == 'mx' else asset_settings['background_v4_resource']
        binding = resources[key]
        if background_refs is not None:
            from .weekly_wind_background_v1 import available as background_available, snapshot

            replacement = {field: background_refs[channel][field] for field in ('path', 'sha256')}
            local = local or any(binding[field] != replacement[field] for field in replacement)
            binding = resources[key] = dict(binding, **replacement)
            descriptor, _, _ = snapshot(binding, project=sources.project)
            available = background_available(descriptor)
        else:
            descriptor, _ = read_metadata(binding, project=sources.project)
            available = clock(descriptor['published_at_utc'])
        if (descriptor['instrument'], descriptor['channel'], descriptor['channel_id']) != (
                instrument, channel, spec['channel_id']):
            raise ValueError('Native Judge Background belongs to another instrument or channel')
        covered_to = clock(descriptor.get('observed_through_exclusive_utc', descriptor['scope']['end_exclusive_utc']))
        if clock(descriptor['scope']['start_utc']) > context_start or covered_to < context_end:
            raise EvidencePending(f'{channel} {instrument} Judge Background must cover through '
                                  f'{context_end.isoformat()}; pinned source reaches {covered_to.isoformat()}')
        if available > at:
            raise EvidencePending(f'{channel} {instrument} Judge Background is not yet available')
        context.append(dict(channel=channel, sha256=binding['sha256'], start_utc=context_start.isoformat(),
                            end_exclusive_utc=context_end.isoformat(), available_at_utc=available.isoformat()))
    rows, proofs = [], []
    for channel, ranges in windows.items():
        spec = profiles[channel]
        for low, high in ranges:
            loaded = message_reader.load_messages(sources.project / spec['archive_path'],
                channel_id=spec['channel_id'], source_name=channel, start=low.isoformat(),
                end_exclusive=high.isoformat(), normalized=False)
            proofs.append(dict(channel=channel, start_utc=low.isoformat(), end_exclusive_utc=high.isoformat(),
                               sha256=digest(loaded), provenance=loaded['provenance']))
            for row in loaded['messages']:
                original = int(str(row['source_id']).rsplit(':', 1)[-1])
                channel_id = spec.get('wire_channel_id', 0)
                rows.append(dict(source_id=2 * original + channel_id if asset == 'mx' else original,
                                 origin_source_id=original, channel=channel, source=channel, channel_id=channel_id,
                                 publication_time=row['publication_time'], text=row['text']))
    rows.sort(key=lambda row: (clock(row['publication_time']), row['source_id']))
    if len({r['source_id'] for r in rows}) != len(rows):
        raise ValueError('Duplicate native weekly Judge source IDs')
    week = dict(worldview_id=world['worldview_id'], worldview_sha256=world['worldview_sha256'],
                worldview_version=world['construction_version'],
                worldview_cutoff_exclusive_utc=world['evidence_end_exclusive_utc'])
    return dict(native=True, rows=rows, week=week, start_utc=start.isoformat(), end_exclusive_utc=end.isoformat(),
                worldview=world, workflow_sha256=workflow_identity(selected, resources),
                configuration_version=request['policy']['configuration_version'],
                source_proofs=proofs, context_proofs=context, active_workflow_sha256=active_identity,
                local_background=background_refs if local else None,
                windows={name: [(a.isoformat(), b.isoformat()) for a, b in portions]
                         for name, portions in windows.items()})

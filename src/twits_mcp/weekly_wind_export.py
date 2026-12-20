"""Finite, read-only preparation of immutable weekly Wind Gate packets."""

import argparse
import calendar
from datetime import date, datetime, time, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

from . import worldview_store
from .weekly_wind_sources import EvidencePending, WeeklySources, clock, digest, segment_window


EXPORT_ROOT = 'research/windgate_weekly_exports/v1'
WEEK = timedelta(days=7)
ASSETS = {
    'gold-v23': ('gold', 'GC1!', 'marketfeed', 'v4', 'worldview-keywords-and-background'),
    'btc-v8': ('btc', 'BTCUSD', 'marketfeed', 'v4', 'high'),
    'btc-worldv71-v1': ('btc', 'BTCUSD', 'marketfeed', 'v4', 'high'),
    'mx-bgh-v2': ('mx', 'MX1!', 'all', 'v4', 'high'),
    'mx-judge14-v1': ('mx', 'MX1!', 'all', 'v4', 'high'),
    'brent-sol-v1': ('oil', 'BRN1!', 'marketfeed', 'v1', 'high'),
    'nasdaq-sol-v1': ('ndx', 'NQ1!', 'marketfeed', 'v1', 'high'),
    'usdrub-sol-hm-v1': ('si', 'USDRUB', 'all', 'v4', 'high-and-medium'),
}
BASE_JUDGE = ('direction', 'reason', 'strength', 'topics')
BTC_JUDGE = BASE_JUDGE + ('dataset_id', 'kind', 'status', 'worldview_cutoff_exclusive_utc', 'worldview_id', 'worldview_sha256')
MX_JUDGE = BASE_JUDGE + ('judge_version', 'kind', 'status')
FORWARD_NATIVE = frozenset({'btc-worldv71-v1', 'mx-judge14-v1'})
BTC_WEEKLY = frozenset({'btc-v8', 'btc-worldv71-v1'})
MX_WEEKLY = frozenset({'mx-bgh-v2', 'mx-judge14-v1'})
ROLLING = BTC_WEEKLY | MX_WEEKLY | {'gold-v23'}


def previous_quarter(end):
    year, month = divmod(end.year * 12 + end.month - 4, 12)
    month += 1
    return end.replace(year=year, month=month, day=min(end.day, calendar.monthrange(year, month)[1]))


def binding(request):
    if request.get('schema') != 'windgate-weekly-export-request-v1':
        raise ValueError('Unsupported weekly export request')
    series = request['series']
    if series not in ASSETS or not re.fullmatch(r'[0-9a-f]{64}', request['recipe_sha256']):
        raise ValueError('Unknown weekly recipe or missing wire template hash')
    asset, instrument, channel, version, recent = ASSETS[series]
    source = request['policy']
    if (source['asset'], source['recent'], source['background_version']) != (asset, recent, version):
        raise ValueError('Weekly export policy differs from its series')
    if digest(source) != request['source_policy_sha256']:
        raise ValueError('Weekly export source policy hash differs')
    week = date.fromisoformat(request['week'])
    local = datetime.fromisoformat(request['local_cutoff'])
    cutoff = clock(request['cutoff_utc'])
    gate_asset = 'usdrub' if asset == 'si' else asset
    if (week.weekday() != 0 or week.isoformat() != request['week'] or local.date() != week or local.time() != time.min
            or clock(request['local_cutoff']) != cutoff or request['asset'] != gate_asset):
        raise ValueError('Asset, Monday week and local/UTC cutoff must match')
    evidence_cutoff(request, cutoff)
    return instrument, channel, cutoff


def evidence_cutoff(request, cutoff):
    if 'evidence_cutoff_utc' not in request:
        return cutoff
    preview = request['evidence_cutoff_utc']
    if not isinstance(preview, str):
        raise ValueError('Preview requests require an explicit earlier evidence cutoff')
    end = clock(preview)
    if not cutoff - WEEK < end < cutoff:
        raise ValueError('Preview evidence cutoff must be within the week before the Monday cutoff')
    return end


def original(row, series, *, judged=False):
    if judged:
        identity = row['source_id']
        published = clock(row['publication_time']).isoformat()
        text = row['text']
    else:
        identity = int(str(row['source_id'] if 'source_id' in row else row['id']).rsplit(':', 1)[-1])
        published = clock(row.get('ts') or row['publication_time']).isoformat()
        text = row.get('raw_text') or row['text']
    if type(identity) is not int or identity <= 0 or not isinstance(text, str) or not text.strip():
        raise ValueError('Weekly packet requires a positive original ID and saved original text')
    if series in BTC_WEEKLY:
        published = published.replace('+00:00', 'Z')
    result = dict(source_id=identity, published_at_utc=published, text=text)
    if series == 'gold-v23':
        wire = dict(result)
    else:
        wire = dict(id=identity, ts=published, text=text)
        if series not in BTC_WEEKLY:
            wire['channel'] = row['channel']
        if judged:
            selection = (BTC_JUDGE if series in BTC_WEEKLY else MX_JUDGE if series in MX_WEEKLY
                         else BASE_JUDGE + ('worldview_id',) if series == 'usdrub-sol-hm-v1' else None)
            if selection:
                wire['judge'] = {key: row[key] for key in selection}
            else:
                wire['judge'] = {key: value for key, value in row.items()
                                 if key not in ('source_id', 'publication_time', 'channel', 'text')}
            if series in MX_WEEKLY:
                wire['judge']['worldview_segment'] = row['segment_id']
        elif series == 'usdrub-sol-hm-v1':
            wire['background'] = {key: row.get(key) for key in ('evidence_type', 'benchmark_scope', 'evidence_status', 'reason')}
    return dict(result, wire=wire)


def ordered(rows):
    result = {}
    for row in rows:
        identity = row['source_id']
        if identity in result and row != result[identity]:
            raise ValueError('Conflicting original article identity across weekly evidence')
        result[identity] = row
    return sorted(result.values(), key=lambda row: (clock(row['published_at_utc']), row['source_id']))


def wire_metadata(series, cutoff, history_start, history_end, recent_start, recent_proof, dataset, at, background_count,
                  grading_worldviews):
    end = (cutoff + WEEK).isoformat()
    current = cutoff.isoformat()
    start = history_start.isoformat()
    history = history_end.isoformat()
    news = recent_start.isoformat()
    retrospective = at >= cutoff + WEEK
    if series == 'usdrub-sol-hm-v1':
        return {'clocks': dict(background_cutoff=history, background_start=start, decision_cutoff=current,
                               forecast_end=end, recent_start=news, retrospective=retrospective)}
    if series in ('brent-sol-v1', 'nasdaq-sol-v1'):
        method = ('MCP v1 heuristic originals; broad MarketClaw digests excluded' if series == 'brent-sol-v1'
                  else 'MarketFeed v1 heuristic; attribution is not verified causality')
        return {'clocks': dict(history_start=start, history_end_exclusive=history, news_start=news,
            decision_cutoff=current, forecast_end=end, background_method=method, retrospective=retrospective,
            intermediate_gap='No automatic news fill between historical cutoff and recent window')}
    clocks = dict(coverage='complete', history_coverage='complete', decision_cutoff_utc=current,
                  forecast_end_utc=end, history_start_utc=start, history_end_exclusive_utc=history, news_start_utc=news)
    limitations = ['The original publication clock differs from event time. Selection and availability are recorded separately.',
                   'Background and recent selections describe covered sources and can omit relevant reports.']
    result = dict(clocks=clocks, limitations=limitations)
    if series == 'gold-v23':
        limitations.append('Recent originals are the deduplicated union of saved Background and dated worldview keyword matches.')
    if series in BTC_WEEKLY:
        statuses = recent_proof['source_status_counts']
        clocks.update(historical_background_messages=background_count, judge_dataset_id=recent_proof['dataset_id'],
                      recent_held_excluded=statuses.get('held', 0), recent_pending_excluded=statuses.get('technical_pending', 0),
                      recent_high_messages=recent_proof['selected_count'], recent_policy_exclusions=statuses.get('excluded', 0),
                      selection_scope='published_btc_background_history_plus_recent_judged_high')
    if series in MX_WEEKLY:
        clocks.update(news_end_exclusive_utc=current, coverage_scope='Complete published selected-corpus window, not complete upstream news')
        result['dataset_provenance'] = dict(application=dataset['application'], dataset_id=recent_proof['dataset_id'],
            manifest_sha256=recent_proof['sha256'], messages_sha256=dataset['messages_sha256'],
            source_access='Owner verified immutable Judge publication', upstream_model=dataset['model'],
            upstream_effort=dataset['reasoning'])
        result['grading_worldviews'] = grading_worldviews
    return result


def bound_judge_worldview(series, segments, cutoff):
    if series in MX_WEEKLY:
        before = [s for s in segments if clock(s['worldview_cutoff_exclusive_utc']) < cutoff]
        if not before:
            raise EvidencePending('The MOEX Judge lineage has no worldview before the weekly cutoff.')
        latest = max(clock(s['worldview_cutoff_exclusive_utc']) for s in before)
        eligible = [s for s in before if clock(s['worldview_cutoff_exclusive_utc']) == latest]
    else:
        eligible = [s for s in segments if segment_window(s)[0] < cutoff <= segment_window(s)[1]]
    if len(eligible) != 1:
        raise EvidencePending('The Judge lineage needs a unique worldview at the weekly boundary.')
    return eligible[0]


def mx_grading_worldviews(rows, segments):
    keys = ('worldview_id', 'worldview_sha256', 'worldview_version', 'worldview_cutoff_exclusive_utc')
    by_id = {s['segment_id']: s for s in segments}
    references = {}
    for row in rows:
        identity = row['segment_id']
        segment = by_id[identity]
        if row['worldview_id'] != segment['worldview_id'] or row['worldview_sha256'] != segment['worldview_sha256']:
            raise ValueError('MOEX headline grading worldview differs from its bound segment')
        references[identity] = {key: segment[key] for key in keys}
    return references


def prepare(request, sources, *, at):
    instrument, channel, cutoff = binding(request)
    evidence_end = evidence_cutoff(request, cutoff)
    if evidence_end > at:
        raise EvidencePending('The weekly evidence cutoff has not passed.')
    series, policy = request['series'], request['policy']
    recent_start = cutoff - WEEK
    dataset, source_rows, recent_proof = None, [], None
    if series != 'gold-v23':
        source_rows, recent_proof, dataset = sources.recent_judged(policy, recent_start, evidence_end, at)
    segment = (bound_judge_worldview(series, dataset['segments'], evidence_end)
               if series in ('mx-bgh-v2', 'usdrub-sol-hm-v1') else None)
    world, raw_world = sources.worldview(policy, evidence_end, bound=segment['worldview_id'] if segment else None)
    world_cutoff = clock(world['evidence_end_exclusive_utc'])
    if segment and (world['worldview_id'] != segment['worldview_id']
                    or world['worldview_sha256'] != segment['worldview_sha256']
                    or world_cutoff != clock(segment['worldview_cutoff_exclusive_utc'])):
        raise ValueError('Weekly worldview differs from its bound Judge segment')
    if world_cutoff >= evidence_end or clock(world['available_at_utc']) >= evidence_end:
        raise ValueError('Selected worldview is outside the weekly evidence and availability boundary')
    rolling = series in ROLLING
    history_start = (previous_quarter(datetime.fromisoformat(request['local_cutoff'])).astimezone(timezone.utc)
                     if rolling else previous_quarter(world_cutoff))
    history_end = recent_start if rolling else world_cutoff
    background_end = evidence_end if series == 'gold-v23' else history_end
    rows, background_proof = sources.background(instrument, channel, policy['background_version'],
                                                history_start, background_end, at)
    background = [original(row, series) for row in rows]
    if any(not history_start <= clock(row['published_at_utc']) < background_end for row in background):
        raise ValueError('Weekly Background contains out-of-window originals')
    if series == 'gold-v23':
        background_proof['selection_eligibility'] = sources.verify_gold_background(rows, history_start, evidence_end)
        matched, recent_proof = sources.gold_originals(recent_start, evidence_end, at, raw_world)
        recent = [original(row, series) for row in matched]
        recent.extend(row for row in background if clock(row['published_at_utc']) >= recent_start)
        background = [row for row in background if clock(row['published_at_utc']) < recent_start]
        recent_proof['recent_background_sha256'] = background_proof['sha256']
    else:
        recent = [original(row, series, judged=True) for row in source_rows]
        if series in ('brent-sol-v1', 'nasdaq-sol-v1'):
            recent_ids = {row['source_id'] for row in recent}
            background = [row for row in background if row['source_id'] not in recent_ids]
    if any(not recent_start <= clock(row['published_at_utc']) < evidence_end for row in recent):
        raise ValueError('Weekly recent block contains out-of-window originals')
    grading_worldviews = mx_grading_worldviews(source_rows, dataset['segments']) if series in MX_WEEKLY else None
    metadata = wire_metadata(series, cutoff, history_start, history_end, recent_start, recent_proof, dataset,
                             at, len(background), grading_worldviews)
    if not recent_proof['complete']:
        metadata['clocks']['headline_judgment_coverage'] = 'partial'
        if 'coverage' in metadata['clocks']:
            metadata['clocks']['coverage'] = 'partial'
        if 'coverage_scope' in metadata['clocks']:
            metadata['clocks']['coverage_scope'] = 'Selected-corpus window with unresolved headline judgments'
    packet = dict(schema='windgate-weekly-packet-v1', asset=request['asset'], week=request['week'],
        cutoff_utc=request['cutoff_utc'], prepared_at_utc=at.isoformat(), recipe_sha256=request['recipe_sha256'],
        source_policy_sha256=request['source_policy_sha256'],
        worldview=worldview_store.without_keywords(raw_world.get('result', raw_world)),
        background=ordered(background), recent=ordered(recent),
        wire_metadata=metadata,
        proofs=dict(worldview=dict(complete=True, sha256=world['worldview_sha256'], available_at_utc=world['available_at_utc'],
                                   worldview_id=world['worldview_id'], cutoff_exclusive_utc=world['evidence_end_exclusive_utc']),
                    background=background_proof, recent=recent_proof))
    if evidence_end < cutoff:
        packet['evidence_cutoff_utc'] = request['evidence_cutoff_utc']
        clocks = metadata['clocks']
        clocks.update(provisional=True, evidence_end_exclusive_utc=evidence_end.isoformat())
        if 'news_end_exclusive_utc' in clocks:
            clocks['news_end_exclusive_utc'] = evidence_end.isoformat()
        metadata.setdefault('limitations', []).append(
            'The recent source window is partial. Evidence after the stated preview cutoff is unavailable here.')
    return packet


def export(request, sources, root, *, at, completed_at=None):
    binding(request)
    target = packet_path(root, request)
    if not target.is_file():
        packet = prepare(request, sources, at=at)
        if not packet['proofs']['recent']['complete']:
            raise EvidencePending('The standard weekly export requires complete headline judging')
        if completed_at is not None:
            observed = completed_at().isoformat()
            packet['prepared_at_utc'] = observed
            if request['policy']['background_version'] == 'v1':
                packet['proofs']['background']['available_at_utc'] = observed
            if request['series'] == 'gold-v23':
                packet['proofs']['recent']['available_at_utc'] = observed
        seal_packet(target, packet)
    saved = read_packet(target, request)
    return dict(status='exported', packet_sha256=saved['sha256'], series=request['series'], week=request['week'],
                new_model_calls=0, telegram_fetches=0)


def packet_path(root, request):
    root = Path(root).resolve()
    if request.get('evidence_cutoff_utc'):
        root = root / 'previews' / digest(request)
    target = (root / request['series'] / (request['week'] + '.json')).resolve()
    if not target.is_relative_to(root):
        raise ValueError('Weekly packet path escapes its declared storage root')
    return target


def seal_packet(target, packet):
    envelope = dict(packet=packet, sha256=digest(packet))
    target.parent.mkdir(parents=True, exist_ok=True)
    scratch = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', dir=target.parent, delete=False) as stream:
            scratch = Path(stream.name)
            json.dump(envelope, stream, ensure_ascii=False, sort_keys=True, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(scratch, target)
        except FileExistsError:
            pass
    finally:
        if scratch is not None:
            scratch.unlink()


def read_packet(target, request):
    saved = json.loads(target.read_text(encoding='utf-8'))
    packet = saved['packet']
    keys = ('asset', 'week', 'cutoff_utc', 'recipe_sha256', 'source_policy_sha256', 'evidence_cutoff_utc')
    if saved['sha256'] != digest(packet) or any(packet.get(key) != request.get(key) for key in keys):
        raise ValueError('Saved weekly packet binds a different or corrupted request')
    return saved


def main():
    from .config import load_settings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', required=True, help='Request JSON path or - for stdin')
    parser.add_argument('--dry-run', action='store_true', help='Check preparation without creating a packet')
    args = parser.parse_args()
    request = json.load(sys.stdin) if args.request == '-' else json.loads(Path(args.request).read_bytes())
    settings = load_settings(Path(__file__).resolve().parents[2] / 'config.yaml')
    sources = WeeklySources(settings)
    now = lambda: datetime.now(timezone.utc)
    try:
        if args.dry_run:
            packet = prepare(request, sources, at=now())
            result = dict(status='ready_to_export', series=request['series'], week=request['week'],
                          proofs=packet['proofs'], new_model_calls=0, telegram_fetches=0)
        else:
            result = export(request, sources, settings.project_root / EXPORT_ROOT, at=now(), completed_at=now)
    except EvidencePending as exc:
        result = dict(status='waiting_evidence', detail=str(exc), new_model_calls=0, telegram_fetches=0)
    print(json.dumps(result, ensure_ascii=True))

if __name__ == '__main__':
    main()

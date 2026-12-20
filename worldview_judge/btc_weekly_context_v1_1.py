"""BTC decision weeks in Istanbul, with three-month historical Background."""
import calendar
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from .weekly_context_v1 import instant, observation, prefix_path

# The BTC archive and this workflow cover 2023 onward, when Istanbul is UTC+03.
ZONE = timezone(timedelta(hours=3), 'Europe/Istanbul')
VERSION = 'btc-weekly-context-v1.1'


def week_start(value):
    local = instant(value).astimezone(ZONE)
    if local.year < 2023:
        raise ValueError('BTC weekly context supports archive dates from 2023')
    monday = local.date() - timedelta(days=local.weekday())
    return (monday + timedelta(days=7)).isoformat()


def bounds(week):
    local = datetime.fromisoformat(week).replace(tzinfo=ZONE)
    if local.year < 2023 or local.weekday() != 0:
        raise ValueError('BTC decision week must start on Monday')
    month = local.year * 12 + local.month - 1 - 3
    year, month = divmod(month, 12)
    month += 1
    oldest = local.replace(year=year, month=month,
                           day=min(local.day, calendar.monthrange(year, month)[1]))
    end = local - timedelta(days=7)
    return oldest.astimezone(timezone.utc), end.astimezone(timezone.utc), local.astimezone(timezone.utc)


def dated_observation(row):
    record = json.loads(observation(row))
    record['date'] = instant(row['publication_time']).date().isoformat()
    return json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n'


def build_prefixes(run, base, sources, publication_times, cutoff, descriptor, observations):
    source_weeks = {str(r['source_id']): week_start(publication_times[r['source_id']]) for r in sources}
    folder = Path(run) / 'inputs/weekly_prefixes'
    folder.mkdir(parents=True)
    coverage_start = instant(descriptor['scope']['start_utc'])
    coverage_end = instant(descriptor.get('observed_through_exclusive_utc', descriptor['scope']['end_exclusive_utc']))
    observations = sorted(observations, key=lambda row: (instant(row['publication_time']), str(row['source_id'])))
    weeks = {}
    for week in sorted(set(source_weeks.values())):
        start, end, decision = bounds(week)
        selected = [r for r in observations if start <= instant(r['publication_time']) < end]
        if coverage_start > start or coverage_end < end:
            raise ValueError('BTC historical Background coverage is incomplete')
        dates = {'decision_week': week, 'timezone': 'Europe/Istanbul',
                 'worldview_cutoff_exclusive_utc': cutoff,
                 'background_start_utc': start.isoformat(), 'background_end_exclusive_utc': end.isoformat(),
                 'recent_start_utc': end.isoformat(), 'decision_cutoff_exclusive_utc': decision.isoformat()}
        path = folder / (week + '.txt')
        path.write_text(base.rstrip() + '\n\nCONTEXT WINDOWS\n' + json.dumps(dates) +
                        '\n\nHISTORICAL BACKGROUND (chronological JSON lines)\n' +
                        ''.join(dated_observation(r) for r in selected), encoding='utf-8')
        weeks[week] = dict(prefix=path.relative_to(run).as_posix(), observation_count=len(selected),
                           uncovered_intervals=[], **dates)
    return dict(version=VERSION, source_weeks=source_weeks, weeks=weeks,
                worldview_cutoff_exclusive_utc=cutoff)

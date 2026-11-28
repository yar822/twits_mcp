"""Build deterministic, retrospective weekly judge prefixes from sealed Background."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re


def instant(value):
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def week_start(value):
    stamp = instant(value)
    return (stamp - timedelta(days=stamp.weekday())).date().isoformat()


def observation(row):
    # The published reason is already a concise evidence summary.
    reason = re.sub(r'https?://[^\s<>]+', '', row['reason'])
    reason = ' '.join(reason.split())
    if not reason:
        raise ValueError('Background observation has no usable summary')
    return json.dumps({'status': row['decision'], 'observation': reason}, ensure_ascii=False,
                      separators=(',', ':')) + '\n'


def build_prefixes(run, base, sources, publication_times, cutoff, descriptor, observations):
    source_weeks = {}
    for row in sources:
        source_id = row['source_id']
        source_weeks[str(source_id)] = week_start(publication_times[source_id])
    earliest = instant(cutoff)
    observations = sorted((row for row in observations if earliest <= instant(row['publication_time'])), key=lambda row: (
        instant(row['publication_time']), int(row['source_id'].rsplit(':', 1)[1])))
    coverage_start = instant(descriptor['scope']['start_utc'])
    coverage_end = instant(descriptor['scope']['end_exclusive_utc'])
    folder = Path(run)/'inputs/weekly_prefixes'
    folder.mkdir(parents=True)
    base = base.rstrip() + '\n\nDATED BACKGROUND OBSERVATIONS (chronological JSON lines):\n'
    lines = [observation(row) for row in observations]
    weeks = {}
    count = 0
    for week in sorted(set(source_weeks.values())):
        end = instant(week + 'T00:00:00Z')
        while count < len(observations) and instant(observations[count]['publication_time']) < end:
            count += 1
        path = folder/f'{week}.txt'
        path.write_bytes((base + ''.join(lines[:count])).encode('utf8'))
        gaps = [(earliest, min(end, coverage_start)), (max(earliest, coverage_end), end)]
        weeks[week] = dict(prefix=path.relative_to(run).as_posix(), observation_count=count,
                           uncovered_intervals=[
                               {'start': start.isoformat(), 'end_exclusive': stop.isoformat()}
                               for start, stop in gaps if start < stop])
    return dict(source_weeks=source_weeks, weeks=weeks)


def prefix_path(run, protocol, ids):
    weekly = protocol['weekly_context']
    weeks = {weekly['source_weeks'][str(source_id)] for source_id in ids}
    if len(weeks) != 1:
        raise ValueError('A judge request must bind exactly one headline week')
    return Path(run)/weekly['weeks'][weeks.pop()]['prefix']

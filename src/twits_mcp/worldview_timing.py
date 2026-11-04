"""UTC evidence boundaries and finite weekly/monthly worldview refresh plans."""
from calendar import monthrange
from datetime import datetime, timedelta, timezone


def instant(value):
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('Worldview timestamps require an explicit timezone')
    return stamp.astimezone(timezone.utc)


def utc(value):
    return instant(value).isoformat().replace('+00:00', 'Z')


def check_cutoff(evidence_end, judge_start, *, available_at=None,
                 mode='retrospective', test_override=False):
    """A later construction date never permits evidence from the judged period."""
    if mode not in ('retrospective', 'as_available'):
        raise ValueError('Use retrospective or as_available timing')
    clean = instant(evidence_end) <= instant(judge_start)
    available = available_at is not None and instant(available_at) <= instant(judge_start)
    failures = []
    if not clean:
        failures.append('Worldview evidence cutoff overlaps the judgment period')
    if mode == 'as_available' and not available:
        failures.append('Worldview was not available before judgment began')
    if failures and not test_override:
        raise ValueError('; '.join(failures))
    return {'mode': mode, 'evidence_end_exclusive_utc': utc(evidence_end),
            'judge_start_utc': utc(judge_start), 'available_at_utc': utc(available_at) if available_at else None,
            'cutoff_check': 'passed' if clean else 'failed',
            'availability_check': 'passed' if available else 'not_available',
            'test_override': bool(test_override), 'failures': failures,
            'strict_historical_isolation': clean and available and not test_override}


def refresh_windows(start, end, *, refresh='weekly', history_months=6):
    """Plan only. Weekly boundaries are Monday 00:00 UTC; monthly are day one."""
    left, finish = instant(start), instant(end)
    if left >= finish or type(history_months) is not int or not 1 <= history_months <= 12:
        raise ValueError('Use a nonempty period and 1–12 history months')
    if refresh not in ('weekly', 'monthly'):
        raise ValueError('Refresh must be weekly or monthly')
    windows = []
    while left < finish:
        boundary = left.replace(hour=0, minute=0, second=0, microsecond=0)
        if refresh == 'weekly':
            boundary -= timedelta(days=boundary.weekday())
            following = boundary + timedelta(days=7)
        else:
            boundary = boundary.replace(day=1)
            following = boundary.replace(year=boundary.year + (boundary.month == 12), month=boundary.month % 12 + 1)
        number = boundary.year * 12 + boundary.month - 1 - history_months
        year, month = divmod(number, 12)
        history = boundary.replace(year=year, month=month + 1,
                                   day=min(boundary.day, monthrange(year, month + 1)[1]))
        stop = min(following, finish)
        windows.append({'start_utc': utc(left.isoformat()), 'end_exclusive_utc': utc(stop.isoformat()),
                        'evidence_start_utc': utc(history.isoformat()),
                        'evidence_end_exclusive_utc': utc(boundary.isoformat())})
        left = stop
    return windows


def bind_windows(windows, artifacts, *, mode='retrospective'):
    """Bind available snapshots without constructing any or hiding missing refreshes."""
    result = []
    for window in windows:
        cutoff = instant(window['evidence_end_exclusive_utc'])
        eligible = [a for a in artifacts if instant(a['evidence_end_exclusive_utc']) <= cutoff
                    and (mode != 'as_available' or (a.get('available_at_utc')
                         and instant(a['available_at_utc']) <= instant(window['start_utc'])))]
        if not eligible:
            result.append({**window, 'status': 'missing', 'worldview_id': None})
            continue
        # Never silently pick one of two methodology versions with the same cutoff.
        latest = max(instant(a['evidence_end_exclusive_utc']) for a in eligible)
        choices = [a for a in eligible if instant(a['evidence_end_exclusive_utc']) == latest]
        if len(choices) != 1:
            raise ValueError('Ambiguous worldviews; filter by asset and creation version first')
        chosen = choices[0]
        check = check_cutoff(chosen['evidence_end_exclusive_utc'], window['start_utc'],
                             available_at=chosen.get('available_at_utc'), mode=mode)
        result.append({**window, 'status': 'ready' if latest == cutoff else 'stale_previous',
                       'worldview_id': chosen['worldview_id'], 'worldview_sha256': chosen['worldview_sha256'],
                       'timing': check})
    return result

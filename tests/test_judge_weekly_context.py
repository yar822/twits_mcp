import json

import pytest

from worldview_judge import unattended_v21 as judge
from worldview_judge.weekly_context_v1 import build_prefixes, prefix_path, week_start


def test_weekly_prefix_has_exclusive_week_boundary_and_append_only_context(tmp_path):
    sources = [{'source_id': 1}, {'source_id': 2}, {'source_id': 3}]
    times = {1: '2026-01-04T20:00:00Z', 2: '2026-01-05T01:00:00+00:00',
             3: '2026-01-11T00:00:00Z'}
    descriptor = {'scope': {'start_utc': '2025-12-23T00:00:00Z',
                            'end_exclusive_utc': '2026-01-02T00:00:00Z'}}
    observations = [
        {'source_id': 'marketfeed:992', 'publication_time': '2026-01-04T00:00:00Z',
         'decision': 'uncertain', 'reason': 'Later observation, attribution unclear. https://t.me/marketfeed/992'},
        {'source_id': 'marketfeed:991', 'publication_time': '2025-12-29T00:00:00Z',
         'decision': 'include', 'reason': 'Observation exactly on the first week boundary.'},
        {'source_id': 'marketfeed:990', 'publication_time': '2025-12-22T00:00:00Z',
         'decision': 'include', 'reason': 'An observation at the worldview cutoff.'},
        {'source_id': 'marketfeed:989', 'publication_time': '2025-12-21T23:59:59Z',
         'decision': 'include', 'reason': 'Too early.'},
        {'source_id': 'marketfeed:993', 'publication_time': '2026-01-05T00:00:00Z',
         'decision': 'include', 'reason': 'Exactly on the second week boundary.'},
    ]
    weekly = build_prefixes(tmp_path, 'Stable instructions and worldview', sources, times,
                            '2025-12-22T00:00:00Z', descriptor, observations)
    protocol = {'weekly_context': weekly}
    first = prefix_path(tmp_path, protocol, [1]).read_bytes()
    second = prefix_path(tmp_path, protocol, [2, 3]).read_bytes()
    assert second.startswith(first)
    assert b'at the worldview cutoff' in first
    assert b'first week boundary' not in first and b'first week boundary' in second
    assert b'second week boundary' not in second and b'Too early' not in second
    assert b'"status":"uncertain"' in second
    assert b'2026-01-04' not in second and b'https://' not in second and b'992' not in second
    assert weekly['weeks']['2026-01-05']['observation_count'] == 3
    assert len(weekly['weeks']['2026-01-05']['uncovered_intervals']) == 2
    with pytest.raises(ValueError, match='exactly one headline week'):
        prefix_path(tmp_path, protocol, [1, 2])


def test_batching_groups_weeks_for_both_initial_and_correction_plans():
    stamps = ['2026-01-05T00:00:00Z', '2026-01-05T00:30:00+01:00', '2026-01-08T00:00:00Z']
    source_map = {
        sid: {'text': 'Original source text', 'metadata': json.dumps({'judge_week': week_start(stamp)})}
        for sid, stamp in enumerate(stamps, 1)
    }
    assert judge.batch_ids([1, 2, 3], source_map, 20, 50000) == [[2], [1, 3]]
    assert judge.batch_ids([1, 2, 3], source_map, 1, 50000) == [[2], [1], [3]]

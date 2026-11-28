from twits_mcp.gold_story_verify import prepare_pairs, timelines, validate_reply


def headline(source_id, day, text, strength='medium'):
    return dict(source_id=source_id, publication_time=f'2025-10-{day}T14:00:00Z',
                text=text, strength=strength, direction='unclear', status='judged',
                judge_version='test')


def verdict(pair, role):
    return dict(pair_id=pair['pair_id'], role=role, reason='Test relationship',
                earlier_quote=pair['earlier']['text'], current_quote=pair['current']['text'])


def test_review_uses_only_earlier_medium_high_and_exact_quotes():
    text = 'A market survey ranks long Gold first among crowded trades'
    earlier = headline(1, 14, text)
    current = headline(2, 20, text, 'high')
    low = headline(3, 19, text, 'low')
    same_time = headline(4, 20, text)
    _, targets, pairs = prepare_pairs([earlier, current, low, same_time], '2025-10-20', '2025-10-21')
    assert [row['source_id'] for row in targets] == [2, 4]
    assert {pair['earlier']['source_id'] for pair in pairs} == {1}
    pair = pairs[0]
    repeat = verdict(pair, 'repeat')
    assert validate_reply({'results': [repeat]}, [pair])
    assert not validate_reply({'results': [repeat, repeat]}, [pair])
    assert not validate_reply({'results': [dict(repeat, current_quote='invented')]}, [pair])


def test_current_repeat_does_not_refresh_the_material_update_clock():
    first = headline(1, 14, 'Proposed action')
    confirmed = headline(2, 15, 'Action announced')
    recap = headline(3, 20, 'Action announced', 'high')
    pairs = [dict(pair_id=1, earlier=first, current=confirmed),
             dict(pair_id=2, earlier=confirmed, current=recap),
             dict(pair_id=3, earlier=first, current=recap)]
    results = {1: verdict(pairs[0], 'confirmation'), 2: verdict(pairs[1], 'repeat'),
               3: verdict(pairs[2], 'confirmation')}
    packet, = timelines(pairs, results, [recap])
    assert packet['first_report_at'] == first['publication_time']
    assert packet['last_material_update_at'] == confirmed['publication_time']


def test_branches_merge_only_after_the_bridge_is_published():
    first = headline(1, 14, 'First report')
    other = headline(2, 16, 'Earlier separate branch')
    recap = headline(3, 20, 'Repeat on the separate branch', 'high')
    bridge = headline(4, 21, 'Later report linking the branches', 'high')
    pairs = [dict(pair_id=1, earlier=other, current=recap),
             dict(pair_id=2, earlier=first, current=bridge),
             dict(pair_id=3, earlier=recap, current=bridge)]
    results = {pair['pair_id']: verdict(pair, 'repeat') for pair in pairs}
    early, late = timelines(pairs, results, [recap, bridge])
    assert [row['source_id'] for row in early['reports']] == [2, 3]
    assert [row['source_id'] for row in late['reports']] == [1, 2, 3, 4]
    assert late['last_material_update_at'] == first['publication_time']


def test_explicitly_different_events_block_transitive_merge():
    one = headline(1, 14, 'First event')
    two = headline(2, 16, 'Different event')
    unclear = headline(3, 20, 'Headline that resembles both', 'high')
    pairs = [dict(pair_id=1, earlier=one, current=two),
             dict(pair_id=2, earlier=one, current=unclear),
             dict(pair_id=3, earlier=two, current=unclear)]
    results = {1: verdict(pairs[0], 'different_event'),
               2: verdict(pairs[1], 'repeat'), 3: verdict(pairs[2], 'repeat')}
    packet, = timelines(pairs, results, [unclear])
    assert [row['source_id'] for row in packet['reports']] == [1, 3]


def test_earlier_context_does_not_block_a_direct_repeat_link():
    context = headline(1, 14, 'General threat')
    announcement = headline(2, 16, 'Specific threat', 'high')
    recap = headline(3, 20, 'Specific threat repeated', 'high')
    pairs = [dict(pair_id=1, earlier=context, current=announcement),
             dict(pair_id=2, earlier=announcement, current=recap),
             dict(pair_id=3, earlier=context, current=recap)]
    results = {1: verdict(pairs[0], 'related_detail'),
               2: verdict(pairs[1], 'repeat'), 3: verdict(pairs[2], 'different_event')}
    packet, = timelines(pairs, results, [recap])
    assert [row['source_id'] for row in packet['reports']] == [2, 3]
    assert packet['last_material_update_at'] == announcement['publication_time']

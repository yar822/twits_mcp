import copy

import pytest

from twits_mcp import gold_context_pilot as pilot
from twits_mcp import worldview_harness as h
from twits_mcp import worldview_story_roles as old
from twits_mcp import worldview_story_roles_context as new


def test_context_rejects_future_simultaneous_and_self_source():
    target = {'source_id': 'marketfeed:2', 'at': '2026-08-28T14:00:00Z',
              'cached_source_context': [{'id': 'marketfeed:1', 'at': '2026-08-28T13:59:59Z', 'text': 'Earlier source'}]}
    pilot.validate_context({'targets': [target]})
    for changes in ({'at': target['at']}, {'at': '2026-08-28T14:00:01Z'}, {'id': target['source_id']}):
        invalid = copy.deepcopy(target); invalid['cached_source_context'][0].update(changes)
        with pytest.raises(ValueError, match='strictly earlier'):
            pilot.validate_context({'targets': [invalid]})


def test_new_protocol_preserves_roles_schema_and_nonjudge_prompts():
    assert h.protocol_for({'wire_protocol': 'story-v2-roles-context'}) is new
    assert new.decode is old.decode
    for stage in ('selection', 'dedup'):
        assert new.prompt(stage, 'GC1!', 'criteria') == old.prompt(stage, 'GC1!', 'criteria')
    assert new.prompt('judge', 'GC1!', 'criteria') != old.prompt('judge', 'GC1!', 'criteria')
    assert 'cached_source_context' not in old.prompt('judge', 'GC1!', 'criteria')


def test_context_policy_bound_and_probe_design():
    assert len(pilot.EXTRA) == 4
    assert all(len(ids) <= 8 for ids in pilot.CONTEXT.values())
    assert '1026994' not in {n for ids in pilot.CONTEXT.values() for n in ids}  # Later speech recap.
    assert '1021366' not in {n for ids in pilot.CONTEXT.values() for n in ids}  # Later Gold reaction.
    assert len(pilot.ARMS) == 3  # One comparison and two predeclared stability packings.

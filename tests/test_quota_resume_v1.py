import hashlib
import json
import shutil
import sqlite3

from worldview_judge.quota_resume_v1 import renew_window
from worldview_judge.unattended_state_v2 import State
from tests.test_relay_release_selection_v1 import installation
from llm_backend.relay.select_release import select


def test_progress_window_renewal_preserves_results_holds_and_attempt_budgets(tmp_path):
    (tmp_path / 'protocol.json').write_text(json.dumps(dict(
        effective_settings=dict(max_correction_rounds=3))))
    state = State(tmp_path)
    state.initialize([dict(source_id=1, text='Accepted source'), dict(source_id=2, text='Uncertain source')])
    with state.db:
        state.db.execute("UPDATE sources SET status='accepted',judgment=?,corrections=2 WHERE id=1",
                         (json.dumps({'strength': 'high'}),))
        state.db.execute("UPDATE sources SET status='held',scope='uncertain_delivery',corrections=3 WHERE id=2")
        state.set('recovery_last_progress_at', 100)
    sources = state.all_sources()
    state.close()
    protocol = dict(effective_settings=dict(transport_no_progress_seconds=3600))
    assert renew_window(tmp_path, protocol, clock=lambda: 200) is None
    event = renew_window(tmp_path, protocol, clock=lambda: 5000)
    assert event['previous_deadline'] == 3700
    assert event['new_deadline'] == 8600
    state = State(tmp_path)
    try:
        assert state.all_sources() == sources
        assert state.get('recovery_last_progress_at') == 5000
        assert len(state.get('quota_recovery_window_renewals')) == 1
        assert renew_window(tmp_path, protocol, clock=lambda: 5001) is None
    finally:
        state.close()


def test_quota_release_selects_existing_provider_budgets(installation):
    root, selector, expected = installation
    project = __import__('pathlib').Path(__file__).resolve().parents[1]
    relative = 'llm_backend/relay/releases/relay-1.10.0'
    shutil.copytree(project / relative, root / relative)
    for name in ('relay_policy.json', 'relay_provider_policies_v6.json'):
        shutil.copyfile(project / 'config' / name, root / 'config' / name)
    chosen = select('relay-1.10.0', expected, root=root)
    assert chosen['provider_policies'] == 'config/relay_provider_policies_v6.json'

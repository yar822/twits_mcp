import json
import pytest
from twits_mcp import worldview_store as s


def snapshot(root, cutoff, version="prompt-v1", available="2026-10-28T00:00:00Z", marker="one", revision="review-v1"):
    source = root / (version + cutoff[:10] + marker + ".json")
    s.write(source, {"prompt_version": version, "cutoff_exclusive_utc": cutoff, "available_at_utc": available,
                    "result": {"topics": [{"name": marker, "positive_change": "supports", "keyword_rules": ["private"]}]}})
    return s.import_worldview("gold", revision, source, project=root)


def configure(root, version="prompt-v1", preferences=None):
    (root / "config").mkdir(exist_ok=True)
    s.write(root / "config/worldview_publication.json", {"version": "worldview-publication-v3",
        "default_construction_versions": {"gold": version}, "snapshot_preferences": preferences or {}})


@pytest.mark.parametrize("requested,expected", [("2025-08-20", None), ("2025-11-20", "2025-10-20T00:00:00Z"), ("2026-03-20", "2026-02-20T00:00:00Z"), ("2025-10-19", None), ("2025-10-20", "2025-10-20T00:00:00Z"), ("2026-02-19", "2025-10-20T00:00:00Z"), ("2026-02-20", "2026-02-20T00:00:00Z")])
def test_dates_within_default_prompt_and_immutable(tmp_path, requested, expected):
    snapshot(tmp_path, "2025-10-20T00:00:00Z", revision="october-reviewed-v2")
    snapshot(tmp_path, "2026-02-20T00:00:00Z", revision="february-reviewed-v1")
    configure(tmp_path)
    before = {p: s.sha(p) for p in (tmp_path / "worldview_create").rglob("*") if p.is_file()}
    r = s.public_worldview(asset="gold", as_of=requested, project=tmp_path)
    assert r['selection']['selected_construction_version'] == 'prompt-v1'
    if expected is None:
        assert r["selection"]["status"] == "no_eligible_worldview"
        assert r["worldview"] is r["manifest"] is None
    else:
        assert r["manifest"]["evidence_end_exclusive_utc"] == expected
        assert r["selection"]["available_by_requested_date"] is False
        assert "keyword_rules" not in json.dumps(r)
    assert r["new_model_calls"] == r["telegram_fetches"] == 0
    assert all(s.sha(p) == h for p,h in before.items())


def test_default_version_filters_before_latest_cutoff(tmp_path):
    old = snapshot(tmp_path, '2025-10-20T00:00:00Z', 'prompt-v1')
    new = snapshot(tmp_path, '2026-02-20T00:00:00Z', 'prompt-v2')
    configure(tmp_path, 'prompt-v1')
    assert s.public_worldview(asset='gold', as_of='2026-03-20', project=tmp_path)['manifest']['worldview_id'] == old['worldview_id']
    configure(tmp_path, 'prompt-v2')
    assert s.public_worldview(asset='gold', as_of='2025-11-20', project=tmp_path)['selection']['status'] == 'no_eligible_worldview'
    assert s.public_worldview(asset='gold', as_of='2026-03-20', project=tmp_path)['manifest']['worldview_id'] == new['worldview_id']
    assert s.public_worldview(asset='gold', as_of='2026-03-20', construction_version='prompt-v1', project=tmp_path)['manifest']['worldview_id'] == old['worldview_id']
    assert s.public_worldview(asset='gold', as_of='2026-03-20', construction_version='missing', project=tmp_path)['worldview'] is None


def test_same_prompt_same_cutoff_preference_and_exact_revision(tmp_path):
    a = snapshot(tmp_path, '2025-10-20T00:00:00Z', revision='review-v1')
    b = snapshot(tmp_path, '2025-10-20T00:00:00Z', revision='review-v2', marker='two')
    configure(tmp_path)
    assert s.public_worldview(asset='gold', as_of='2025-11-20', project=tmp_path)['selection']['status'] == 'ambiguous_worldview'
    pref = {'worldview_id':b['worldview_id'],'worldview_sha256':b['worldview_sha256']}
    configure(tmp_path, preferences={'gold':{'prompt-v1':{'2025-10-20T00:00:00Z':pref}}})
    for explicit in (None,'prompt-v1'):
        r=s.public_worldview(asset='gold',as_of='2025-11-20',construction_version=explicit,project=tmp_path)
        assert r['manifest']['worldview_id']==b['worldview_id']
    assert s.public_worldview(a['worldview_id'],project=tmp_path)['manifest']['worldview_id']==a['worldview_id']
    assert s.public_worldview(asset='gold',as_of='2025-11-20',construction_version='review-v2',project=tmp_path)['worldview'] is None
    pref['worldview_sha256']='wrong'
    configure(tmp_path, preferences={'gold':{'prompt-v1':{'2025-10-20T00:00:00Z':pref}}})
    with pytest.raises(ValueError,match='binding mismatch'):
        s.public_worldview(asset='gold',as_of='2025-11-20',project=tmp_path)


@pytest.mark.parametrize('bad', ['20/11/2025','2025-02-30','2025-11-20T12:00:00Z','2025-1-01','',123])
def test_invalid_dates(tmp_path,bad):
    with pytest.raises(ValueError,match='ISO date'):
        s.public_worldview(asset='gold',as_of=bad,project=tmp_path)


def test_required_date_and_missing_default(tmp_path):
    m=snapshot(tmp_path,'2025-10-20T00:00:00Z')
    with pytest.raises(ValueError,match='as_of is required'):
        s.public_worldview(asset='gold',project=tmp_path)
    assert s.public_worldview(asset='gold',as_of='2025-11-20',project=tmp_path)['selection']['status']=='no_default_construction_version'
    assert s.public_worldview(asset='gold',as_of='2025-11-20',construction_version='prompt-v1',project=tmp_path)['manifest']['worldview_id']==m['worldview_id']
    with pytest.raises(ValueError,match='as_of requires'):
        s.public_worldview(m['worldview_id'],as_of='2025-11-20',project=tmp_path)
    with pytest.raises(ValueError,match='construction_version requires'):
        s.public_worldview(asset='gold',construction_version='prompt-v1',project=tmp_path)
    assert s.public_worldview(asset='oil',as_of='2025-11-20',project=tmp_path)['selection']['status']=='no_default_construction_version'


def test_intraday_cutoff_and_unknown_availability(tmp_path):
    snapshot(tmp_path,'2025-10-20T12:00:00Z',available=None)
    configure(tmp_path)
    assert s.public_worldview(asset='gold',as_of='2025-10-20',project=tmp_path)['worldview'] is None
    assert s.public_worldview(asset='gold',as_of='2025-10-21',project=tmp_path)['selection']['available_by_requested_date'] is None


def test_listing_marks_both_dates_as_default_construction(tmp_path):
    snapshot(tmp_path,'2025-10-20T00:00:00Z',revision='oct-v2')
    snapshot(tmp_path,'2026-02-20T00:00:00Z',revision='feb-v1')
    snapshot(tmp_path,'2026-03-20T00:00:00Z',version='prompt-v2')
    configure(tmp_path)
    listing=s.public_worldview_list('gold',project=tmp_path)
    assert listing['defaults']=={'gold':'prompt-v1'}
    assert sum(r['is_default_construction_version'] for r in listing['worldviews'])==2
    assert {r['construction_version'] for r in listing['worldviews'] if r['is_default']}=={'prompt-v1'}


def test_prompt_metadata_conflict_fails_closed(tmp_path):
    m=snapshot(tmp_path,'2025-10-20T00:00:00Z')
    path=tmp_path/'worldview_create/results'/m['worldview_id']/'manifest.json'
    stored=s.read(path)
    stored['construction']['prompt_version']='different'
    s.write(path,stored)
    with pytest.raises(ValueError,match='Construction version binding mismatch'):
        s.public_worldview(m['worldview_id'],project=tmp_path)

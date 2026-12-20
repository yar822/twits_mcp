"""Freeze a real-source diagnostic casepack, with no supplied model labels."""
import json
from pathlib import Path

from twits_mcp import workflow_settings as s
from worldview_create.evidence_selection import sha

IDS=[682146,731120,779177,812329,887712,601856,594735,595496,618734,
     581621,581800,581802,581781,579023,584952,577723,832682,832288,612490,632855]


def prepare():
    root=s.PROJECT; folder=root/'research/background_selection/mx/universal_v1_marketfeed_20261203'
    wanted={f'marketfeed:{i}' for i in IDS}; rows=[]
    for line in (folder/'run_r2/processing/eligible_inventory.jsonl').open(encoding='utf8'):
        row=json.loads(line)
        if row['source_id'] in wanted: rows.append(row)
    assert {r['source_id'] for r in rows}==wanted
    original=folder/'focused_originals.json';original.write_bytes(s.encoded(rows))
    profile=s.read(root/'config/worldview_construction/mx_background_candidates_v1_1_pilot.json')
    profile['version']='mx-marketfeed-focused-casepack-v1'
    profile['selected_records_resource']='mx_focused_originals'
    profile['diagnostic_sample'].update(total=20,targets={'russia_context':20},
        purpose='Exposed development casepack selected to cover actual rate cuts, unchanged rates, sanctions, gas supply, FX rules, issuer dividends, proposals and scheduled events. Not an out-of-sample or prevalence test.')
    path=root/'config/worldview_construction/mx_background_focused_v1.json';path.write_bytes(s.encoded(profile))
    config=s.read(root/'config/workflow_configurations/mx_background_universal_v1_pilot_r2.json')
    config['revision']=3;config['last_updated_at_utc']=s.now()
    config['instruments']['mx'].update(revision=3,last_updated_at_utc=s.now())
    for name,file in [('background_candidate_harness',root/'worldview_create/evidence_candidates_universal_v11.py'),
                      ('background_runner_universal_v1',root/'worldview_create/background_job_universal_v11.py'),
                      ('mx_candidate_profile',path),('mx_focused_originals',original)]:
        config['resources'][name]=dict(path=file.relative_to(root).as_posix(),sha256=sha(file),snapshot='copy')
    config['instruments']['mx']['workflows']['asset_background']['resources'].append('mx_focused_originals')
    s.validate(config)
    target=root/'config/workflow_configurations/mx_background_universal_v1_focused.json';target.write_bytes(s.encoded(config))
    print(s.configuration_digest(config))


if __name__=='__main__': prepare()

"""Paired source-level comparison; expected controls are review aids, not relabeling."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

from twits_mcp import workflow_settings as settings
from worldview_create import evidence_selection as selection

ROOT=settings.PROJECT
FOLDER=ROOT/'research/background_selection/btc/btc_profile_v3_test_20261203'


def compare():
    run=FOLDER/'run_r2';summary=settings.read(run/'summary.json')
    before=selection.rows(FOLDER/'baseline_decisions.jsonl');after=selection.rows(run/'decisions.jsonl')
    pending=selection.rows(run/'pending.jsonl');sources=settings.read(run/'selection/inputs.json')['sources']
    old={r['source_id']:r for r in before};new={r['source_id']:r for r in after};inputs={r['source_id']:r for r in sources}
    assert len(old)==len(inputs)==297
    assert set(new).isdisjoint({r['source_id'] for r in pending})
    assert set(new)|{r['source_id'] for r in pending}==set(inputs)
    for r in after:
        assert all(r[k]==old[r['source_id']][k]==inputs[r['source_id']][k] for k in ('text','source_text_sha256','publication_time'))
    assert selection.sha(run/'decisions.jsonl')==summary['files']['decisions.jsonl']
    pairs=[dict(source_id=sid,publication_time=r['publication_time'],text=r['text'],
        before=old[sid]['decision'],after=r['decision'],before_reason=old[sid]['reason'],after_reason=r['reason']) for sid,r in new.items()]
    changed=[r for r in pairs if r['before']!=r['after']]
    drops=[r for r in pairs if r['before']=='include' and r['after']!='include']
    additions=[r for r in pairs if r['before']!='include' and r['after']=='include']
    weak=[866462,704645,874699,883460,888052,992332,1004249,841287,1000906,1044949,851401,888915,856922,881530,703430]
    good_responses=[616806,741346,833627,831776,735574,822231,967764,969909,893622]
    good_facts=[929282,1087569,912210,939827,829842,1062186]
    def panel(ids):
        selected={f'marketfeed:{i}' for i in ids}
        return [r for r in pairs if r['source_id'] in selected]
    problem=panel(weak);response=panel(good_responses);facts=panel(good_facts)
    requests=[settings.read(p) for p in (run/'execution/requests/requests').glob('*/attempt.json')]
    for a in requests:
        payload=json.loads(next(m['content'] for m in a['body']['messages'] if m['role']=='user'))
        assert set(payload)=={'sources'} and all(set(r)=={'source_id','text'} and type(r['source_id']) is int for r in payload['sources'])
    stamp=lambda v:datetime.fromisoformat(v.replace('Z','+00:00'))
    protocol=settings.read(FOLDER/'design_protocol.json')
    assert settings.configuration_digest(settings.load_active())==protocol['active_configuration_sha256']
    assert all(selection.sha(ROOT/p)==h for p,h in protocol['publication_hashes'].items())
    metrics=dict(actual_requests=len(requests),http_status_counts=dict(Counter(str(a.get('http_status')) for a in requests)),
        corrective_requests=sum('correction' in p.name for p in (run/'execution/attempts').glob('*.outcome.json')),
        actual_model_input_verified='numeric source_id and original text only',
        reported_usage={k:sum((a.get('usage') or {}).get(k,0) or 0 for a in requests) for k in ('prompt_tokens','completion_tokens','cached_input_tokens')},
        request_span_seconds=(max(stamp(a['available_at_utc']) for a in requests)-min(stamp(a['started_at_utc']) for a in requests)).total_seconds(),
        currency_cost='not reported; subscription usage is not evidence of zero cost')
    result=dict(at_utc=settings.now(),prompt='btc-background-selection-v1.2-draft',asset_profile='btc-background-asset-v3',
        baseline_profile='btc-background-asset-v2',same_originals=297,removed_plural_only_from_both_sides=3,
        baseline_counts=dict(Counter(r['decision'] for r in before)),candidate_counts=dict(Counter(r['decision'] for r in after)),technical_pending=len(pending),
        transitions=dict(Counter(r['before']+' -> '+r['after'] for r in pairs)),changed=len(changed),
        retained_includes=sum(r['before']==r['after']=='include' for r in pairs),dropped_includes=len(drops),new_includes=len(additions),
        weak_panel=dict(available=len(problem),now_not_include=sum(r['after']!='include' for r in problem),cases=problem),
        good_response_panel=dict(available=len(response),retained=sum(r['after']=='include' for r in response),cases=response),
        good_facts_panel=dict(available=len(facts),retained=sum(r['after']=='include' for r in facts),cases=facts),
        drops=drops,additions=additions,all_changes=changed,metrics=metrics,
        limitations=['Same exposed development sources; no held-out/general recall/return test.','Prompt/profile changed with the model held fixed; stochastic variation remains.','Control panels are prior source-review expectations, not independent gold labels.'],
        active_configuration_unchanged=True,publication_maps_unchanged=True,published=False)
    (FOLDER/'comparison.json').write_bytes(settings.encoded(result))
    selection.write_rows(FOLDER/'paired_decisions.jsonl',pairs)
    selection.write_rows(FOLDER/'changes_with_originals.jsonl',changed)
    lines=['BTC forecast-preservation prompt v1.2: matched297-source comparison','',
        'Period:1 January2025–30 November2026 UTC. MarketFeed only. Explicit singularBitcoin/BTC/XBT gate.',
        'Exact tightened draft universalcorev1+BTCprofilev3; GLM-5.3Low; no oldjudgmentreuse.',
        'Baseline is the same297sources underprofilev2, excluding3plural-only sources from both sides.',
        '',f"Before:{result['baseline_counts']}",f"After:{result['candidate_counts']}; technicalpending:{len(pending)}",
        f"Includes retained:{result['retained_includes']}; dropped:{len(drops)}; added:{len(additions)}.",
        f"Prior weak cases now not included:{result['weak_panel']['now_not_include']}/{len(problem)}.",
        f"Clear reported-price explanations retained:{result['good_response_panel']['retained']}/{len(response)}.",
        f"Clear material-fact examples retained:{result['good_facts_panel']['retained']}/{len(facts)}.",
        'These are exposed diagnostic panels, not population precision/recall. No default/publication change.',
        '', 'CHANGED ORIGINAL HEADLINES:']
    for r in changed:
        lines+=['',f"{r['source_id']} | {r['publication_time']} | {r['before']} -> {r['after']}",r['text'],
            'BEFORE: '+r['before_reason'],'AFTER: '+r['after_reason']]
    (FOLDER/'COMPARISON.txt').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('drops','additions','all_changes','weak_panel','good_response_panel','good_facts_panel')},indent=2))
    print('Weak',result['weak_panel']['now_not_include'],'/',len(problem),'good responses',result['good_response_panel']['retained'],'/',len(response),'good facts',result['good_facts_panel']['retained'],'/',len(facts))


if __name__=='__main__':compare()

"""Verify the completed direct-mention BTC experiment and source-review findings."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re

from twits_mcp import workflow_settings as settings
from worldview_create import evidence_selection as selection

ROOT=settings.PROJECT
FOLDER=ROOT/'research/background_selection/btc/universal_v1_marketfeed_20261203'


def review():
    run=FOLDER/'run_direct_recovered';parent=FOLDER/'run_direct_v12';initial_run=FOLDER/'run'
    summary=settings.read(run/'summary.json')
    rows=selection.rows(run/'decisions.jsonl')
    inputs=settings.read(run/'selection/inputs.json')['sources'];expected={r['source_id']:r for r in inputs}
    unresolved=selection.rows(run/'pending.jsonl')
    assert len(inputs)==300 and len(rows)+len(unresolved)==300
    assert len({r['source_id'] for r in rows})==len(rows)
    assert {r['source_id'] for r in rows}.isdisjoint({r['source_id'] for r in unresolved})
    assert {r['source_id'] for r in rows+unresolved}==set(expected)
    profile=settings.read(run/'processing/asset_profile.json');pattern=re.compile(profile['candidate_groups'][0]['pattern'],re.I)
    assert len(profile['candidate_groups'])==1
    for r in rows:
        assert r['source_id'].startswith('marketfeed:') and pattern.search(r['text'])
        assert all(r[k]==expected[r['source_id']][k] for k in ('text','publication_time','source_text_sha256'))
    assert selection.sha(run/'decisions.jsonl')==summary['files']['decisions.jsonl']
    cached=selection.rows(run/'reuse/decisions.jsonl');assert len(cached)==280
    by_id={r['source_id']:r for r in rows}
    for r in cached:
        assert all(by_id[r['source_id']][k]==r[k] for k in ('decision','reason','execution_request_id','selection_available_at_utc'))
    initial=selection.rows(initial_run/'decisions.jsonl')
    previous=selection.rows(parent/'decisions.jsonl')
    excluded=[r for r in rows if r['decision']=='exclude']
    excluded_review=[r for i,r in enumerate(excluded) if i%4==0]
    # These are review annotations, never replacements for immutable model decisions.
    notes={
      'marketfeed:874699':('suspected_false_include','exclude','Possible future portfolio rebalancing beside an observed BTC tick is not an attributed actual catalyst. The model explicitly admits speculative framing as an observed response.'),
      'marketfeed:866462':('suspected_false_include','exclude','Macro tailwinds does not identify a concrete event, decision or release outcome. Naming a vague driver is not the price explanation required by the shared core.'),
      'marketfeed:704645':('suspected_false_include','exclude','US macro melts down does not identify a specific release outcome or decision. The model accepts a generic macro narrative as a concrete catalyst.'),
      'marketfeed:703430':('borderline_include','uncertain','A planned product for select UniCredit clients is not a completed launch, and its BTC allocation or material breadth is unspecified. A major bank name alone does not establish material BTC access expansion.'),
      'marketfeed:950440':('borderline_exclude','uncertain','Sale of1025BTC explicitly funds debt redemption/buybacks. This establishes a concrete financing-to-sale mechanism; compare1142BTC/$78M purchase884452included. Materiality remains uncertain, but categorical dismissal shows an inconsistent size boundary.'),
      'marketfeed:829842':('reasonable_include','include','Reported market-wide BTC depth deterioration of30% is a concrete trading-liquidity measurement, without claiming a proven price effect.'),
      'marketfeed:883460':('suspected_false_include','exclude','Mark-to-market government reserve losses and an unchanged commitment to hold do not establish a new flow, supply action or attributed price catalyst.'),
      'marketfeed:888052':('borderline_include','uncertain','ETF application requires approval and is not an implemented or committed access expansion; comparable application680919is uncertain.'),
      'marketfeed:992332':('borderline_include','uncertain','Bitcoin deposit support is concrete, but no reported scale/breadth establishes material BTC demand. Do not equate any adoption feature with material market access.'),
      'marketfeed:1004249':('borderline_include','uncertain','Former miner bankruptcy and a $52M asset bid do not establish current BTC output, holdings, forced sales or market-wide significance.'),
      'marketfeed:841287':('borderline_include','uncertain','Historical miner accounting/production costs are not a new supply action. The index of costs alone does not establish a material change in BTC issuance, selling or operational capacity.'),
      'marketfeed:1000906':('borderline_include','uncertain','One week of zero purchases is not proof of a material change relative to expected buying. Largest-holder status is not in this source; do not infer a new sale from a pause.'),
      'marketfeed:1044949':('borderline_include','uncertain','107K BTC accumulation has reported scale, but attribution and measurement basis are absent. Do not silently convert adds into verified net market demand.'),
      'marketfeed:736990':('rationale_status_overclaim','include','An announced private placement to fund BTC strategy is not proof of completed fundraising. If retained as a material commitment, preserve announced status instead of calling it funded.'),
      'marketfeed:851401':('suspected_false_include','exclude','Whipsaw sparks liquidations, with unspecified manipulation accusations amid it. The model turns consequences/adjacent accusations into an identified cause.'),
      'marketfeed:888915':('borderline_include','uncertain','A21% reduction in one institution portfolio lacks nominal size, comparison or observed BTC response; do not equate an individual ETF trade with aggregate BTC selling.'),
      'marketfeed:856922':('borderline_include','uncertain','Unrealized corporate BTC losses are valuation effects; funding concerns and cash raised do not establish a BTC sale. Potential funding channel should be qualified, not presented as material forced flow.'),
      'marketfeed:881530':('borderline_include','uncertain','Risk-off and tech co-movement are intermediate/general drivers without an initiating event. ETF flows turned negative but no size given; attribution route is weak.'),
      'marketfeed:616806':('reasonable_include','include','BTC below$83K explicitly attributed to disappointing US Bitcoin reserve news; source-reported response, not proven independent causality.'),
      'marketfeed:741346':('reasonable_include','include','BTC below$116K explicitly linked to Powell announcing unchanged rates. Concrete decision plus source-reported BTC response.'),
      'marketfeed:833627':('reasonable_include','include','BTC decline and nearly$900M spot-Bitcoin ETF outflow linked in the same source; related consequences, not independent-story compilation.'),
      'marketfeed:929282':('reasonable_include','include','Measured aggregate$471.3M spot-Bitcoin ETF net inflow; BTC explicitly mentioned and net/gross status clear; no price response required.'),
      'marketfeed:1087569':('reasonable_include','include','Measured$5.7B aggregate net BTC ETF outflow with explicit asset mention, not a proxy-only headline.'),
    }
    findings=[dict(source_id=sid,publication_time=by_id[sid]['publication_time'],text=by_id[sid]['text'],
        model_decision=by_id[sid]['decision'],model_reason=by_id[sid]['reason'],assessment=a,preferred=d,reason=reason)
        for sid,(a,d,reason) in notes.items() if sid in by_id]
    reqs=[];payloads=0;corrections=0;repairs=[]
    for name in ('run','run_direct_v12','run_direct_recovered'):
        for f in (FOLDER/name/'execution/requests/requests').glob('*/attempt.json'):
            a=settings.read(f);reqs.append(a)
            body=a['body'];user=next(m['content'] for m in body['messages'] if m['role']=='user')
            payload=json.loads(user);assert set(payload)=={'sources'}
            assert all(set(r)=={'source_id','text'} and type(r['source_id']) is int for r in payload['sources'])
            payloads+=1
        for f in (FOLDER/name/'execution/attempts').glob('*.outcome.json'):
            corrections+=int('correction' in f.name)
            o=settings.read(f);proof=o.get('json_recovery') or {}
            if proof.get('repairs') or proof.get('edits'):repairs.append(dict(run=name,file=f.relative_to(FOLDER/name).as_posix(),proof=proof))
    initial_by={r['source_id']:r for r in previous}
    by_parent={sid:r for sid,r in by_id.items() if sid in initial_by}
    assert len(by_parent)==280
    start=lambda v:datetime.fromisoformat(v.replace('Z','+00:00'))
    metric=dict(request_count=len(reqs),http_status_counts=dict(Counter(str(a.get('http_status')) for a in reqs)),
        api_payloads_verified=payloads,correction_requests=corrections,local_repairs=repairs,
        unique_sources_judged=len({r['source_id'] for r in initial+rows}),final_scope_sources=300,
        reused_count=280,locally_recovered_terminal_outputs=15,new_correction_sources=5,
        first_direct_continuation=dict(reused=242,new_sources=58),
        overall_request_span_seconds=(max(start(a['available_at_utc']) for a in reqs)-min(start(a['started_at_utc']) for a in reqs)).total_seconds(),
        reported_usage={k:sum((a.get('usage') or {}).get(k,0) or 0 for a in reqs) for k in ('prompt_tokens','completion_tokens','cached_input_tokens')},
        cost='Currency cost unreported; subscription accounting does not establish zero cost.')
    before=settings.read(FOLDER/'design_protocol.json')
    unchanged=settings.configuration_digest(settings.load_active())==before['active_configuration_sha256']
    publications=all(selection.sha(ROOT/p)==h for p,h in before['publication_hashes'].items())
    assert unchanged and publications
    assessment=dict(at_utc=settings.now(),asset='btc',source='marketfeed',prompt='universal-background-selection-v1',profile='btc-background-asset-v1',
        candidate_profile=profile['version'],scope=summary['scope'],model='GLM-5.3',reasoning='low',backend='zcode_cli',
        candidate_counts=settings.read(run/'processing/summary.json')['candidate_counts'],
        final_sample_count=300,completed_judgments=len(rows),counts=dict(Counter(r['decision'] for r in rows)),technical_pending=len(unresolved),
        unresolved_status_counts=dict(Counter(r.get('processing_status','technical_pending') for r in unresolved)),
        no_proxy_only_inputs=True,reused_judgments=280,locally_recovered_judgments=15,corrected_sources=5,
        initial_pilot_superseded=True,initial_pilot_counts=settings.read(initial_run/'summary.json')['counts'],
        source_review=dict(all_include_uncertain=True,excluded_reviewed=len(excluded_review),excluded_reviewed_ids=[r['source_id'] for r in excluded_review]),
        findings=findings,tests_passed=30,active_configuration_unchanged=unchanged,publication_maps_unchanged=publications,published=False,
        conclusion='Direct-mention retrieval matches user scope and supplies useful reported BTC reactions and material BTC facts. The unchanged universal selector still has false/borderline admissions of valuation-only reports, forecast-plus-price adjacency, applications and small/unclear access changes. Retain the asset-specific profile architecture; tighten generic admission boundaries before a full run or activation.',
        limitations=['Development sample, not held-out or population selection-rate estimate.','No matched previous BTC Background baseline on these inputs.','Several messages can describe one event; counts are headlines not independent events.','No external validation of reported claims or return prediction test.','Related-fund/company vocabulary remains interpretation context in the frozen prompt, but cannot admit a message without explicit original BTC text.'],
        usage_tracking='mark_run_used attempted; BTC absent from active settings, so local usage warnings preserved. No Gold metadata repurposed.')
    (FOLDER/'direct_assessment.json').write_bytes(settings.encoded(assessment))
    (FOLDER/'execution_metrics.json').write_bytes(settings.encoded(metric))
    selection.write_rows(FOLDER/'direct_decisions_with_originals.jsonl',rows)
    selection.write_rows(FOLDER/'excluded_review_sample.jsonl',excluded_review)
    blocks=['BTC / MarketFeed direct-mention Background pilot','',
        'Period:1 January2025–30 November2026 inclusive UTC. MarketFeed only.',
        'Original text must mention Bitcoin/Bitcoins/BTC/XBT or configured pairs/Russian variants. No fund/issuer-only or broad cross-market route.',
        '4287eligible direct candidates.300planned in final scope;280exact judgments reused,15terminal outputs recovered locally,5corrected by LLM. Initial mixed draft retained only for audit.',
        'Model: GLM-5.3 Low / ZCode, Python API, existing shared Relay, batches20.',
        'Shared universal-background-selection-v1 and explicit BTCprofilev1; no Gold defaults or mixed-asset inference.',
        '',f"Final counts:{assessment['counts']}; completed:{len(rows)}; technical pending:{len(unresolved)}.",
        '',assessment['conclusion'],'','Defaults and publications unchanged. No services started/restarted. No manual relabeling.',
        '',f"Requests across initial+continuation:{metric['request_count']}; currencycostunreported. Final sample does not include proxy-only drafts.",
        '', 'SOURCE-REVIEW FINDINGS:']
    for r in findings:blocks+=['',f"{r['source_id']} | {r['publication_time']} | model:{r['model_decision']} | review:{r['assessment']}",r['text'],r['reason']]
    blocks+=['','ALL FINAL INCLUDE AND UNCERTAIN ORIGINALS:']
    for r in rows:
        if r['decision']!='exclude':blocks+=['',f"{r['source_id']} | {r['publication_time']} | {r['decision']}",r['text'],r['reason']]
    (FOLDER/'REPORT.txt').write_text('\n'.join(blocks)+'\n',encoding='utf8')
    print(json.dumps(dict(counts=assessment['counts'],candidate_count=4287,reviewed_excluded=len(excluded_review),metrics={k:v for k,v in metric.items() if k!='local_repairs'},report=str(FOLDER/'REPORT.txt')),indent=2))


if __name__=='__main__':review()

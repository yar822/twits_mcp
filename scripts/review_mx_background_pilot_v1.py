"""Summarize completed frozen MX pilots and preserve source-reviewed findings."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

from twits_mcp import workflow_settings as settings
from worldview_create import evidence_selection as selection

FOLDER=settings.PROJECT/'research/background_selection/mx/universal_v1_marketfeed_20261203'


def review():
    runs={}; allrows=[]; requests=[]; repairs=[]
    for name in ('run_r2','run_focused'):
        run=FOLDER/name
        summary=settings.read(run/'summary.json')
        rows=selection.rows(run/'decisions.jsonl')
        inputs=settings.read(run/'selection/inputs.json')['sources']
        expected={r['source_id']:r for r in inputs}
        assert summary['pending']==0 and len(rows)==len(inputs)
        assert len({r['source_id'] for r in rows})==len(rows)
        for r in rows:
            assert r['source_id'].startswith('marketfeed:')
            assert all(r[k]==expected[r['source_id']][k] for k in ('text','publication_time','source_text_sha256'))
        assert selection.sha(run/'decisions.jsonl')==summary['files']['decisions.jsonl']
        requests.extend(settings.read(p) for p in (run/'execution/requests/requests').glob('*/attempt.json'))
        outcomes=[(p,settings.read(p)) for p in (run/'execution/attempts').glob('*.outcome.json')]
        for path,o in outcomes:
            recovery=o.get('json_recovery') or {}
            if recovery.get('edits') or recovery.get('repairs'):
                repairs.append(dict(run=name,file=path.relative_to(run).as_posix(),proof=recovery))
        runs[name]=dict(counts=dict(Counter(r['decision'] for r in rows)),source_count=len(rows),
            counts_by_route={route:dict(Counter(r['decision'] for r in rows if r['candidate_route']==route)) for route in sorted({r['candidate_route'] for r in rows})},
            included_ids=[r['source_id'] for r in rows if r['decision']=='include'],
            pending=0,summary_sha256=selection.sha(run/'summary.json'))
        allrows.extend([{**r,'experiment_run':name} for r in rows])
    assert len({r['source_id'] for r in allrows})==320
    main=[r for r in allrows if r['experiment_run']=='run_r2']
    excluded=[r for r in main if r['decision']=='exclude']
    excluded_review=[r for r in excluded if r['candidate_route']=='direct_asset']+[r for i,r in enumerate(excluded) if i%4==0 and r['candidate_route']!='direct_asset']
    assert len(excluded_review)==69
    annotations={
      'marketfeed:632869':dict(assessment='borderline_include',preferred='uncertain',reason='Permission for one named holder transaction does not establish material index scale or a general market-access rule; permission is not evidence that the sale completed.'),
      'marketfeed:632855':dict(assessment='borderline_include',preferred='uncertain',reason='Same named Goldman/Balchug authorization as632869; number of issuers unspecified, no transaction size or aggregate index effect. Do not equate any share transfer with material net equity demand.'),
      'marketfeed:581781':dict(assessment='borderline_include',preferred='uncertain',reason='Sanctions on some Russian tankers are concrete, but calling this market-wide invents breadth. Materiality may be real but this source alone leaves scope unresolved.'),
      'marketfeed:1006305':dict(assessment='borderline_include',preferred='uncertain',reason='Source identifies a TotalEnergies benefit from a reprieve; does not establish the breadth or economic benefit for Russian listed issuers. Foreign-beneficiary news must not imply index materiality.'),
      'marketfeed:974542':dict(assessment='borderline_include',preferred='uncertain',reason='Concrete OFAC license, but project-specific authorizations need a defensible link to material Russian listed cash flows/access; generic energy-by-extension reasoning is insufficient.'),
      'marketfeed:1068746':dict(assessment='incorrect_rationale',preferred='exclude',reason='Russia is reported as the attacker, not the location of the damaged infrastructure. The rationale incorrectly relocates outages to Russia. No measured Russian equity effect given.'),
      'marketfeed:955111':dict(assessment='decision_reason_inconsistency',preferred='exclude',reason='Reason calls this forecast alone insufficient but decision is uncertain. Distinguish forecast revision from measured exports or an implemented export decision.'),
      'marketfeed:595496':dict(assessment='borderline_exclude',preferred='uncertain',reason='A concrete cut in FX swap facility size can affect financing availability; source lacks baseline/uptake or equity significance. Calling it routine is unsupported, but inclusion is not established.'),
      'marketfeed:751784':dict(assessment='reasonable_include_with_qualification',preferred='include',reason='4.5% broad Russian-stock index response tied to a specific summit statement; preserve unnamed benchmark and possible summit status. This is not a measured IMOEX return with a confirmed peace agreement.'),
      'marketfeed:779744':dict(assessment='reasonable_include',preferred='include',reason='Actual market-wide trading interruption; call it a suspension rather than infer a permanent trading-rule amendment.'),
      'marketfeed:600797':dict(assessment='reasonable_exclude',preferred='exclude',reason='Index up5% without a catalyst; bare price reporting does not meet the user requirement.'),
      'marketfeed:601856':dict(assessment='reasonable_exclude',preferred='exclude',reason='Unchanged, expected policy rate with no reported response or change in terms.'),
      'marketfeed:832682':dict(assessment='reasonable_uncertain',preferred='uncertain',reason='Dividend recommendation, not paid cash; missing comparison and index materiality.'),
      'marketfeed:832288':dict(assessment='reasonable_exclude',preferred='exclude',reason='Scheduled dividend discussion without a decision.'),
    }
    rate_ids=[682146,731120,779177,812329,887712]
    by_id={r['source_id']:r for r in allrows}
    assert all(by_id[f'marketfeed:{i}']['decision']=='include' for i in rate_ids)
    assessment=dict(at_utc=settings.now(),prompt='universal-background-selection-v1',asset_profile='mx-background-asset-v1.1',
        source='marketfeed',backend='zcode_cli',model='GLM-5.3',reasoning='low',runs=runs,
        original_count=320,source_review=dict(all_main_includes_and_uncertain=25,main_excluded_reviewed=len(excluded_review),
            main_excluded_reviewed_ids=[r['source_id'] for r in excluded_review],all_focused_reviewed=20,
            important_control_results=dict(rate_cuts_kept=5,bare_index_tick_excluded=True,unchanged_rate_excluded=True,dividend_agenda_excluded=True)),
        findings=[dict(source_id=sid,publication_time=by_id[sid]['publication_time'],text=by_id[sid]['text'],model_decision=by_id[sid]['decision'],model_reason=by_id[sid]['reason'],**a) for sid,a in annotations.items()],
        conclusion='Two-route modular design works for major actions without reported prices, but not ready for activation: tighten asset-level materiality/beneficiary and preserve actor/location facts. Broad Russia retrieval is necessary and noisy. No unbiased recall or precision estimate.',
        next_prompt_changes=['Keep shared two-route structure and asset profile.',
            'Limited transactions/sector licenses require source-supported material aggregate scale or an established issuer/index link; do not infer market-wide scope from some or foreign-company benefit.',
            'Keep actor, affected location, beneficiary, action status and benchmark tied to source text; do not complete these facts from a mechanism profile.',
            'Retain rate cuts, broad sanctions, concrete export disruptions and exchange-wide trading changes without requiring price reaction; uncertainty for genuinely unresolved financing scale.',
            'Align exclusion-versus-uncertain reasons. No new prompt version executed in this review.'],
        baseline='No matched previous MX Background selection exists on these sources; this is a first pilot, not measured improvement versus a published baseline.',
        limitations=['Diagnostic stratified/exposed development cases, not an out-of-sample set or population inclusion rate.',
            'Main300 contains no CBR rate decisions; focused20 intentionally covers them.',
            'Counts are messages, not unique events; several sanctions headlines describe the same action.',
            'Cached-row eligibility does not prove complete Telegram archive.'],
        published=False,defaults_changed=False)
    t=lambda v:datetime.fromisoformat(v.replace('Z','+00:00'))
    metrics=dict(actual_requests=len(requests),http_status_counts=dict(Counter(str(r.get('http_status')) for r in requests)),
        started_at_utc=min(r['started_at_utc'] for r in requests),last_response_at_utc=max(r['available_at_utc'] for r in requests),
        overall_request_span_seconds=(max(t(r['available_at_utc']) for r in requests)-min(t(r['started_at_utc']) for r in requests)).total_seconds(),
        reported_usage={key:sum((r.get('usage') or {}).get(key,0) or 0 for r in requests) for key in ('prompt_tokens','completion_tokens','cached_input_tokens')},
        currency_cost='not reported; subscription quota accounting does not establish zero cost',
        correction_requests=sum('correction' in p.name for name in runs for p in (FOLDER/name/'execution/attempts').glob('*.outcome.json')),
        local_recovery_proofs=repairs,
        relay_instances=[json.loads(s) for s in sorted({json.dumps(r.get('relay'),sort_keys=True) for r in requests if r.get('relay')})])
    before=settings.read(FOLDER/'offline_verification.json')
    assessment['active_configuration_unchanged']=before['active_configuration_sha256']==settings.configuration_digest(settings.load_active())
    assessment['publication_maps_unchanged']=all(selection.sha(Path(path))==h for path,h in before['publication_hashes'].items())
    assert assessment['active_configuration_unchanged'] and assessment['publication_maps_unchanged']
    assessment['usage_tracking']='Both runners attempted mark_run_used; active MX is unconfigured so warnings are preserved locally. Actual start/attempt/settings identities remain frozen; active Gold usage metadata was not repurposed.'
    (FOLDER/'assessment.json').write_bytes(settings.encoded(assessment))
    (FOLDER/'execution_metrics.json').write_bytes(settings.encoded(metrics))
    selection.write_rows(FOLDER/'all_decisions_with_originals.jsonl',allrows)
    blocks=['MX / MarketFeed unified Background pilot','',
        'Prompt: universal-background-selection-v1; profile: mx-background-asset-v1.1.',
        'Model: GLM-5.3 Low / ZCode, Python API / existing shared Relay, batches20.',
        'Scope:2025-01-01 inclusive to2026-12-01 exclusive UTC; no MarketTwits.',
        'Main300:6include /19uncertain /275exclude. Focused20:11include /4uncertain /5exclude. No technical pending.',
        'No defaults, publication maps, shared filtering policy or service lifecycle changed. All raw model decisions remain unchanged.',
        '',assessment['conclusion'],'',
        'RECOMMENDATION: retain modular core, broad Russia retrieval and major-action route; tighten materiality and source-fact binding before scaling.',
        'All5rate cuts retained; price-only+5% headline, unchanged21% rate and dividend-meeting agenda excluded.',
        'Five included sources have borderline materiality (632869,632855,581781,974542,1006305). One uncertain rationale reverses attack location (1068746).',
        'Review is source-based, not a return/prediction test. Diagnostic sample inclusion percentages cannot be extrapolated to all candidates.',
        '',f"Requests:{metrics['actual_requests']}; correction requests:{metrics['correction_requests']}; request span:{metrics['overall_request_span_seconds']:.1f}s; cost unreported.",
        '', 'SOURCE-REVIEW FINDINGS:']
    for r in assessment['findings']:
        blocks += ['',f"{r['source_id']} | {r['publication_time']} | model:{r['model_decision']} | review:{r['assessment']}",r['text'],r['reason']]
    blocks += ['','ALL INCLUDED AND UNCERTAIN ORIGINALS:']
    for r in allrows:
        if r['decision']!='exclude':blocks += ['',f"{r['source_id']} | {r['publication_time']} | {r['decision']} | {r['experiment_run']}",r['text'],r['reason']]
    (FOLDER/'REPORT.txt').write_text('\n'.join(blocks)+'\n',encoding='utf8')
    print(json.dumps(dict(runs=runs,requests=metrics['actual_requests'],span_seconds=metrics['overall_request_span_seconds'],reported_usage=metrics['reported_usage'],correction_requests=metrics['correction_requests'],unchanged_active=assessment['active_configuration_unchanged'],report=str(FOLDER/'REPORT.txt')),indent=2))


if __name__=='__main__':review()

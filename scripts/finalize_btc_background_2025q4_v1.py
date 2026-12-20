"""Validate and export the finite BTC Q4 run locally; never publish it."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re

from twits_mcp import workflow_settings as settings
from worldview_create import evidence_selection as selection
from worldview_create.background_job_universal_v14 import verify

ROOT=settings.PROJECT
FOLDER=ROOT/'research/background_selection/btc/btc_v12_20251001_20260101_glm53low_20261203'


def finalize():
    run=FOLDER/'run';protocol=verify(run)
    result_layer=run
    recovery=FOLDER/'recovery_intact_rows_v1'
    if recovery.exists():
        from worldview_create.background_fragment_job_v1 import verify_output
        summary=verify_output(recovery,run);result_layer=recovery
    else:summary=settings.read(run/'summary.json')
    rows=selection.rows(result_layer/'decisions.jsonl');pending=selection.rows(result_layer/'pending.jsonl')
    inputs=settings.read(run/'selection/inputs.json')['sources'];expected={r['source_id']:r for r in inputs}
    assert len(inputs)==619 and len(rows)+len(pending)==619
    assert len({r['source_id'] for r in rows})==len(rows)
    assert {r['source_id'] for r in rows}.isdisjoint({r['source_id'] for r in pending})
    assert {r['source_id'] for r in rows+pending}==set(expected)
    for r in rows:
        assert all(r[k]==expected[r['source_id']][k] for k in ('text','source_text_sha256','publication_time'))
    profile=settings.read(run/'processing/asset_profile.json');pattern=re.compile(profile['candidate_groups'][0]['pattern'],re.I)
    assert not profile.get('diagnostic_sample') and not profile.get('selected_records_resource')
    assert all(pattern.search(r['text']) for r in rows+pending)
    cached=selection.rows(run/'reuse/decisions.jsonl');by_id={r['source_id']:r for r in rows}
    assert len(cached)==46
    for r in cached:
        assert all(r[k]==by_id[r['source_id']][k] for k in ('decision','reason','execution_request_id','selection_available_at_utc'))
    stamp=lambda v:datetime.fromisoformat(v.replace('Z','+00:00'))
    start=stamp('2025-10-01T00:00:00Z');end=stamp('2026-01-01T00:00:00Z')
    assert all(r['source_id'].startswith('marketfeed:') and start<=stamp(r['publication_time'])<end for r in rows+pending)
    selected=[r for r in rows if r['decision']=='include'];uncertain=[r for r in rows if r['decision']=='uncertain']
    excluded=[r for r in rows if r['decision']=='exclude']
    for name,records in [('selected_background.jsonl',selected),('uncertain_background.jsonl',uncertain),('excluded_headlines.jsonl',excluded),('unresolved_headlines.jsonl',pending)]:
        selection.write_rows(FOLDER/name,records)
    lines=['BTC Background — selected original headlines','Period:1 October–31 December2025inclusiveUTC. MarketFeedonly.',
           'Prompt:BTCv1.2/BTCprofilev3;GLM-5.3Low. Local/unpublished.','']
    for r in selected:
        lines += [r['publication_time']+' | '+r['source_id'],r['text'],'Selection reason: '+r['reason'],'']
    (FOLDER/'SELECTED_HEADLINES.txt').write_text('\n'.join(lines),encoding='utf8')
    requests=[settings.read(p) for p in (run/'execution/requests/requests').glob('*/attempt.json')]
    for a in requests:
        payload=json.loads(next(m['content'] for m in a['body']['messages'] if m['role']=='user'))
        assert set(payload)=={'sources'} and all(set(r)=={'source_id','text'} and type(r['source_id']) is int for r in payload['sources'])
    config_before=settings.read(FOLDER/'design_protocol.json')
    assert settings.configuration_digest(settings.load_active())==config_before['active_configuration_sha256']
    assert all(selection.sha(ROOT/p)==h for p,h in config_before['publication_hashes'].items())
    preparation=settings.read(run/'processing/summary.json')
    metrics=dict(actual_requests=len(requests),http_status_counts=dict(Counter(str(a.get('http_status')) for a in requests)),
        corrective_requests=sum('correction' in p.name for p in (run/'execution/attempts').glob('*.outcome.json')),
        payloads_verified=len(requests),reported_usage={k:sum((a.get('usage') or {}).get(k,0) or 0 for a in requests) for k in ('prompt_tokens','completion_tokens','cached_input_tokens')},
        request_span_seconds=(max(stamp(a['available_at_utc']) for a in requests)-min(stamp(a['started_at_utc']) for a in requests)).total_seconds(),
        currency_cost='not reported; subscription usage is not evidence of zero cost')
    result=dict(at_utc=settings.now(),status=summary['status'],source='marketfeed',instrument='BTCUSD',
        scope=summary['scope'],prompt='btc-background-selection-v1.2-draft',asset_profile='btc-background-asset-v3',
        model='GLM-5.3',reasoning='low',backend='zcode_cli',raw_archive_rows=preparation['archive_rows_in_window'],
        shared_eligible_rows=preparation['eligible_archive_rows'],filtered_candidates=619,judgments_completed=len(rows),technical_pending=len(pending),
        counts=dict(Counter(r['decision'] for r in rows)),reused_judgments=46,newly_judged=summary['newly_judged_count'],
        selected_by_month=dict(Counter(r['publication_time'][:7] for r in selected)),
        result_layer=result_layer.relative_to(ROOT).as_posix(),locally_recovered=summary.get('locally_recovered',0),
        response_reason_count=sum(r['reason'].startswith('observed_response:') for r in selected),
        material_reason_count=sum(r['reason'].startswith('material_development:') for r in selected),
        unmatched_reason_labels=sum(not r['reason'].startswith(('observed_response:','material_development:')) for r in selected),
        metrics=metrics,active_configuration_unchanged=True,publication_maps_unchanged=True,published=False,
        verification='Fullperiodinputsnotasample;allIDs/text/hashes/timestamps match;46cacheddecisionsandavailabilityunchanged;allnewAPIpayloads ID/fulltextonly.',
        quality_status='Model selection output preserved without manual relabeling; known v1.2 material-access/qualitative-flow boundaries remain. No independent truth/return validation or public promotion.',
        files={name:selection.sha(FOLDER/name) for name in ('selected_background.jsonl','uncertain_background.jsonl','excluded_headlines.jsonl','unresolved_headlines.jsonl','SELECTED_HEADLINES.txt')})
    (FOLDER/'completion.json').write_bytes(settings.encoded(result))
    report=['BTC Q4 2025 Background selection completed locally','',
        'InclusiveUTCperiod:1 October2025–31 December2025.',
        'MarketFeedonly;sharedeligibility/dedupthenexplicitBitcoin/BTC/XBT/pairs/Russianmentions;noEnglishplural-only orproxy-only/cross-market route.',
        'ExactBTCpromptv1.2/profilev3;fullGLM-5.3Low/ZCode/PythonAPI/existingRelay;batches20.',
        '',f"Raw:{result['raw_archive_rows']}; sharedeligible:{result['shared_eligible_rows']}; filteredcandidates:619.",
        f"Judged:{len(rows)}; included:{len(selected)}; uncertain:{len(uncertain)}; excluded:{len(excluded)}; technicalpending:{len(pending)}.",
        '46exactcompatiblejudgmentsreused; remaining573newcandidates processed with automatic localJSONrecovery/corrections.',
        f"Additional localintact-rowrecovery:{summary.get('locally_recovered',0)}; no furthermodelretries; original599completedrowsand3correctionbudgets preserved.",
        f"Selectedbymonth:{result['selected_by_month']}",
        f"Actualrequests:{metrics['actual_requests']}; correctiverequests:{metrics['corrective_requests']}; modelrequestspan:{metrics['request_span_seconds']:.1f}s; currencycostunreported.",
        '', 'No manual selection overrides, publication, default change or service lifecycle action.',
        'SELECTED_HEADLINES.txt contains dates/fulloriginalmessages/modelreasons. JSONLexports preserve originalprovenance.',
        'These are message counts, not unique events; local shared eligibility is not proof of complete Telegram acquisition.']
    (FOLDER/'REPORT.txt').write_text('\n'.join(report)+'\n',encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('files','verification','quality_status')},indent=2))


if __name__=='__main__':finalize()

"""Offline human-reviewed presentation of the completed FP8 replay.

Explicit story families are a compact view, not extra model calls or deletions.
Raw judgments, component timestamps and duplicate decisions remain available.
"""
from collections import Counter
import json
from pathlib import Path

from . import nq_fp8_worldview as flow
from . import nq_qwen_pipeline as rules
from .topic_router_benchmark import save, digest

ROOT=Path('research/headline_judging/nq/nq_fp8_worldview_oct12_18_v1')
# Deliberate review of all 49 high headlines. Separate unnamed Hormuz reports
# remain separate because identity cannot be established from the cached text.
FAMILIES=[
 ('Third supertanker reportedly hit, October 12','1056342 1056343 1056352',
  'IRGC reports a third supertanker hit in two days; later posts add fire and warnings to shipping. Unverified reports, one evolving story.'),
 ('Container-vessel strike report, October 12','1056555',
  'UKMTO reports a projectile strike on an inbound container vessel in Hormuz; physical shipping-risk channel.'),
 ('Volta AI loan underwriting and cost','1056666',
  'Reported $5B AI loan: JPMorgan/Goldman underwriting $1.3B, remaining $3.7B not underwritten by them, marketed near 11% yield. Funding-risk interpretation remains conditional.'),
 ('Tanker fire and missile shots, October 13','1057203',
  'Reported tanker fire and missile shots in eastern Hormuz; claimed physical transit escalation.'),
 ('Williams policy path and AI-inflation channels','1057228 1057230',
  'Williams sees one further 2026 hike and none in 2027 versus a more hawkish priced path; additional AI-cost/inflation remarks retain a mixed channel.'),
 ('Container-vessel strike report, October 13','1057259',
  'UKMTO reports a projectile strike on a container ship. Relationship to earlier unnamed vessel reports remains unresolved.'),
 ('Another tanker struck, October 13','1057263',
  'UKMTO reports another tanker struck in Hormuz. No ship identity establishing equivalence with other reports.'),
 ('Aramco headquarters attack and evacuation','1057342 1057350',
  'Reports of a Dhahran headquarters hit and evacuation. Escalation risk is assessed; an actual production loss is not established.'),
 ('Container ship reportedly sunk by mine','1057778',
  'IRGC reports a 2,500-container ship sunk after a naval-mine strike in Hormuz; remains a reported claim.'),
 ('September US CPI and subsequent rates repricing','1057905 1057907 1057908 1057909 1057910 1057913 1057916 1057919 1057921 1057925 1057926 1057928 1057929 1057932 1057933 1057958 1057961',
  'Hot headline/core CPI, then energy/real-earnings detail and unrounded comparisons. Follow-through includes October hike odds moving 33% then 55%, changed hike horizons and a 10bp two-year yield rise. These are linked updates, not 17 independent inflation shocks.'),
 ('AI financing stress and broader technology CDS','1058228 1058697 1059102',
  'CoreWeave distressed bonds, later broader technology CDS stress and quantified CoreWeave CDS/bond levels. The 63% figure is market-implied five-year default probability, not an actual default.'),
 ('TSMC Q4 guidance above consensus','1058570',
  'Q4 revenue guidance $52.3–54.3B versus $50.35B consensus supports AI-chip demand and earnings; guidance is not realized revenue.'),
 ('September US PPI and related release components','1058753 1058762 1058763 1058766 1058768 1058771 1058779 1058784',
  'PPI: headline 6.3% y/y vs 5.4%, 1.3% m/m vs 0.6%; core 5.0% y/y vs 4.4%, 0.7% m/m vs 0.3%. Later composites also contain retail-sales, claims or additional PPI components; preserve them within the release packet.'),
 ('GFS Pride hit and later sinking confirmation','1058985 1059112',
  'US reports GFS Pride hit by an IRGC projectile; later CENTCOM report says it sank, crew rescued, while 40+ ships still transited. Confirmation/sinking is retained as an update.'),
 ('Anthropic IPO valuation expectations','1059070 1059071',
  'Investors reportedly consider roughly $1.5T versus an earlier $2T valuation amid growth/cost concerns. Indicative expectations, not a completed IPO pricing.'),
 ('Anthropic proposed chip financing','1059791 1059808',
  'Reported offer above 10% yield on a $60B package, then a planned $9B Blackstone debt investment. Proposed/planned financing, not completed funding or demonstrated loss of access.'),
 ('Iranian Navy declares Hormuz closed','1059947',
  'Navy declares Hormuz closed and requires coordination for passage. Treat as a reported access-risk claim, not independently verified cessation of transit.')]


def main():
    summary=flow.load(ROOT/'summary.json')
    inputs=flow.load(ROOT/'inputs.json')
    rows=rules.read_rows(ROOT/'decisions.jsonl'); byid={r['id']:r for r in rows}
    dedup=rules.read_rows(ROOT/'dedup_decisions.jsonl'); dmap={r['id']:r for r in dedup}
    for row in rows:
        source=dmap.get(row['id']) or dmap.get(row.get('represented_target_id'))
        if source:
            row['dedup_novelty']=source['novelty']
            row['dedup_classification_available_at_utc']=source['classification_available_at_utc']
        row['prompt_hash']=digest(flow.JUDGE_PROMPT)
        row['classification_context_policy']='Visible batch peers plus own earlier records and frozen earlier wave state; not lookahead-free.'
        row['event_link_status']='provisional_update' if row['novelty']=='update' else 'unlinked'
        if row['novelty']=='repeat' and row['prior_ids']:
            row['event_id']='nq-fp8:'+row['prior_ids'][0]
            row['event_link_status']='model_repeat_reference'
    high=[r for r in rows if r['strength']=='high']; highids={r['id'] for r in high}
    groups=[]; assigned=[]
    for title,ids,description in FAMILIES:
        members=[byid['-1001263412188:'+ident] for ident in ids.split()]
        assert all(r['strength']=='high' for r in members)
        assigned.extend(r['id'] for r in members)
        members.sort(key=rules.order)
        groupid='nq-wv-family:'+members[0]['id']
        group={'event_id':groupid,'provisional':True,'title':title,'summary':description,
               'first_high_evidence_at_utc':members[0]['publication_time'],
               'directions':sorted({r['direction'] for r in members}),
               'topics':sorted({r['topic'] for r in members}),
               'headline_ids':[r['id'] for r in members],
               'updates':[{k:r[k] for k in ('id','publication_time','permalink','novelty','direction','relation','reason','evidence','claim_status','classification_available_at_utc')} for r in members],
               'policy':'Presentation family only. All component/update records preserved; not proof of independent shocks or shared incident identity beyond stated grouping.'}
        groups.append(group)
        for r in members:
            r['story_family_id']=groupid
    assert set(assigned)==highids and len(assigned)==len(highids)
    rules.write_rows(ROOT/'decisions.jsonl',rows)
    rules.write_rows(ROOT/'high_impact.jsonl',high)
    save(ROOT/'high_events.json',groups)
    save(ROOT/'high_context.json',[{k:g[k] for k in ('event_id','provisional','title','summary','first_high_evidence_at_utc','directions','headline_ids')} for g in groups])
    # Explicit release components and expectation changes; do not flatten CPI
    # or PPI into one number or turn repeated components into independent shocks.
    save(ROOT/'release_component_review.json',{
      'CPI':{'family_members':17,'retained_component_and_followthrough_examples':[
        {'id':'1057905','delta':'Headline/core annual actual versus forecast.'},
        {'id':'1057907','delta':'Monthly/core components and previous values.'},
        {'id':'1057908','delta':'Energy, gasoline and real-earnings details.'},
        {'id':'1057929','delta':'October hike odds 33% versus 21%.'},
        {'id':'1057932','delta':'Unrounded actual/forecast comparisons.'},
        {'id':'1057933','delta':'Two-year yield up 10bp to 4.89%.'},
        {'id':'1057958','delta':'Two hikes priced by end-January; a different horizon.'},
        {'id':'1057961','delta':'October hike probability rises to 55%.'}],
        'residual_repeat_example':'1057916 repeats core y/y actual/forecast/prior already present in 1057907.',
        'forecast_disagreement':'1057926 quotes core annual consensus 2.4%, whereas other posts quote 2.5%; this is not another actual CPI print.'},
      'PPI':{'family_members':8,'preserved_measures':['headline m/m','headline y/y','core m/m','core y/y',
        'additional exclusions/components','retail-sales/claims details in mixed packets'],
        'policy':'Same release packet; member posts and timestamps remain individually accessible.'}})
    pending=[r for r in rows if r['strength']=='pending']
    flags={'high_headlines_reviewed':len(high),'presentation_event_families':len(groups),
        'pending_model_uncertainty':sum(r['processing_status']=='completed' for r in pending),
        'pending_processing_failures':sum(r['processing_status']=='processing_failed' for r in pending),
        'findings':[
          'Bounded top-three retrieval missed repeated CPI/PPI components. 49 high headlines are not 49 independent shocks.',
          'Some high updates add only a fire, evacuation or speech detail to an existing story; event families retain them without counting another independent catalyst.',
          'Anthropic proposed financing (1059791/1059808) remains a contestable high call: offered/planned terms are not completed funding or proven deterioration versus a financing baseline.',
          'Unconfirmed shipping and Hormuz-closure reports remain claims, not verified disruption/volume measurements.',
          'The existing cross-day exact-text rule is unchanged at user request.',
          'Validation failures are explicit: excessive/incorrect references, extra fields, missing target or overlong reason. No extra model calls or silent label overrides.']}
    save(ROOT/'quality_review.json',flags)
    refs=flow.load(flow.SOURCE/'important_checks.json')
    coverage=[]
    for ref in refs:
        ident=ref['id']; duplicate=dmap[ident]
        root=duplicate.get('repeat_root_id',ident)
        judged=byid.get(root)
        coverage.append({'id':ident,'dedup_novelty':duplicate['novelty'],'representative_id':root,
                         'worldview_strength':judged['strength'] if judged else 'preperiod_reference',
                         'worldview_direction':judged['direction'] if judged else None})
    save(ROOT/'important_coverage.json',coverage)
    summary.update(reviewed_story_families=len(groups),
                   pending_model_uncertainty=flags['pending_model_uncertainty'],
                   important_reference_strength_counts=dict(Counter(r['worldview_strength'] for r in coverage)),
                   all_pipeline_reported_cost_usd=summary['reported_new_cost_usd']+flow.load(flow.SOURCE/'summary.json')['reported_cost_usd'])
    save(ROOT/'summary.json',summary)
    lines=['# NQ worldview replay: October 12–18, 2026 UTC','',
      'DeepSeek v4.1 Flash via inference-net/fp8; batches of 20; four independent worker processes. Cached messages only. No service changes.','',
      '| Step | Count |','|---|---:|',
      '| Topic-selected input headlines | 1,608 |','| Suppressed exact/semantic repeats | 288 |',
      '| Retained original targets | 1,320 |','| Earlier period representatives added | 27 |',
      '| Worldview judgments | 1,347 |','| High-impact headlines | 49 |',
      '| Medium impact | 411 |','| Low impact | 872 |','| Pending | 15 |',
      '| Reviewed presentation families for the 49 high headlines | 17 |','',
      'High directions: **2 positive, 46 negative, 1 mixed**. Fifteen pending judgments comprise **5 model uncertainties and 10 validation failures**. The 104 upstream topic-pending cases were outside the requested 1,608 and remain separate. Forty-four unresolved dedup checks were retained and sent to the judge.','',
      f"New reported cost **${summary['reported_new_cost_usd']:.6f}** (dedup ${summary['costs']['dedup']['reported_cost_usd']:.6f}; judge ${summary['costs']['judge']['reported_cost_usd']:.6f}). Total with earlier topic selection: **${summary['all_pipeline_reported_cost_usd']:.6f}**. New run elapsed **{summary['total_wall_seconds']:.1f} seconds**. No API errors; no reasoning tokens.",'',
      '## High-impact examples','',
      '| UTC publication | Assessed NQ impact | New information |','|---|---|---|']
    for ident,title in [('1057228','Williams rate path less hawkish than the priced path'),
                        ('1058570','TSMC Q4 revenue guidance $52.3–54.3B vs $50.35B consensus'),
                        ('1058228','CoreWeave bonds reported at distressed levels'),
                        ('1058697','Broader tech CDS stress; CoreWeave market-implied five-year default risk'),
                        ('1058763','US PPI m/m 1.3% vs 0.6% expected')]:
        row=byid['-1001263412188:'+ident]
        lines.append(f"| {row['publication_time']} | {row['direction']} | [{title}]({row['permalink']}) |")
    lines+=['','## Worldview evidence changes','',
      '- **AI:** TSMC guidance supports earnings/demand, while CoreWeave/technology credit stress challenges the funding and returns side. CoreWeave bond recovery is medium positive, so partial relief remains visible without being called a major reversal.',
      '- **Rates:** Williams initially offers relief versus the priced path; subsequent upside CPI/PPI surprises and stronger hike pricing reinforce the inflation/rates headwind.',
      '- **Energy:** Shipping attacks and access-risk claims support the energy-risk hypothesis. Reserve-release/diesel updates are mostly medium positive relief and do not erase the disruption evidence.','',
      '## Compact context and no-event valve','',
      'Use `high_context.json` for 17 compact, reviewed story families. `high_events.json` retains all 49 constituent updates, timestamps and source links. Families are a presentation layer, not extra deletions or proof of independent shocks.',
      'CPI has 17 high member headlines and PPI has 8. These are **one release story each with components/follow-through**, not 25 independent inflation shocks. Monthly/annual, headline/core, energy detail, forecast discrepancies and changes in hike odds remain explicit in `release_component_review.json`.','',
      f"Across 168 hours: **{summary['hour_status_counts']['high_impact']} high-impact**, **{summary['hour_status_counts']['no_high_impact_detected']} no-high detected**, **{summary['hour_status_counts']['pending_review']} pending review**. `hours.json` keeps pending separate; no-high applies only to the evaluated selection.",'',
      '## Audit limits','',*['- '+v for v in flags['findings']],
      '- All source classifications remain unchanged. The model-high label describes assessed potential impact, not realized market moves or an automatic trade direction.',
      '- Batch peers are visible; this is a reconstructed experiment, not a lookahead-free historical trading signal.',
      '- `important_coverage.json` traces the earlier 40-headline coverage set through duplicates and worldview judgments; high selection is not required for every reference headline.',
      '- All 66 protected cached classification files remain unchanged. No Telegram requests, database writes, Oil recalculation or MCP restart.']
    (ROOT/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps({'families':len(groups),'pending':flags['pending_model_uncertainty'],
                      'technical_pending':flags['pending_processing_failures'],
                      'reference_coverage':summary['important_reference_strength_counts']},indent=2))


if __name__=='__main__':
    main()

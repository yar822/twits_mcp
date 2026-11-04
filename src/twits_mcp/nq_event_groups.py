"""Offline reviewed presentation of the 75 reconciled-pilot high headlines.

Explicit membership conserves every headline once. These are report/event
families, not assertions that unnamed ships or correlated moves share a cause.
Original classifications, deduplication and caches are never rewritten.
"""
from collections import Counter
import hashlib
from pathlib import Path

from . import nq_qwen_pipeline as rules
from .topic_router_benchmark import save

ROOT=Path('research/headline_judging/nq/nq_reconciled_fp8_oct12_18_v2')
GROUPS=[]


def add(key,kind,title,ids,updates,worldview,*,related=(),notes=(),identity='report_family'):
    GROUPS.append(dict(key=key,impact_kind=kind,title=title,ids=ids.split(),
        important_updates=updates,worldview_interpretation=worldview,
        related_group_keys=list(related),review_notes=list(notes),identity_status=identity))


F='fundamental';R='market_reaction'
ENERGY='Supports the energy-supply/inflation-risk hypothesis; adverse for NQ through costs, inflation and rates. The NQ transmission is inferred, not established by the shipping headline alone.'
RATES='Supports the restrictive-rates/inflation-risk hypothesis; adverse for NQ discount rates.'
AI='Challenges the constructive AI-demand/returns hypothesis. Reported attribution or leadership is evidence of theme sensitivity, not proven causality.'

add('f_tanker12',F,'IRGC report: third supertanker hit','1056342',
    'Reports a third supertanker hit within two days. Vessel identity, incident times and physical supply loss are not established.',ENERGY,
    notes=['IRGC/Fars claim, not independently verified. Do not merge with later unnamed vessels.'],identity='unnamed_incident_unresolved')
add('f_energy12',F,'Saudi attacks and Russia–Ukraine energy-ceasefire uncertainty','1056602',
    'Mixed wrap reports fresh Saudi attacks and continued Russian-energy targeting, alongside Brent $106.65 (+1.8%) and WTI $93.74 (+2.1%).',ENERGY,
    related=['f_aramco'],notes=['Original fundamental label retained; this source mixes geopolitical claims and price reaction. Original action timing and incremental factual newness remain unclear.'])
add('f_cxmt',F,'Reported CXMT memory-chip progress','1056672',
    'Reports Chinese memory-chip progress and competition concerns. The preceding reaction post already mentions CXMT; this is not a verified first announcement.',
    'Challenges incumbent AI/memory-chip earnings and pricing assumptions; no quantified earnings loss established.',related=['r_chips13'],
    notes=['Original fundamental label retained, although the headline itself is framed as an equity reaction. No new technical specifications are supplied.'])
add('f_container13',F,'UKMTO container-vessel projectile strike','1057259',
    'Container vessel reportedly hit; projectile source and damage remain unclear. Transit caution is advised.',ENERGY,
    related=['f_projectile14','f_gfs'],identity='unnamed_incident_unresolved',
    notes=['Possible relationship to later sinking reports is unresolved; not merged on location alone.'])
add('f_tanker13',F,'UKMTO: another tanker struck','1057263',
    'An additional tanker-strike report, distinct wording from the container-vessel report but no vessel name.',ENERGY,
    identity='unnamed_incident_unresolved',notes=['Do not infer a verified second incident count or identify it with another report.'])
add('f_aramco',F,'Saudi Aramco attack, evacuation and limited-fire reports','1057342 1057350 1057377',
    '20:32:37 Dhahran headquarters reportedly hit → 20:40:23 evacuation reported by Iranian media → 21:34:54 Saudi state-agency report says an Aramco building suffered a limited fire, no casualties.',
    'Supports Saudi energy/geopolitical-risk concerns. Headquarters damage is not evidence that oil production or exports stopped.',
    related=['f_threat13'],identity='provisional_related_attack_reports',
    notes=['The later Aramco-building report does not explicitly identify the same headquarters. Grouped as related attack reporting, not verified single-site identity.'])
add('f_threat13',F,'Houthi threat against Saudi oil/vital installations','1057372',
    'An official threatens action “tonight”; this post supplies no confirmed new strike or production interruption.',ENERGY,
    related=['f_aramco'],notes=['Threat-only item retained because it is one of the requested 75; materiality/freshness are weaker than confirmed physical disruption.'])
add('f_mine14',F,'IRGC claim: 2,500-container ship sank after mine strike','1057778',
    'Claims a mine strike, fire and sinking in southern Hormuz waters. No vessel name or independent confirmation.',ENERGY,
    related=['f_projectile14','f_mine17'],identity='unnamed_incident_unresolved',
    notes=['Different claimed mechanism from projectile reports; do not assume same vessel or count as independently confirmed.'])
add('f_projectile14',F,'Security-source reports: container sinking and separate bulk-ship incident','1057897',
    'A container vessel reportedly sank after a projectile hit; a dry-bulk ship reportedly sinking is explicitly described as a separate incident.',ENERGY,
    related=['f_container13','f_mine14','f_gfs'],identity='multi_incident_report_unresolved',
    notes=['One post contains two incident claims. Links to other unnamed reports are not established.'])
add('f_cpi',F,'September US CPI release packet','1057903 1057905 1057907 1057908 1057909 1057910',
    '12:30:22 first retained headline: annual CPI 3.7%. 12:30:37 adds headline 3.7% vs 3.6% expected and core 2.6% vs 2.5%. 12:30:38 complete print: headline m/m 0.6% vs 0.6%, core m/m 0.3% vs 0.2%, with priors. 12:30:52 adds gasoline +9.1%, energy +5.2%, real earnings −0.5%. Later standalone annual prints repeat existing components.',
    RATES,related=['r_cpi','r_close14','f_ppi_retail'],
    notes=['One release family, not six independent surprises. Preserve headline/core, monthly/annual, forecasts and priors. Headline monthly CPI matched expectations.'])
add('f_credit',F,'CoreWeave distressed debt → broader technology CDS stress','1058228 1058697 1059102',
    'Oct 14 20:14:59: CoreWeave bonds reported at distressed levels. Oct 15 10:22:02: record tech default-insurance costs across CoreWeave, Oracle, Nvidia, Amazon, Alphabet and Meta; CoreWeave implied five-year default probability 63%. 21:51:42: CDS 1,194.5bp and 2031 bonds at 82.75 cents.',
    'Challenges the constructive AI investment/returns case through financing cost and debt-service concerns. A 63% market-implied probability is not an actual default.',
    related=['r_credit'],notes=['The earliest retained equity-leadership report precedes the earliest retained distressed-bond report; do not use later credit news to prove the earlier price move’s cause. The final numbers quantify stress; 82.75 vs an earlier 82.8-cent recovery alone is not proof of material renewed deterioration.'])
add('f_tsmc',F,'TSMC Q4 guidance above consensus','1058570',
    'Revenue guidance $52.3–54.3B versus $50.35B consensus; gross-margin guidance 65–67%, operating margin 56.5–58.8%.',
    'Supports AI-chain demand/earnings expectations. Positive counterevidence to the AI-return concerns; guidance is not realized revenue.')
add('f_ppi_retail',F,'October 15 US PPI and retail-sales release packet','1058753 1058762 1058763 1058766 1058768 1058771 1058780 1058784',
    'PPI: headline 6.3% y/y vs 5.4% expected; 1.3% m/m vs 0.6%. Core: 5.0% y/y vs 4.4%; 0.7% m/m vs 0.3%. At 12:32:25 the mixed PPI/retail post adds retail sales +0.8% vs +0.3%. At 12:39:25 retail detail adds ex-auto +0.9% vs +0.5%, but control group +0.1% vs +0.3%. Final PPI post adds further exclusions.',
    'Hot producer inflation and stronger headline demand support restrictive-rate risk. Weak control-group retail sales is an offsetting growth detail, not another hot-demand surprise.',
    related=['f_cpi','f_trade_prices','r_chips15'],
    notes=['PPI and retail sales are distinct economic subevents within a common publication packet; the mixed post belongs once. Preserve all component values. The ex-food/energy/transport annual field in the final source is ambiguous and is not used to infer another surprise.'])
add('f_tow15',F,'US report: unnamed civilian container ship sank while towed','1058984',
    'Reports sinking during towing; vessel name is absent.',ENERGY,
    related=['f_gfs','f_projectile14'],identity='unnamed_incident_unresolved',
    notes=['May relate to GFS Pride, but the headline alone does not establish identity. Kept separate.'])
add('f_gfs',F,'Named GFS Pride strike → US CENTCOM sinking confirmation','1058985 1059112',
    '17:15:05: US attributes a projectile hit on GFS Pride to IRGC. 22:09:12: CENTCOM confirms sinking; all 21 crew rescued; more than 40 vessels transited Hormuz in the prior 24 hours.',
    ENERGY+' Continued transit is important countercontext to a claim that the entire route had already stopped.',
    related=['f_tow15','f_container13','f_closure17'],identity='named_vessel_link',
    notes=['Only the two explicitly named GFS Pride posts are merged as the same vessel.'])
add('f_trade_prices',F,'September US import/export prices','1059533',
    'Import prices +1.1% m/m vs +1.0% expected and +8.1% y/y vs +8.2%; export prices +2.2% m/m vs +0.9% and +11.6% y/y vs +9.6%.',
    'Supports persistent inflation/rate-risk concerns, especially export-price surprises. Import annual inflation undershot consensus slightly; measures are not uniformly above forecast.',
    related=['f_cpi','f_ppi_retail'])
add('f_mtst3',F,'India identifies MT ST 3 projectile strike','1059700',
    'India’s shipping minister reports an Oct 16 strike on crude tanker MT ST 3, carrying 15 Indian seafarers.',ENERGY,
    related=['r_oil16'],identity='named_vessel_report',notes=['No linkage to earlier unnamed tanker claims is established.'])
add('f_mine17',F,'IRGC report: tanker fire after naval-mine strike','1059805',
    'Reports a tanker fire following a mine strike; no vessel name or incident time is given.',ENERGY,
    related=['f_mine14','f_mtst3'],identity='unnamed_incident_unresolved',
    notes=['Publication on a later day does not prove a separate new incident; retain as an unresolved report rather than merge or count confidently.'])
add('f_closure17',F,'Iranian Navy declares Hormuz closed / coordination required','1059947',
    'Claims closure and requires coordination for safe passage. Does not independently establish actual cessation of shipping.',ENERGY,
    related=['f_gfs','r_oil16'],notes=['Preserve claimed access restriction versus verified physical closure.'])

add('r_chips12',R,'October 12 US chip-led Nasdaq underperformance','1056609',
    'Nasdaq-100 −0.7%, S&P little changed, Dow +0.4%; report attributes tech weakness to chipmakers.',AI,
    related=['r_chips13'],notes=['Reported relative performance, not a new earnings or financing announcement.'])
add('r_chips13',R,'October 13 Asia-to-US chip/memory selloff','1056670 1056702 1056764 1057023 1057024',
    '00:12:05 report links Nasdaq/memory weakness to CXMT competition. 00:46:36 adds AI valuations, borrowing costs and data-center spending concerns; NQ futures −0.5%. 04:29:51 SK Hynix −10.3%. US-session lists add broad chip/equipment losses (e.g. Marvell −4.2%) and storage weakness (WDC −6.5%, Seagate −6.1%).',AI,
    related=['f_cxmt','r_chips12'],identity='dated_session_reaction_family',
    notes=['Multiple possible drivers; no single proven cause. Source 1057023 model reason incorrectly says double-digit declines: its listed changes are −0.8% to −4.2%. Summary uses source numbers. Different session/venue percentages are not a continuous same-baseline path.'])
add('r_cpi',R,'CPI follow-through: hike probabilities and Treasury yields','1057919 1057925 1057928 1057929 1057933 1057945 1057958 1057961',
    '12:31:45 rate futures fall/hike bets rise. 12:32:53 October hike bets; 12:34:22 horizon extends to end-2027. Kalshi October probability 21% → 33% → 55%. Two-year yield +10bp to 4.89%, then +12.72bp to 4.92%. At 13:06:07 traders fully price two hikes by end-January.',
    'Supports the rates/discount-rate risk mechanism through observed repricing. Separate instruments and horizons are preserved; Kalshi odds are not interchangeable with rate-futures pricing.',
    related=['f_cpi','r_close14'],notes=['Eight linked follow-through posts, not eight fresh inflation shocks.'])
add('r_credit',R,'CoreWeave/Nebius leadership weakness and AI-debt selloff reports','1058006 1058686 1059758 1059760 1059848',
    'Oct 14 14:14:54: CoreWeave −14.9%, Nebius −9.7%, steepest Nasdaq-100 decliners. Oct 15 premarket: CoreWeave −6.5%, Oracle −2.25% in a financing-concern watchlist. Oct 16: CoreWeave −12%, weekly −25%; later wraps attribute tech/AI weakness to financing/debt fears.',
    AI+' The initial leadership headline alone does not prove credit stress; later wraps report an attribution.',
    related=['f_credit'],identity='linked_theme_reaction_family',
    notes=['Different dates and session baselines are not directly comparable percentages. Oct 17 wrap publication does not prove a new cash-market session or restart the underlying event clock.'])
add('r_close14',R,'October 14 US close: chips and post-CPI rate fears','1058226 1058227',
    '20:12:12 wrap links deeper chip selling to inflation/Fed fears; 20:14:43 reports Nasdaq-100 −2% alongside semiconductor losses and stronger-than-expected inflation.',
    'Challenges the constructive AI/semiconductor case while supporting restrictive-rate risk. These can be linked transmission channels rather than competing independent shocks.',
    related=['f_cpi','r_cpi','f_credit','r_asia15'])
add('r_asia15',R,'October 15 Asian-market risk-off and trading halt','1058336 1058339 1058351 1058452 1058453',
    'Nikkei −3.5%, led by SoftBank/Advantest/Tokyo Electron; later −5%. KOSPI −7% appears twice, then −8% with a 20-minute trading suspension.',
    'Challenges AI-equity resilience and supports the higher-rate transmission concern where explicitly reported. Bare regional-index updates do not separately prove an AI cause.',
    related=['r_close14','r_chips15'],identity='dated_session_reaction_family',
    notes=['The two −7% KOSPI posts are the same reported level, not two independent shocks.'])
add('r_anthropic',R,'Reported Anthropic growth slowdown and AI-chain premarket losses','1058676 1058794',
    '09:54:14 report says quarterly revenue grew 45% to $16.8B, slower than prior triple-digit growth, with AI stocks selling. 12:46:10 watchlist adds NQ −1.10%, SMH −2.5%, DRAM −6.5% alongside the revenue-expectations report.',
    AI+' Revenue was reported growing more slowly, not falling; these two mixed fact/reaction sources retain their original reaction classification.',
    related=['r_chips15','f_tsmc'],notes=['Reported financial figures and valuation expectations are not independently verified.'])
add('r_chips15',R,'October 15 US chip selloff: breadth, new low and scale','1058824 1058825 1058827',
    '13:33:56 Nvidia −3%, AMD −5%, Intel −5.9%, Marvell −5.5%. 13:35:27 semiconductor index −3.6%, near-month low. 13:38:41 projected seven-session market-value loss exceeds $2T.',AI,
    related=['r_anthropic','r_asia15','f_ppi_retail'],
    notes=['The $2T figure spans seven sessions; it is not a single-day loss or a new independent economic announcement.'])
add('r_oil15',R,'October 15 WTI settlement','1059019 1059023',
    'Two posts report the same settlement: $97.97, +$2.88 / +3.03%. No incremental price information in the second wording.',
    'Supports the energy-cost/inflation-risk mechanism; NQ consequences are inferred through the opening worldview.',
    related=['f_gfs','r_oil16'],notes=['Presentation collapses the two identical settlement observations while preserving both headline IDs. No underlying dedup rules were changed.'])
add('r_nasdaq16',R,'October 16 Nasdaq decline and closing relative performance','1059665 1059756',
    '17:07:04 Nasdaq-100 decline reaches 2%. 20:02:18 an unqualified “Nasdaq” closing report gives −2.13%, versus S&P −1.06% and Dow −0.40%.',
    'Shows Nasdaq weakness/relative underperformance. These two posts alone do not establish an AI or rate cause, so hypothesis attribution remains unresolved.',
    related=['r_credit','r_oil16'],notes=['The closing source says Nasdaq, not explicitly Nasdaq-100; do not treat the two percentages as an exact same-index path. Bare 1059665 contains no driver attribution despite its original AI label.'])
add('r_oil16',R,'October 16 oil escalation: WTI above $100, Brent $110–111 reports','1059718 1059723 1059733 1059737',
    '18:31:43 WTI settles $101.41 (+3.51%). 18:35:10 Brent touches $110, first since May 20. 18:52:42 Brent settlement $109.86 (+3.72%). 18:59:26 a later post reports Brent over $111.',
    'Supports persistent energy-cost/inflation pressure on NQ. These prices do not independently verify a particular attack or closure, or prove an NQ response.',
    related=['r_oil15','f_mtst3','f_closure17'],notes=['Keep intraday milestone, settlement and later unqualified price report distinct; contract/baseline equivalence is not established.'])


def main():
    path=ROOT/'worldview/high_impact.jsonl';original_hash=hashlib.sha256(path.read_bytes()).hexdigest()
    rows=rules.read_rows(path);byid={r['id'].split(':')[-1]:r for r in rows}
    assert len(rows)==75 and Counter(r['impact_kind'] for r in rows)=={F:36,R:39}
    assigned=[ident for g in GROUPS for ident in g['ids']]
    assert len(assigned)==len(set(assigned))==75 and set(assigned)==set(byid)
    groups=[]
    for spec in GROUPS:
        members=sorted([byid[i] for i in spec['ids']],key=rules.order)
        assert all(r['impact_kind']==spec['impact_kind'] for r in members)
        group={k:v for k,v in spec.items() if k!='ids'}
        group.update(group_id='nq-reviewed-group:'+spec['key'],
            first_retained_high_publication_utc=members[0]['publication_time'],
            last_retained_high_publication_utc=members[-1]['publication_time'],
            headline_count=len(members),headline_ids=[r['id'] for r in members],
            first_source_url=members[0]['permalink'],
            original_model_relations=dict(Counter(r['relation'] for r in members)),
            original_model_directions=dict(Counter(r['direction'] for r in members)),
            members=members)
        groups.append(group)
    groups.sort(key=lambda g:(g['impact_kind'],g['first_retained_high_publication_utc']))
    output={'period_start_utc':'2026-10-12T00:00:00Z','period_end_exclusive_utc':'2026-10-19T00:00:00Z',
        'source_high_headlines':75,'groups':groups,
        'group_counts':dict(Counter(g['impact_kind'] for g in groups)),
        'headline_counts':dict(Counter(r['impact_kind'] for r in rows)),
        'policy':'Offline reviewed presentation only. Every high headline appears exactly once. No model calls or classification/dedup changes. Earliest means earliest retained high publication, not original event time or first publication anywhere. Groups are not a count of verified independent incidents.',
        'source_sha256':original_hash}
    save(ROOT/'grouped_events.json',output)
    lines=['# The 75 high-impact NQ headlines, grouped by event/report','',
        'October 12–18, 2026 UTC. **36 fundamental posts → 19 groups; 39 reaction posts → 11 groups.**', '',
        output['policy'],'',
        'Supports/challenges describes the economic hypothesis: supply disruption supports an energy-risk hypothesis while hurting NQ; weaker AI returns challenge the constructive AI case. Group interpretations below are reviewed summaries; original model labels/reasons remain attached to each member.','']
    for kind,label in ((F,'Fundamental news'),(R,'Market reactions')):
        lines.extend([f'## {label}','',
            '| Group | Earliest retained UTC | Posts | Important information / updates | NQ worldview |',
            '|---|---|---:|---|---|'])
        selected=[g for g in groups if g['impact_kind']==kind]
        for g in selected:
            lines.append(f"| [{g['title']}]({g['first_source_url']}) | {g['first_retained_high_publication_utc']} | {g['headline_count']} | {g['important_updates']} | {g['worldview_interpretation']} |")
        for g in selected:
            lines.extend(['',f"### {g['title']}",'',
                f"**Earliest retained high:** {g['first_retained_high_publication_utc']}; **posts:** {g['headline_count']}; **identity:** {g['identity_status']}.",'',
                g['important_updates'],'',g['worldview_interpretation'],''])
            for note in g['review_notes']:lines.append('- Review note: '+note)
            if g['related_group_keys']:lines.append('- Related groups: '+', '.join(g['related_group_keys'])+'. These links do not assert causality or vessel identity.')
            for member in g['members']:
                lines.extend(['',f"#### {member['publication_time']} — [{member['id'].split(':')[-1]}]({member['permalink']})",'',
                    f"Original judgment: **{member['strength']} / {member['impact_kind']} / {member['direction']} / {member['relation']}**; novelty: {member['novelty']}; claim status: {member['claim_status']}.",'',
                    member['text'],'',f"Original judgment reason: {member['reason']}"])
    (ROOT/'grouped_events.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    assert hashlib.sha256(path.read_bytes()).hexdigest()==original_hash
    save(ROOT/'grouping_audit.json',{'source_rows':len(rows),'unique_assigned_rows':len(set(assigned)),
        'unassigned':sorted(set(byid)-set(assigned)),'duplicate_assignments':[],
        'cross_kind_merges':0,'source_unchanged':True,
        'groups':output['group_counts'],'headline_counts':output['headline_counts'],'model_calls':0})
    print(output['group_counts'],output['headline_counts'],'All 75 assigned once; source unchanged.')


if __name__=='__main__':main()

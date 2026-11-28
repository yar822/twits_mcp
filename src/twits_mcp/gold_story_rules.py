"""Derive auditable Gold story keys and event clocks from saved Judge rows."""
import argparse
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal
import json
from pathlib import Path
import re

from .gold_story_review import headline, normalized_text
from .gold_story_verify import save
from .judged_datasets_v2 import registry, resolve
from .judged_messages import PROJECT, PUBLICATION, digest, instant, local, read_snapshot

VERSION = 'gold-story-rules-v1'
FED_DATA = 'Fed policy expectations and US data'
POSITIONING = 'Gold ETF flows and positioning'
TRADE = 'Trade-policy uncertainty haven channel'
FED_INDEPENDENCE = 'Fed independence and institutional credibility'
MONTHS = ('jan january feb february mar march apr april may may jun june jul july aug august '
          'sep september oct october nov november dec december').split()
MONTH = re.compile(r'\b(' + '|'.join([*dict.fromkeys(MONTHS), 'sept']) + r')\b\.?')
US = re.compile(r'\b(?:u\.?s\.?|united states)\b')
CPI = re.compile(r'\b(?:core\s+)?(?:cpi|consumer prices)\b')


def reporting_month(text, at):
    found = MONTH.search(text)
    if not found:
        return None
    month = MONTHS.index('sep' if found[1] == 'sept' else found[1]) // 2 + 1
    year = at.year - (month > at.month)
    return f'{year}-{month:02}'


def cpi_readings(text):
    """Use each component's first percentage as the release actual."""
    marks = list(CPI.finditer(text))
    readings = {}
    for i, match in enumerate(marks):
        stop = marks[i+1].start() if i + 1 < len(marks) else len(text)
        section = text[match.end():stop]
        actual = re.search(r'([+-]?\d+(?:\.\d+)?)\s*%', section)
        period = re.search(r'\b(m\s*/?\s*m|mom|y\s*/?\s*y|yoy)\b', section)
        if not actual or not period:
            continue
        window = 'mom' if period[1].startswith('m') else 'yoy'
        series = 'core' if match[0].startswith('core') else 'headline'
        readings[f'{series}_{window}'] = str(Decimal(actual[1]).normalize())
    return readings


def identify(row, latest_release):
    text = normalized_text(row['text'])
    at = instant(row['publication_time'])
    topics = set(row['topics'])
    if FED_DATA in topics and US.search(text) and CPI.search(text):
        period = reporting_month(text, at)
        readings = cpi_readings(text)
        if period and readings:
            key = ('inflation_release', 'us_cpi', period)
            latest_release['cpi'] = (at, key)
            return key, readings
        previous = latest_release.get('cpi')
        if readings and previous and at - previous[0] <= timedelta(minutes=15):
            return previous[1], readings
    if FED_DATA in topics and ('nonfarm payroll' in text or 'non-farm payroll' in text):
        period = reporting_month(text, at)
        actual = re.search(r'payrolls?\s*(?:rise|rose|up|\+)?\s*\+?([\d,.]+)\s*(k)?\b', text)
        if period and actual:
            jobs = Decimal(actual[1].replace(',', '')) * (1000 if actual[2] else 1)
            facts = {'nonfarm_payrolls': str(int(jobs))}
            for label, pattern in {
                'unemployment_rate': r'unemployment rate\s+(\d+(?:\.\d+)?%)',
                'hourly_earnings': r'average hourly earnings\s+([+-]?\d+(?:\.\d+)?%)',
            }.items():
                if match := re.search(pattern, text):
                    facts[label] = match[1]
            key = ('employment_release', 'us_payrolls', period)
            latest_release['payrolls'] = (at, key)
            return key, facts
    if FED_DATA in topics and (previous := latest_release.get('payrolls')):
        revision = re.search(r'us payrolls\s+(20\d\d) avg monthly change revised to ([+\d]+k) from ([+\d]+k)', text)
        if revision and at - previous[0] <= timedelta(minutes=15):
            return previous[1], {f'{revision[1]}_monthly_average_revision': f'{revision[3]} to {revision[2]}'}
    if FED_DATA in topics and re.search(r'\bfed minutes\b', text):
        signals = {}
        if re.search(r'inflation.{0,60}(?:above.target|remain elevated)|inflation running persistently', text):
            signals['inflation_risk'] = 'inflation may persist above target'
        if re.search(r'\bhikes?\b.{0,45}\b(?:could|if|may)\b|\b(?:possibility|possible)\b.{0,25}\bhikes?\b', text):
            signals['conditional_hikes'] = 'hikes discussed if inflation stays elevated'
        if match := re.search(r'\b(two|2) dissents? favoring a cut\b', text):
            signals['cut_dissents'] = 'two'
        if match := re.search(r'held rates at ([\d.]+%?\s*[–-]\s*[\d.]+%)', text):
            signals['held_rates'] = match[1]
        if signals:
            return ('policy_minutes', 'fed', at.date().isoformat()), signals
    if FED_INDEPENDENCE in topics and 'warsh' in text and re.search(r'\bfed(?:eral reserve)?\b', text):
        if re.search(r'\b(?:preparing to nominate|preparing warsh|eyes warsh)\b', text):
            return ('nomination', 'fed_chair', 'kevin_warsh'), {'nomination_reported': 'preparing nomination'}
        if re.search(r'\b(?:i am nominating|trump picks warsh|trump nominates warsh)\b', text):
            return ('nomination', 'fed_chair', 'kevin_warsh'), {'nomination_announced': 'official selection'}
    if POSITIONING in topics and re.search(r'\bbofa\b|bank of america', text) and 'crowded trade' in text:
        if share := re.search(r'\b(\d+(?:\.\d+)?)%\s+of (?:the )?(?:investors|managers|respondents)', text):
            if 'gold' in text:
                period = reporting_month(text, at) or at.strftime('%Y-%m')
                facts = {'perceived_gold_crowding_share': share[1] + '%'}
                if allocation := re.search(r'average gold allocation is\s+(\d+(?:\.\d+)?%)', text):
                    facts['average_gold_allocation'] = allocation[1]
                return ('crowding_survey', 'bofa', period), facts
    if POSITIONING in topics and re.search(r'\bgold\b.*\binflows?\b', text):
        window = re.search(r'\b(?:week to \w+|(?:past |last )?\d+\s+(?:weeks|months))\b', text)
        amount = re.search(r'\$\s*([\d.]+)\s*(?:billion|bln|bn)\b', text)
        if window and amount and 'bofa' in text:
            return ('fund_flows', 'bofa_gold', window[0], at.date().isoformat()), {'inflow_usd_bn': amount[1]}
    if TRADE in topics and re.search(r'\b(?:china|chinese)\b', text) and 'tariff' in text:
        deadline = re.search(r'\bnov(?:ember)?\.?\s*1(?:st)?\b', text)
        if deadline:
            year = at.year + (at.month > 11)
            # A prevailing tariff quoted alongside the prospective rate is context.
            rate = re.search(r'\b(?:potential|about|rise to|may pay|go up to)\s+(\d+(?:\.\d+)?%)', text)
            if not rate:
                rate = re.search(r'\b(\d+(?:\.\d+)?%)\s+(?:tariffs?|on nov)', text)
            if rate:
                facts = {'threatened_rate': rate[1]}
            elif re.search(r'\bannounces additional tariffs\b', text):
                facts = {'tariff_announced': 'additional tariffs'}
            else:
                return None
            return ('tariff', 'us_on_china', f'{year}-11-01'), facts
    return None


def recover(rows, start, end):
    begin, finish = instant(start), instant(end)
    if begin >= finish:
        raise ValueError('Start must precede exclusive end')
    lookback = begin - timedelta(days=30)
    history = sorted((row for row in rows if row['status'] == 'judged'
        and row['strength'] in {'medium', 'high'}
        and lookback <= instant(row['publication_time']) < finish),
        key=lambda row: (instant(row['publication_time']), row['source_id']))
    groups = defaultdict(list)
    inventory = defaultdict(set)
    latest_release = {}
    indexed = {}
    for row in history:
        found = identify(row, latest_release)
        if not found:
            continue
        key, facts = found
        known = inventory[key]
        report_facts = set(facts.items())
        new = sorted(report_facts - known)
        role = 'first_report' if not known else 'material_update' if new else 'repeat'
        known.update(report_facts)
        groups[key].append(dict(headline(row), facts=facts, new_facts=dict(new), role=role))
        indexed[row['source_id']] = key

    def packet(anchor):
        key = indexed.get(anchor['source_id'])
        if key is None:
            return dict(headline=headline(anchor), story=None)
        cutoff = (instant(anchor['publication_time']), anchor['source_id'])
        reports = [row for row in groups[key]
                   if (instant(row['publication_time']), row['source_id']) <= cutoff]
        latest = next(row for row in reversed(reports) if row['role'] != 'repeat')
        return dict(headline=headline(anchor), story=dict(tag=key[0], story_key=list(key[1:]),
                    first_report_at=reports[0]['publication_time'],
                    last_material_update_at=latest['publication_time'], reports=reports))

    targets = [row for row in history if instant(row['publication_time']) >= begin]
    high = [packet(row) for row in targets if row['strength'] == 'high']
    carry = [packet(row) for row in history if row['strength'] == 'high'
             and indexed.get(row['source_id'])
             and begin - timedelta(days=7) <= instant(row['publication_time']) < begin]
    return history, targets, groups, high, carry


def run(dataset_id, start, end, output, project=PROJECT):
    project = Path(project).resolve()
    registry_data = registry(json.loads((project/PUBLICATION).read_bytes()), project)
    selected, error = resolve(registry_data, 'gold', None, dataset_id)
    if error:
        raise ValueError(error)
    _, _, entry = selected
    manifest_path = local(project, entry['manifest_path'])
    manifest = json.loads(manifest_path.read_bytes())
    path = local(project, manifest['messages_path'])
    stat = lambda p: (p.stat().st_mtime_ns, p.stat().st_size)
    _, rows = read_snapshot(str(project), entry['manifest_path'], entry['manifest_sha256'],
                            stat(manifest_path), stat(path))
    history, targets, groups, high, carry = recover(rows, start, end)
    output = Path(output)
    output.mkdir(parents=True)
    begin = instant(start)
    in_scope = [(key, reports) for key, reports in groups.items() if len(reports) > 1 and
        any(instant(row['publication_time']) >= begin for row in reports)]
    save(output/'stories.json', [dict(tag=key[0], story_key=list(key[1:]), reports=reports)
                                 for key, reports in in_scope])
    save(output/'wind_story_context.json', high)
    save(output/'carry_in_highs.json', carry)
    summary = dict(version=VERSION, dataset_id=dataset_id, manifest_sha256=entry['manifest_sha256'],
        script_sha256=digest(Path(__file__).read_bytes()), requested_start_utc=start,
        requested_end_exclusive_utc=end, dataset_coverage_end_utc=manifest['publication_end_inclusive_utc'],
        targets=len(targets), history=len(history)-len(targets), highs=len(high),
        high_with_earlier_story=sum(bool(item['story'] and len(item['story']['reports']) > 1) for item in high),
        carry_in_highs=len(carry), linked_stories=len(in_scope),
        tags=dict(Counter(key[0] for key, _ in in_scope)), new_model_calls=0)
    save(output/'summary.json', summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset-id', required=True)
    parser.add_argument('--start', required=True)
    parser.add_argument('--end', required=True)
    parser.add_argument('--output', type=Path, required=True)
    print(json.dumps(run(**vars(parser.parse_args())), indent=2))


if __name__ == '__main__':
    main()

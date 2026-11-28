"""Screen dense story candidates for factual continuity."""
from datetime import timedelta
from difflib import SequenceMatcher
import re

from . import gold_story_relevance as rules
from .gold_story_rules import reporting_month
from .judged_messages import instant

PUTIN_MEETING = rules.group(r'\btrump\b', r'\bputin\b', r'\b(?:meeting|meet|summit|talks)\b')
CANCELLATION = re.compile(r'\b(?:cancel\w*|called off|no plans to meet|will not meet|won t meet|'
                          r'meeting (?:is |was )?off|scrap\w*)\b')
SUSPENDED = re.compile(r'\b(?:postpon\w*|suspend\w*|on hold)\b')
NUMBERS = re.compile(r'\b\d+(?:\.\d+)?\s*(?:%|bps?\b|basis points\b|billion\b|million\b)', re.I)
RATES = re.compile(r'\b\d+(?:\.\d+)?\s*%')
VERSION = 'gold-story-embedding-relevance-v1.2'
PPI = re.compile(r'\b(?:ppi|producer prices|producer price index)\b')
COURT_REFUND = rules.group(r'\bsupreme court\b', rules.TARIFF, r'\brefund\w*\b')
GULF_FACILITIES = re.compile(r'\b(?:ras laffan|ras tanura|ruwais|fujairah)\b')
ENERGY_WARNING = re.compile(r'\b(?:evacuat\w*|warn\w*|threat\w*|legitimate targets?)\b')
IRAN_PEACE_PROPOSAL = rules.group(r'\biran\b', r'\b(?:us|u s|united states|trump)\b',
                                  r'\b(?:peace|ceasefire|ending the war|end the war)\b')
PROPOSAL_SIZE = re.compile(r'\b(\d+) (?:point|conditions?)\b')
LAUNCH_ALERT = rules.group(r'\b(?:missile|missiles|projectiles?)\b',
                           r'\b(?:launch\w*|incoming)\b', r'\bdetect\w*\b')
US_TARIFF_ON_CHINA = re.compile(
    rf'\b\d+ (?:percent|per cent) tariffs? (?:on|against) (?:imports from )?{rules.CHINA}'
    rf'|{rules.CHINA} (?:(?:may|could|will|would) )?(?:pay|face) \d+ (?:percent|per cent) tariffs?\b')
OTHER_TARIFF_ACTION = re.compile(rf'{rules.CANADA}|{rules.FENTANYL}')
REPORTED_AGREEMENT = re.compile(
    r'\b(?:reach(?:ed)? (?:a |an )?(?:preliminary )?(?:trade )?(?:consensus|agreement|deal)|'
    r'preliminary agreement with|agreed on|agreed to|agreed with)\b')
FRAGILE_ROUTES = {'shutdown_growth', 'ukraine_peace_talks', 'supreme_court_tariff_case',
                  'cme_metals_margin', 'china_fentanyl_tariffs', 'canada_china_tariff'}


def find_rule(text):
    for topic in dict.fromkeys(route[0] for route in rules.ROUTES):
        name, evidence, window = rules.identify(topic, text)
        if name != 'anchor_overlap':
            return name, evidence, window
    return 'wording_overlap', None, timedelta(days=7)


def similar_wording(anchor, other):
    terms = rules.informative(anchor)
    shared = terms & rules.informative(other)
    if len(shared) < 5 or SequenceMatcher(None, anchor, other, autojunk=False).ratio() < 0.74:
        return False
    return len(rules.bigrams(anchor) & rules.bigrams(other)) >= 3


def development_match(a, b, at, then, lead, other_lead, a_text, b_text):
    age = abs(at - then)
    if PPI.search(lead) and rules.US.search(lead):
        period = reporting_month(a.casefold(), at)
        if (period and age <= timedelta(minutes=15) and PPI.search(other_lead)
                and rules.US.search(other_lead) and period == reporting_month(b.casefold(), then)
                and not re.search(r'\b(?:preview|forecast|ahead of)\b', other_lead)):
            return 'related', 'same_us_ppi_release'
    if age <= timedelta(days=2) and COURT_REFUND.search(lead) and COURT_REFUND.search(b_text):
        if re.search(r'\b(?:overturn\w*|struck down|illegal tariff\w*|court ruled)\b', b_text):
            return 'related', 'same_tariff_ruling_refund_issue'
    if (age <= timedelta(hours=12) and ENERGY_WARNING.search(lead) and ENERGY_WARNING.search(b_text)
            and set(GULF_FACILITIES.findall(lead)) & set(GULF_FACILITIES.findall(b_text))
            and 'iran' in lead.split() and 'iran' in b_text.split()):
        return 'background', 'same_facility_warning_or_evacuation'
    if (age <= timedelta(days=2) and IRAN_PEACE_PROPOSAL.search(a_text)
            and IRAN_PEACE_PROPOSAL.search(b_text)
            and set(PROPOSAL_SIZE.findall(a_text)) & set(PROPOSAL_SIZE.findall(b_text))):
        return 'related', 'same_numbered_peace_proposal'
    return None


def classify(anchor, candidate):
    """Return a narrow rule-supported relation when the two sources warrant it."""
    a, b = anchor['text'], candidate['text']
    at, then = instant(anchor['publication_time']), instant(candidate['publication_time'])
    age = abs(at - then)
    # The opening text sets the event identity. Full text supports its facts.
    lead, other_lead = rules.lead(a), rules.lead(b)
    a_text, b_text = rules.normalized(a), rules.normalized(b)
    if LAUNCH_ALERT.search(lead) and age > timedelta(minutes=30):
        return None
    if match := development_match(a, b, at, then, lead, other_lead, a_text, b_text):
        return match
    if PUTIN_MEETING.search(lead) and CANCELLATION.search(lead) and age <= timedelta(days=3):
        if PUTIN_MEETING.search(other_lead) and CANCELLATION.search(other_lead):
            return 'related', 'trump_putin_meeting_cancelled'
        if PUTIN_MEETING.search(other_lead) and SUSPENDED.search(other_lead):
            return 'background', 'trump_putin_talks_suspended'
    name, evidence, window = find_rule(lead)
    if name == 'wording_overlap':
        # Some official statements start with a generic source header.
        name, evidence, window = find_rule(a_text)
    if evidence and evidence.search(b_text) and age <= window:
        if name == 'china_tariff_deadline':
            score = rules.score(name, a_text, b_text, (), (), ())
            if score == 3 and rules.RATE.search(a_text):
                return 'related', 'same_tariff_deadline_and_rate'
            if (score == 1 and then < at and US_TARIFF_ON_CHINA.search(lead)
                    and US_TARIFF_ON_CHINA.search(other_lead)
                    and not (OTHER_TARIFF_ACTION.search(lead) or OTHER_TARIFF_ACTION.search(other_lead))):
                return 'related', 'earlier_rate_same_tariff_deadline'
            return None
        if name == 'bofa_gold_crowding':
            if rules.BOFA_ANCHOR.search(b_text):
                months = [reporting_month(text.casefold(), stamp) for text, stamp in ((a, at), (b, then))]
                shares = ({r.replace(' ', '') for r in RATES.findall(a)}, {r.replace(' ', '') for r in RATES.findall(b)})
                if shares[0] & shares[1] and (months[0] and months[0] == months[1] or age <= timedelta(days=7)):
                    return 'related', 'same_gold_crowding_measure'
                return 'background', 'bofa_gold_crowding_series'
            if age <= timedelta(days=8) and re.search(rules.ALLOCATION, b_text):
                return 'background', 'bofa_gold_allocation_measure'
            return None
        if name == 'us_cpi':
            if not rules.score(name, a_text, b_text, (), (), ()):
                return None
            left = reporting_month(a.casefold(), at)
            right = reporting_month(b.casefold(), then)
            if left and right and left != right:
                return None
            if age <= timedelta(minutes=30) or rules.US.search(b_text) and (
                    rules.comparable_cpi(a) & rules.comparable_cpi(b)):
                return 'related', 'same_us_cpi_release'
            return None
        if name in {'us_payrolls', 'us_pce', 'fed_minutes', 'warsh_nomination', 'china_fight_to_the_end'}:
            if name == 'us_pce' and not rules.score(name, a_text, b_text, (), (), ()):
                return None
            return 'related', name
        if name == 'china_trade_consensus':
            if age <= timedelta(hours=18):
                if REPORTED_AGREEMENT.search(a_text) and REPORTED_AGREEMENT.search(other_lead):
                    return 'related', 'reported_trade_consensus'
                return 'background', 'same_trade_negotiations_window'
            return None
        if name in FRAGILE_ROUTES and age <= timedelta(days=2) and similar_wording(lead, other_lead):
            return 'related', 'same_action_and_wording'
    # Distinct numbers in otherwise similar releases are a useful rejection.
    if evidence and name not in FRAGILE_ROUTES:
        return None
    left_numbers = {value.casefold().replace(' ', '') for value in NUMBERS.findall(a)}
    right_numbers = {value.casefold().replace(' ', '') for value in NUMBERS.findall(b)}
    if left_numbers and right_numbers and not left_numbers & right_numbers:
        return None
    if age <= timedelta(days=2) and similar_wording(lead, other_lead):
        return 'related', 'strong_wording_overlap'
    return None

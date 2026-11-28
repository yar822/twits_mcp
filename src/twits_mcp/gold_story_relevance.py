"""Anchor-specific relevance for the Gold story collection."""
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import re

from .gold_story_rules import cpi_readings
from .gold_story_search import words

BOFA = r'\b(?:bofa|bank of america)\b'
GOLD = r'\b(?:gold|bullion)\b'
CROWDING = r'\b(?:crowd\w*|most popular trade)\b'
ALLOCATION = r'\b(?:gold allocation|allocation to gold|gold holdings)\b'
WARSH = r'\bwarsh\b'
NOMINATION = r'\b(?:nominat\w+|picks? warsh|warsh as (?:the )?(?:next )?fed chair|fed chair (?:pick|selection))\b'
MINUTES = r'\b(?:fed|fomc|federal reserve) minutes\b'
PAYROLLS = r'\b(?:non ?farm payrolls?|nfp|us payrolls)\b'
PAYROLL_COMPONENTS = r'\b(?:payrolls?|unemployment rate|average hourly (?:earnings|wages)|benchmark revision)\b'
CPI = r'\b(?:cpi|consumer prices|consumer price index)\b'
PCE = r'\b(?:pce|personal consumption expenditures)\b'
US = re.compile(r'\b(?:us|u s|united states)\b')
CME = r'\b(?:cme|comex)\b'
MARGINS = r'\bmargin(?:s| requirements?| hikes?)?\b'
METALS = r'\b(?:gold|silver|palladium|platinum|precious metals)\b'
CHINA = r'\b(?:china|chinese|beijing)\b'
TRADE_WAR = r'\b(?:trade war|trade tensions|tariffs?)\b'
FIGHT = r'\bfight\b(?: +\w+){0,5} +to the end\b'
TARIFF = r'\btariffs?\b'
CANADA = r'\b(?:canada|canadian)\b'
DEADLINE = re.compile(r'\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|'
                      r'jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|'
                      r'dec(?:ember)?) (0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?\b')
RATE = re.compile(r'\b(\d{2,3}) (?:percent|per cent)\b')
UKRAINE = r'\b(?:ukrain\w*|kyiv|zelensk\w*)\b'
DIPLOMACY = r'\b(?:ceasefire|cease fire|peace talks|peace plan|peace framework|peace deal|truce)\b'
SHUTDOWN = r'\b(?:government|federal|us|u s|prolonged) shutdown\b'
SHUTDOWN_EFFECT = r'\b(?:gdp|growth|furlough\w*|economic damage)\b'
CONSENSUS = r'\b(?:consensus|preliminary trade deal|trade agreement|trade framework)\b'
FENTANYL = r'\b(?:fentanyl|synthetic opioids)\b'
STOP = frozenset('about after amid also and are before being but could during from have into just more '
                 'most news now only over said says should since than that the their then there these '
                 'they this through trump under until very want was were when which while will with '
                 'would year years according report reports breaking president percentage percent'.split())


def group(*patterns):
    return re.compile('^' + ''.join(fr'(?=.*(?:{pattern}))' for pattern in patterns))


def nearby(left, right, gap=8):
    between = rf'(?: +\w+){{0,{gap}}} +'
    return rf'(?:{left}{between}{right}|{right}{between}{left})'


# Patterns match normalized full text. Each rule has an explicit anchor test
# and an evidence test. Related series reports are ranked below direct evidence.
GOLD_CROWDING = (
    rf'(?:{GOLD}(?: +\w+){{0,8}} +{CROWDING}|{CROWDING} trades?'
    r'(?:(?: is| was| remains)? long gold\b|(?: +\w+){0,16} +long gold +\d+ percent\b))'
)
BOFA_ANCHOR = group(BOFA, GOLD_CROWDING)
BOFA_EVIDENCE = group(BOFA, GOLD, f'{CROWDING}|{ALLOCATION}')
WARSH_EVENT = re.compile(nearby(WARSH, NOMINATION, gap=5))
WARSH_ANCHOR = group(WARSH, NOMINATION, r'\b(?:fed|federal reserve)\b')
CME_EVENT = group(CME, MARGINS, METALS)
CHINA_STATEMENT = group(CHINA, TRADE_WAR, FIGHT)
CHINA_TARIFF = group(CHINA, TARIFF, DEADLINE.pattern)
CANADA_TARIFF = group(CANADA, CHINA, TARIFF, r'\b100\b')
UKRAINE_TALKS = group(UKRAINE, DIPLOMACY)
SHUTDOWN_GROWTH = group(SHUTDOWN, SHUTDOWN_EFFECT)
CHINA_CONSENSUS = group(CHINA, r'\b(?:trade|negotiat\w*)\b', CONSENSUS)
CHINA_FENTANYL_TARIFF = group(CHINA, r'\b(?:tariffs?|levies|duties)\b', FENTANYL)
TARIFF_CASE = group(r'\b(?:supreme court|ieepa|section 122)\b', TARIFF)
FOREIGN_INFLATION = re.compile(r'\b(?:uk|canada|china|japan|eurozone|euro area|germany|france|australia) (?:core )?(?:cpi|pce|consumer prices)\b')

ROUTES = (
    ('gold_record_rally_and_investor_flows', 'bofa_gold_crowding', BOFA_ANCHOR, BOFA_EVIDENCE, timedelta(days=90)),
    ('trump_fed_chair_succession_and_powell_pressure', 'warsh_nomination', WARSH_ANCHOR, WARSH_EVENT, timedelta(days=30)),
    ('fed_rate_cuts_and_shutdown', 'fed_minutes', re.compile(MINUTES), re.compile(MINUTES), timedelta(hours=12)),
    ('fed_rate_cuts_and_shutdown', 'shutdown_growth', SHUTDOWN_GROWTH, SHUTDOWN_GROWTH, timedelta(days=30)),
    ('us_labor_market_and_inflation_data', 'us_payrolls', re.compile(PAYROLLS), re.compile(PAYROLL_COMPONENTS), timedelta(minutes=30)),
    ('us_labor_market_and_inflation_data', 'us_cpi', re.compile(CPI), re.compile(CPI), timedelta(days=10)),
    ('us_labor_market_and_inflation_data', 'us_pce', re.compile(PCE), re.compile(PCE), timedelta(minutes=30)),
    ('cme_margin_hikes_precious_metals', 'cme_metals_margin', CME_EVENT, CME_EVENT, timedelta(days=90)),
    ('us_china_trade_war', 'china_fight_to_the_end', CHINA_STATEMENT, CHINA_STATEMENT, timedelta(days=7)),
    ('us_china_trade_war', 'china_tariff_deadline', CHINA_TARIFF, CHINA_TARIFF, timedelta(days=30)),
    ('us_china_trade_war', 'china_trade_consensus', CHINA_CONSENSUS, CHINA_CONSENSUS, timedelta(days=10)),
    ('us_china_trade_war', 'china_fentanyl_tariffs', CHINA_FENTANYL_TARIFF, CHINA_FENTANYL_TARIFF, timedelta(days=30)),
    ('trump_canada_china_tariff_threat', 'canada_china_tariff', CANADA_TARIFF, CANADA_TARIFF, timedelta(days=30)),
    ('russia_ukraine_war', 'ukraine_peace_talks', UKRAINE_TALKS, UKRAINE_TALKS, timedelta(days=30)),
    ('supreme_court_trump_tariffs_case', 'supreme_court_tariff_case', TARIFF_CASE, TARIFF_CASE, timedelta(days=90)),
)

# FTS preselection terms are necessary for each route. The evidence regex
# and anchor comparison remain authoritative after retrieval.
ARCHIVE_TERMS = {
    'bofa_gold_crowding': (('bofa', 'bank of america'), ('gold', 'bullion')),
    'warsh_nomination': (('warsh',),),
    'fed_minutes': (('fed minutes', 'fomc minutes', 'federal reserve minutes'),),
    'shutdown_growth': (('shutdown',),),
    'us_payrolls': (('payroll', 'payrolls', 'unemployment rate', 'average hourly earnings',
                     'average hourly wages', 'benchmark revision'),),
    'us_cpi': (('cpi', 'consumer prices', 'consumer price index'),),
    'us_pce': (('pce', 'personal consumption expenditures'),),
    'cme_metals_margin': (('cme', 'comex'), ('margin', 'margins')),
    'china_fight_to_the_end': (('china', 'chinese', 'beijing'), ('fight',)),
    'china_tariff_deadline': (('china', 'chinese', 'beijing'), ('tariff', 'tariffs')),
    'china_trade_consensus': (('china', 'chinese', 'beijing'),),
    'china_fentanyl_tariffs': (('china', 'chinese', 'beijing'), ('fentanyl', 'synthetic opioids')),
    'canada_china_tariff': (('canada', 'canadian'), ('china', 'chinese', 'beijing')),
    'russia_ukraine_peace_talks': (('ceasefire', 'cease fire', 'peace talks', 'peace plan',
                                  'peace framework', 'peace deal', 'truce'),),
    'supreme_court_tariff_case': (('supreme court', 'ieepa', 'section 122'), ('tariff', 'tariffs')),
}


def identify(tag, anchor):
    for route_tag, name, trigger, evidence, window in ROUTES:
        relates = tag == route_tag or (tag == 'fed_rate_cuts_and_shutdown' and name in {'us_cpi', 'us_pce', 'us_payrolls'})
        if relates and trigger.search(anchor):
            return name, evidence, window
    return 'anchor_overlap', None, timedelta(days=21)


def informative(text):
    return frozenset(word for word in text.split() if len(word) >= 3 and word not in STOP and not word.isdecimal())


def bigrams(text):
    tokens = text.split()
    return frozenset(zip(tokens, tokens[1:]))


def score(name, anchor, text, anchor_terms, anchor_pairs, broad_terms):
    """A positive score means sufficient evidence for a relevance candidate."""
    if name == 'bofa_gold_crowding':
        return 3 if BOFA_ANCHOR.search(text) else 1
    if name in {'us_cpi', 'us_pce'} and not US.search(text) and FOREIGN_INFLATION.search(text):
        return 0
    if name == 'china_tariff_deadline':
        dates = {(month[:3], int(day)) for month, day in DEADLINE.findall(text)}
        anchor_dates = {(month[:3], int(day)) for month, day in DEADLINE.findall(anchor)}
        if not dates.intersection(anchor_dates):
            return 0
        # Prefer the largest quoted rate when the report mentions both the
        # current rate and a threatened rate for the deadline.
        rates = RATE.findall(anchor)
        return 3 if not rates or max(rates, key=int) in RATE.findall(text) else 1
    if name != 'anchor_overlap':
        return 2
    shared = anchor_terms.intersection(informative(text))
    distinctive = shared - broad_terms
    pair = any(a in shared and b in shared and (a in distinctive or b in distinctive)
               for a, b in anchor_pairs.intersection(bigrams(text)))
    if len(distinctive) >= 2 and (pair or len(distinctive) >= 5):
        return min(8, len(distinctive) + 2*pair)
    return 0


def normalized(text):
    return ' '.join(words(re.sub(r'(\d)\s*%', r'\1 percent', text)))


def lead(text):
    first_paragraph = text.strip().split('\n\n', 1)[0]
    return ' '.join(normalized(first_paragraph).split()[:60])


def comparable_cpi(text):
    """Round to official headline precision for release commentary comparisons."""
    return {(component, Decimal(value).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))
            for component, value in cpi_readings(text.casefold()).items()}

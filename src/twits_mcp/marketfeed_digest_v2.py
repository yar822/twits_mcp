"""Compilation-format filter; no region, stock, topic or financial-word lists."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path
import re
from .marketfeed_digest_v1 import reviews as previous_reviews
from .filter_digest_settings_v2 import default_rules,normalize_heading

VERSION='marketfeed-digest-v2-structure'
CHANNEL=-1001263412188
WORDS=re.compile(r'\b[A-Za-z]+\b')
TICKER=re.compile(r'^\s*(?:[-*•▪]\s*)?\$([A-Z]{1,6})\b(.*)',re.I|re.S)
QUOTE=re.compile(r'^\s*[#$]?[A-Z][A-Z0-9!./_-]{0,18}\s+(?:[-+]?\d[\d,.]*%?|FLAT)(?:\s+[-+]?\d[\d,.]*%?)*\s*$',re.I)
TAG_LINE=re.compile(r'^(?:[#\$][\w!./_-]+\s*)+(?:\.{3}|…)?\s*$')
BULLET=re.compile(r'^\s*(?:[-*•▪]|\d+[.)])\s+\S')
CAUSE=re.compile(r'\b(?:after|following|in response to|because of|on the back of)\s+((?:\w+\s+){0,3}\w+)',re.I)
CAUSAL_CONTEXT=re.compile(r'\b(?:as|after|following|amid|because|on)\b',re.I)
CALENDAR=re.compile(r'^\W*(?:looking ahead|speakers include)\b',re.I)


@lru_cache(maxsize=1)
def reviews():
    added=json.loads(Path(__file__).with_name('digest_reviews_v2_additions.json').read_text())
    result=dict(previous_reviews())
    for key,value in added.items():
        if key in result and result[key]['decision']!=value['decision']:raise ValueError('Conflicting digest review')
        result[key]=value
    return result


@lru_cache(maxsize=128)
def heading_pattern(phrase):
    return re.compile(r'(?<!\w)'+r'[\W_]+'.join(re.escape(w)for w in phrase.split())+r'(?!\w)',re.I)


def contains_heading(text,phrases):
    # Require heading position, not an ordinary sentence mentioning a market
    # opening or a digest. Prefixes are generic; no region/company vocabulary.
    for line in text.splitlines():
        for phrase in phrases:
            m=heading_pattern(phrase).search(line)
            if not m:continue
            before=WORDS.findall(line[:m.start()]);after=line[m.end():].strip()
            if len(before)>2:continue
            if not before and len(WORDS.findall(line))<=18:return True
            if not after or not WORDS.findall(after) or after[0] in ':|[(!-–—':return True
    return False


def narrative_sections(text,rules):
    # Format grammar only: headings/dates/quote grids are not narrative stories.
    blocks=[]
    for paragraph in re.split(r'\n\s*\n',text):
        lines=[x.strip() for x in paragraph.splitlines() if x.strip()]
        if lines and contains_heading(lines[0],rules.headings+rules.sessions+rules.movers):lines=lines[1:]
        if not lines or all(QUOTE.fullmatch(x) or TAG_LINE.fullmatch(x) for x in lines):continue
        body='\n'.join(lines)
        if len(WORDS.findall(body))>=6:blocks.append(body)
    return blocks


def classify(text,channel=CHANNEL,rules=None):
    def result(decision,reason,details):
        return {'decision':decision,'reason':reason,'details':details,'version':VERSION if channel==CHANNEL else 'not_applied'}
    if channel!=CHANNEL:return result('not_applied','channel_not_enabled','Digest filter is enabled for MarketFeed only.')
    rules=rules or default_rules()
    reviewed=reviews().get(hashlib.sha256(text.encode('utf8')).hexdigest())
    if reviewed:return result(reviewed['decision'],'reviewed_'+reviewed['decision'],str(reviewed['reason']))
    lines=[x.strip() for x in text.splitlines() if x.strip()]
    if len(lines)<min(rules.minimum_sections,rules.minimum_companies):
        return result('keep','no_compilation_evidence','Too few physical sections for a narrative compilation.')
    if sum(bool(QUOTE.fullmatch(x)) for x in lines)>=3:
        other=[x for x in lines if not QUOTE.fullmatch(x) and not x.startswith(('#','$'))]
        if sum(len(WORDS.findall(x))for x in other)<=40:return result('keep','price_board','Quotation grid without independent narrative stories.')
    header='\n'.join(lines[:6]);is_digest=contains_heading(header,rules.headings);is_mover=contains_heading(header,rules.movers)
    is_session=contains_heading(header,rules.sessions)
    if not (is_digest or is_mover or is_session):return result('keep','no_compilation_evidence','No explicit compilation format; preserve single stories and ambiguous reports.')
    sections=narrative_sections(text,rules)
    if is_session and not (is_digest or is_mover):
        if sum(bool(BULLET.search(s))for s in sections)<rules.minimum_sections:
            return result('keep','no_compilation_evidence','Session/greeting label without a structured narrative list.')
        body=[s for s in sections if not CALENDAR.search(s)]
        if len(body)>=3 and all(CAUSAL_CONTEXT.search(s) for s in body):
            return result('keep','ambiguous_shared_context','Session format with causal/context-linked reports; preserve ambiguous multi-asset reactions.')
    causes=[CAUSE.search(s)for s in sections]
    if len(sections)>=3 and all(causes) and len({re.sub(r'\s+',' ',m[1].lower()).rstrip('.')for m in causes})==1:
        return result('keep','common_catalyst','Narrative sections share one explicit catalyst.')
    if is_mover:
        reports={}
        # A line with words describing a company is a report; price-only rows
        # and repeated sections for one ticker do not establish a compilation.
        for line in lines:
            m=TICKER.match(line)
            if m and len(WORDS.findall(m[2]))>=4 and not QUOTE.fullmatch(line):reports.setdefault(m[1].upper(),[]).append(line)
        bodies=[' '.join(v)for v in reports.values()]
        mc=[CAUSE.search(b)for b in bodies]
        if len(bodies)>=3 and all(mc) and len({re.sub(r'\s+',' ',m[1].lower()).rstrip('.')for m in mc})==1:
            return result('keep','common_catalyst','Company reports share one explicit catalyst.')
        if len(reports)>=rules.minimum_companies:
            return result('skip','multi_company_market_mover_compilation','Explicit mover compilation with separate ticker-led narrative reports.')
        return result('keep','no_compilation_evidence','Mover label without enough separate company reports.')
    subjects={tuple(WORDS.findall(s.lower().lstrip('-*•▪ '))[:4])for s in sections}
    if len(sections)>=rules.minimum_sections and len(subjects)>=rules.minimum_sections:
        return result('skip','labelled_narrative_compilation','Explicit compilation heading and multiple distinct narrative sections.')
    return result('keep','no_compilation_evidence','Compilation label without enough distinct narrative sections.')

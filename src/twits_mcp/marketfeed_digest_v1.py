"""Asset-independent MarketFeed compilation gate; preserve ambiguous stories.

Reconciles shared news-digest-v3 and background-single-story-v2, with
hash-bound reviewed keep/skip corrections, price-board and catalyst protection.
"""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

VERSION='marketfeed-digest-v1'
CHANNEL=-1001263412188
WORDS=re.compile(r'\b\w+\b')
BULLET=re.compile(r'^\s*(?:[-*•▪]|\d+[.)])\s+\S',re.M)
SEPARATOR=re.compile(r'^[\s━─═_—–-]{8,}$',re.M)
TICKER=re.compile(r'^\s*(?:[-*•▪]\s*)?\$([A-Z]{1,6})\b',re.I)
QUOTE=re.compile(r'^\s*[#$]?[A-Z][A-Z0-9!./_-]{0,18}\s+[-+]?\d[\d,.]*(?:\s+[-+]?\d[\d,.]*%?)+\s*$',re.I)
from .filter_digest_settings import default_rules



@lru_cache(maxsize=1)
def reviews():
    p=Path(__file__).with_name('digest_reviews_v1.json')
    if hashlib.sha256(p.read_bytes()).hexdigest()!='9399089e320c7d05ecb0b10600214e49298a0b91ca30adf56cb79eb8bf6ea8b6':
        raise ValueError('Reviewed digest registry hash mismatch')
    data=json.loads(p.read_text(encoding='utf8'))
    if len(data)!=580 or any(v['decision'] not in ('keep','skip') for v in data.values()):
        raise ValueError('Invalid reviewed digest registry')
    return data


def classify(text,channel=CHANNEL,rules=None):
    def result(decision,reason,details):
        return {'decision':decision,'reason':reason,'details':details,'version':VERSION if channel==CHANNEL else 'not_applied'}
    if channel!=CHANNEL:
        return result('not_applied','channel_not_enabled','Digest filter is enabled for MarketFeed only.')
    rules=rules or default_rules()
    t=rules.thresholds
    reviewed=reviews().get(hashlib.sha256(text.encode('utf8')).hexdigest())
    if reviewed:
        return result(reviewed['decision'],'reviewed_'+reviewed['decision'],str(reviewed['reason']))
    lines=[line.strip() for line in text.splitlines() if line.strip()]
    quote_lines=[x for x in lines if QUOTE.fullmatch(x)]
    prose=[x for x in lines if x not in quote_lines and not x.startswith(('#','$'))]
    if len(quote_lines)>=t['price_board_min_rows'] and sum(len(WORDS.findall(x)) for x in prose)<=t['price_board_max_prose_words']:
        return result('keep','price_board','Quotation grid without independent narrative stories.')
    blocks=[p.strip() for p in re.split(r'\n\s*\n',text) if p.strip()]
    story_blocks=[b for b in blocks if len(WORDS.findall(b))>=t['minimum_story_words']
                  and not (b.count('\n')==0 and (QUOTE.fullmatch(b) or rules.HEADING.search(b) or rules.MOVER.search(b)))]
    causes=[rules.CAUSE.search(b) for b in story_blocks]
    if len(story_blocks)>=t['minimum_common_catalyst_blocks'] and all(causes):
        keys=[re.sub(r'\s+',' ',m.group(1).lower()).rstrip('.') for m in causes]
        if len(set(keys))==1:
            return result('keep','common_catalyst','All story blocks describe the same explicit catalyst.')
    reactions=[b for b in story_blocks if not rules.CALENDAR.search(b)]
    if len(reactions)>=t['minimum_reaction_blocks'] and all(rules.REACTION.search(b) and not rules.UPDATE.search(b) for b in reactions):
        return result('keep','market_reaction_summary','Only market-reaction blocks plus calendar/housekeeping; no affirmative independent-story updates.')
    distinct=set()
    for block in blocks:
        matched=[i for i,d in enumerate(rules.DOMAINS) if d.search(block)]
        if len(matched)==1:distinct.add(matched[0])
    # Preserve the validated conservative shared v2/v3 paths.
    long=len(text.strip())>=t['long_report_min_characters'] and len(text.split())>=t['long_report_min_words'] and len(blocks)>=t['long_report_min_blocks']
    if long and len(distinct)>=t['minimum_distinct_domains'] and (len(SEPARATOR.findall(text))>=t['minimum_separator_lines'] or (rules.MARKER.search(text) and len(BULLET.findall(text))>=t['minimum_bullet_lines'])):
        return result('skip','multi_story_digest_structure','Structured compilation with at least three separately represented topic domains.')
    if long and rules.MOVER.search(text):
        companies=set();updates=set()
        for block in blocks:
            m=TICKER.search(block)
            if m:
                companies.add(m[1].upper())
                if rules.UPDATE.search(block):updates.add(m[1].upper())
        if len(companies)>=t['minimum_distinct_companies'] and len(updates)>=t['minimum_company_updates']:
            return result('skip','multi_company_market_mover_compilation','Mover heading, at least three companies and two company-update sections.')
    # Background coverage, tightened for unseen texts: require narrative blocks
    # with independent subjects, not a label plus arbitrary layout alone.
    header='\n'.join(lines[:t['header_line_limit']])
    if rules.HEADING.search(header) and len(story_blocks)>=t['minimum_roundup_blocks']:
        subjects={tuple(WORDS.findall(b.lower().lstrip('-*•▪ '))[:t['subject_prefix_words']]) for b in story_blocks}
        if len(subjects)>=t['minimum_distinct_subjects'] and len(distinct)>=t['minimum_roundup_domains']:
            return result('skip','labelled_roundup_independent_blocks','Roundup heading and three distinct narrative blocks across independent topic domains.')
    return result('keep','no_compilation_evidence','No affirmative independent-story compilation evidence; retain ambiguous or single-topic reports.')

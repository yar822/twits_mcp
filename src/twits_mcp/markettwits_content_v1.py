"""MarketTwits content-only rules, transferred from the reviewed v4 experiment.

The classification body is preserved; settings are explicitly supplied per batch.
"""
import re

VERSION = 'markettwits-content-v4'
TAGS = re.compile(r'#([\w]+)', re.UNICODE)
WORDS = re.compile(r'[^\W\d_]+', re.UNICODE)

def classify(text, settings):
    SETTINGS = settings
    tags = set(TAGS.findall(text.casefold()))
    hits = []
    for tag, reason in SETTINGS['excluded_tags'].items():
        if tag in tags:
            hits.append((reason, '#'+tag))
    body = text
    for pat in SETTINGS['boilerplate']:
        body = re.sub(pat,'',body,flags=re.I)
    body = re.sub(r'https?://\S+','',TAGS.sub('',body)).strip()
    body = re.sub(r'^[^\w]+','',body)
    if re.search(SETTINGS['advertising_disclosure'],body,re.I):
        hits.append(('advertisement','explicit disclosure'))
    if re.search(SETTINGS['promotion_subject'],body,re.I) and re.search(SETTINGS['promotion_invitation'],body,re.I):
        hits.append(('promotion','event/product subject plus invitation'))
    if re.search(SETTINGS['broker_invitation'],body,re.I|re.S):
        hits.append(('promotion','invitation to open a trading account via a link'))
    if re.search(SETTINGS['broker_access_invitation'],body,re.I|re.S) and re.search(r'подробнее|по ссылке',body,re.I):
        hits.append(('promotion','broker access pitch plus action link'))
    lines = [line.strip() for line in body.splitlines() if WORDS.search(line)]
    heading = lines[0].casefold() if lines else ''
    if re.search(SETTINGS['calendar_heading'],heading,re.I):
        hits.append(('calendar','daily/weekly heading after boilerplate'))
    if re.search(SETTINGS['reminder_heading'],heading,re.I) and re.search(SETTINGS['time_pattern'],body,re.I):
        hits.append(('calendar_reminder','upcoming release plus scheduled time'))
    if (re.search(SETTINGS['dated_earnings_notice'],heading,re.I)
            and len(lines)==1 and not re.search(SETTINGS['actual_financial_figures'],body,re.I)):
        hits.append(('calendar_reminder','dated earnings-release notice without results'))
    if (re.search(SETTINGS['scheduled_speech'],body,re.I)
            and re.search(SETTINGS['speech_subject'],body,re.I)
            and re.search(SETTINGS['time_pattern'],body,re.I)
            and not re.search(r'заявил|сообщил|сказал|решил|повысил|снизил|выступил',body,re.I)):
        hits.append(('calendar_reminder','scheduled speech with time, without actual statement'))
    if (re.search(r'сегодня.{0,35}уже отчитались',heading,re.I)
            and not re.search(SETTINGS['actual_financial_figures'],body,re.I)):
        hits.append(('reporting_notice','list of reporting companies without results'))
    sections = [s for s in re.split(r'\n\s*\n',body) if len(WORDS.findall(s)) >= 4]
    if len(sections) >= SETTINGS['minimum_digest_sections'] and re.search(SETTINGS['digest_heading'],heading,re.I):
        hits.append(('digest','explicit roundup heading and sections'))
    if re.search(SETTINGS['routine_fx'],body,re.I):
        hits.append(('routine_fx_notice','official fixing notice'))
    if tags & set(SETTINGS['off_topic_tags']) or re.search(SETTINGS['entertainment_subject'],body,re.I):
        hits.append(('entertainment','known entertainment subject/tag'))
    # Context guard protects actual developments mixed with colourful language.
    news = bool(re.search(SETTINGS['news_context'],body,re.I))
    for pattern in SETTINGS['joke_patterns']:
        if re.search(pattern,body,re.I) and (not news or
                ('трамп' in pattern and re.match(r'^трамп (?:не )?бьет по ирану',heading,re.I)) or
                'макропрогноз' in pattern):
            hits.append(('empty_commentary',pattern))
            break
    if re.search(SETTINGS['live_status'],heading,re.I) and re.search(r'трансляци',body,re.I):
        # A link/status only: do not swallow an attached substantive statement.
        rest = re.sub(SETTINGS['live_status']+r'[^\n]*','',body,flags=re.I)
        rest = re.sub(r'трансляци\w*|прямая|смотреть|онлайн','',rest,flags=re.I)
        if not WORDS.search(rest):
            hits.append(('live_status_only','arrival plus broadcast link'))
    if (re.search(r'конгресс|форум|конференци|симпозиум',heading,re.I)
            and len(lines)==2 and re.fullmatch(r'смотреть|трансляция|прямой эфир',lines[-1],re.I)
            and not re.search(r'заявил|сообщил|сказал|решил',body,re.I)):
        hits.append(('live_status_only','conference title and broadcast link only'))
    if not news and re.search(SETTINGS['technical_commentary'],body,re.I):
        hits.append(('chart_commentary','technical state without explanatory development'))
    words = WORDS.findall(body)
    if not words:
        reason = 'price_only' if re.search(r'\d',body) else 'empty_content'
        hits.append((reason,'no prose after tags/links'))
    elif not news:
        # Full-body grammar, not a short-message cutoff. Uppercase Latin tickers
        # and asset names provided as hashtags are comparison-local identifiers.
        identifiers = {s.casefold() for s in re.findall(r'\b[A-Z][A-Z0-9]{1,14}\b',body)}
        allowed = set(SETTINGS['price_prose_vocabulary']) | tags | identifiers
        remaining = {w.casefold() for w in words} - allowed
        market = bool(tags & set(SETTINGS['price_market_tags']) or identifiers)
        movement = bool(re.search(r'[=<>%$€₽]|рекорд|раст[её]т|растут|пад[ае]ет|снижа|вырос|упал',body,re.I))
        if market and movement and not remaining:
            hits.append(('price_only','all prose belongs to price-state grammar'))
    reasons = list(dict.fromkeys(reason for reason,_ in hits))
    return dict(decision='skip' if reasons else 'keep', skip_reason=reasons[0] if reasons else None,
                all_skip_reasons=reasons, rule_matches=[dict(reason=r,match=m) for r,m in hits])
